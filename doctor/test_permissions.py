"""医生端 P0：身份守卫、跨医生越权、接诊与处方状态守卫。"""
from django.test import Client, TestCase
from django.urls import reverse

from core.models import Consultation, Doctor, Prescription
from core.tests_support import (
    add_item, create_actors, make_client, make_consult, make_drug,
    make_other_doctor, make_prescription,
)


class DoctorPermissionTests(TestCase):
    def setUp(self):
        self.actors = create_actors()
        self.doctor_id = self.actors['doctor']
        self.other_user = make_other_doctor()
        self.other_id = self.other_user.user_id
        self.doctor = make_client('doctor')
        self.other = make_client('doctor', phone='20000001')

    def test_anonymous_and_patient_are_redirected_to_doctor_login(self):
        anonymous = Client()
        response = anonymous.get(reverse('doctor:dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:staff_login', args=['doctor']))

        patient = make_client('patient')
        response = patient.get(reverse('doctor:dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:staff_login', args=['doctor']))

    def test_other_doctor_consult_detail_and_chat_are_denied(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.other_id)
        for url in (
            reverse('doctor:consult_detail', args=[consult.consult_id]),
            reverse('doctor:consult_chat', args=[consult.consult_id]),
        ):
            response = self.doctor.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse('doctor:dashboard'))

    def test_other_doctor_prescription_pages_and_submit_are_denied(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.other_id)
        presc = make_prescription(consult, doctor_id=self.other_id)
        for url in (
            reverse('doctor:prescription_edit', args=[presc.presc_id]),
            reverse('doctor:prescription_review', args=[presc.presc_id]),
        ):
            response = self.doctor.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.url, reverse('doctor:prescription_list'))

        response = self.doctor.post(
            reverse('doctor:prescription_submit', args=[presc.presc_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:prescription_list'))
        self.assertEqual(Prescription.objects.get(pk=presc.presc_id).status, '草稿')

    def test_other_doctor_cannot_prescribe_or_send_message(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.other_id)
        response = self.doctor.get(
            reverse('doctor:prescription_new', args=[consult.consult_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:dashboard'))

        response = self.doctor.post(
            reverse('doctor:send_message', args=[consult.consult_id]),
            {'content': '越权消息'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:dashboard'))

    def test_own_and_unassigned_consult_detail_are_visible(self):
        own = make_consult(self.actors['patient'], doctor_id=self.doctor_id)
        unassigned = make_consult(self.actors['patient'])
        for consult in (own, unassigned):
            response = self.doctor.get(
                reverse('doctor:consult_detail', args=[consult.consult_id]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, '主诉：轻微咳嗽两天')

    def test_cannot_accept_consult_already_owned_by_another_doctor(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.other_id)
        response = self.doctor.post(
            reverse('doctor:consult_accept', args=[consult.consult_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:dashboard'))
        consult.refresh_from_db()
        self.assertEqual((consult.doctor_id, consult.accepted),
                         (self.other_id, 0))

    def test_accept_pool_sets_owner_busy_and_logs(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.doctor_id)
        response = self.doctor.post(
            reverse('doctor:consult_accept', args=[consult.consult_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url,
                         reverse('doctor:consult_detail', args=[consult.consult_id]))
        consult.refresh_from_db()
        self.assertEqual(consult.accepted, 1)
        self.assertEqual(Doctor.objects.get(pk=self.doctor_id).work_status, 2)

    def test_busy_doctor_cannot_accept_second_consult(self):
        first = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                             accepted=1)
        second = make_consult(self.actors['patient'], doctor_id=self.doctor_id)
        response = self.doctor.post(
            reverse('doctor:consult_accept', args=[second.consult_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:dashboard'))
        second.refresh_from_db()
        self.assertEqual(second.accepted, 0)
        self.assertEqual(first.accepted, 1)

    def test_submit_without_items_is_blocked(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                               accepted=1)
        presc = make_prescription(consult)
        response = self.doctor.post(
            reverse('doctor:prescription_submit', args=[presc.presc_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url,
                         reverse('doctor:prescription_edit', args=[presc.presc_id]))
        self.assertEqual(Prescription.objects.get(pk=presc.presc_id).status, '草稿')

    def test_submitted_prescription_cannot_be_edited(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                               accepted=1)
        presc = make_prescription(consult, status='待审核')
        response = self.doctor.post(
            reverse('doctor:prescription_edit', args=[presc.presc_id]), {
                'drug_id': '', 'qty': '', 'dosage': '',
            })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url,
                         reverse('doctor:prescription_edit', args=[presc.presc_id]))
        self.assertEqual(Prescription.objects.get(pk=presc.presc_id).status, '待审核')

    def test_submit_valid_prescription_closes_consult_and_releases_doctor(self):
        consult = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                               accepted=1)
        Doctor.objects.filter(pk=self.doctor_id).update(work_status=2)
        presc = make_prescription(consult)
        add_item(presc, make_drug('DOC-1', '医生测试药'))
        response = self.doctor.post(
            reverse('doctor:prescription_submit', args=[presc.presc_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('doctor:prescription_list'))
        presc.refresh_from_db()
        consult.refresh_from_db()
        self.assertEqual((presc.status, presc.doctor_confirm), ('待审核', 1))
        self.assertEqual(consult.status, '已结束')
        self.assertEqual(Doctor.objects.get(pk=self.doctor_id).work_status, 1)

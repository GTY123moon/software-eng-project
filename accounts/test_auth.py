"""患者与职工认证 P0：登录、停用、角色错配、会话退出与患者越权。"""
from django.test import Client, TestCase
from django.urls import reverse

from core.models import Prescription, SysUser
from core.tests_support import (
    TEST_PASSWORD, TEST_PHONES, add_item, create_actors, login, make_client,
    make_consult, make_drug, make_other_patient, make_prescription,
)


class AuthAndOwnershipTests(TestCase):
    def setUp(self):
        self.actors = create_actors()
        self.patient = make_client('patient')

    def test_patient_login_success_sets_session(self):
        client = Client()
        response = login(client, 'patient')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:dashboard'))
        self.assertEqual(client.session['patient_id'], self.actors['patient'])
        self.assertEqual(client.session['role_type'], 1)

    def test_patient_wrong_password_is_rejected(self):
        client = Client()
        response = login(client, 'patient', secret='wrong-password')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '手机号或密码错误')
        self.assertNotIn('patient_id', client.session)

    def test_disabled_patient_cannot_login(self):
        SysUser.objects.filter(pk=self.actors['patient']).update(status=0)
        client = Client()
        response = login(client, 'patient')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '该账号已停用')
        self.assertNotIn('patient_id', client.session)

    def test_staff_login_rejects_wrong_role(self):
        client = Client()
        response = client.post('/accounts/staff/pharmacist/', {
            'phone': TEST_PHONES['doctor'], 'secret': TEST_PASSWORD,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '工作账号或内部密钥错误')
        self.assertNotIn('staff_pharmacist_id', client.session)

    def test_staff_login_rejects_missing_role_profile(self):
        SysUser.objects.create(user_id=30009, name='无药师档案', phone='30000009',
                               password=TEST_PASSWORD, role_type=3, status=1)
        client = Client()
        response = client.post('/accounts/staff/pharmacist/', {
            'phone': '30000009', 'secret': TEST_PASSWORD,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '不是药师档案')
        self.assertNotIn('staff_pharmacist_id', client.session)

    def test_disabled_staff_cannot_login(self):
        SysUser.objects.filter(pk=self.actors['doctor']).update(status=0)
        client = Client()
        response = login(client, 'doctor')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '该账号已停用')
        self.assertNotIn('staff_doctor_id', client.session)

    def test_admin_login_redirects_to_adminpanel(self):
        client = Client()
        response = login(client, 'admin')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('adminpanel:dashboard'))
        self.assertEqual(client.session['staff_admin_id'], 1)

    def test_logout_flushes_session(self):
        response = self.patient.get(reverse('accounts:logout'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:role_select'))
        self.assertNotIn('patient_id', self.patient.session)

    def test_role_select_and_dashboard_guard(self):
        anonymous = Client()
        self.assertEqual(anonymous.get(reverse('accounts:role_select')).status_code, 200)
        response = anonymous.get(reverse('accounts:dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:login'))

    def test_patient_cannot_open_another_patients_consult(self):
        other = make_other_patient()
        consult = make_consult(other.user_id, doctor_id=self.actors['doctor'])
        response = self.patient.get(
            reverse('accounts:consult_chat', args=[consult.consult_id]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:messages'))

        response = self.patient.get(
            reverse('accounts:call_signal', args=[consult.consult_id]))
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['error'], 'not_found')

    def test_patient_cannot_open_another_patients_prescription(self):
        other = make_other_patient()
        consult = make_consult(other.user_id, doctor_id=self.actors['doctor'])
        presc = make_prescription(consult, status='已通过')
        add_item(presc, make_drug('OTHER-1', '他人药品'))

        response = self.patient.get(
            reverse('accounts:prescription_detail', args=[presc.presc_id]))
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context['prescription'])
        self.assertNotContains(response, '他人药品')

    def test_patient_cannot_choose_pickup_for_another_patients_prescription(self):
        other = make_other_patient()
        consult = make_consult(other.user_id, doctor_id=self.actors['doctor'])
        presc = make_prescription(consult, status='已通过')
        response = self.patient.post(
            reverse('accounts:prescription_pickup', args=[presc.presc_id]),
            {'pickup_method': '0'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:prescription_list'))
        self.assertIsNone(Prescription.objects.get(pk=presc.presc_id).pickup_method)

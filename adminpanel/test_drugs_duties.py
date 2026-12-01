"""管理员后台 P1：药品目录与值班排班的校验和落库。"""
from django.test import TestCase
from django.urls import reverse

from core.models import Drug, DutySchedule, OperationLog
from core.tests_support import create_actors, make_client


class AdminDrugDutyTests(TestCase):
    def setUp(self):
        self.actors = create_actors()
        self.admin = make_client('admin')

    def test_create_drug_writes_row_and_log(self):
        response = self.admin.post(reverse('adminpanel:drug_add'), {
            'drug_code': 'NEW-1', 'name': '新药品', 'specification': '10mg',
            'unit_price': '12.50', 'stock_qty': '20', 'is_prescription': '1',
            'contraindication': '孕妇禁用',
        })
        self.assertEqual(response.status_code, 302)
        drug = Drug.objects.get(drug_code='NEW-1')
        self.assertEqual((drug.name, drug.stock_qty, str(drug.unit_price)),
                         ('新药品', 20, '12.50'))
        self.assertTrue(OperationLog.objects.filter(
            action='新增药品', target_id=drug.drug_id).exists())

    def test_duplicate_drug_code_is_rejected(self):
        response = self.admin.post(reverse('adminpanel:drug_add'), {
            'drug_code': 'E2E-A', 'name': '重复药品', 'specification': '10mg',
            'unit_price': '12.50', 'stock_qty': '20',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '已存在')
        self.assertEqual(Drug.objects.filter(drug_code='E2E-A').count(), 1)

    def test_negative_price_or_stock_is_rejected(self):
        response = self.admin.post(reverse('adminpanel:drug_add'), {
            'drug_code': 'BAD-1', 'name': '非法药品', 'specification': '10mg',
            'unit_price': '-1', 'stock_qty': '-5',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '单价不能为负数')
        self.assertContains(response, '库存不能为负数')
        self.assertFalse(Drug.objects.filter(drug_code='BAD-1').exists())

    def test_once_duty_is_created(self):
        before = DutySchedule.objects.filter(
            doctor_id=self.actors['doctor'], weekday__isnull=True).count()
        response = self.admin.post(reverse('adminpanel:duty_add'), {
            'mode': 'once', 'doctor_id': str(self.actors['doctor']),
            'shift_type': '白班', 'status': '正常',
            'start_time': '2026-12-03T08:00+08:00',
            'end_time': '2026-12-03T12:00+08:00',
        })
        self.assertEqual(response.status_code, 302)
        self.assertEqual(DutySchedule.objects.filter(
            doctor_id=self.actors['doctor'], weekday__isnull=True).count(),
            before + 1)

    def test_duty_end_before_start_is_rejected(self):
        response = self.admin.post(reverse('adminpanel:duty_add'), {
            'mode': 'once', 'doctor_id': str(self.actors['doctor']),
            'shift_type': '白班', 'status': '正常',
            'start_time': '2026-12-03T12:00+08:00',
            'end_time': '2026-12-03T08:00+08:00',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '结束时间必须晚于开始时间')

    def test_overlapping_once_duty_is_rejected(self):
        DutySchedule.objects.create(
            doctor_id=self.actors['doctor'], shift_type='白班', status='正常',
            start_time='2026-12-04T08:00+08:00',
            end_time='2026-12-04T12:00+08:00', created_by=1)
        response = self.admin.post(reverse('adminpanel:duty_add'), {
            'mode': 'once', 'doctor_id': str(self.actors['doctor']),
            'shift_type': '白班', 'status': '正常',
            'start_time': '2026-12-04T09:00+08:00',
            'end_time': '2026-12-04T11:00+08:00',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '已有排班')

    def test_duplicate_weekly_duty_is_rejected(self):
        response = self.admin.post(reverse('adminpanel:duty_add'), {
            'mode': 'weekly', 'doctor_id': str(self.actors['doctor']),
            'shift_type': '白班', 'status': '正常',
            'weekday': '0', 'start_time': '08:00', 'end_time': '12:00',
        })
        self.assertEqual(response.status_code, 302)
        response = self.admin.post(reverse('adminpanel:duty_add'), {
            'mode': 'weekly', 'doctor_id': str(self.actors['doctor']),
            'shift_type': '夜班', 'status': '正常',
            'weekday': '0', 'start_time': '20:00', 'end_time': '23:00',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '已有循环排班')

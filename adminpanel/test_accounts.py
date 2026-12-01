"""管理员后台 P0：权限、账号开通事务、停用启用与编辑冲突。"""
from unittest.mock import patch

from django.db import IntegrityError
from django.test import Client, TestCase
from django.urls import reverse

from core.models import Doctor, OperationLog, Pharmacist, SysUser
from core.tests_support import create_actors, make_client


class AdminAccountTests(TestCase):
    def setUp(self):
        self.actors = create_actors()
        self.admin = make_client('admin')

    def test_anonymous_and_doctor_are_redirected_to_admin_login(self):
        anonymous = Client()
        response = anonymous.get(reverse('adminpanel:account_list'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:staff_login', args=['admin']))

        doctor = make_client('doctor')
        response = doctor.get(reverse('adminpanel:account_list'))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse('accounts:staff_login', args=['admin']))

    def test_create_doctor_writes_user_profile_and_log(self):
        response = self.admin.post(reverse('adminpanel:account_add'), {
            'role': '2', 'name': '新医生', 'phone': '20000001',
            'password': '123456', 'gender': '男',
            'department': '心内科', 'title': '主治医师', 'skill': '高血压',
        })
        self.assertEqual(response.status_code, 302)
        user = SysUser.objects.get(phone='20000001')
        self.assertEqual((user.name, user.role_type, user.status), ('新医生', 2, 1))
        doctor = Doctor.objects.get(doctor_id=user.user_id)
        self.assertEqual((doctor.department, doctor.title, doctor.work_status),
                         ('心内科', '主治医师', 1))
        self.assertTrue(OperationLog.objects.filter(
            action='开通账号', target_id=user.user_id).exists())

    def test_create_pharmacist_writes_user_profile(self):
        response = self.admin.post(reverse('adminpanel:account_add'), {
            'role': '3', 'name': '新药师', 'phone': '30000001',
            'password': '123456', 'gender': '女',
            'pharmacist_type': '审方药师',
        })
        self.assertEqual(response.status_code, 302)
        user = SysUser.objects.get(phone='30000001')
        self.assertEqual(user.role_type, 3)
        profile = Pharmacist.objects.get(pharmacist_id=user.user_id)
        self.assertEqual((profile.pharmacist_type, profile.pharmacist_status),
                         ('审方药师', 1))

    def test_duplicate_phone_is_rejected_without_new_user(self):
        SysUser.objects.create(user_id=20002, name='已存在', phone='20000002',
                               password='123456', role_type=2, status=1)
        before = SysUser.objects.count()
        response = self.admin.post(reverse('adminpanel:account_add'), {
            'role': '2', 'name': '重复账号', 'phone': '20000002',
            'password': '123456', 'department': '心内科',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '已被占用')
        self.assertEqual(SysUser.objects.count(), before)

    def test_role_prefix_and_weak_secret_are_rejected(self):
        response = self.admin.post(reverse('adminpanel:account_add'), {
            'role': '2', 'name': '错前缀', 'phone': '30000002',
            'password': '123', 'department': '心内科',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '医生账号首位必须是 2')
        self.assertContains(response, '内部密钥至少 6 位')
        self.assertFalse(SysUser.objects.filter(phone='30000002').exists())

    def test_profile_failure_rolls_back_sys_user(self):
        with patch('adminpanel.views.Doctor.objects.create',
                   side_effect=IntegrityError('模拟医生档案写入失败')):
            response = self.admin.post(reverse('adminpanel:account_add'), {
                'role': '2', 'name': '回滚医生', 'phone': '20000003',
                'password': '123456', 'department': '心内科',
            })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '开通失败')
        self.assertFalse(SysUser.objects.filter(phone='20000003').exists())

    def test_toggle_disables_doctor_and_syncs_work_status(self):
        doctor_id = self.actors['doctor']
        response = self.admin.post(reverse('adminpanel:account_toggle',
                                           args=[doctor_id]))
        self.assertEqual(response.status_code, 302)
        user = SysUser.objects.get(pk=doctor_id)
        self.assertEqual(user.status, 0)
        self.assertEqual(Doctor.objects.get(pk=doctor_id).work_status, 0)
        self.assertTrue(OperationLog.objects.filter(
            action='停用账号', target_id=doctor_id).exists())

    def test_edit_rejects_phone_used_by_another_account(self):
        other = SysUser.objects.create(user_id=20004, name='其他医生',
                                       phone='20000004', password='123456',
                                       role_type=2, status=1)
        doctor_id = self.actors['doctor']
        response = self.admin.post(reverse('adminpanel:account_edit',
                                           args=[doctor_id]), {
            'action': 'save', 'name': '联调测试_doctor',
            'phone': other.phone, 'department': '测试内科',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '已被其他账号占用')
        self.assertEqual(SysUser.objects.get(pk=doctor_id).phone,
                         '13990000002')

    def test_account_list_filters_by_role_status_and_keyword(self):
        response = self.admin.get(reverse('adminpanel:account_list'), {
            'role': '2', 'status': '1', 'q': '联调测试_doctor',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row.user_id for row in response.context['rows']],
                         [self.actors['doctor']])
        self.assertEqual(response.context['total'], 1)

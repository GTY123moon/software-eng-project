"""测试数据工厂与登录辅助。

只在隔离测试库中使用；不读取、不写入业务库。
文件名以 tests_ 开头会被 Django 发现，但本模块没有 TestCase，不产生用例。
"""
from datetime import timedelta

from django.test import Client
from django.utils import timezone

from core.models import (
    AiPreAssessment, Consultation, ConsultationMessage, Doctor, Drug,
    Patient, Prescription, PrescriptionItem, SysUser,
)
from pharmacist.test_support import TEST_PASSWORD, TEST_PHONES, create_actors

ADMIN_PHONE = '13990000000'

__all__ = [
    'ADMIN_PHONE', 'TEST_PASSWORD', 'TEST_PHONES', 'create_actors',
    'login', 'make_client', 'make_other_doctor', 'make_other_patient',
    'make_consult',
    'make_prescription', 'add_item', 'make_drug', 'make_ai', 'make_message',
]


def login(client, role, phone=None, secret=None):
    """通过真实登录视图建立会话，不用 session 注入。"""
    if role == 'patient':
        return client.post('/accounts/login/', {
            'phone': phone or TEST_PHONES['patient'],
            'password': secret or TEST_PASSWORD,
        })
    if role not in ('doctor', 'pharmacist', 'admin'):
        raise ValueError('未知角色: %s' % role)
    if phone is None:
        phone = ADMIN_PHONE if role == 'admin' else TEST_PHONES[role]
    return client.post('/accounts/staff/%s/' % role, {
        'phone': phone,
        'secret': secret or TEST_PASSWORD,
    })


def make_client(role, phone=None):
    client = Client()
    response = login(client, role, phone=phone)
    if response.status_code != 302:
        raise AssertionError('%s 登录失败: %s' % (role, response.status_code))
    return client


def make_other_doctor(user_id=20001, phone='20000001', name='其他医生',
                      department='测试外科'):
    now = timezone.now()
    user = SysUser.objects.create(
        user_id=user_id, name=name, phone=phone,
        password=TEST_PASSWORD, role_type=2, status=1)
    Doctor.objects.create(
        doctor_id=user_id, department=department, title='主治医师',
        work_status=1)
    return user


def make_other_patient(user_id=20002, phone='13990000006', name='其他患者'):
    now = timezone.now()
    user = SysUser.objects.create(
        user_id=user_id, name=name, phone=phone,
        password=TEST_PASSWORD, role_type=1, status=1)
    Patient.objects.create(
        patient_id=user_id, id_card_no=str(user_id).zfill(18),
        medical_no='OTHER' + str(user_id), created_at=now,
        age=28, gender='男', allergy='无', medical_history='无')
    return user


def make_consult(patient_id, doctor_id=None, accepted=0, status='进行中',
                 record='主诉：轻微咳嗽两天', start_time=None):
    return Consultation.objects.create(
        patient_id=patient_id, doctor_id=doctor_id,
        record_content=record, status=status, accepted=accepted,
        start_time=start_time or (timezone.now() - timedelta(minutes=5)))


def make_prescription(consultation, doctor_id=None, patient_id=None,
                      status='草稿', ai_check_result='通过', created_at=None):
    return Prescription.objects.create(
        consultation_id=consultation.consult_id,
        doctor_id=doctor_id or consultation.doctor_id,
        patient_id=patient_id or consultation.patient_id,
        status=status, ai_check_result=ai_check_result,
        doctor_confirm=0, pickup_status=0,
        created_at=created_at or timezone.now(),
        updated_at=timezone.now())


def add_item(prescription, drug, qty=1, dosage='每日一次'):
    return PrescriptionItem.objects.create(
        prescription_id=prescription.presc_id,
        drug_id=drug.drug_id,
        drug_name=drug.name,
        qty=qty,
        dosage=dosage,
        unit_price=drug.unit_price,
        subtotal=drug.unit_price * qty)


def make_drug(code, name='测试药品', stock=100, price='10.00'):
    return Drug.objects.create(
        drug_code=code, name=name, specification='测试规格',
        unit_price=price, stock_qty=stock, is_prescription=1)


def make_ai(consultation, risk_level='中低危', summary='测试摘要',
            review_result=None):
    return AiPreAssessment.objects.create(
        consultation_id=consultation.consult_id,
        risk_level=risk_level,
        ai_summary=summary,
        review_result=review_result,
        created_at=timezone.now())


def make_message(consultation, sender_role='患者', content='测试消息',
                 read_status=0):
    return ConsultationMessage.objects.create(
        consultation_id=consultation.consult_id,
        sender_role=sender_role,
        sender_id=(consultation.patient_id if sender_role in ('patient', '患者')
                   else consultation.doctor_id or 0),
        msg_type='text',
        content=content,
        send_time=timezone.now(),
        read_status=read_status)

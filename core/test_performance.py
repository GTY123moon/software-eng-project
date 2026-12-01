"""非功能基线测试：关键页面响应时间与 AI 本地降级耗时。

本文件只验证单请求基线，真实 1000 并发压测见 performance/locustfile.py。
阈值来自需求规格：问诊消息响应 < 2 秒，AI 预问诊 < 1 秒。
"""
import time
from unittest.mock import patch

from django.test import Client, TestCase
from django.urls import reverse

from core.ai_service import assess_risk, next_guide_question
from core.tests_support import (
    create_actors, make_client, make_consult, make_message,
)


class PerformanceBaselineTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.actors = create_actors()
        cls.consult = make_consult(
            cls.actors['patient'], doctor_id=cls.actors['doctor'], accepted=1)
        for index in range(200):
            role = '患者' if index % 2 == 0 else '医生'
            make_message(cls.consult, sender_role=role, content='性能基线消息 %d' % index)

    def setUp(self):
        self.public_client = Client()
        self.patient_client = make_client('patient')
        self.doctor_client = make_client('doctor')
        self.pharmacist_client = make_client('pharmacist')
        self.admin_client = make_client('admin')

    def _timed_get(self, client, url, label, limit=2.0):
        start = time.perf_counter()
        response = client.get(url)
        elapsed = time.perf_counter() - start
        self.assertEqual(response.status_code, 200)
        self.assertLess(
            elapsed, limit,
            '%s 耗时 %.3fs，超过 %.1fs 基线' % (label, elapsed, limit))
        return response

    def test_patient_message_poll_under_2s(self):
        response = self._timed_get(
            self.patient_client,
            reverse('accounts:consult_messages', args=[self.consult.consult_id]),
            '患者端问诊消息轮询')
        payload = response.json()
        self.assertGreaterEqual(payload['count'], 200)

    def test_doctor_message_poll_under_2s(self):
        self._timed_get(
            self.doctor_client,
            reverse('doctor:messages_poll', args=[self.consult.consult_id]),
            '医生端问诊消息轮询')

    def test_primary_pages_under_2s(self):
        pages = [
            ('身份选择页', self.public_client, reverse('accounts:role_select')),
            ('患者工作台', self.patient_client, reverse('accounts:dashboard')),
            ('医生工作台', self.doctor_client, reverse('doctor:dashboard')),
            ('药师工作台', self.pharmacist_client, reverse('pharmacist:dashboard')),
            ('管理员工作台', self.admin_client, reverse('adminpanel:dashboard')),
        ]
        for label, client, url in pages:
            with self.subTest(page=label):
                self._timed_get(client, url, label)

    def test_ai_risk_local_assessment_under_1s(self):
        durations = []
        with patch('core.ai_service._remote_assess', return_value=None):
            for _ in range(10):
                start = time.perf_counter()
                result = assess_risk('我胸痛得厉害，喘不上气')
                durations.append(time.perf_counter() - start)
                self.assertEqual(result['source'], '本地规则降级')
        self.assertLess(
            max(durations), 1.0,
            'AI 风险分级最慢 %.3fs，超过 1s 基线' % max(durations))

    def test_ai_guide_local_fallback_under_1s(self):
        durations = []
        with patch('core.ai_service._remote_guide_next', return_value=None):
            for _ in range(10):
                start = time.perf_counter()
                result = next_guide_question([{'role': '患者', 'text': '我头痛'}])
                durations.append(time.perf_counter() - start)
                self.assertIn('question', result)
        self.assertLess(
            max(durations), 1.0,
            'AI 引导追问最慢 %.3fs，超过 1s 基线' % max(durations))

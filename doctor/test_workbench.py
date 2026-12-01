"""医生端 P1：工作台队列、统计、历史问诊与全局待办。"""
from django.test import TestCase
from django.urls import reverse

from core.tests_support import (
    create_actors, make_ai, make_client, make_consult, make_message,
    make_other_doctor, make_prescription,
)


class DoctorWorkbenchTests(TestCase):
    def setUp(self):
        self.actors = create_actors()
        self.doctor_id = self.actors['doctor']
        self.other_id = make_other_doctor().user_id
        self.doctor = make_client('doctor')

    def test_workbench_only_shows_own_pool_and_active_consult(self):
        own_pool = make_consult(self.actors['patient'], doctor_id=self.doctor_id)
        own_mine = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                                accepted=1)
        other_pool = make_consult(self.actors['patient'], doctor_id=self.other_id)
        other_mine = make_consult(self.actors['patient'], doctor_id=self.other_id,
                                  accepted=1)

        response = self.doctor.get(reverse('doctor:dashboard'))
        self.assertEqual(response.status_code, 200)
        pool_ids = [row['id'] for row in response.context['pool']]
        mine_ids = [row['id'] for row in response.context['mine']]
        self.assertEqual(pool_ids, [own_pool.consult_id])
        self.assertEqual(mine_ids, [own_mine.consult_id])
        self.assertNotIn(other_pool.consult_id, pool_ids)
        self.assertNotIn(other_mine.consult_id, mine_ids)

    def test_workbench_counts_and_draft_prescription_are_scoped(self):
        mine = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                            accepted=1)
        make_ai(mine, summary='待复核摘要')
        make_prescription(mine, status='草稿')
        make_prescription(mine, status='待审核')

        response = self.doctor.get(reverse('doctor:dashboard'))
        self.assertEqual(response.context['counts'], {
            'pool': 0, 'mine': 1, 'ai': 1, 'draft': 1,
        })

    def test_history_only_contains_own_ended_consults(self):
        own_history = make_consult(self.actors['patient'],
                                   doctor_id=self.doctor_id, status='已结束')
        other_history = make_consult(self.actors['patient'],
                                     doctor_id=self.other_id, status='已结束')

        response = self.doctor.get(reverse('doctor:dashboard'))
        history_ids = [row['id'] for row in response.context['history']]
        self.assertIn(own_history.consult_id, history_ids)
        self.assertNotIn(other_history.consult_id, history_ids)

    def test_todo_aggregates_queue_ai_and_unread_for_own_consults(self):
        pool = make_consult(self.actors['patient'], doctor_id=self.doctor_id)
        mine = make_consult(self.actors['patient'], doctor_id=self.doctor_id,
                            accepted=1)
        make_ai(mine)
        make_message(mine, sender_role='患者', content='患者新留言')
        other = make_consult(self.actors['patient'], doctor_id=self.other_id,
                             accepted=1)
        make_message(other, sender_role='患者', content='别人的留言')

        response = self.doctor.get(reverse('doctor:todo'))
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload['badges'], {'queue': 1, 'ai': 1, 'unread': 1})
        kinds = [item['kind'] for item in payload['calls']]
        self.assertEqual(kinds.count('consult_queue'), 1)
        self.assertEqual(kinds.count('ai_review'), 1)
        self.assertEqual(kinds.count('message'), 1)
        self.assertNotIn(str(other.consult_id),
                         [item['url'] for item in payload['calls']])

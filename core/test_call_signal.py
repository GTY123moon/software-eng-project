"""视频信令 P1：房间隔离、Offer/Answer、ICE 队列、挂断与过期。"""
import shutil
import tempfile
from threading import Barrier, Thread
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from core import call_signal


class CallSignalTests(SimpleTestCase):
    def setUp(self):
        self.media_root = tempfile.mkdtemp(prefix='call-signal-')
        self.override = override_settings(MEDIA_ROOT=self.media_root)
        self.override.enable()

    def tearDown(self):
        self.override.disable()
        shutil.rmtree(self.media_root, ignore_errors=True)

    def test_rooms_are_isolated_by_consultation(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        call_signal.post(1, 'doctor', {'type': 'offer', 'sdp': 'offer-1'})
        self.assertEqual(call_signal.poll(1, 'patient')['offer']['sdp'], 'offer-1')
        self.assertEqual(call_signal.poll(2, 'patient')['status'], 'idle')

    def test_offer_and_answer_are_visible_only_to_the_other_side(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        call_signal.post(1, 'doctor', {'type': 'offer', 'sdp': 'offer-1'})
        patient_view = call_signal.poll(1, 'patient')
        self.assertEqual(patient_view['status'], 'ringing')
        self.assertEqual(patient_view['offer']['sdp'], 'offer-1')
        self.assertIsNone(call_signal.poll(1, 'doctor')['offer'])

        call_signal.post(1, 'patient', {'type': 'answer', 'sdp': 'answer-1'})
        doctor_view = call_signal.poll(1, 'doctor')
        self.assertEqual(doctor_view['status'], 'connected')
        self.assertEqual(doctor_view['answer']['sdp'], 'answer-1')
        self.assertIsNone(call_signal.poll(1, 'patient')['answer'])

    def test_answer_survives_a_later_ice_post(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        call_signal.post(1, 'doctor', {'type': 'offer', 'sdp': 'offer-1'})
        call_signal.post(1, 'patient', {'type': 'answer', 'sdp': 'answer-1'})
        call_signal.post(1, 'doctor', {'type': 'ice', 'candidate': 'doctor-candidate'})
        self.assertEqual(call_signal.poll(1, 'doctor')['status'], 'connected')
        self.assertEqual(call_signal.poll(1, 'doctor')['answer']['sdp'], 'answer-1')

    def test_concurrent_answer_and_ice_do_not_lose_answer(self):
        for _ in range(20):
            call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
            call_signal.post(1, 'doctor', {'type': 'offer', 'sdp': 'offer-1'})
            barrier = Barrier(2)

            def worker(role, payload):
                barrier.wait()
                call_signal.post(1, role, payload)

            threads = [
                Thread(target=worker, args=('patient',
                                            {'type': 'answer', 'sdp': 'answer-1'})),
                Thread(target=worker, args=('doctor',
                                            {'type': 'ice', 'candidate': 'd1'})),
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(call_signal.poll(1, 'doctor')['answer']['sdp'], 'answer-1')

    def test_ice_candidates_are_queued_by_role_and_deduplicated(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        call_signal.post(1, 'patient', {'type': 'ice', 'candidate': 'p1'})
        call_signal.post(1, 'patient', {'type': 'ice', 'candidate': 'p1'})
        call_signal.post(1, 'patient', {'type': 'ice', 'candidate': 'p2'})
        self.assertEqual(call_signal.poll(1, 'doctor')['ice'], ['p1', 'p2'])

        call_signal.post(1, 'doctor', {'type': 'ice', 'candidate': 'd1'})
        self.assertEqual(call_signal.poll(1, 'patient')['ice'], ['d1'])

    def test_hangup_marks_room_ended(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        call_signal.post(1, 'doctor', {'type': 'hangup'})
        self.assertEqual(call_signal.poll(1, 'patient')['status'], 'ended')

    def test_expired_room_returns_idle(self):
        call_signal.post(1, 'doctor', {'type': 'call', 'mode': 'video'})
        with patch('core.call_signal.time.time',
                   return_value=call_signal.time.time() + call_signal.ROOM_TTL + 1):
            self.assertEqual(call_signal.poll(1, 'patient')['status'], 'idle')

"""Template regressions using synthetic frames, independent of personal recordings."""
import unittest
from pathlib import Path

import cv2
import numpy as np

from tasks.Mentorship.guard import GuardAction, decide_guard_invite, decide_guard_ready
from tasks.Mentorship.guardian_device import _selected
from tasks.Mentorship.vision import _ROOT, _RULES, detect, lineup_state


class GuardTemplateTests(unittest.TestCase):
    def blank(self):
        return np.zeros((720, 1280, 3), dtype=np.uint8)

    def stamp(self, frame, path, x, y):
        if not path.is_file():
            self.skipTest('Local task template unavailable: ' + path.name)
        bgr = cv2.imdecode(np.fromfile(str(path), np.uint8), cv2.IMREAD_COLOR)
        self.assertIsNotNone(bgr)
        h, w = bgr.shape[:2]
        frame[y:y+h, x:x+w] = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

    def page(self, kind):
        image = self.blank()
        filename, (x, y, _, _) = _RULES[kind]
        self.stamp(image, _ROOT / filename, x, y)
        return image

    def test_markers_reject_wrong_locations(self):
        for kind in ('guard_room', 'guard_entry', 'guard_challenge',
                     'guard_invite_entry', 'guard_invite_title', 'guard_invitation'):
            with self.subTest(kind=kind):
                filename, (x, y, _, _) = _RULES[kind]
                self.assertEqual(detect(self.page(kind), kind)[:2], (x, y))
                outside = self.blank()
                self.stamp(outside, _ROOT / filename, 0, 0)
                self.assertIsNone(detect(outside, kind))

    def test_invite_requires_name_and_selected_candidate(self):
        page = self.page('guard_invite_title')
        self.assertEqual(decide_guard_invite(page, self.blank(), '甲', '乙'), GuardAction.WAIT)
        self.assertEqual(decide_guard_invite(page, self.blank(), '乙', '乙'), GuardAction.SELECT_APPRENTICE)
        self.assertFalse(_selected(page, (500, 201)))
        page[181:241, 410:605] = (150, 215, 230)
        self.assertTrue(_selected(page, (500, 201)))
        self.assertEqual(decide_guard_invite(page, self.blank(), '乙', '乙', candidate_selected=True),
                         GuardAction.SEND_INVITE)

    def lock(self, frame, state):
        path = Path('tasks/Component/GeneralInvite/gi') / f'gi_{state}.png'
        self.stamp(frame, path, 32, 624)
        self.assertEqual(lineup_state(frame), state)

    def test_lock_requires_both_room_frames_and_confirmed_identities(self):
        mentor, student = self.page('guard_room'), self.page('guard_room')
        self.lock(mentor, 'lock')
        self.lock(student, 'unlock')
        self.assertEqual(decide_guard_ready(mentor, student, True), GuardAction.LOCK_APPRENTICE)
        self.assertEqual(decide_guard_ready(mentor, student, False), GuardAction.WAIT)
        self.assertEqual(decide_guard_ready(mentor, self.blank(), True), GuardAction.WAIT)
        student = self.page('guard_room')
        self.lock(student, 'lock')
        self.assertEqual(decide_guard_ready(mentor, student, True), GuardAction.START)

    def test_blank_or_ambiguous_lock_icons_have_no_state(self):
        frame = self.blank()
        self.assertIsNone(lineup_state(frame))
        self.lock(frame, 'lock')
        self.stamp(frame, Path('tasks/Component/GeneralInvite/gi/gi_unlock.png'), 160, 624)
        self.assertIsNone(lineup_state(frame))

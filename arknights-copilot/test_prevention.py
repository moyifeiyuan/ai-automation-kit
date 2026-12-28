"""No game or API required."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_prevention as p


class ExerciseTests(unittest.TestCase):
    def setUp(self):
        self.w = p.Window(93, 4, 2, 22, 31, 3)
        self.alarm = p.Warning(self.w)
        self.shield = p.Move('device', 10, (8, 5), 'Left')
        self.extra = p.Move('device', 10, (8, 7), 'Left')
        self.medic = p.Move('first', 18, (8, 5), 'Right')
        self.fast = p.Move('second', 9, (10, 7), 'Left')
        self.d = p.Defences(self.w, [self.shield, self.extra], self.medic, self.fast)

    def row(self, t, **kw):
        return dict(dict(t=t, view=2, kills=[28, 93], exercise=True, exclusive=True, slots=3,
                         cooldown=[], dp=90, cards={"first": 401, "second": 630, "device": 822}), **kw)

    def test_requires_prior_pose_two_frames_one_warning(self):
        for t in (1, 2):
            self.assertFalse(self.alarm.push(self.row(t)))
        self.assertFalse(self.alarm.push(self.row(3, view=4)))
        self.assertFalse(self.alarm.push(self.row(4)))
        self.assertTrue(self.alarm.push(self.row(5)))
        self.assertFalse(self.alarm.push(self.row(6)))

    def test_warning_missing_or_late(self):
        for k, v in (("exercise", False), ("view", None), ("slots", 4), ("cooldown", [899]),
                     ("kills", [28, 91]), ("kills", [33, 93])):
            a = p.Warning(self.w)
            a.push(self.row(0, view=4))
            a.push(self.row(1))
            self.assertFalse(a.push(self.row(2, **{k:v})), k)
        self.alarm.push(self.row(1, view=4))
        self.alarm.push(self.row(2))
        self.assertFalse(self.alarm.push(self.row(12)))

    def test_no_drag_unless_stable_and_exclusive(self):
        for k, v in (("exclusive", False), ("exercise", False), ("view", 4), ("slots", 0),
                     ("dp", 9), ("cards", {"device": 710}), ("cards", {}), ("kills", None)):
            self.assertIsNone(self.d.choose(self.row(1), self.row(2, **{k:v})), k)
        self.assertIsNone(self.d.choose(self.row(1), self.row(7)))

    def test_shields_staggered_and_do_not_replace_occupied(self):
        self.assertEqual(self.d.choose(self.row(1), self.row(2)), self.shield)
        self.d.attempted(self.shield, 3)
        self.assertIsNone(self.d.choose(self.row(2), self.row(4)))
        self.assertEqual(self.d.choose(self.row(4), self.row(5)), self.extra)
        self.assertIsNone(self.d.choose(self.row(5), self.row(6, occupied=[(8, 7)])))
        self.d.attempted(self.extra, 7)
        self.assertIsNone(self.d.choose(self.row(8), self.row(9)))

    def test_two_reserves(self):
        a = dict(cooldown=[810], slots=4)
        b = dict(cooldown=[810, 930], slots=5)
        self.assertEqual(self.d.choose(self.row(1, **a), self.row(2, **a)), self.medic)
        self.d.attempted(self.medic, 3)
        self.assertIsNone(self.d.choose(self.row(4, **a), self.row(5, **a)))
        self.assertEqual(self.d.choose(self.row(6, **b), self.row(7, **b)), self.fast)
        self.assertIsNone(self.d.choose(self.row(8), self.row(9)))

    def test_device_may_remain_in_hand(self):
        self.assertTrue(p.shield_spent(self.row(1), self.row(2, dp=81), self.shield))
        self.assertFalse(p.shield_spent(self.row(1), self.row(2), self.shield))
        self.assertFalse(p.shield_spent(self.row(1), self.row(2, dp=81, view=4), self.shield))

    def test_device_timer_and_missing_slot_cannot_trigger_reserves(self):
        before = self.row(1)
        after = self.row(2, cooldown=[820], dp=80)
        self.assertTrue(p.instant_device(before, after, self.shield))
        self.assertFalse(p.instant_device(before, {**after, "slots":4}, self.shield))
        self.assertFalse(p.instant_device(before, {**after, "cooldown":[410]}, self.shield))
        self.d.attempted(self.shield, 2, "spent", before)
        for slots, cooldown in ((3,[820]), (4,[820]), (3,[520]), (None,[520])):
            kw = dict(slots=slots, cooldown=cooldown)
            self.assertIsNone(self.d.choose(self.row(3, **kw), self.row(4, **kw)))
        kw = dict(slots=4, cooldown=[820, 510])
        self.assertEqual(self.d.choose(self.row(5, **kw), self.row(6, **kw)), self.medic)

"""Synthetic exercise observations, no emulator or assets."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_recovery as rec


class MonitorTest(unittest.TestCase):
    def setUp(self):
        self.m = rec.Monitor()
        self.t = 0
        self.row()
        self.row()

    def row(self, view=0, slots=2, cooling=0, start=10, kills=(28, 93), gap=2):
        self.t += gap
        cells = frozenset(((start, 7), (start+1, 7)))
        return self.m.push(rec.Reading(self.t, view, slots, cooling, cells, kills))

    def test_camera_not_loss(self):
        self.assertFalse(self.row(None, 4, 2))
        self.assertFalse(self.row(2, 4, 2))
        self.assertEqual(self.row(2), ())
        self.assertEqual(self.row(2), ("镜头切换",))
        self.assertEqual(self.m.loss, 0)

    def test_combined_impact(self):
        self.assertFalse(self.row(0, 4, 2, 11))
        self.assertEqual(self.row(0, 4, 2, 11), ("疑似整排位移", "确认退场"))
        self.assertFalse(self.row(0, 4, 2, 11))
        self.assertEqual(self.m.loss, 2)

    def test_no_cooldown_no_trigger(self):
        self.row(slots=4)
        self.assertFalse(self.row(slots=4))
        self.assertFalse(self.row(slots=4, cooling=2))
        self.assertFalse(self.row(slots=4, cooling=2, gap=11))
        self.assertFalse(self.row(slots=4, cooling=2, kills=(0, 93)))
        self.assertFalse(self.row(slots=4, cooling=2, kills=(0, 93)))
        self.assertEqual(self.m.loss, 0)

    def test_real_landmarks_required(self):
        im = np.zeros((100, 200, 3), np.uint8)
        patch = np.zeros((20, 20, 3), np.uint8)
        cv2.circle(patch, (10, 10), 6, (255, 120, 65), -1)
        view = rec.View(2, ((10, 10, patch), (80, 20, patch)))
        camera = rec.Camera({}, [view])
        im[10:30, 10:30] = patch
        self.assertIsNone(camera.locate(im))
        im[20:40, 80:100] = patch
        self.assertEqual(camera.locate(im), 2)
        self.assertIsNone(rec.Camera({}, [view, view]).locate(im))
        with self.assertRaises(ValueError):
            camera.project(None, (0, 0))


class CardTest(unittest.TestCase):
    def test_marker_override_only_for_bottom_row(self):
        with patch.object(rec.response, "cancel_mark", side_effect=[None, None, (533, 400)]) as mark:
            self.assertIsNone(rec.direction_mark(None, (674, 385)))
            self.assertEqual(mark.call_count, 1)
            self.assertEqual(rec.direction_mark(None, (674, 543)), (533, 400))
            mark.assert_called_with(None, (665, 519))

    def test_require_both_labels(self):
        frame = np.zeros((720, 1280, 3), np.uint8)
        self.assertFalse(rec.panel_matches(frame, frame))
        cv2.putText(frame, "name", (20, 206), 0, .8, (180, 180, 180), 2)
        cv2.putText(frame, "skill", (91, 430), 0, .8, (165, 165, 165), 2)
        self.assertTrue(rec.panel_matches(frame, frame.copy()))
        different = frame.copy()
        different[410:438] = 0
        self.assertFalse(rec.panel_matches(different, frame))
        different = frame.copy()
        different[182:211] = 0
        self.assertFalse(rec.panel_matches(different, frame))

    def setUp(self):
        self.a = dict(t=1, view=0, slots=3, cards={"A": 811}, exercise=True,
                      exclusive=True, confirmed_loss=True, dp=80, kills=[3, 93])
        self.b = dict(self.a, t=3)

    def test_gate(self):
        self.assertTrue(rec.can_recover(self.a, self.b, "A", 21, 93))
        for k, v in (("t", 10), ("view", None), ("slots", 0), ("cards", {"A": 905}),
                     ("dp", 10), ("kills", [3, 95]), ("kills", [1, 93]), ("exercise", False),
                     ("exclusive", False), ("confirmed_loss", False)):
            self.assertFalse(rec.can_recover(self.a, {**self.b, k: v}, "A", 21, 93), k)

    def test_verify(self):
        c = dict(self.b, slots=2, bar=True, cards={}, dp=61)
        self.assertTrue(rec.landed(self.a, c, "A", 21))
        for k, v in (("bar", False), ("slots", 3), ("cards", {"A": 810}), ("dp", 80),
                     ("view", 2), ("kills", [2, 93])):
            self.assertFalse(rec.landed(self.a, {**c, k: v}, "A", 21), k)

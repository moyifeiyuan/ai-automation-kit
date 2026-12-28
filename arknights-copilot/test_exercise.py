"""OS-10 public exercise gates. Synthetic frames and mocked controls only."""
import sys
import subprocess
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_exercise as x


class CaptureTest(unittest.TestCase):
    def test_transient_interrupt(self):
        front = Mock()
        device = x.assist.Device(front)
        failure = subprocess.CalledProcessError(3221225786, "adb")
        im = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(x.time, "sleep"), patch.object(x.prep, "raw_frame", side_effect=[failure, im]):
            self.assertEqual(device.frame().shape, im.shape)
            self.assertEqual(front.call_count, 2)
        with patch.object(subprocess, "check_call", side_effect=failure) as action:
            with self.assertRaises(subprocess.CalledProcessError):
                device.tap(128, 89)
            action.assert_called_once()

    def test_permanent_interrupt(self):
        device = x.assist.Device(Mock())
        device.width = 1280
        with patch.object(x.time, "sleep"), patch.object(x.prep, "raw_frame",
                side_effect=subprocess.TimeoutExpired("adb", 10)) as grab:
            with self.assertRaisesRegex(RuntimeError, "三次"):
                device.frame()
            self.assertIsNone(device.width)
            self.assertEqual(grab.call_count, 3)

    def test_focus_loss(self):
        device = x.assist.Device(Mock(side_effect=RuntimeError("切换应用")))
        with patch.object(x.prep, "raw_frame") as grab:
            with self.assertRaisesRegex(RuntimeError, "切换应用"):
                device.frame()
            grab.assert_not_called()


class TestPublicExercise(unittest.TestCase):
    def test_fast_portrait_still_requires_unique_skill(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        for name, skill, ok in (("绒默德克萨斯", "剑雨涝沱", True),
                                ("绒默德克萨斯", "剑雨", False),
                                ("德克萨斯", "剑雨滂沱", False)):
            eyes = Mock()
            eyes.words.side_effect = [[name], [skill]]
            self.assertEqual(x.identity(eyes, im, x.FAST), ok)

    def test_plan(self):
        plan = x.opening()
        x.ark.validate(plan, "act46side_10")
        deployed = [a["name"] for a in plan["actions"] if a["type"] == "Deploy"]
        self.assertEqual(len(deployed), 5)
        self.assertTrue({x.FAST, "Mon3tr"}.isdisjoint(deployed))
        self.assertEqual(plan["actions"][-1], {"type":"SkillDaemon"})

    def test_roster(self):
        labels = [n.upper() for n in x.TEAM]
        self.assertTrue(x.roster_ok(labels))
        self.assertFalse(x.roster_ok([v for v in labels if v != x.FAST]))

    def test_camera(self):
        for pose, left, right, gate in x.POSES:
            im = np.zeros((720, 1280, 3), dtype=np.uint8)
            for pt in (left, right):
                im[272:310, pt-8:pt+8] = (0, 120, 224)
                self.assertIsNone(x.locate(im))
            im[400:465, gate-12:gate+12] = (245, 130, 80)
            self.assertEqual(x.locate(im), pose)
            im[250:320, right-20:right+20] = 0
            self.assertIsNone(x.locate(im))

    def test_no_other_modes(self):
        for code, mode in (("OS-10", "Normal"), ("OS-9", "Exercise"), ("OS-10", "Raid")):
            with self.assertRaises(ValueError):
                x.run(dict(code=code, mode=mode), print)

    def test_stop_if_mode_changes(self):
        s, core = Mock(), Mock()
        with patch.object(x.prep, "mode", side_effect=["Exercise", "Normal"]):
            with self.assertRaises(ValueError):
                x.Session.opening_phase(s, core, Path("dummy"))
        core.a.start.assert_not_called()
        params = core.a.append_task.call_args.args[1]
        self.assertFalse(params["formation"] or params["use_sanity_potion"] or params["is_raid"])
        self.assertEqual(params["loop_times"], 1)

    def test_stop_before_handoff(self):
        s, core = Mock(), Mock()
        core.events = [(2, {"what":"CopilotAction", "details":{"action":"SkillDaemon"}})]
        s.alert.push.return_value = True
        with patch.object(x.time, "sleep"), patch.object(x.prep, "mode", return_value="Exercise"):
            self.assertTrue(x.Session.opening_phase(s, core, Path("dummy")))
        core.a.stop.assert_called_once()

    def test_confirm_two_frames_and_correct_code(self):
        s = Mock()
        with patch.object(x.time, "sleep"), patch.object(x.ark, "save") as save, \
                patch.object(x.adverse, "failure", return_value=False), \
                patch.object(x, "confirmed_result", side_effect=[True, False, True, True]):
            s.folder = Path("test")
            self.assertIn("三星", x.Session.finish(s, False))
            self.assertEqual(s.dev.frame.call_count, 4)
            save.assert_called_once()
        eyes = Mock()
        eyes.words.return_value = ["OS-9"]
        with patch.object(x.prep, "score", side_effect=[.45, .98]):
            self.assertFalse(x.confirmed_result(np.zeros((720,1280,3)), eyes))

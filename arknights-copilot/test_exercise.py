"""OS-10 public exercise gates. Synthetic frames and mocked controls only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_exercise as x


class TestPublicExercise(unittest.TestCase):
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

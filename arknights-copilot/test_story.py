import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_adverse as adv
import ark_story as story


EVENTS = [
    (20002, dict(taskchain="Copilot", details={"task": "BattleStartNormal"})),
    (20003, dict(taskchain="Copilot", what="CopilotAction")),
    (10002, dict(taskchain="Copilot")),
]


class StoryTests(unittest.TestCase):
    def setUp(self):
        self.im = np.zeros((720, 1280, 3), dtype=np.uint8)
        self.device = Mock()
        self.device.frame.return_value = self.im
        self.flow = story.Story("17-10", True, Mock())
        self.stop = Mock(return_value=False)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.enterContext(patch.object(story.time, "sleep"))

    def step(self):
        self.flow.step(self.im, Mock(), self.device, self.stop)

    def test_chain_order(self):
        self.assertTrue(story.completed(EVENTS))
        for events in ([], EVENTS[1:], EVENTS[:-1], EVENTS[::-1], EVENTS[:1] + EVENTS[2:],
                       EVENTS[:2] + [(10002, dict(taskchain="Fight"))]):
            self.assertFalse(story.completed(events))

    def test_question_and_title(self):
        with patch.object(story, "button", return_value=(800, 460)):
            def read(title, question="是否跳过剧情？"):
                words = Mock(side_effect=[[question], [title]])
                return story.confirmation(self.im, words, "17-10")
            self.assertTrue(read("《相变临界》 17-10 爱的尺度 行动后"))
            for wrong in ("17-11 行动后", "17-10 行动前", "17-10", "17-10 17-10 行动后",
                          "S17-10 行动后", "17-100 行动后", "17-10A 行动后", "行动后"):
                self.assertIsNone(read(wrong))
            self.assertIsNone(read("17-10 行动后", "是否恢复理智？"))

    def test_skip_only_is_not_a_story(self):
        with patch.object(story, "button", return_value=(1180, 52)):
            self.assertIsNone(story.opening(self.im, lambda _: ["跳过"]))
            self.assertTrue(story.opening(self.im, lambda _: ["自动 OFF", "跳过"]))

    def test_missing_or_duplicate_template(self):
        with patch.object(story, "template", return_value=None):
            self.assertIsNone(story.button(self.im, True))
        mark = np.random.default_rng(42).integers(0, 255, (30, 30), dtype=np.uint8)
        self.im[430:460, 740:770] = mark[:, :, None]
        with patch.object(story, "template", return_value=mark):
            self.assertEqual(story.button(self.im, True), (755, 445))
            self.im[430:460, 800:830] = mark[:, :, None]
            self.assertIsNone(story.button(self.im, True))

    def test_manual_does_not_touch(self):
        self.flow.enabled = False
        with patch.object(story, "opening", return_value=(1182, 50)):
            self.step()
            self.step()
        self.assertTrue(self.flow.manual)
        self.flow.progress.assert_called_once()
        self.device.tap.assert_not_called()

    def test_changing_frame_and_stop(self):
        with patch.object(story, "opening", side_effect=[(1182, 50), (1199, 50)]):
            self.step()
        self.assertTrue(self.flow.manual)
        self.flow = story.Story("17-10", True, Mock())
        self.stop.side_effect = [False, True]
        with patch.object(story, "opening", return_value=(1182, 50)):
            self.step()
        self.device.tap.assert_not_called()

    def test_one_click_per_action(self):
        with patch.object(story, "opening", return_value=(1182, 50)), \
             patch.object(story, "confirmation", return_value=(798, 462)):
            for _ in range(6):
                self.step()
        self.assertTrue(self.flow.confirmed)
        self.assertEqual([c.args for c in self.device.tap.call_args_list], [(1182, 50), (798, 462)])
        self.assertEqual(self.device.frame.call_count, 2)

    def test_mismatched_popup_stays_manual(self):
        with patch.object(story, "opening", return_value=(1182, 50)), \
             patch.object(story, "confirmation", side_effect=[None, (798, 462)]), \
             patch.object(story, "button", return_value=(798, 462)):
            self.step()
            self.step()
            self.step()
        self.assertTrue(self.flow.manual)
        self.device.tap.assert_called_once_with(1182, 50)

    def test_confirmation_expiry(self):
        with patch.object(story, "opening", return_value=(1182, 50)):
            self.step()
        self.flow.confirm_by = 0
        with patch.object(story, "confirmation", return_value=(798, 462)):
            self.step()
        self.assertTrue(self.flow.manual)
        self.device.tap.assert_called_once()

    def resolve(self, states):
        with patch.object(adv, "front"), patch.object(adv.prep, "frame", return_value=self.im), \
             patch.object(adv, "outcome", side_effect=states), patch.object(adv, "verify", return_value=.97):
            return adv.resolve("17-10", self.out, EVENTS, Mock(), self.flow)

    def test_plot_never_means_victory_or_retry(self):
        self.flow.confirmed = True
        self.flow.deadline = story.time.monotonic() + 30
        self.assertEqual(self.resolve(["lost", "lost"]), "unknown")
        self.assertEqual(self.resolve(["won", None]), "unknown")
        self.assertFalse((self.out / "verified.json").exists())
        self.assertEqual(self.resolve(["won", "won"]), "won")
        self.assertTrue((self.out / "verified.json").exists())

    def test_deadline_does_not_extend(self):
        self.flow.enabled = False
        with patch.object(story, "opening", return_value=(1182, 50)), \
             patch.object(story.time, "monotonic", side_effect=[0, 1, 2, 183]):
            self.assertEqual(self.resolve([None]), "unknown")
        self.assertFalse((self.out / "verified.json").exists())
        self.device.tap.assert_not_called()


if __name__ == "__main__":
    unittest.main()

"""Offline checks only. Synthetic pixels, no emulator or account."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_stage as stage
import ark_adverse as app
import ark_patch
import ark_signal


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.im = np.zeros((720, 1280, 3), np.uint8)
        self.im[645:683, 1060:1090, 2] = 160
        self.terms = {103: ["17-8."], 102: ["开始作战", "-21"], 98: ["常规作战"],
                      117: ["三星获得"], 77: ["31/180"]}
        self.words = lambda frame: self.terms[frame.shape[0]]

    def test_inspect(self):
        self.assertEqual(stage.verified_pair(self.im, self.im, self.words, "17-8"),
                         stage.Entry("17-8", 31, 21))

    def test_block_replay(self):
        other = self.im.copy()
        other[96:140, 1072:1122] = 240
        with self.assertRaises(ValueError):
            stage.verified_pair(self.im, other, self.words, "17-8")

    def test_bad_pages(self):
        for h, bad in [(103, ["17-80"]), (102, ["开始作战"]), (102, ["开始作战", "-210"]),
                       (77, ["12/180"]), (77, ["???"]), (117, []), (98, ["险地作战"])]:
            with self.subTest(h=h, bad=bad), patch.dict(self.terms, {h: bad}):
                with self.assertRaises(ValueError):
                    stage.inspect(self.im, self.words, "17-8")

    def test_map_read(self):
        ocr = Mock()
        mark = ([[600, 330], [680, 330], [680, 362], [600, 362]], "17-7", "0.758")
        ocr.return_value = ([mark], 0)
        ocr.text_recognizer.return_value = ([("17-7", .73)], 0)
        self.assertEqual(stage.node(self.im, ocr, "17-7"), (640, 346))
        ocr.text_recognizer.return_value = ([("17-1", .93)], 0)
        self.assertIsNone(stage.node(self.im, ocr, "17-7"))
        ocr.return_value = ([mark, mark], 0)
        self.assertIsNone(stage.node(self.im, ocr, "17-7"))

    def test_result(self):
        with patch.object(app.prep, "score", return_value=.95):
            self.assertIsNone(app.verify(self.im, "17-8", lambda _: ["17-7"]))
            self.assertTrue(app.verify(self.im, "17-8", lambda _: ["17-8"]))
        with patch.object(app.prep, "score", return_value=.50):
            self.assertIsNone(app.verify(self.im, "17-8", lambda _: ["17-8"]))

    def test_no_taps_when_already_won(self):
        self.im[96:140, 1072:1122] = 255
        with tempfile.TemporaryDirectory() as d, patch.object(app, "front"), \
             patch.object(app.prep, "frame", return_value=self.im), \
             patch.object(app.subprocess, "check_call") as tap, patch.object(app.ark, "Maa") as core, \
             patch("rapidocr_onnxruntime.RapidOCR") as reader:
            reader.return_value.side_effect = lambda im: ([(None, x, .9) for x in self.words(im)], 0)
            with self.assertRaises(ValueError):
                app.play("17-8", Path(d))
            tap.assert_not_called()
            core.assert_not_called()


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.grid = [[{"buildableType": 1}, {"buildableType": 2}]]
        self.plan = dict(opers=[dict(name="A")], actions=[
            dict(type="Deploy", name="A", location=[1, 0]), dict(type="SpeedUp"),
            dict(type="SkillDaemon")])

    def add(self, **kw):
        return ark_patch.reinforce(self.plan, "B", 3, 0, 0, "Left", self.grid, **kw)

    def test_early(self):
        copy = self.add(ready=True, after="A", reserves=[("C", 2)])
        self.assertEqual(copy["actions"][1]["name"], "B")
        self.assertEqual([x["skill_usage"] for x in copy["opers"][1:]], [1, 0])
        self.assertEqual(len(self.plan["opers"]), 1)
        self.assertEqual(self.add()["actions"][-2]["name"], "B")

    def test_refuse(self):
        for opts in (dict(after="D"), dict(reserves=[("B", 2)]), dict(reserves=[("A", 1)]),
                     dict(reserves=[(str(i), 2) for i in range(11)])):
            with self.assertRaises(ValueError):
                self.add(**opts)
        self.plan["actions"][0]["location"] = [0, 0]
        with self.assertRaises(ValueError):
            self.add()
        self.plan["actions"][0]["location"] = [1, 0]
        self.grid[0][0]["buildableType"] = 2
        with self.assertRaises(ValueError):
            self.add()

    def test_no_automatic_restart(self):
        for name in ("CheckIfStartOver", "检查重开", "MoveCamera"):
            self.plan["actions"][1]["type"] = name
            with self.assertRaises(ValueError):
                self.add()

    def test_simultaneous_loss(self):
        self.assertEqual(ark_signal.split([750, 1220], 4, 3, 4), ([750], [1220]))
        for first, last, delay in [(4, 4, 3), (4, 2, 1), (4, 3, 9), (None, 3, 2)]:
            self.assertEqual(ark_signal.split([1220], first, last, delay), ([1220], []))

    def test_device_window(self):
        model = ark_signal.Barricade()
        im = np.zeros((720, 1280, 3), np.uint8)
        def read(crops):
            return [(f"X{value}", .7)] * 2, 0
        value = 4
        model.classify(im, dict(cooldown=[]), read, 5)
        model.action("Deploy", "障碍物", 6)
        value = 3
        row = dict(cooldown=[750, 1220], hp=1)
        out = model.classify(im, row, read, 8)
        self.assertEqual(out["cooldown"], [750])
        self.assertEqual(out["hp"], 1)
        self.assertEqual(model.classify(im, row, read, 15)["cooldown"], [750, 1220])


if __name__ == "__main__":
    unittest.main()

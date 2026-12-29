"""Local-only exercises, no credentials or device required."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_memory as memory
import ark_pilot as pilot
import ark_practice as p


def report(code):
    title, w, h, *_ = p.STAGES[code]
    return dict(
        map=dict(
            name=title,
            width=w,
            height=h,
            stageId=p.sid(code),
            code=code,
            tiles=[[dict(buildableType=3) for _ in range(w)] for _ in range(h)],
        ),
        occupied=set(),
    )


def loss(code, k):
    return dict(code=code, mode="Exercise", attempt=1, state="lost", complete=True, first_leak=k)


class PracticeTests(unittest.TestCase):
    def test_validated_variants(self):
        for code, (_, w, h, total, _) in p.STAGES.items():
            r = report(code)
            baseline, _ = p.plan_for(code, r)
            for k in range(total):
                plan, _ = p.plan_for(code, r, loss(code, k))
                self.assertNotEqual(plan, baseline)
                self.assertEqual(plan["actions"][-1], dict(type="SkillDaemon"))
                self.assertEqual(
                    len(plan["actions"]),
                    len(
                        [a for a in plan["actions"] if a["type"] in ("Deploy", "SpeedUp", "SkillDaemon")]
                    ),
                )
                for a in plan["actions"]:
                    if "location" in a:
                        x, y = a["location"]
                        self.assertTrue(0 <= x < w and 0 <= y < h)
            self.assertEqual(p.plan_for(code, r)[0], baseline)

    def test_wrong_map_and_blocked(self):
        code = "OS-EX-3"
        r = report(code)
        r["occupied"].add((6, 1))
        with self.assertRaises(ValueError):
            p.plan_for(code, r)
        with self.assertRaises(ValueError):
            p.plan_for("OS-EX-5", r)
        with self.assertRaises(ValueError):
            p.sid("OS-EX-1")

    def test_unsupported_mode(self):
        for m, retry in (("Normal", True), ("Raid", True), ("Exercise", "true")):
            with self.assertRaises(ValueError):
                p.run(dict(code="OS-EX-3", mode=m, retry=retry), print)

    def test_damaged_evidence(self):
        code = "OS-EX-3"
        for k, v in (
            ("first_leak", None),
            ("first_leak", True),
            ("first_leak", 55),
            ("mode", "Raid"),
            ("complete", False),
            ("attempt", 2),
            ("state", "uncertain"),
            ("code", "OS-EX-5"),
        ):
            self.assertFalse(p.eligible({**loss(code, 10), k: v}, code))

    def test_record(self):
        row = dict(code="OS-EX-5", kills=0, samples=0, first_leak=None)
        for k, total, hp in [(1, 55, 2), (10, 44, 3), (8, 44, 1), (29, 44, 2), (31, 44, 1)]:
            p.record(row, dict(kills=[k, total], hp=hp))
        self.assertEqual((row["kills"], row["first_leak"], row["samples"]), (31, 29, 3))

    def test_callback(self):
        good = [(20002, {"details": {"task": "BattleStartExercise"}}), (10002, {})]
        self.assertTrue(p.completed(good))
        self.assertFalse(p.completed(good[1:]))
        self.assertFalse(p.completed([*good, (10004, {})]))

    def test_only_red_selected_device_and_exercise(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        im[335:395, 20:80, 2] = 220
        eyes = Mock()
        eyes.words.return_value = [n.upper() for n in p.lab.TEAM]
        with patch.object(p.prep, "mode", return_value="Exercise"):
            self.assertTrue(p.roster(im, eyes, "OS-EX-3"))
            self.assertFalse(p.roster(im, eyes, "OS-EX-2"))
            eyes.words.return_value = []
            self.assertFalse(p.roster(im, eyes, "OS-EX-3"))
        with patch.object(p.prep, "mode", return_value="Normal"):
            self.assertFalse(p.roster(im, eyes, "OS-EX-3"))

    def simulate(self, state, retry):
        code = "OS-EX-5"
        with tempfile.TemporaryDirectory() as folder:
            d = Path(folder)
            obj = p.Practice(code, None, d, Mock())
            obj.core = Mock()
            obj.enter = Mock()
            obj.back_to_stage = Mock()

            def fight(row, path):
                row.update(first_leak=27, complete=True)
                return state

            obj.fight = fight
            result = obj.play(report(code), retry)
            self.assertEqual(json.loads((d / "review.json").read_text("utf8")), result["records"])
            self.assertEqual(obj.enter.call_count, len(result["records"]))
            return obj.back_to_stage.call_count, result["records"]

    def test_manual_followup_cannot_add_attempts(self):
        code = "OS-EX-3"
        with tempfile.TemporaryDirectory() as folder:
            obj = p.Practice(code, None, Path(folder), Mock())
            obj.core = Mock()
            obj.enter = Mock()
            obj.back_to_stage = Mock()
            obj.fight = Mock(return_value="won")
            result = obj.play(report(code), True, loss(code, 6))
            self.assertEqual(len(result["records"]), 1)
            self.assertEqual(result["records"][0]["attempt"], 2)
            obj.back_to_stage.assert_not_called()
            obj.fight.assert_called_once()

    def test_retry_bound(self):
        n, rows = self.simulate("lost", True)
        self.assertEqual(n, 1)
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["change"], rows[1]["change"])

    def test_no_automatic_retry_by_default(self):
        n, rows = self.simulate("lost", False)
        self.assertEqual(n, 0)
        self.assertIn("suggestion", rows[0])

    def test_stop_on_victory_or_uncertainty(self):
        for state in ("won", "uncertain"):
            self.assertEqual(self.simulate(state, True)[0], 0)

    def test_changed_before_enter(self):
        obj = p.Practice("OS-EX-3", None, None, None)
        obj.dev = Mock()
        with (
            patch.object(p.ark_daily, "maa_running", return_value=False),
            patch.object(p, "detail", side_effect=[True, False]),
        ):
            with self.assertRaises(ValueError):
                obj.enter()
            obj.dev.tap.assert_not_called()


class GuideTests(unittest.TestCase):
    def test_examples(self):
        for msg, kind in (
            ("电脑有点卡", "memory"),
            ("清理运行内存", "memory"),
            ("看看上次演习", "recap"),
            ("怎么用", "help"),
            ("练 EX-3", "practice"),
            ("演习 OS-EX-2", "practice"),
            ("练习皮毛加身", "practice"),
        ):
            self.assertEqual(pilot.local_plan(msg)["kind"], kind)
        self.assertEqual(pilot.local_plan("再练一次", pilot.local_plan("练EX-3"))["stage"], "OS-EX-3")

    def test_clarify(self):
        self.assertEqual(pilot.local_plan("EX-3", {"clarify": "帮我演习"})["stage"], "OS-EX-3")
        self.assertEqual(pilot.local_plan("帮我演习")["kind"], "ask")
        self.assertIsNone(pilot.helper_intent("不要清理内存"))

    def test_scope(self):
        for msg in ["别练EX-3", "演习OS-EX-2和OS-EX-3", "演习OS-EX-5突袭", "OS-EX-5实战", "只练EX-2"]:
            with self.assertRaises(ValueError):
                pilot.verify_scope(msg, None, {"kind": "practice", "stage": "OS-EX-3"})

    def test_model_cannot_choose_pid_or_retry(self):
        for obj in (
            dict(kind="memory", pid=123),
            dict(kind="practice", stage="OS-EX-3", retry=True),
            dict(kind="practice", stage="OS-EX-1"),
        ):
            with self.assertRaises(ValueError):
                pilot.parse(json.dumps(obj))

    def test_payload_integrity(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = memory.materialize(Path(temp), b"synthetic")
            self.assertEqual(memory.materialize(Path(temp), b"synthetic"), exe)
            exe.write_bytes(b"other")
            with self.assertRaises(ValueError):
                memory.materialize(Path(temp), b"synthetic")

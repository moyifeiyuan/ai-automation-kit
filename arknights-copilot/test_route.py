"""离线队列与历史事件回放，无需连接真实设备。"""
import copy
import json
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_adverse as adv
import ark_jobs as jobs
import ark_route as route
import ark_smart as smart
import ark_response as response


def team(name, **stats):
    counts = dict(weak=0, checks=0, actions=5, manual=0, medics=0, defenders=0, reserves=0)
    return dict(title=name, members=["主力", name], stats={**counts, **stats})


class RouteTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.settings = dict(code="17-9", end="17-10", mode="Adverse", retries=1, budget=60)
        self.rows = [team("先锋"), team("输出", actions=2), team("治疗", medics=2)]
        self.queue = [(c, self.rows) for c in ("17-9", "17-10")]
        self.stop = threading.Event()
        self.calls = []

    def play(self, results, phase="pressure", cost=20):
        def call(job, progress):
            self.calls.append(job)
            return dict(code=job["code"], cost=cost, state=results.pop(0),
                        report=dict(text="回放", risks=["主力"], phase=phase))
        return route.execute(self.settings, self.queue, call, lambda _: None, self.stop, self.folder)

    def test_limit_range(self):
        for pair in (("17-7", "18-8"), ("17-7", "17-6"), ("17-3", "17-13"), ("17-09", "")):
            with self.assertRaises(ValueError):
                route.stages(*pair)
        self.assertEqual(route.stages("17-8", ""), ["17-8"])
        for args in ((-1, 20), (1, 0), (3, 30), (False, 20)):
            with self.assertRaises(ValueError):
                route.limits(*args)

    def test_loss_pressure_retry_and_advance(self):
        self.assertIn("队列完成", self.play(["lost", "won", "won"]))
        self.assertEqual([c["row"]["title"] for c in self.calls], ["先锋", "治疗", "先锋"])
        self.assertEqual([c["remaining"] for c in self.calls], [60, 40, 20])
        self.assertEqual([c["code"] for c in self.calls], ["17-9", "17-9", "17-10"])
        self.assertEqual(self.calls[2]["previous"], {"state": "won", "code": "17-9"})
        data = json.loads(next(self.folder.glob("route*.json")).read_text("utf8"))
        self.assertIn("换入 治疗", data["attempts"][1]["summary"])
        self.assertEqual(data["won"], ["17-9", "17-10"])

    def test_early_loss_simple_retry(self):
        self.assertIn("上限", self.play(["lost", "lost"], "early"))
        self.assertEqual(self.calls[1]["row"]["title"], "输出")

    def test_budget(self):
        self.settings["budget"] = 20
        self.assertIn("理智上限", self.play(["won"]))
        self.assertEqual(len(self.calls), 1)

    def test_unknown_never_retries(self):
        self.assertIn("未确认", self.play(["unknown"]))
        self.assertEqual(len(self.calls), 1)

    def test_stop_before_start(self):
        self.stop.set()
        self.assertIn("已停止", self.play([]))
        self.assertFalse(self.calls)

    def test_same_roster_cannot_repeat(self):
        other = dict(self.rows[0], members=["先锋", "主力"], title="重复")
        self.rows[:] = [self.rows[0], other]
        self.assertEqual(len(route.unique(self.rows)), 1)
        self.assertIn("没有未尝试", self.play(["lost"]))

    def test_no_cross_stage_on_loss(self):
        with self.assertRaises(ValueError):
            adv.permitted(dict(state="lost", code="17-9"), "17-10")
        with self.assertRaises(ValueError):
            adv.permitted(dict(state="won", code="17-9"), "17-11")
        with self.assertRaises(ValueError):
            adv.permitted(dict(state="unknown", code="17-9"), "17-9")

    def test_changed_result_no_input(self):
        device = Mock()
        with patch.object(adv.time, "sleep"), patch.object(adv, "outcome", side_effect=["won", None]):
            with self.assertRaises(ValueError):
                adv.navigate(device, None, None, {"state": "won", "code": "17-9"}, "17-10")
        device.tap.assert_not_called()

    def test_transition_to_next(self):
        from unittest.mock import call
        device = Mock()
        device.frame.return_value = np.zeros((720, 1280, 3), np.uint8)
        with patch.object(adv.time, "sleep"), patch.object(adv, "outcome", return_value="won"), \
             patch.object(adv.ark_stage, "adverse", side_effect=[ValueError(), False, False, True]), \
             patch.object(adv.ark_stage, "node", return_value=(410, 301)):
            adv.navigate(device, Mock(), Mock(return_value=[]), dict(code="17-9", state="won"), "17-10")
        self.assertEqual(device.tap.call_args_list, [call(647, 396), call(410, 301), call(730, 657)])

    def test_return_same_stage(self):
        device = Mock()
        with patch.object(adv.time, "sleep"), patch.object(adv, "outcome", return_value="lost"), \
             patch.object(adv.ark_stage, "adverse", return_value=True):
            adv.navigate(device, Mock(), Mock(), dict(code="17-9", state="lost"), "17-9")
        device.tap.assert_called_once_with(647, 396)

    def test_no_ambiguous_results(self):
        im = np.zeros((720, 1280, 3), np.uint8)
        labels = lambda _: ["任务失败", "MISSION FAILED"]
        self.assertTrue(adv.failure(im, labels))
        self.assertFalse(adv.failure(im, lambda _: ["任务失败"]))
        with patch.object(adv, "verify", return_value=.94):
            self.assertIsNone(adv.outcome(im, "17-9", labels))

    def test_failure_must_be_stable_after_battle_start(self):
        events = [(20002, {"details": {"task": "BattleStartNormal"}})]
        with patch.object(adv.time, "sleep"), patch.object(adv, "front"), patch.object(adv.prep, "frame"), \
             patch.object(adv, "outcome", side_effect=["lost", None, "lost", "lost"]), \
             patch.object(adv.prep, "shot") as shot:
            self.assertEqual(adv.resolve("17-9", self.folder, [], Mock()), "unknown")
            self.assertEqual(adv.resolve("17-9", self.folder, events, Mock()), "unknown")
            self.assertEqual(adv.resolve("17-9", self.folder, events, Mock()), "lost")
            shot.assert_called_once()

    def test_stopped_assist(self):
        (self.folder / "stop_assist").touch()
        events = [(20002, {"details": {"task": "BattleStartNormal"}})]
        self.assertEqual(adv.resolve("17-9", self.folder, events, Mock()), "unknown")

    def test_budget_rechecked_before_any_tap(self):
        from types import SimpleNamespace
        with patch("rapidocr_onnxruntime.RapidOCR"), patch.object(adv.time, "sleep"), \
             patch.object(adv, "front"), patch.object(adv.prep, "frame"), \
             patch.object(adv.ark_stage, "verified_pair", return_value=SimpleNamespace(cost=21)), \
             patch.object(adv.subprocess, "check_call") as tap:
            with self.assertRaisesRegex(ValueError, "预算"):
                adv.play("17-9", self.folder, route=dict(remaining=20))
            tap.assert_not_called()

    def test_failure_evidence(self):
        logs = [{"response": "持续掉血", "target": "先锋"}, {"response": "落地核实", "move": {"name": "医疗"}}]
        (self.folder / "response.jsonl").write_text("\n".join(map(json.dumps, logs)), "utf8")
        data = route.review(self.folder, [(20003, dict(what="CopilotAction", details={"action": "SkillDaemon"}))], "lost")
        self.assertEqual(data["phase"], "pressure")
        self.assertEqual(data["landed"], ["医疗"])

    def test_team_replacement_preserves_author_requirements(self):
        op = dict(name="替换", skill=2, requirements=dict(elite=2))
        group = dict(name="治疗", opers=[dict(name="原始"), op])
        row = dict(members=["原始"], title="演示", source=dict(groups=[group]))
        [(name, plan)] = list(route.substitutions([row]))
        self.assertEqual(plan["groups"][0]["opers"], [op])
        self.assertEqual(len(group["opers"]), 2)

    def test_bad_later_plan_blocks_preview(self):
        call = Mock(side_effect=[dict(rows=self.rows), ValueError("无作业")])
        with self.assertRaisesRegex(ValueError, "17-10"):
            route.prepare(self.settings, [], call, Mock())
        self.assertEqual([c.args[0]["task"] for c in call.call_args_list], ["find", "find"])

class SmartTests(unittest.TestCase):
    def setUp(self):
        self.op = dict(name="塔露拉", skill=3, skill_usage=0)
        self.plan = dict(stage_name="main_17-08", opers=[self.op],
                         actions=[dict(type="Deploy", name="塔露拉", location=[3, 4]), dict(type="SkillDaemon")])

    def test_ready_on_copy(self):
        job = dict(code="17-9", smart=True, mode="Adverse")
        box = {"塔露拉": dict(elite=2, level=90, rarity=5)}
        item, plan, _ = jobs.preview(job, self.plan, box, "main_17-08", {})
        self.assertEqual(plan["opers"][0]["skill_usage"], 1)
        self.assertIn("就绪即开", item["notes"])
        self.assertEqual(self.op["skill_usage"], 0)

    def test_manual_respected(self):
        for action in (dict(type="Skill", name="塔露拉"), dict(type="Skill", location=[3, 4]),
                       dict(type="SkillUsage", name="塔露拉"), dict(type="Retreat", name="塔露拉"),
                       dict(type="MoveCamera")):
            p = copy.deepcopy(self.plan)
            p["actions"].insert(1, action)
            self.assertFalse(smart.ready_skills(p))

    def test_no_wrong_skill(self):
        for k, value in (("skill", 2), ("skill_usage", 2), ("skill_usage", 3), ("skill_times", 1)):
            p = copy.deepcopy(self.plan)
            p["opers"][0][k] = value
            self.assertFalse(smart.ready_skills(p))

    def test_group_manual_respected(self):
        self.plan["groups"] = [dict(name="远卫", opers=self.plan.pop("opers"))]
        self.plan["actions"][0]["name"] = "远卫"
        self.plan["actions"].insert(1, dict(type="Skill", name="远卫"))
        self.assertFalse(smart.ready_skills(self.plan))

    def test_fast_available_if_block_expensive(self):
        moves = [response.Move("重装", "前排", "block", (1, 2), "Up", 24),
                 response.Move("快活", "前排", "fast", (1, 2), "Up", 9)]
        status = dict(dp=10, slots=1, cards={"快活": 5, "重装": 10}, selected={"快活", "重装"})
        self.assertEqual(response.choice(moves, 65, status, set(), set()), moves[1])
        status["ready"] = [1]
        self.assertIsNone(response.choice(moves, 65, status, set(), set()))

    def test_hp_trend_expires(self):
        t = response.Trend()
        t.push("A", 100, 0)
        t.push("A", 76, 1)
        self.assertTrue(t.push("A", 45, 2))
        self.assertEqual(t.fall["A"], 25)
        self.assertFalse(t.push("A", None, 3))
        self.assertEqual(t.fall["A"], 0)

    def test_invalid_cost(self):
        with self.assertRaises(ValueError):
            smart.choose_reserves("17-7", self.plan, {}, [("星熊", 66)])

    def test_no_route_no_input(self):
        self.assertIsNone(smart.choose_reserves("17-8", self.plan, {}, [("星熊", 22)]))


if __name__ == "__main__":
    unittest.main()

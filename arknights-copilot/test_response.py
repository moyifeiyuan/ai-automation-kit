"""使用合成地图、录制格式的模拟回调和人工色条，不需要模拟器、MAA 或账号。"""

import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_adverse as adv
import ark_assist as assist
import ark_hud as hud
import ark_response as rescue

REQUESTS = [("夜莺", "18"), ("星熊", "22"), ("缄默德克萨斯", "9")]


def terrain():
    rows = [
        [{"tileKey": "tile_road", "heightType": 0, "buildableType": 1} for _ in range(11)]
        for _ in range(7)
    ]
    for x, y in [(7, 3), (8, 3), (7, 5)]:
        rows[y][x] = {"tileKey": "tile_wall", "heightType": 1, "buildableType": 2}
    return {
        "stageId": "main_17-08",
        "code": "17-9",
        "width": 11,
        "height": 7,
        "tiles": rows,
        "view": [[0, -6.6, -10.63], [1.09588, -7.1, -11.46851]],
    }


def sample():
    return {
        "stage_name": "main_17-08",
        "opers": [{"name": "逻各斯", "skill": 1}, {"name": "前卫", "skill": 1}],
        "actions": [
            {"type": "Deploy", "name": "逻各斯", "location": [7, 3], "direction": "Left"},
            {"type": "SpeedUp"},
            {"type": "Deploy", "name": "前卫", "location": [9, 2], "direction": "Left"},
            {"type": "SkillDaemon"},
        ],
    }


class AssistTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        names = ["逻各斯", "前卫", *dict(REQUESTS)]
        self.roster = {
            n: {"name": n, "id": f"char_{i}", "elite": 2, "level": 50} for i, n in enumerate(names)
        }
        chars = {
            v["id"]: {"name": n, "profession": "MEDIC" if n == "夜莺" else "OTHER", "rangeId": ["y"] * 3}
            for n, v in self.roster.items()
        }
        data = {"chars": chars, "ranges": {"y": [[x, y] for x in range(-1, 3) for y in range(-1, 2)]}}
        self.mp = terrain()
        self.enterContext(patch.object(rescue, "board", return_value=self.mp))
        self.enterContext(patch.object(rescue, "battle_data", return_value=data))
        self.config = assist.prepare("17-9", sample(), self.roster, REQUESTS)
        self.med = self.config[3]["逻各斯"][0]
        self.state = {
            "cards": {"夜莺": 530, "星熊": 632, "缄默德克萨斯": 740},
            "dp": 30,
            "slots": 2,
            "hp": 3,
            "kills": [9, 23],
            "selected": set(names),
            "ready": [],
            "cooldown": [],
        }

    def watcher(self, observe=True):
        events = [
            (20003, {"what": "BattleFormationSelected", "details": {"selected": n}}) for n in self.roster
        ]
        events.extend(
            (20003, {"what": "CopilotAction", "details": {"action": kind}})
            for kind in ["Deploy", "SwitchSpeed", "Deploy", "SkillDaemon"]
        )
        w = assist.Watcher(
            SimpleNamespace(events=events), self.folder, "17-9", Mock(), Mock(), self.config, observe
        )
        w.idle_action = True
        w.index = len(events)
        w.device = Mock()
        return w

    def test_preview_uses_a_copy_and_checks_ranges(self):
        source = sample()
        plan, _, box, moves = assist.prepare("17-9", source, self.roster, REQUESTS)
        self.assertEqual(source, sample())
        self.assertNotIn("cost", self.roster["夜莺"])
        self.assertEqual(box["夜莺"]["cost"], 18)
        self.assertEqual([o["skill"] for o in plan["opers"][2:]], [2, 2, 3])
        self.assertEqual((self.med.tile, self.med.direction), ((7, 5), "Up"))
        self.assertIn((7, 3), rescue.healing_tiles(box["夜莺"], self.med.tile, self.med.direction))
        self.assertEqual([m.tile for m in moves["前卫"] if m.role == "fast"], [(8, 2)])

    def test_no_unverified_reserve(self):
        for req in [[], [("夜莺", 0)], [("夜莺", 41)], [("未知", 9)], [("夜莺", 18)] * 2, REQUESTS * 4]:
            with self.subTest(req=req), self.assertRaises(ValueError):
                assist.prepare("17-9", sample(), self.roster, req)
        for faulty in [{"elite": 1}, {"id": "char_0"}, {}]:
            with self.subTest(faulty=faulty), self.assertRaises(ValueError):
                assist.prepare("17-9", sample(), {**self.roster, "夜莺": faulty}, REQUESTS)

    def test_reject_invalid_plan_or_occupied_front(self):
        for change in [
            {"type": "Retreat"},
            {"type": "MoveCamera"},
            {"location": [8, 2]},
            {"location": [7, 3]},
            {"direction": "None"},
            {"location": [-1, 3]},
        ]:
            p = sample()
            p["actions"][2].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                assist.prepare("17-9", p, self.roster, REQUESTS)
        p = sample()
        p["actions"].pop()
        with self.assertRaises(ValueError):
            assist.prepare("17-9", p, self.roster, REQUESTS)
        self.mp["tiles"][2][8]["buildableType"] = 0
        with self.assertRaises(ValueError):
            assist.prepare("17-9", sample(), self.roster, REQUESTS)

    def test_different_stage_or_camera(self):
        for code in ("17-8", "17-14", "17-18"):
            with self.assertRaises(ValueError):
                assist.prepare(code, sample(), self.roster, REQUESTS)
        self.mp["stageId"] = "other"
        with self.assertRaises(ValueError):
            assist.prepare("17-9", sample(), self.roster, REQUESTS)

    def test_single_choice_group_resolves_member(self):
        p = sample()
        p["groups"] = [{"name": "甲组", "opers": [p["opers"].pop()]}]
        p["actions"][2]["name"] = "甲组"
        self.assertIn("前卫", assist.prepare("17-9", p, self.roster, REQUESTS)[3])
        p["groups"][0]["opers"].append({"name": "其他"})
        with self.assertRaises(ValueError):
            assist.prepare("17-9", p, self.roster, REQUESTS)

    def test_preview_never_plays(self):
        path = self.folder / "source.json"
        path.write_text(json.dumps(sample()), encoding="utf-8")
        self.enterContext(patch.object(adv.ark, "WORK", self.folder))
        self.enterContext(patch.object(adv.ark, "stage_id", return_value=("main_17-08", "")))
        self.enterContext(patch.object(adv.ark, "load_box", return_value=self.roster))
        play = self.enterContext(patch.object(adv, "play"))
        self.enterContext(redirect_stdout(io.StringIO()))
        with patch.object(sys, "argv", ["ark_adverse.py", "17-9", str(path), "--rescue", "夜莺", "18"]):
            self.assertTrue(adv.main())
        play.assert_not_called()
        with (
            patch.object(sys, "argv", ["ark_adverse.py", "17-9", str(path), "--watch-only", "--start"]),
            self.assertRaises(ValueError),
        ):
            adv.main()
        play.assert_not_called()

    def test_emergency_priority(self):
        moves = [self.med, *[m for m in self.config[3]["前卫"] if m.role != "medic"]]
        for level, role in [(79, "medic"), (55, "block"), (35, "fast")]:
            self.assertEqual(rescue.choice(moves, level, self.state, set(), set()).role, role)
        self.assertIsNone(rescue.choice(moves, 80, self.state, set(), set()))
        self.assertIsNone(rescue.choice(moves[-1:], 71, self.state, set(), set()))
        self.assertEqual(rescue.choice(moves[-1:], 70, self.state, set(), set()).role, "fast")

    def test_unsafe_state_skips_deployment(self):
        for changed in [
            {"dp": 17},
            {"slots": 0},
            {"cards": {}},
            {"ready": [1]},
            {"cooldown": [2]},
            {"selected": set()},
        ]:
            with self.subTest(changed=changed):
                self.assertIsNone(rescue.choice([self.med], 60, {**self.state, **changed}, set(), set()))
        self.assertIsNone(rescue.choice([self.med], 60, self.state, {"夜莺"}, set()))
        self.assertIsNone(rescue.choice([self.med], 60, self.state, set(), {(7, 5)}))

    def test_only_after_complete_matching_callbacks(self):
        w = self.watcher()
        self.assertTrue(w.guard.control())
        for idx in (0, -1, -2):
            lost = w.core.events.pop(idx)
            self.assertFalse(w.guard.control())
            w.core.events.insert(idx if idx >= 0 else len(w.core.events) + idx + 1, lost)
        w.core.events[-2][1]["details"]["action"] = "Retreat"
        self.assertFalse(w.guard.control())
        w = self.watcher()
        w.core.events.append((3, {}))
        self.assertFalse(w.guard.control())
        w = self.watcher()
        (self.folder / "stop_assist").touch()
        self.assertFalse(w.guard.control())

    def test_observe_never_touches_device(self):
        w = self.watcher()
        g = w.guard
        im = np.zeros((720, 1280, 3), np.uint8)
        g.state = Mock(return_value=self.state)
        g.recommend = Mock(return_value=self.med)
        g.fresh = Mock(return_value=(im, self.state, 72))
        x, y = g.centers["逻各斯"]
        for t, width in enumerate([82, 62, 60]):
            im.fill(0)
            im[y + 31 : y + 35, x - 42 : x - 42 + width] = [227, 190, 110]
            fired = g.tick(im, self.state, t)
        self.assertTrue(fired)
        self.assertFalse(g.send(self.med, im, self.state, 72))
        self.assertEqual(w.device.mock_calls, [])
        lines = (self.folder / "response.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(lines[-1])["response"], "只观察")
        self.assertEqual(g.done, [])

    def test_no_second_swipe_when_panel_missing(self):
        w = self.watcher(observe=False)
        frame = np.zeros((720, 1280, 3), np.uint8)
        w.device.frame.return_value = frame
        with patch.object(rescue.time, "sleep"), patch.object(hud, "save_img"):
            w.guard.send(self.med, frame, self.state, 72)
            w.guard.send(self.med, frame, self.state, 72)
        self.assertTrue(w.guard.disabled)
        w.device.swipe.assert_called_once()
        w.device.tap.assert_not_called()

    def test_confirmed_swipes_are_not_repeated(self):
        w = self.watcher(observe=False)
        frame = np.zeros((720, 1280, 3), np.uint8)
        w.device.frame.return_value = frame
        w.eyes.stats = Mock(return_value={"hp": 3, "kills": [10, 23], "dp": 13, "cooldown": []})
        w.guard.hand.read = Mock(return_value={"星熊": 632, "缄默德克萨斯": 740})
        self.enterContext(patch.object(rescue.time, "sleep"))
        self.enterContext(patch.object(hud, "save_img"))
        self.enterContext(patch.object(hud, "slots", return_value=1))
        self.enterContext(patch.object(rescue, "health", return_value=94))
        self.enterContext(patch.object(rescue, "cancel_mark", return_value=(760, 340)))
        self.enterContext(patch.object(rescue, "identity", return_value=True))
        self.assertTrue(w.guard.send(self.med, frame, self.state, 72))
        self.assertFalse(w.guard.send(self.med, frame, self.state, 72))
        self.assertEqual(w.guard.done, ["夜莺"])
        self.assertIn(self.med.tile, w.guard.occupied)
        self.assertEqual(w.device.swipe.call_count, 2)
        w.device.swipe.assert_called_with((875, 440), (875, 265), 175)
        w.device.tap.assert_not_called()

    def test_wrong_identity_cancels_only_on_stable_panel(self):
        self.enterContext(patch.object(rescue.time, "sleep"))
        self.enterContext(patch.object(hud, "save_img"))
        self.enterContext(patch.object(rescue, "identity", return_value=False))
        mark = (760, 340)
        for second in [mark, None]:
            w = self.watcher(observe=False)
            with patch.object(rescue, "cancel_mark", side_effect=[mark, second]):
                w.guard.send(self.med, Mock(), self.state, 72)
            self.assertTrue(w.guard.disabled)
            w.device.swipe.assert_called_once()
            if second:
                w.device.tap.assert_called_once_with(*mark)
            else:
                w.device.tap.assert_not_called()

    def test_post_deploy_evidence(self):
        after = {
            **self.state,
            "cards": {"星熊": 632, "缄默德克萨斯": 740},
            "slots": 1,
            "dp": 14,
            "landed": 91,
        }
        self.assertTrue(rescue.verified(self.med, self.state, after))
        for change in [
            {"cards": self.state["cards"]},
            {"dp": 30},
            {"slots": 2},
            {"hp": 2},
            {"landed": None},
            {"kills": [5, 30]},
            {"cooldown": [50]},
        ]:
            with self.subTest(change=change):
                self.assertFalse(rescue.verified(self.med, self.state, {**after, **change}))

    def test_projection_and_blue_strip(self):
        self.assertEqual(rescue.point(self.mp, (7, 3)), (803, 311))
        self.assertEqual(rescue.point(self.mp, (7, 3), True), (856, 300))
        self.assertEqual(rescue.point(self.mp, (7, 5), True), (875, 440))
        im = np.zeros((720, 1280, 3), np.uint8)
        self.assertIsNone(rescue.health(im, (803, 311)))
        im[343:347, 761:843] = [227, 190, 110]
        self.assertEqual(rescue.health(im, (803, 311)), 100)
        with self.assertRaises(ValueError):
            hud.norm(im[:600])

    def test_fading_hp_requires_more_than_one_frame(self):
        for values in [[100, 77, 76], [100, None, 76], [100, 70, 76], [80, 78, 75]]:
            trend = rescue.Trend()
            flags = [trend.push("前卫", v, i) for i, v in enumerate(values)]
            self.assertEqual(flags, [False, False, values == [100, 77, 76]])
        trend = rescue.Trend()
        self.assertFalse(any(trend.push("前卫", h, t) for t, h in [(0, 100), (1, 75), (5, 71)]))


if __name__ == "__main__":
    unittest.main()

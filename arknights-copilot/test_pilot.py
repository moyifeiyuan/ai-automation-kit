"""助手协议和本机计划的离线测试，不接触真实密钥和模拟器。"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as ai
import ark_pilot as p


def plan(**fields):
    return p.parse(json.dumps(fields))


class Pilot(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = ai.Config("chat", ai.PRESETS["DeepSeek"][1], ai.MODELS["DeepSeek"][0], "test-only")

    def test_known_model(self):
        second = ai.MODELS["DeepSeek"][1]
        with patch.object(ai, "available", return_value=["other", second]), patch.object(ai, "ask") as ask:
            cfg = p.connect("DeepSeek", self.cfg)
        self.assertEqual(cfg.model, second)
        self.assertEqual(cfg.base, self.cfg.base)
        self.assertEqual(ask.call_args.args[0], cfg)

    def test_custom_origin(self):
        cfg = ai.Config("chat", "http://127.0.0.1:8000/v1", self.cfg.model, "")
        with patch.object(ai, "available") as models, patch.object(ai, "ask"):
            self.assertEqual(p.connect("DeepSeek", cfg), cfg)
        models.assert_not_called()

    def test_no_secret_in_message(self):
        with patch.object(ai, "ask") as ask:
            for text in ["sk-00000000", "test-only", "密钥：abc", "API_KEY=abc", "x"*501, "  "]:
                with self.assertRaises(ai.AdvisorError):
                    p.request_plan(self.cfg, text)
            ask.assert_not_called()

    def test_follow_up(self):
        first = plan(kind="route", start="17-8")
        reply = dict(first, budget=60)
        with patch.object(ai, "ask", return_value=json.dumps(reply)) as ask:
            self.assertEqual(p.request_plan(self.cfg, "改60", first), reply)
        prompt = ask.call_args.args[1]
        self.assertNotIn(self.cfg.key, prompt)
        self.assertEqual(json.loads(prompt.splitlines()[-1]), dict(message="改60", previous=first))

    def test_forbidden(self):
        for obj in [dict(kind="single", stage="../foo", mode="Normal"), dict(kind="sync", command="start"),
                    dict(kind="daily", device={}), dict(kind="daily", tasks=["Infrast", "Infrast"]),
                    dict(kind="daily", event=True, stage="1-7"), dict(kind="daily", schedule=1),
                    dict(kind="daily", event=True, tasks=["Mall"]), dict(kind="daily", limit=False),
                    dict(kind="route", start="17-1", end="17-11"), dict(kind="route", chapter=17, end="17-3"),
                    dict(kind="route", start="17-1", retries=3), dict(kind="route", chapter=True),
                    dict(kind="farm", item="龙门币\n固源岩", count=1), dict(kind="farm", item="龙门币", count=0),
                    dict(kind="train", name="甲", elite=1, level=1, mastery=1), dict(kind="upgrade"),
                    dict(kind="ask", question="x\nxyz"), dict(kind="device", base="https://example.invalid")]:
            with self.subTest(obj=obj), self.assertRaises(ai.AdvisorError):
                plan(**obj)
        for raw in ['{"kind":"device","kind":"report"}', "null", "{}", "[]", "not json"]:
            with self.assertRaises(ai.AdvisorError):
                p.parse(raw)

    def test_training(self):
        target = plan(kind="train", name="甲", elite=2, level=90, mastery=3, skill=3)
        self.assertIsNone(target["current"])
        self.assertIsNone(target["owned"])
        self.assertEqual(target["rank"], 7)

    def test_reserves(self):
        box = {"甲": dict(id="a", potential=2, elite=2), "乙": dict(id="a", potential=2, elite=1)}
        cost = dict(attributesKeyFrames=[dict(data=dict(cost=20))])
        mod = dict(value=-1, attributeType="COST", formulaItem="ADDITION")
        rank = dict(buff=dict(attributes=dict(attributeModifiers=[mod])))
        char = dict(name="甲", phases=[{}, {}, cost], potentialRanks=[rank, rank])
        (self.root / "character.json").write_text(json.dumps(dict(a=char)))
        self.assertEqual(p.reserve_costs(box, self.root, ["甲", "乙", "丙"]), {"甲": "19"})

    def test_chapter(self):
        path = self.root / "resource/Arknights-Tile-Pos/overview.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({i: dict(code=f"17-{i}", stageId=f"main_17-{i}") for i in range(1, 16)}))
        self.assertEqual(p.chapter_window(self.root, self.root, 17), ("17-1", "17-10", 5))
        for i in (1, 4):
            verified = self.root / f"17-{i}_1_Adverse_run/verified.json"
            verified.parent.mkdir()
            verified.touch()
        self.assertEqual(p.chapter_window(self.root, self.root, 17), ("17-2", "17-3", 11))

    def test_events(self):
        path = self.root / "cache/gui/StageActivityV2.json"
        self.assertEqual(p.event_stage(self.root), "")
        path.parent.mkdir(parents=True)
        path.write_text("{")
        self.assertEqual(p.event_stage(self.root), "")
        start = "2026/01/01 00:00:00"
        end = "2026/01/02 00:00:00"
        value = dict(Activity=dict(UtcStartTime=start, UtcExpireTime=end),
                     Stages=[dict(Value=s) for s in ("AB-2", "AB-EX-9", "AB-8")])
        path.write_text(json.dumps(dict(Official=dict(sideStoryStage=dict(current=value)))))
        self.assertEqual(p.event_stage(self.root, datetime(2026, 1, 1, tzinfo=timezone.utc)), "AB-8")
        self.assertEqual(p.event_stage(self.root, datetime(2026, 1, 2, tzinfo=timezone.utc)), "")

    def test_ranking(self):
        row = dict(stats=dict(members=1, manual=3, actions=5, medics=1, defenders=0, weak=0, checks=0, reserves=0))
        risky = dict(stats=dict(row["stats"], manual=0, weak=1))
        for goal in ("小队", "省操作", "稳妥"):
            self.assertLess(p.rank(row, goal), p.rank(risky, goal))

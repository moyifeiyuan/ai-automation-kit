"""桌面版稳定性回归。使用临时目录、合成回调和模拟网络。"""
import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as ai
import ark_daily as daily
import ark_desktop as desk
import ark_meter as meter
import ark_pilot as pilot


class Usage(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.m = meter.Meter(tmp.name)
        self.other = meter.Meter(tmp.name)
        self.cfg = ai.Config("chat", ai.PRESETS["DeepSeek"][1], "deepseek-flash", "sample", meter=self.m)
        self.good = dict(usage=dict(prompt_tokens=90, completion_tokens=10))

    def test_out_of_order(self):
        ready, release = threading.Event(), threading.Event()
        def delayed():
            ready.set()
            release.wait(4)
            return self.good
        self.m.configure(self.cfg, 4000, 0, [100, 200, 10])
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(self.m.invoke, self.cfg, "one", 256, delayed)
            try:
                self.assertTrue(ready.wait(2))
                self.assertEqual(self.other.read()["estimated"], 1)
                self.other.configure(self.cfg, 4200, 0, [300, 500, 30])
                self.other.invoke(self.cfg, "two", 256, lambda: self.good)
                self.assertEqual(self.m.read()["tokens"], 423)
            finally:
                release.set()
            first.result(timeout=4)
        state = self.m.read()
        self.assertEqual((state["calls"], state["tokens"], state["amount"]), (2, 200, 43000))
        self.assertEqual((state["limit"], state["estimated"], state["pending"]), (4200, 0, {}))

    def test_inflight_counts_against_budget(self):
        self.m.configure(self.cfg, 500, 0, None)
        def response():
            with self.assertRaisesRegex(ai.AdvisorError, "余量"):
                self.other.invoke(self.cfg, "two", 256, lambda: self.fail("超预算"))
            return self.good
        self.m.invoke(self.cfg, "one", 256, response)
        self.assertEqual(self.m.read()["tokens"], 100)

    def test_release_only_rejected_call(self):
        def response():
            self.other.invoke(self.cfg, "two", 256, lambda: self.good)
            raise ai.Rejected("401")
        with self.assertRaises(ai.Rejected):
            self.m.invoke(self.cfg, "one", 256, response)
        self.assertEqual(self.m.read()["calls"], 1)
        self.assertEqual(self.m.read()["tokens"], 100)

    def test_midnight(self):
        with patch.object(meter, "today", side_effect=["day1", "day2", "day2", "day2", "day2", "day2"]):
            self.m.invoke(self.cfg, "one", 256, lambda: self.good)
            self.assertEqual(self.m.read()["tokens"], 0)

    def test_null_optional_counts(self):
        self.assertEqual(meter.counts(dict(usage=dict(prompt_tokens=123, completion_tokens=12,
            prompt_cache_hit_tokens=None, prompt_tokens_details=dict(cached_tokens=9),
            completion_tokens_details=dict(reasoning_tokens=None)))), (123, 12, 9, 0))
        self.assertEqual(meter.counts(dict(usage=dict(input_tokens=22, output_tokens=9,
            cache_read_input_tokens=None, cache_creation_input_tokens=None))), (22, 9, 0, 0))
        self.assertEqual(meter.counts(dict(usageMetadata=dict(promptTokenCount=20, totalTokenCount=28,
            cachedContentTokenCount=None, thoughtsTokenCount=None))), (20, 8, 0, 0))
        self.assertIsNone(meter.counts({"usage":{"prompt_tokens":None,"completion_tokens":2}}))

    def test_system_separation(self):
        for provider in ("DeepSeek", "Kimi", "Claude", "Gemini", "Qwen · 通义千问"):
            cfg = ai.Config(*ai.PRESETS[provider], ai.MODELS.get(provider, ("sample",))[0], "sample")
            prompt = pilot.plan_prompt("PRIVATE_REQUEST")
            body = json.loads(ai.payload(cfg, prompt)[1])
            if cfg.protocol == "chat":
                self.assertEqual([m["role"] for m in body["messages"]], ["system", "user"])
                self.assertEqual(body["messages"][0]["content"], pilot.PROMPT)
            elif cfg.protocol == "messages":
                self.assertEqual(body["system"], pilot.PROMPT)
            else:
                self.assertEqual(body["systemInstruction"]["parts"][0]["text"], pilot.PROMPT)
            if provider in ("DeepSeek", "Qwen · 通义千问"):
                self.assertEqual(body["max_tokens"], 256)
        self.assertLess(meter.reserve_input(prompt) + 256, 1200)


class Scope(unittest.TestCase):
    def setUp(self):
        self.previous = pilot.local_plan("推17-9到17-11险地，预算60，不重试")

    def test_edit(self):
        goal = pilot.local_plan("把17-9改成17-10", self.previous)
        self.assertEqual(goal, dict(self.previous, start="17-10"))
        self.assertEqual(pilot.verify_scope("把17-9改成17-10", self.previous, goal), goal)
        with self.assertRaises(ai.AdvisorError):
            pilot.local_plan("把17-8改为17-9", self.previous)
        with self.assertRaises(ai.AdvisorError):
            pilot.local_plan("把17-9改为17-12", self.previous)

    def test_chapters(self):
        self.assertEqual(pilot.local_plan("第十六章险地")["chapter"], 16)
        self.assertEqual(pilot.local_plan("第二十一章险地")["chapter"], 21)

    def test_reject_expansion(self):
        for text, proposal in [
            ("这次想打17-9险地", dict(kind="route", start="17-9", end="17-15")),
            ("打17-9险地", dict(kind="daily", tasks=["Fight"], schedule=True)),
            ("请打一下AB-EX-3突袭", dict(kind="single", stage="AB-EX-5", mode="Raid")),
            ("AB-EX-3演习", dict(kind="single", stage="AB-EX-3", mode="Normal")),
            ("收菜", dict(kind="daily", schedule=True)),
            ("每天九点公招", dict(kind="daily", tasks=["Recruit", "Mall"], schedule=True)),
            ("只领奖", dict(kind="daily", tasks=["Award", "Fight"])),
            ("第十六章险地", dict(kind="route", chapter=17)),
            ("预算改为50", dict(self.previous, end="17-12", budget=50)),
            ("只重试一次", dict(self.previous, retries=2)),
            ("打17-8险地，预算30", dict(kind="route",start="17-8",budget=60))]:
            with self.subTest(text=text), self.assertRaises(ai.AdvisorError):
                pilot.verify_scope(text, self.previous, pilot.parse(json.dumps(proposal)))

    def test_allow_match(self):
        for text, proposal in [
            ("请打一下ab-ex-3突袭", dict(kind="single", stage="AB-EX-3", mode="Raid")),
            ("想打17-9到17-11险地，预算60", self.previous),
            ("每天早上九点收菜", dict(kind="daily", schedule=True)),
            ("每天9:00刷1-7，最多5局", dict(kind="daily", schedule=True, tasks=["Fight"], stage="1-7", limit=5))]:
            p = pilot.parse(json.dumps(proposal))
            self.assertEqual(pilot.verify_scope(text, None, p), p)


class Callbacks(unittest.TestCase):
    def test_success_has_empty_error(self):
        r = daily.summarize([(10002, {"taskchain": "StartUp"})], "StartUp")
        self.assertTrue(desk.worker_result(r)["ok"])
        self.assertFalse(desk.worker_result(daily.summarize([], "StartUp"))["ok"])
        with self.assertRaisesRegex(ValueError, "故障"):
            desk.worker_result({"error":"故障"})

    def test_depot_string(self):
        for data in ['{"111":5}', {"111":5}]:
            result = daily.summarize([(20003, dict(what="DepotInfo", details=dict(data=data,done=True))),
                                      (10002, {"taskchain":"Depot"})], "Depot")
            self.assertTrue(result["ok"])
            self.assertEqual(result["stock"], {"111":5})

    def test_malformed(self):
        for data in ['{"1":5,"1":3}', '{"1":true}', '{"1":-1}', '{}', '{', '[]']:
            with self.assertRaises(ValueError):
                daily.materials.inventory(dict(done=True, data=data))

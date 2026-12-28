"""离线验证本地优先、服务商用量、预留与失败复盘。"""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as ai
import ark_meter as met
import ark_meter_ui as ui
import ark_pilot as pilot


class MeterTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.m = met.Meter(self.root)
        self.cfg = ai.Config("chat", ai.PRESETS["DeepSeek"][1], "deepseek-flash", "test-only", meter=self.m)
        self.reply = dict(choices=[dict(message=dict(content="OK"))],
                          usage=dict(prompt_tokens=100, completion_tokens=30, total_tokens=130,
                                     prompt_cache_hit_tokens=50, completion_tokens_details=dict(reasoning_tokens=18)))

    def test_cache_and_reasoning_once(self):
        with patch.object(ai, "exchange", return_value=self.reply), patch.object(met, "peak_time", return_value=False):
            ai.ask(self.cfg, "no-logging")
            row = self.m.read()
            self.assertEqual(row["tokens"], 130)
            self.assertEqual(row["values"], [100, 30, 50, 18])
            self.assertEqual(row["amount"], 171000)
            self.assertIn("130", ui.summary(self.m, row))
            self.assertNotIn(self.cfg.key, self.m.file.read_text())
            self.assertNotIn("no-logging", self.m.file.read_text())

    def test_anthropic(self):
        self.assertEqual(met.counts(dict(usage=dict(input_tokens=5, output_tokens=6, cache_creation_input_tokens=3,
                                                   cache_read_input_tokens=7))), (15, 6, 7, 0))

    def test_gemini(self):
        self.assertEqual(met.counts(dict(usageMetadata=dict(promptTokenCount=19, totalTokenCount=34,
                         cachedContentTokenCount=8, thoughtsTokenCount=5))), (19, 15, 8, 5))

    def test_qwen(self):
        self.assertEqual(met.counts(dict(usage=dict(prompt_tokens=5, completion_tokens=6,
                    prompt_tokens_details=dict(cached_tokens=2)))), (5, 6, 2, 0))

    def test_bad_report(self):
        for val in [None, {}, dict(usage=dict(prompt_tokens=True, completion_tokens=2)),
                    dict(usage=dict(prompt_tokens=1, completion_tokens=2, total_tokens=1))]:
            self.assertIsNone(met.counts(val))

    def test_shared_limit(self):
        self.m.configure(self.cfg, 650, 0, None)
        with patch.object(ai, "exchange", return_value=self.reply) as send:
            ai.ask(self.cfg, "test")
            other = replace(self.cfg, meter=met.Meter(self.root))
            with self.assertRaisesRegex(ai.AdvisorError, "余量"):
                ai.ask(other, "test")
            send.assert_called_once()
            with patch.object(met, "today", return_value="2099-01-01"):
                self.assertEqual(other.meter.read()["tokens"], 0)
                self.assertEqual(other.meter.read()["limit"], 650)
                ai.ask(other, "test")
                self.assertEqual(other.meter.read()["tokens"], 130)

    def test_currency_limit(self):
        self.m.configure(self.cfg, 0, 100_000, None)
        with patch.object(ai, "exchange") as send, self.assertRaisesRegex(ai.AdvisorError, "金额预算"):
            ai.ask(self.cfg, "a")
        send.assert_not_called()

    def test_manual_rate_by_model(self):
        custom = replace(self.cfg, base="https://example.invalid")
        self.m.configure(custom, 0, met.UNIT, [1000, 5000, 100])
        with patch.object(ai, "exchange", return_value=self.reply):
            ai.ask(custom, "test")
            self.assertEqual(self.m.read()["amount"], 205000)
            with self.assertRaisesRegex(ai.AdvisorError, "未定价"):
                ai.ask(replace(custom, model="another"), "test")
        self.assertNotIn("example.invalid", self.m.file.read_text())

    def test_missing_usage(self):
        self.reply.pop("usage")
        with patch.object(ai, "exchange", return_value=self.reply):
            ai.ask(self.cfg, "hi")
        self.assertEqual(self.m.read()["tokens"], 2 + 64 + 512)
        self.assertIn("预留", ui.summary(self.m, self.m.read()))

    def test_bad_output_is_still_billed(self):
        self.reply.pop("choices")
        with patch.object(ai, "exchange", return_value=self.reply), self.assertRaises(ai.AdvisorError):
            ai.ask(self.cfg, "test")
        self.assertEqual(self.m.read()["tokens"], 130)

    def test_reject_vs_timeout(self):
        with patch.object(ai, "exchange", side_effect=ai.Rejected("401")), self.assertRaises(ai.Rejected):
            ai.ask(self.cfg, "test")
        self.assertEqual(self.m.read()["calls"], 0)
        with patch.object(ai, "exchange", side_effect=ai.AdvisorError("timeout")), self.assertRaises(ai.AdvisorError):
            ai.ask(self.cfg, "test")
        self.assertEqual(self.m.read()["estimated"], 1)

    def test_invalid_storage_fails_closed(self):
        self.m.file.write_text("{")
        with patch.object(ai, "exchange") as send, self.assertRaises(ai.AdvisorError):
            ai.ask(self.cfg, "test")
        send.assert_not_called()

    def test_caps_and_protocols(self):
        for cfg, key, value in [
            (self.cfg, "thinking", {"type": "disabled"}),
            (replace(self.cfg, base=ai.PRESETS["Qwen · 通义千问"][1], model="qwen-flash"), "enable_thinking", False),
            (replace(self.cfg, protocol="gemini"), "generationConfig", dict(maxOutputTokens=1024)),
            (replace(self.cfg, base=ai.PRESETS["OpenAI"][1]), "max_completion_tokens", 1024),
            (replace(self.cfg, protocol="messages"), "max_tokens", 1024),
        ]:
            self.assertEqual(json.loads(ai.payload(cfg, "test")[1])[key], value)
        custom = replace(self.cfg, base="https://example.invalid")
        self.assertNotIn("thinking", json.loads(ai.payload(custom, "test")[1]))

    def test_prices(self):
        self.assertEqual(ui.number("0.003", 9), 3000000)
        for t in ("-1", "inf", ".1", "NaN", "0.0012"):
            with self.assertRaises(ValueError):
                ui.number(t, 3)

    def test_review(self):
        file = self.root / "route_1.json"
        file.write_text(json.dumps(dict(attempts=[])))
        with self.assertRaises(ValueError):
            pilot.review_prompt(self.root)
        turn = dict(summary="sensitive", team=["personal"], report=dict(state="lost", phase="early",
                    risks=["private"], landed=["private"], text="secret"))
        file.write_text(json.dumps(dict(attempts=[turn])))
        _, prompt, n = pilot.review_prompt(self.root)
        self.assertEqual(n, 1)
        self.assertIn("early", prompt)
        for s in ("sensitive", "private", "secret", "personal"):
            self.assertNotIn(s, prompt)


class Local(unittest.TestCase):
    def test_route_and_followup(self):
        p = pilot.local_plan("帮我推 17-9 到 17-11 险地，求稳，最多用 90 理智")
        self.assertEqual(p["end"], "17-11")
        q = pilot.local_plan("只重试一次，预算改成 60", p)
        self.assertEqual((q["budget"], q["retries"], p["budget"]), (60, 1, 90))
        self.assertEqual(pilot.local_plan("第十七章险地")["chapter"], 17)

    def test_model_must_respect_stage(self):
        cfg = ai.Config("chat", "http://localhost", "model", "")
        with patch.object(ai, "ask", return_value='{"kind":"route","start":"17-9"}'):
            with self.assertRaisesRegex(ai.AdvisorError, "关卡"):
                pilot.request_plan(cfg, "这次想打17-8险地")

    def test_templates(self):
        self.assertTrue(pilot.local_plan("每天早上九点收菜，优先刷活动，最多 20 局")["schedule"])
        self.assertEqual(pilot.local_plan("帮我规划维什戴尔精二90级，三技能专三")["mastery"], 3)
        self.assertEqual(pilot.local_plan("把固源岩刷到 100 个，最多 15 局")["count"], 100)
        self.assertEqual(pilot.local_plan("检查设备")["kind"], "device")
        self.assertEqual(pilot.local_plan("演习1-7")["mode"], "Exercise")
        self.assertEqual(pilot.local_plan("今日战报")["kind"], "report")

    def test_ambiguous(self):
        for t in ["不要推17-9险地", "每天21点收菜", "1-7", "取消收菜", "收菜，然后帮我碎石", "预算改成50",
                  "别把固源岩刷到100个", "17-9险地，只刷2局"]:
            self.assertIsNone(pilot.local_plan(t))
        for t in ["推17-1到17-15险地", "17-8险地，预算0", "收菜，最多100局"]:
            with self.assertRaises(ai.AdvisorError):
                pilot.local_plan(t)

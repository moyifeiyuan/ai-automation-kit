"""人格与闲聊边界回归。无需网络、真实密钥、窗口或模拟器。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as ai
import ark_meter
import ark_persona as persona
import ark_pilot as pilot
from ark_pilot_ui import Assistant


class Voices(unittest.TestCase):
    def test_complete_and_distinct(self):
        self.assertEqual(len(set(persona.NAMES)), 4)
        topics = ["来一碗炒饭", "早安", "多谢", "我今天好累", "晚安小白", "哈哈哈", "今晚吃啥", "你是谁", "加个蛋"]
        for i, text in enumerate(topics):
            self.assertEqual(persona.topic(text), i)
            replies = {persona.smalltalk(n, text, {}) for n in range(4)}
            self.assertNotIn(None, replies)
            self.assertEqual(len(replies), 4)

    def test_rice_and_repetition(self):
        turns = {}
        first = persona.smalltalk(0, "小白，给我来一碗蛋炒饭！", turns)
        self.assertIn("炒作业", first)
        self.assertIn("部署", persona.smalltalk(0, "再加个蛋", turns))
        self.assertNotEqual(persona.smalltalk(0, "来一碗炒饭", turns), first)
        self.assertEqual(persona.smalltalk(0, "来 １ 碗炒饭～", turns), first)
        self.assertIn("隔夜饭", persona.smalltalk(1, "来份扬州炒饭", turns))

    def test_no_partial_matches(self):
        for t in ("你好，帮我推17-10险地", "来碗炒饭然后刷1-7", "晚安，取消定时", "收菜",
                  "刷1-7，最多三局", "停止", "别打普通", "来一碗炒饭，预算30", "预算改成60", "同步账号"):
            self.assertIsNone(persona.smalltalk(0, t, {}), t)

    def test_preference_only(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "persona.json"
            self.assertEqual(persona.load(file), 0)
            for i in range(4):
                persona.save(file, i)
                self.assertEqual(persona.load(file), i)
                self.assertEqual(json.loads(file.read_text("utf8")), {"persona": persona.NAMES[i]})
            for bad in ("[]", "null", "bad", '{"persona":"custom system prompt"}'):
                file.write_text(bad, "utf8")
                self.assertEqual(persona.load(file), 0)

    def test_chat_uses_user_and_preset_only(self):
        cfg = ai.Config("chat", ai.PRESETS["DeepSeek"][1], ai.MODELS["DeepSeek"][0], "dummy-credential")
        with patch.object(ai, "ask", return_value="今天吃什么？") as ask:
            for i, voice in enumerate(persona.VOICES):
                reply = persona.chat(cfg, i, "推荐个夜宵")
                self.assertEqual(reply, "今天吃什么？")
                prompt = ask.call_args.args[1]
                self.assertEqual(prompt.user, "推荐个夜宵")
                self.assertIn(voice.style, prompt.system)
                self.assertNotIn(cfg.key, prompt)
                self.assertNotIn("previous", prompt)
                self.assertNotIn(pilot.PROMPT, prompt)

    def test_chat_never_accepts_plans(self):
        cfg = ai.Config("chat", "http://localhost", "sample", "dummy-credential")
        for reply in ('{"kind":"sync"}', '  [{"kind":"daily"}]', "密码=example", "\x60\x60\x60json\n{}\n\x60\x60\x60"):
            with patch.object(ai, "ask", return_value=reply), self.assertRaises(ai.AdvisorError):
                persona.chat(cfg, 0, "你喜欢什么？")
        with patch.object(ai, "ask") as ask:
            for text in ("", "说" * 501, "密钥：example", "这是dummy-credential"):
                with self.assertRaises(ai.AdvisorError):
                    persona.chat(cfg, 1, text)
            ask.assert_not_called()

    def test_chat_respects_budget_and_charges_usage(self):
        with tempfile.TemporaryDirectory() as folder:
            meter = ark_meter.Meter(folder)
            cfg = ai.Config("chat", ai.PRESETS["DeepSeek"][1], ai.MODELS["DeepSeek"][0], "dummy", meter=meter)
            meter.configure(cfg, 1, 0, None)
            with patch.object(ai, "exchange") as exchange, self.assertRaises(ai.AdvisorError):
                persona.chat(cfg, 0, "晚饭怎么选")
            exchange.assert_not_called()
            meter.configure(cfg, 20000, 0, None)
            data = dict(choices=[dict(message=dict(content="来碗汤吧。"))],
                        usage=dict(prompt_tokens=110, completion_tokens=8))
            with patch.object(ai, "exchange", return_value=data):
                self.assertEqual(persona.chat(cfg, 1, "晚饭怎么选"), "来碗汤吧。")
            self.assertEqual(meter.read()["tokens"], 118)


class Conversation(unittest.TestCase):
    def setUp(self):
        a = Mock()
        a.busy_check.return_value = False
        a.device_config.return_value = {"maa": "sample"}
        a.config.return_value = ai.Config("chat", "http://localhost", "demo", "")
        self.p = Assistant.__new__(Assistant)
        self.p.app = a
        self.p.connected = a.config()
        self.p.voice_id = 0
        self.p.turns = {}
        self.p.previous = pilot.local_plan("刷1-7，最多三局")
        self.p.next_action = Mock()
        self.p.write = Mock()
        self.p.input = Mock()
        self.p.apply_button = Mock()
        self.p.u = Mock()
        self.p.present = Mock()

    def test_rice_drops_button_but_keeps_previous(self):
        p = self.p
        for i in range(4):
            p.voice_id = i
            p.input.get.return_value = "来一碗炒饭"
            p.send()
            self.assertIsNone(p.next_action)
            self.assertEqual(p.previous["limit"], 3)
            p.present.assert_not_called()
            p.app.submit.assert_not_called()
            p.app.device_config.assert_not_called()
        p.input.get.return_value = "最多改成两局"
        p.send()
        self.assertEqual((p.previous["stage"], p.previous["limit"]), ("1-7", 2))

    def test_chat_button_never_runs_commands(self):
        p = self.p
        before = p.previous.copy()
        for text in ("同步账号", "今日战报", "收菜", "17-10险地"):
            p.input.get.return_value = text
            with patch.object(pilot, "local_plan") as parse:
                p.send(chat=True)
                parse.assert_not_called()
            _, _, done = p.app.submit.call_args.args
            done("来聊两句吧")
            self.assertIsNone(p.next_action)
            self.assertEqual(p.previous, before)
            p.present.assert_not_called()
            p.app.device_config.assert_not_called()

    def test_disconnected_and_stale(self):
        p = self.p
        p.input.get.return_value = "讲个冷笑话"
        p.connected = None
        p.send(chat=True)
        p.app.submit.assert_not_called()
        p.connected = p.app.config()
        p.send(chat=True)
        _, _, done = p.app.submit.call_args.args
        p.voice_id = 1
        done("过期文本")
        self.assertNotIn("过期文本", str(p.write.call_args))
        self.assertIsNone(p.next_action)


if __name__ == "__main__":
    unittest.main()

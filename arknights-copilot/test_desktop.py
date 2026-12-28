"""桌面版离线回归测试。只在 127.0.0.1 模拟服务，不使用真实密钥。"""

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as api
import ark_desktop as desk
import ark_jobs as jobs


class LocalService(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.seen.append((self.path, self.headers, {}))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(
            json.dumps({"data": [{"id": "chat-1"}, {"id": "bad name"}, {"id": "chat-1"}]}).encode()
        )

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.seen.append((self.path, self.headers, body))
        if self.path.startswith("/redirect"):
            self.send_response(307)
            self.send_header("Location", "/unexpected")
            self.end_headers()
            return
        if self.path.startswith("/expired"):
            self.send_response(401)
            self.end_headers()
            self.wfile.write(self.headers["Authorization"].encode())
            return
        text = self.server.reply
        if self.path.endswith("/messages"):
            response = {"content": [{"type": "text", "text": text}]}
        elif self.path.endswith(":generateContent"):
            response = {
                "candidates": [
                    {"content": {"parts": [{"thought": True, "text": "ignore"}, {"text": text}]}}
                ]
            }
        else:
            response = {"choices": [{"message": {"content": text}}]}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(response).encode())


class Advisor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), LocalService)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.server.seen = []
        self.reply = {"choice": 2, "reason": "操作较少", "risk": "核对技能"}
        self.server.reply = json.dumps(self.reply)
        self.cfg = api.Config("chat", self.base, "test-model", "session-test")
        self.prompt = api.prompt_for("17-9", "Demo", api.GOALS[0], desk.sample_rows())

    def test_presets_and_headers(self):
        urls = [
            "https://api.deepseek.com/chat/completions",
            "https://api.moonshot.cn/v1/chat/completions",
            "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        ]
        for name, url in zip(api.MODELS, urls, strict=True):
            cfg = api.Config(*api.PRESETS[name], api.MODELS[name][0], "demo-key")
            self.assertEqual(cfg.endpoint(), url)
            with patch.object(
                api, "exchange", return_value={"choices": [{"message": {"content": self.server.reply}}]}
            ) as send:
                self.assertEqual(api.decide(cfg, self.prompt, 2)[0], 1)
                req = send.call_args.args[0]
                self.assertEqual(req.full_url, url)
                self.assertEqual(req.get_header("Authorization"), "Bearer demo-key")
                body = json.loads(req.data)
                self.assertEqual(body["model"], cfg.model)
                self.assertNotIn(cfg.key, str(body))
                if name == "Kimi":
                    self.assertEqual(body["reasoning_effort"], "low")

    def test_compatible_and_regional_endpoint(self):
        for base in [
            "https://service.example/compatible-mode/v1",
            "https://service.example/compatible-mode/v1/chat/completions/",
        ]:
            cfg = api.Config("chat", base, "qwen-plus", "dummy")
            self.assertEqual(
                cfg.endpoint(), "https://service.example/compatible-mode/v1/chat/completions"
            )

    def test_models_and_each_wire_format(self):
        self.assertEqual(api.available(self.cfg), ["chat-1"])
        self.assertEqual(self.server.seen[-1][0], "/v1/models")
        for proto, path, header, value in [
            ("chat", "/v1/chat/completions", "Authorization", "Bearer session-test"),
            ("messages", "/v1/messages", "x-api-key", "session-test"),
            ("gemini", "/v1beta/models/test-model:generateContent", "x-goog-api-key", "session-test"),
        ]:
            self.assertEqual(
                api.decide(api.Config(proto, self.base, "test-model", "session-test"), self.prompt, 2),
                (1, "操作较少", "核对技能"),
            )
            hit, headers, body = self.server.seen[-1]
            self.assertEqual(hit, path)
            self.assertEqual(headers[header], value)
            self.assertNotIn("session-test", str(body))

    def test_decline_invalid_reply(self):
        for obj in [
            {**self.reply, "choice": True},
            {**self.reply, "choice": 0},
            {**self.reply, "choice": 3},
            {**self.reply, "tool": "touch"},
            {**self.reply, "risk": "session-test"},
            None,
        ]:
            self.server.reply = json.dumps(obj)
            with self.subTest(obj=obj), self.assertRaises(api.AdvisorError):
                api.decide(self.cfg, self.prompt, 2)
        self.server.reply = "```json\n" + json.dumps(self.reply) + "\n```"
        self.assertEqual(api.decide(self.cfg, self.prompt, 2)[0], 1)

    def test_reject_redirect_and_redact_http_error(self):
        for suffix in ("/redirect", "/expired"):
            with self.assertRaises(api.AdvisorError) as err:
                api.ask(api.Config("chat", self.base + suffix, "model", "session-test"), "test")
            self.assertNotIn("session-test", str(err.exception))
        self.assertEqual(len(self.server.seen), 2)
        self.assertNotIn("session-test", repr(self.cfg))

    def test_direct_only_applies_to_this_call(self):
        cfg = api.Config("chat", "https://api.deepseek.com", "model", "session-test", direct=True)
        with patch.object(
            api,
            "exchange",
            side_effect=[{"data": [{"id": "model"}]}, {"choices": [{"message": {"content": "OK"}}]}],
        ) as fn:
            self.assertEqual(api.available(cfg), ["model"])
            self.assertEqual(api.ask(cfg, "test"), "OK")
            self.assertTrue(all(c.args[1] for c in fn.call_args_list))
        self.assertFalse(self.cfg.direct)

    def test_bad_destinations(self):
        for url in [
            "http://outside.example",
            "https://user@site.example",
            "https://site.example?key=bad",
            "https://site.example#fragment",
            "https://site.example:70000",
            "file:///bad",
        ]:
            with self.assertRaises(api.AdvisorError):
                api.Config("chat", url, "model", "demo").endpoint()
        with self.assertRaises(api.AdvisorError):
            api.Config("chat", "https://example.org", "model", "").endpoint()

    def test_private_strings_never_enter_prompt(self):
        rows = desk.sample_rows()
        rows[0].update(team="private-team", file="path-private", source={"text": "untrusted-instruction"})
        prompt = api.prompt_for("17-9", "Adverse", api.GOALS[0], rows)
        for word in ("private-team", "path-private", "untrusted-instruction", "示例 A"):
            self.assertNotIn(word, prompt)
        rows[0]["stats"]["actions"] = "untrusted-instruction"
        with self.assertRaises(api.AdvisorError):
            api.prompt_for("17-9", "Adverse", api.GOALS[0], rows)

    def test_local_without_key(self):
        cfg = api.Config("chat", self.base, "local", "")
        api.ask(cfg, "test")
        self.assertNotIn("Authorization", self.server.seen[-1][1])


class JobChecks(unittest.TestCase):
    def setUp(self):
        self.job = {"mode": "Exercise", "code": "1-7"}
        self.plan = {
            "stage_name": "main_01-07",
            "opers": [{"name": "先锋", "skill": 1}],
            "actions": [{"name": "先锋", "location": [2, 2]}, {"type": "SkillDaemon"}],
        }
        self.box = {"先锋": {"elite": 2, "id": "char_1"}}

    def prepare(self):
        return jobs.preview(self.job, self.plan, self.box, "main_01-07", {})[0]

    def test_stats(self):
        row = self.prepare()
        self.assertEqual(row["stats"]["deploys"], 1)
        self.assertEqual(set(row["stats"]), set(api.FIELDS))
        self.assertIn("先锋", row["team"])

    def test_no_restart_or_unsupported_action(self):
        for typ in ("CheckIfStartOver", "检查重开", "Swipe", "Click"):
            self.plan["actions"] = [{"type": typ}]
            with self.assertRaises(ValueError):
                self.prepare()

    def test_invalid_mode_and_roster(self):
        self.job["mode"] = "Raid"
        with self.assertRaises(ValueError):
            self.prepare()
        self.job["mode"] = "Exercise"
        self.job["rescue"] = [["夜莺", 18]]
        with self.assertRaises(ValueError):
            self.prepare()
        self.job.pop("rescue")
        self.box = {}
        with self.assertRaises(ValueError):
            self.prepare()


if __name__ == "__main__":
    unittest.main()

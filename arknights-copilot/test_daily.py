"""全离线回放。无需真实目录、账户、密钥和模拟器。"""
import json
import sys
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_daily as d
import ark_pilot as pilot
import ark_materials as m
import ark_schedule as scheduler


class Daily(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cfg = self.root / "config/gui.new.json"
        self.cfg.parent.mkdir()
        self.cfg.write_text(json.dumps({"Timers": {"List": [
            dict(Id=1, Hour=9, Minute=0, IsEnabled=True),
            dict(Id=2, Hour=18, Minute=0, IsEnabled=True),
        ]}}), "utf8")
        r = self.root / "resource"
        r.mkdir()
        (r / "item_index.json").write_text(json.dumps({"101": {"name": "固源岩"}, "102": {"name": "装置"}}))
        (r / "stages.json").write_text(json.dumps([
            dict(stageId="main_01-07", code="1-7", apCost=6,
                 dropInfos=[dict(dropType="NORMAL_DROP", itemId="101")]),
            dict(stageId="act_tmp", code="X-1", apCost=10,
                 dropInfos=[dict(dropType="NORMAL_DROP", itemId="102")])
        ]))
        self.profile = dict(device=dict(maa=str(self.root), address="127.0.0.1:5555", adb="adb.exe"),
                            enabled=True, limit=8, tasks=["StartUp", "Recruit", "Infrast", "Fight", "Award"])
        self.stop = threading.Event()
        self.calls = []
        self.date = "2026-01-01"

    def execute(self, fail="", stock=None, always=False):
        def mock(job, _, stop):
            name = job["kind"]
            seen = any(j["kind"] == name for j in self.calls)
            self.calls.append(job)
            if name == fail and (always or not seen):
                raise RuntimeError("模拟核心崩溃")
            if name == "Depot":
                return dict(ok=True, stock=stock)
            if name == "Fight":
                return dict(ok=True, runs=2, drops={"固源岩": 3})
            return dict(ok=True)
        return d.run(self.profile, mock, lambda _: None, self.stop, self.root, self.date)

    def names(self):
        return [j["kind"] for j in self.calls]

    def test_event_no_fallback(self):
        self.profile["event"] = True
        with patch.object(pilot, "event_stage", return_value=""):
            self.assertIn("无有效活动关", self.execute())
        self.assertNotIn("Fight", self.names())
        self.assertIn("Award", self.names())

    def test_event_valid(self):
        self.profile["event"] = True
        with patch.object(pilot, "event_stage", return_value="AB-8"):
            self.execute()
        job = self.calls[self.names().index("Fight")]["params"]
        self.assertEqual((job["stage"], job["times"], job["stone"], job["medicine"]), ("AB-8", 8, 0, 0))

    def test_event_conflict(self):
        with self.assertRaises(ValueError):
            d.build(dict(self.profile, event=True, stage="1-7"))

    def test_assistant_farm(self):
        intent = pilot.parse('{"kind":"farm","item":"固源岩","count":100,"limit":8}')
        self.profile = pilot.daily_plan(intent, self.profile)
        self.assertFalse(self.profile["enabled"])
        self.execute(stock={"101": 96})
        self.assertEqual(self.names(), ["StartUp", "Depot", "Fight"])
        self.assertEqual(self.calls[-1]["params"]["drops"], {"101": 4})
        self.assertEqual(self.calls[-1]["params"]["stage"], "1-7")
        with self.assertRaises(ValueError):
            pilot.daily_plan(dict(intent, item="装置"), self.profile)

    def test_complete_once(self):
        report = self.execute()
        self.assertEqual(self.names(), self.profile["tasks"])
        self.assertIn("固源岩 ×3", report)
        self.assertEqual(self.execute(), report)
        self.assertEqual(len(self.calls), 5)
        self.assertEqual(d.report(self.root, self.root, self.date), report)

    def test_recover_infrastructure_not_recruit(self):
        result = self.execute("Infrast")
        self.assertEqual(self.names(), ["StartUp", "Recruit", "Infrast", "StartUp", "Infrast", "Fight", "Award"])
        self.assertEqual(self.calls[4]["touch"], "adb")
        self.assertEqual(self.calls[4]["params"]["drones"], "_NotUse")
        self.assertIn("重连后完成", result)

    def test_crash_after_spending(self):
        for task in ("Recruit", "Mall", "Fight"):
            self.date += "1"
            self.profile["tasks"] = [task, "Award"]
            self.calls.clear()
            self.assertIn("待复核", self.execute(task))
            self.assertEqual(self.names().count(task), 1)
            self.assertIn("Award", self.names())

    def test_retry_bound(self):
        self.assertIn("待复核", self.execute("Infrast", always=True))
        self.assertEqual(self.names().count("Infrast"), 2)
        self.assertIn("Award", self.names())

    def test_wake_failure(self):
        self.assertIn("未能确认", self.execute("StartUp", always=True))
        self.execute()
        self.assertEqual(self.names(), ["StartUp", "StartUp"])

    def test_stop_before_task(self):
        self.stop.set()
        self.assertIn("停止", self.execute())
        self.assertFalse(self.calls)

    def test_no_potions(self):
        params = d.fight("1-7", 8)
        self.assertFalse(any(params[k] for k in ["medicine", "stone", "expiring_medicine",
                                                "report_to_penguin", "report_to_yituliu"]))
        self.assertFalse(d.params(self.root, self.profile)["Recruit"]["expedite"])

    def test_no_farm_on_unknown_inventory(self):
        self.profile["targets"] = "固源岩 100 1-7"
        self.execute("Depot", always=True)
        self.assertNotIn("Fight", self.names())
        self.assertIn("Award", self.names())

    def test_target_cap(self):
        self.profile["targets"] = "固源岩 100 1-7"
        self.execute(stock={"101": 97})
        params = next(x["params"] for x in self.calls if x["kind"] == "Fight")
        self.assertEqual(params["drops"], {"101": 3})
        self.assertEqual(params["stage"], "1-7")
        self.assertEqual(params["times"], 8)

    def test_already_full(self):
        self.profile["targets"] = "固源岩 100 1-7"
        self.execute(stock={"101": 100})
        self.assertNotIn("Fight", self.names())

    def test_plan_only(self):
        self.profile["targets"] = "固源岩 100"
        self.execute(stock={"101": 77})
        self.assertNotIn("Fight", self.names())

    def test_invalid_material(self):
        for text in ("装置 4 X-1", "固源岩 -2", "装置 4 1-7", "固源岩 1\n固源岩 2", "未知 6"):
            with self.assertRaises(ValueError):
                m.parse(text, self.root)

    def test_inventory_validation(self):
        for value in [dict(done=False), dict(done=True, data={}), dict(done=True, data={"a": -1})]:
            with self.assertRaises(ValueError):
                m.inventory(value)

    def test_summarize(self):
        done = (10002, {"taskchain": "Fight"})
        drops = (20003, {"what": "StageDrops", "details": {"cur_times": 1,
                 "drops": [dict(itemName="固源岩", quantity=2)]}})
        self.assertEqual(d.summarize([drops, drops, done], "Fight")["drops"], {"固源岩": 4})
        self.assertFalse(d.summarize([drops, (10000, {}), done], "Fight")["ok"])
        self.assertFalse(d.summarize([done], "Fight")["ok"])
        self.assertFalse(d.summarize([done], "Recruit")["ok"])

    def test_no_unsafe_resume(self):
        rows = {"StartUp": dict(status="完成", time="09:00", note=""),
                "Recruit": dict(status="执行中", tries=1, time="09:01", note="")}
        d.persist(self.root, dict(day=self.date, rows=rows, status="中断", profile=self.profile,
                                  source="小白", messages=[]))
        self.assertIn("待复核", self.execute())
        self.assertNotIn("Recruit", self.names())

    def test_legacy_crash(self):
        log = self.root / "debug/asst.log"
        log.parent.mkdir()
        log.write_text("".join(f"[{self.date} 09:04:52.000] {line}\n" for line in [
            'append_callback | TaskChainStart {"taskchain":"Recruit"}',
            'append_callback | TaskChainCompleted {"taskchain":"Recruit"}',
            'append_callback | TaskChainStart {"taskchain":"Infrast"}',
            'unable to start minitouch', '=== UNHANDLED EXCEPTION ===']), encoding="utf8")
        data = d.legacy(self.root, self.date)
        self.assertEqual(data["rows"]["Recruit"]["status"], "完成")
        self.assertIn("崩溃", data["status"])
        self.assertEqual(data["rows"]["Infrast"]["status"], "中断")

    def test_schedule_rollback(self):
        exe = self.root / "XiaobaiArk.exe"
        exe.touch()
        old = self.cfg.read_bytes()
        with patch.object(scheduler, "MARKER", self.root / "installed.json"), \
             patch.object(d, "BASE", self.root), patch.object(scheduler, "task"), \
             patch.object(d, "maa_running", return_value=False):
            scheduler.install(self.profile, exe)
            self.assertEqual([t["IsEnabled"] for t in d.read(self.cfg)["Timers"]["List"]], [False, True])
            self.assertEqual(Path(d.read(scheduler.MARKER)["backup"]).read_bytes(), old)
            scheduler.uninstall()
            self.assertTrue(d.read(self.cfg)["Timers"]["List"][0]["IsEnabled"])


if __name__ == "__main__":
    unittest.main()

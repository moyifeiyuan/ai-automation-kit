"""离线测试设备识别，无需模拟器和真实配置。"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_discover as d


class DetectTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.maa = self.root / "MAA"
        self.adb = self.root / "emulator/adb.exe"
        for f in (self.maa / "MaaCore.dll", self.maa / "resource/Arknights-Tile-Pos/overview.json", self.adb):
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()
        self.cfg = self.maa / "config/gui.new.json"
        self.cfg.parent.mkdir()
        self.profile("127.0.0.1:16384")
        for p in (patch.dict(os.environ, MAA_DIR="", ARK_ADDRESS="", ARK_ADB=""),
                  patch.object(d, "attached", return_value=[])):
            p.start()
            self.addCleanup(p.stop)

    def profile(self, addr):
        conn = {"AdbPath": str(self.adb), "Address": addr}
        data = {"Current": "cn", "Configurations": {"cn": {"Gui": {"ConnectSettings": conn}}}}
        self.cfg.write_text(json.dumps(data), encoding="utf-8-sig")

    def test_maa(self):
        values, addrs, _ = d.detect({}, [self.root])
        self.assertEqual(addrs, ["127.0.0.1:16384"])
        self.assertEqual(values, dict(maa=str(self.maa), adb=str(self.adb), address=addrs[0]))

    def test_duplicate(self):
        d.attached.return_value = ["127.0.0.1:16384"]
        self.assertEqual(len(d.detect({}, [self.root])[1]), 1)

    def test_disagree(self):
        d.attached.return_value = ["127.0.0.1:5555"]
        values, addrs, _ = d.detect({}, [self.root])
        self.assertEqual(len(addrs), 2)
        self.assertNotIn("address", values)

    def test_invalid(self):
        for addr in (None, "10.0.0.5:5555", "127.0.0.1:0", "127.0.0.1:65536", "localhost:80/foo"):
            self.profile(addr)
            self.assertNotIn("address", d.detect({}, [self.root])[0])

    def test_corrupt(self):
        self.cfg.write_text("{", encoding="utf8")
        d.attached.return_value = ["127.0.0.1:12345"]
        values = d.detect({}, [self.root])[0]
        self.assertEqual(values["address"], "127.0.0.1:12345")
        self.assertNotIn("adb", values)

    def test_no_install(self):
        self.assertEqual(d.detect({}, [self.root / "missing"])[0], {})

    def test_partial(self):
        (self.maa / "MaaCore.dll").unlink()
        self.assertNotIn("maa", d.detect({}, [self.root])[0])


if __name__ == "__main__":
    unittest.main()

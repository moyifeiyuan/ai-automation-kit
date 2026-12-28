"""离线验证桌面版升级、预检和迟到回复。无需网络、模拟器或真实用户数据。"""

import copy
import hashlib
import io
import os
import queue
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_desktop as desk
import ark_firstclear as ark
import ark_jobs as jobs
import ark_updates as up


def listed(version, raw=b"candidate"):
    tag = up.PREFIX + version
    name = f"XiaobaiArk-v{version}-patch-windows-x64.zip"
    return {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "assets": [
            {
                "name": name,
                "browser_download_url": f"{up.ROOT}/download/{tag}/{name}",
                "state": "uploaded",
                "size": len(raw),
                "digest": "sha256:" + hashlib.sha256(raw).hexdigest(),
            }
        ],
    }


class Updates(unittest.TestCase):
    def setUp(self):
        self.app = Path(self.enterContext(tempfile.TemporaryDirectory()))
        internal = self.app / "_internal"
        internal.mkdir()
        with zipfile.ZipFile(internal / "base_library.zip", "w") as z:
            z.writestr("sample.txt", "runtime")
        for name in up.FILES:
            (self.app / name).write_bytes(b"old")
        self.user = self.app / "user-file"
        self.user.write_bytes(b"keep")

    def archive(self, extra=None):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name in up.FILES:
                z.writestr(name, up.runtime_id(self.app) if name == up.MARKER else b"MZnew")
            if extra:
                z.writestr(extra, b"ignored")
        return buf.getvalue()

    def apply(self, raw, received=None):
        release = up.select_release([listed("1.0.1", raw)], "1.0.0")
        with patch.object(up, "fetch", return_value=raw if received is None else received):
            return up.install(self.app, "1.0.0", release)

    def assert_unchanged(self):
        for name in up.FILES:
            self.assertEqual((self.app / name).read_bytes(), b"old")
        self.assertEqual(self.user.read_bytes(), b"keep")

    def test_versions_and_unrelated_releases(self):
        releases = [
            listed("1.0.9"),
            listed("1.0.10"),
            dict(listed("2.0.0"), draft=True),
            dict(listed("3.0.0"), prerelease=True),
            dict(listed("4.0.0"), tag_name="other-v4.0.0"),
        ]
        self.assertEqual(up.select_release(releases, "1.0.0").version, "1.0.10")
        self.assertIsNone(up.select_release(releases, "1.0.10"))
        self.assertIsNone(up.select_release(releases, "1.1.0"))

    def test_wrong_origin_or_missing_hash_has_no_auto_install(self):
        for change in [
            {"browser_download_url": "https://example.org/not-ours"},
            {"digest": None},
            {"state": "starter"},
            {"size": up.MAX_PATCH + 1},
        ]:
            row = listed("1.0.1")
            row["assets"][0].update(change)
            self.assertFalse(up.select_release([row], "1.0.0").url)
        with self.assertRaises(ValueError):
            up.GithubRedirect().redirect_request(
                None, None, 302, None, {}, "https://example.org/redirect"
            )

    def test_valid_patch_backup(self):
        folder = self.app / self.apply(self.archive())
        self.assertEqual((folder / up.EXE).read_bytes(), b"old")
        self.assertEqual((self.app / up.EXE).read_bytes(), b"MZnew")
        self.assertEqual(self.user.read_bytes(), b"keep")

    def test_changed_runtime(self):
        raw = self.archive()
        (self.app / "_internal" / "library").write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError, "运行库"):
            self.apply(raw)
        self.assert_unchanged()

    def test_hash_size_and_manifest_are_verified_before_replacing(self):
        raw = self.archive()
        for actual in [raw[:-1], raw[:-1] + b"X"]:
            with self.assertRaisesRegex(ValueError, "SHA"):
                self.apply(raw, actual)
        with self.assertRaisesRegex(ValueError, "清单"):
            self.apply(self.archive("../unknown"))
        self.assert_unchanged()

    def test_failed_final_replace_rolls_back(self):
        replace = os.replace

        def replace_except_exe(src, dest):
            if Path(dest) == self.app / up.EXE and Path(src).parent.name.startswith(".update-"):
                raise PermissionError
            return replace(src, dest)

        with (
            patch.object(up.os, "replace", side_effect=replace_except_exe),
            self.assertRaisesRegex(ValueError, "已恢复"),
        ):
            self.apply(self.archive())
        self.assert_unchanged()


class Roster(unittest.TestCase):
    def test_matching_preserves_skill_and_author_copy(self):
        src = {
            "stage_name": "stage",
            "actions": [{"name": "甲", "location": [1, 2]}],
            "groups": [
                {
                    "name": "甲",
                    "opers": [
                        {"name": "A", "skill": 1},
                        {"name": "B", "skill": 3, "requirements": {"skill_level": 10, "module": 2}},
                    ],
                },
                {"name": "乙", "opers": [{"name": "A", "skill": 2}]},
            ],
        }
        original = copy.deepcopy(src)
        have = {"A": {"elite": 2}, "B": {"elite": 2}}
        row, plan, _ = jobs.preview({"mode": "Normal"}, src, have, "stage", {})
        self.assertEqual(src, original)
        self.assertEqual(row["team"], "B S3、A S2")
        self.assertEqual(len(plan["groups"][0]["opers"]), 1)
        self.assertEqual(row["stats"]["checks"], 2)

    def test_missing_skill_details_stay_pending(self):
        op = {"name": "A", "skill": 2, "requirements": {"skill_level": 9}}
        have = {"elite": 2, "skills": [{}, {}]}
        self.assertTrue(ark.pending_checks({"opers": [op]}, {"A": have}))
        self.assertIsNone(ark.skill_requirement(have, op))
        have.update(mainSkillLevel=7, skills=[{"level": 3}, {"level": 1}])
        self.assertFalse(ark.usable(have, op))
        have["skills"][1]["level"] = 2
        self.assertTrue(ark.usable(have, op))

    def test_invalid_skill_or_tile(self):
        for skill, coords in [(4, [1, 2]), (-1, [1, 2]), (True, [1, 2]), (2, [-1, 0]), (1, [2, "1"])]:
            with self.assertRaises(ValueError):
                ark.validate(
                    {
                        "stage_name": "s",
                        "opers": [{"name": "A", "skill": skill}],
                        "actions": [{"name": "A", "location": coords}],
                    },
                    "s",
                )

    def test_invalid_board_position(self):
        with tempfile.TemporaryDirectory() as d, patch.object(ark, "MAA_DIR", Path(d)):
            path = Path(d) / "resource/Arknights-Tile-Pos/s-obt-main-level_s.json"
            path.parent.mkdir(parents=True)
            ark.save(path, {"width": 3, "height": 3})
            with self.assertRaisesRegex(ValueError, "超出地图"):
                jobs.check_map("s", {"actions": [{"location": [3, 1]}]})

    def test_late_response_ignored(self):
        app = desk.App.__new__(desk.App)
        app.operation = "model"
        app.sequence = 10
        app.root = Mock()
        app.status = Mock()
        app.refresh_meter = Mock()
        app.indicator = Mock()
        app.stop_btn = Mock()
        app.events = queue.Queue()
        app.closing = False
        app.abort()
        old, new = Mock(), Mock()
        app.events.put((10, "done", (old, "late")))
        app.events.put((app.sequence, "done", (new, "now")))
        app.poll()
        old.assert_not_called()
        new.assert_called_once_with("now")


if __name__ == "__main__":
    unittest.main()

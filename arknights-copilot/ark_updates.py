"""手动检查本仓库桌面版稳定更新。运行库完全一致时，才允许替换固定清单中的文件。"""

import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from urllib import error, request
from urllib.parse import urlsplit

REPO = "moyifeiyuan/ai-automation-kit"
ROOT = "https://github.com/" + REPO + "/releases"
API = "https://api.github.com/repos/" + REPO + "/releases?per_page=100"
PREFIX = "arknights-desktop-v"
EXE = "XiaobaiArk.exe"
DOCS = ("DESKTOP.md", "README.md", "EP03.md", "ASSIST.md", "LICENSE", "先读我.txt")
MARKER = "runtime.sha256"
FILES = (*DOCS, MARKER, EXE)
MAX_PATCH = 32 * 1024 * 1024


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def runtime_id(app):
    """PyInstaller 写入的 ZIP 时间戳随构建变化。只比较真实文件名和内容。"""
    root = app / "_internal"
    if not (root / "base_library.zip").is_file():
        raise ValueError("没有找到完整的运行库。请使用完整包。")
    result = hashlib.sha256()

    def add(name, checksum):
        result.update(name.encode("utf-8") + b"\0" + bytes.fromhex(checksum))

    for path in sorted(root.rglob("*"), key=lambda p: p.as_posix()):
        if not path.is_file():
            continue
        name = path.relative_to(root).as_posix()
        if name == "base_library.zip":
            with zipfile.ZipFile(path) as stdlib:
                for entry in sorted(stdlib.infolist(), key=lambda e: e.filename):
                    add(name + "/" + entry.filename, hashlib.sha256(stdlib.read(entry)).hexdigest())
        else:
            add(name, digest(path))
    return result.hexdigest()


def version_key(v):
    if not re.fullmatch(r"(?:0|[1-9][0-9]{0,4})(?:\.(?:0|[1-9][0-9]{0,4})){2}", v):
        raise ValueError("版本号格式异常。")
    return tuple(int(part) for part in v.split("."))


@dataclass(frozen=True)
class Update:
    version: str
    url: str = ""
    size: int = 0
    checksum: str = ""

    @property
    def page(self):
        return ROOT + "/tag/" + PREFIX + self.version


def select_release(rows, current):
    if not isinstance(rows, list):
        raise TypeError("无法读取发布列表。")
    newer = []
    for row in rows:
        tag = row.get("tag_name", "")
        if row.get("draft", True) or row.get("prerelease", True) or not tag.startswith(PREFIX):
            continue
        v = tag[len(PREFIX) :]
        try:
            key = version_key(v)
        except ValueError:
            continue
        if key > version_key(current):
            newer.append((key, v, row))
    if not newer:
        return None
    _, v, row = max(newer, key=lambda x: x[0])
    name = f"XiaobaiArk-v{v}-patch-windows-x64.zip"
    url = f"{ROOT}/download/{PREFIX}{v}/{name}"
    for item in row.get("assets", []):
        size = item.get("size")
        check = item.get("digest") or ""
        if (
            item.get("name") == name
            and item.get("browser_download_url") == url
            and item.get("state") == "uploaded"
            and type(size) is int
            and 0 < size <= MAX_PATCH
            and re.fullmatch("sha256:[0-9a-f]{64}", check)
        ):
            return Update(v, url, size, check[7:])
    return Update(v)


class GithubRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if url.scheme != "https" or url.netloc not in {
            "github.com",
            "release-assets.githubusercontent.com",
            "objects.githubusercontent.com",
        }:
            raise ValueError("更新下载地址不在 GitHub，已停止。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    req = request.Request(url, headers={"User-Agent": "XiaobaiArk-Update"})
    # 公共版本列表优先直连。网络不可达时再尝试系统代理，不重试 HTTP 拒绝。
    response = None
    if url == API:
        try:
            response = request.build_opener(request.ProxyHandler({}), GithubRedirect).open(req, timeout=7)
        except error.HTTPError:
            raise
        except OSError:
            pass
    with response or request.build_opener(GithubRedirect).open(req, timeout=30) as res:
        data = res.read(limit + 1)
    if len(data) > limit:
        raise ValueError("下载内容超出预期大小。")
    return data


def latest(current):
    try:
        rows = json.loads(fetch(API, 5 * 1024 * 1024))
        return select_release(rows, current)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError("暂时无法检查 GitHub 更新。可稍后再试，或在发布页手动下载。") from exc


def unpack(app, release, raw, stage):
    if (
        not release.url
        or len(raw) != release.size
        or len(raw) > MAX_PATCH
        or hashlib.sha256(raw).hexdigest() != release.checksum
    ):
        raise ValueError("补丁大小或 SHA-256 与 GitHub 不一致，未改动安装目录。")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        if (
            sorted(z.namelist()) != sorted(FILES)
            or sum(f.file_size for f in z.infolist()) > 2 * MAX_PATCH
        ):
            raise ValueError("更新包文件清单不符，已停止。")
        for name in FILES:
            (stage / name).write_bytes(z.read(name))
    if runtime_id(app) != (stage / MARKER).read_text("ascii").strip():
        raise ValueError("运行库发生变化或不完整，本次需要在发布页下载完整包。当前版本保持不变。")
    with (stage / EXE).open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise ValueError("缺少 Windows 程序，未安装。")


def install(app, current, release):
    name = f"XiaobaiArk-v{release.version}-patch-windows-x64.zip"
    expected = f"{ROOT}/download/{PREFIX}{release.version}/{name}"
    if release.url != expected or version_key(release.version) <= version_key(current):
        raise ValueError("没有可安装的新版补丁。")
    try:
        raw = fetch(release.url, release.size)
    except OSError as exc:
        raise ValueError("补丁下载失败。请检查网络或从发布页手动下载。") from exc
    with tempfile.TemporaryDirectory(dir=app, prefix=".update-") as folder:
        stage = Path(folder)
        unpack(app, release, raw, stage)
        backup = Path(tempfile.mkdtemp(dir=app, prefix="rollback-v" + current + "-"))
        # 先备份文档。Windows 允许同目录卷上重命名正在使用的 EXE。
        changed = []
        try:
            for name in (*DOCS, MARKER):
                if (app / name).exists():
                    shutil.copyfile(app / name, backup / name)
                os.replace(stage / name, app / name)
                changed.append(name)
            os.replace(app / EXE, backup / EXE)
            changed.append(EXE)
            os.replace(stage / EXE, app / EXE)
        except OSError as exc:
            for name in reversed(changed):
                if (backup / name).exists():
                    os.replace(backup / name, app / name)
                else:
                    (app / name).unlink(missing_ok=True)
            raise ValueError("文件被占用或目录不可写，已恢复原版。请关闭其他实例后重试。") from exc
        return backup.name

"""只读识别本机设备。只读配置和已运行的 ADB 服务，不运行找到的程序。"""

import ctypes
import json
import os
import re
import socket
import sys
from pathlib import Path


def endpoint(value):
    if not isinstance(value, str):
        return ""
    m = re.fullmatch(r"(?:localhost|127\.0\.0\.1):([0-9]{1,5})", value.strip(), re.I)
    return f"127.0.0.1:{int(m[1])}" if m and 1 <= int(m[1]) <= 65535 else ""


def local_path(value):
    if not isinstance(value, (str, Path)) or "\0" in str(value):
        return None
    p = Path(value)
    if not p.is_absolute() or str(p).startswith(("\\\\", "//")):
        return None
    if os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(p.anchor) != 3:
        return None
    return p


def roots():
    dirs = [Path(sys.executable).parent, Path.home(), Path.home() / "Desktop"]
    if os.name == "nt":
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        for i in range(26):
            if mask & (1 << i):
                p = local_path(f"{chr(65+i)}:/")
                if p:
                    dirs.extend((p, p / "Program Files", p / "Games"))
    return dirs


def valid_maa(p):
    return p and (p / "MaaCore.dll").is_file() and (
        p / "resource/Arknights-Tile-Pos/overview.json"
    ).is_file()


def valid_adb(p):
    return p and p.name.lower().endswith("adb.exe") and p.is_file()


def maa_connection(folder):
    for file in ("gui.new.json", "gui.json"):
        try:
            with (folder / "config" / file).open("rb") as stream:
                doc = json.loads(stream.read(4 * 1024 * 1024))
            profile = doc["Configurations"][doc.get("Current") or "Default"]
            conn = profile["Gui"]["ConnectSettings"]
            if isinstance(conn, dict):
                return local_path(conn.get("AdbPath")), endpoint(conn.get("Address"))
        except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
            continue
    return None, ""


def attached():
    # Query the existing ADB server only. Never start adb, connect devices or probe ports.
    try:
        with socket.create_connection(("127.0.0.1", 5037), timeout=0.32) as sock:
            sock.sendall(b"000chost:devices")
            with sock.makefile("rb") as f:
                if f.read(4) != b"OKAY":
                    return []
                size = int(f.read(4), 16)
                if not 0 < size <= 65535:
                    return []
                data = f.read(size)
                if len(data) != size:
                    return []
        result = []
        for line in data.decode("ascii", "replace").splitlines():
            serial, _, state = line.partition("\t")
            addr = endpoint(serial)
            if state == "device" and addr and addr not in result:
                result.append(addr)
        return result
    except (OSError, ValueError):
        return []


def detect(current, dirs=None):
    dirs = roots() if dirs is None else dirs
    maa = local_path(current.get("maa"))
    if not valid_maa(maa):
        maa = local_path(os.getenv("MAA_DIR"))
        if not valid_maa(maa):
            choices = list(dict.fromkeys(
                d / name for d in dirs for name in ("MAA", "MaaAssistantArknights")
                if valid_maa(d / name)
            ))
            if len(choices) > 1:
                return {}, [], "找到多个 MAA，请先选择要使用的目录，再点自动识别。"
            maa = choices[0] if choices else None
    adb, configured = maa_connection(maa) if maa else (None, "")
    if not valid_adb(adb):
        paths = [local_path(current.get("adb")), local_path(os.getenv("ARK_ADB"))]
        if maa:
            paths.extend([maa / "adb.exe", maa / "platform-tools/adb.exe"])
        paths.extend(d / tail for d in dirs for tail in (
            "MuMuPlayer/nx_main/adb.exe", "LDPlayer/LDPlayer9/adb.exe",
            "Netease/MuMuPlayer-12.0/shell/adb.exe", "platform-tools/adb.exe",
        ))
        adb = next((p for p in paths if valid_adb(p)), None)
    devices = attached()
    configured = configured or endpoint(os.getenv("ARK_ADDRESS"))
    values = list(dict.fromkeys(devices + ([configured] if configured else [])))
    result = {}
    if maa:
        result["maa"] = str(maa)
    if adb:
        result["adb"] = str(adb)
    if len(values) == 1:
        result["address"] = values[0]
    if len(values) > 1:
        msg = "检测到多个地址，请从下拉框选择目标模拟器。"
    elif not values:
        msg = "未找到地址。请启动模拟器并用 MAA 连接一次，再点自动识别。"
    elif not maa:
        msg = "未找到 MAA，请选择安装目录。"
    elif not adb:
        msg = "未找到 ADB，请选择模拟器自带的 adb.exe。"
    else:
        source = "ADB 已在线" if devices else "沿用本机配置，尚未确认在线"
        msg = f"已识别 MAA 和 ADB  ·  {values[0]}（{source}）。核对后点「保存设备」。"
    return result, values, msg

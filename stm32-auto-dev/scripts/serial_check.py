#!/usr/bin/env python3
"""串口回传验证：打开串口，读一段时间，检查输出里是否出现期望的内容。

典型用法（烧录完成后）：
    python serial_check.py --list
    python serial_check.py --port auto --baud 115200 --expect "tick=\\d+" --timeout 5
    python serial_check.py --port COM5 --expect "boot ok" --expect "tick=3" --log run.jsonl
    python serial_check.py --selftest          # 离线自检，不碰任何真实串口

退出码：0 全部匹配；1 参数/环境错误；2 超时未全部匹配；3 串口打不开（多半被占用）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import datetime

try:
    import serial  # pyserial
    from serial.tools import list_ports
except ImportError:  # pragma: no cover
    serial = None
    list_ports = None

ST_VID = 0x0483  # STMicroelectronics (ST-LINK V2-1/V3 虚拟串口)

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_serial_config(project_root: str | None) -> dict:
    """读 <skill>/config.json 与 <project>/stm32auto.json 中的 serial 段（后者覆盖前者）。"""
    cfg = {"port": "auto", "baud": 115200}
    paths = [os.path.join(SKILL_ROOT, "config.json")]
    if project_root:
        paths.append(os.path.join(project_root, "stm32auto.json"))
    for p in paths:
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8-sig") as f:
                    data = json.load(f)
                cfg.update({k: v for k, v in (data.get("serial") or {}).items() if v not in (None, "")})
            except (OSError, ValueError) as e:
                print(f"[serial] WARN 读取配置失败 {p}: {e}", file=sys.stderr)
    return cfg


def describe_ports():
    out = []
    for p in sorted(list_ports.comports(), key=lambda x: x.device):
        vidpid = f"{p.vid:04X}:{p.pid:04X}" if p.vid is not None else "-"
        out.append({"device": p.device, "desc": p.description or "", "vidpid": vidpid,
                    "is_stlink": p.vid == ST_VID})
    return out


def pick_port(ports: list[dict]) -> str | None:
    """auto：优先 ST-LINK 虚拟串口；只有一个口时用它；否则放弃让用户指定。"""
    st = [p for p in ports if p["is_stlink"]]
    if len(st) == 1:
        return st[0]["device"]
    if len(st) > 1:
        return None
    if len(ports) == 1:
        return ports[0]["device"]
    return None


class Matcher:
    """按行累积文本，检查所有 expect 正则是否都已命中。"""

    def __init__(self, patterns: list[str], fail_patterns: list[str] | None = None):
        self.patterns = [re.compile(p) for p in patterns]
        self.fail = [re.compile(p) for p in (fail_patterns or [])]
        self.hit: dict[str, str] = {}
        self.failed: str | None = None
        self.lines: list[str] = []
        self._buf = ""

    def feed(self, text: str) -> list[str]:
        self._buf += text
        parts = re.split(r"\r?\n|\r", self._buf)
        self._buf = parts.pop()  # 最后一段可能不完整
        for line in parts:
            self._check(line)
        return parts

    def flush(self):
        if self._buf:
            self._check(self._buf)
            self._buf = ""

    def _check(self, line: str):
        self.lines.append(line)
        for rx in self.patterns:
            if rx.pattern not in self.hit and rx.search(line):
                self.hit[rx.pattern] = line
        for rx in self.fail:
            if self.failed is None and rx.search(line):
                self.failed = line

    @property
    def done(self) -> bool:
        return len(self.hit) == len(self.patterns)

    @property
    def missing(self) -> list[str]:
        return [rx.pattern for rx in self.patterns if rx.pattern not in self.hit]


def run(ser, matcher: Matcher, timeout: float, encoding: str, echo: bool = True,
        send: str | None = None, min_time: float = 0.0) -> bool:
    if send:
        ser.write(send.replace("\\r", "\r").replace("\\n", "\n").encode(encoding))
    t0 = time.monotonic()
    while True:
        elapsed = time.monotonic() - t0
        if elapsed >= timeout:
            break
        if matcher.failed is not None:
            break
        if matcher.done and elapsed >= min_time:
            break
        data = ser.read(ser.in_waiting or 1)
        if data:
            for line in matcher.feed(data.decode(encoding, errors="replace")):
                if echo:
                    print(f"  | {line}")
    matcher.flush()
    return matcher.done and matcher.failed is None


def selftest() -> int:
    """用 pyserial 的 loop:// 虚拟回环口做离线自检，不占用任何真实串口。"""
    assert serial is not None, "pyserial 未安装：pip install pyserial"
    ok = True

    # 1) 跨块拆行 + 多个 expect 全部命中
    m = Matcher([r"boot ok", r"tick=\d+"])
    m.feed("bo")
    m.feed("ot ok\r\ntick=")
    m.feed("1\r\n")
    ok &= m.done and m.hit["tick=\\d+"] == "tick=1"

    # 2) fail 正则命中即失败
    m = Matcher([r"tick"], [r"HardFault"])
    m.feed("HardFault_Handler\n")
    ok &= m.failed is not None

    # 3) loop:// 真实收发路径
    ser = serial.serial_for_url("loop://", timeout=0.05)
    ser.write(b"[app] boot ok\r\ntick=1\r\ntick=2\r\n")
    m = Matcher([r"boot ok", r"tick=2"])
    ok &= run(ser, m, timeout=1.0, encoding="utf-8", echo=False)
    ser.close()

    # 4) 超时路径
    ser = serial.serial_for_url("loop://", timeout=0.05)
    m = Matcher([r"never"])
    t = time.monotonic()
    ok &= (not run(ser, m, timeout=0.3, encoding="utf-8", echo=False)) and m.missing == ["never"]
    ok &= time.monotonic() - t < 1.5
    ser.close()

    # 5) 端口挑选
    ports = [{"device": "COM3", "is_stlink": False}, {"device": "COM7", "is_stlink": True}]
    ok &= pick_port(ports) == "COM7"
    ok &= pick_port([{"device": "COM3", "is_stlink": False}]) == "COM3"
    ok &= pick_port([{"device": "COM3", "is_stlink": False}, {"device": "COM4", "is_stlink": False}]) is None

    print("[serial] selftest", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="STM32 串口回传验证")
    ap.add_argument("--list", action="store_true", help="列出串口")
    ap.add_argument("--port", default=None, help="COMx 或 auto（默认读配置，再默认 auto）")
    ap.add_argument("--baud", type=int, default=None)
    ap.add_argument("--expect", action="append", default=[], help="期望出现的正则，可多次给出，全部命中才算通过")
    ap.add_argument("--fail", action="append", default=[], help="一旦出现就判失败的正则，如 HardFault")
    ap.add_argument("--timeout", type=float, default=5.0, help="最长等待秒数")
    ap.add_argument("--duration", type=float, default=0.0, help="至少读这么多秒（不给 --expect 时就是纯监听时长）")
    ap.add_argument("--send", default=None, help="打开串口后先发送的文本，支持 \\r\\n 转义")
    ap.add_argument("--encoding", default="utf-8", help="固件输出编码，中文 printf 用 GBK 时填 gbk")
    ap.add_argument("--no-reset-flush", action="store_true", help="不丢弃打开串口前缓冲区里的旧数据")
    ap.add_argument("--project", default=None, help="工程根目录（读取 stm32auto.json 的 serial 段）")
    ap.add_argument("--log", default=None, help="把结果追加写入 JSONL")
    ap.add_argument("--quiet", action="store_true", help="不回显串口内容")
    ap.add_argument("--selftest", action="store_true", help="离线自检")
    a = ap.parse_args(argv)

    if serial is None:
        print("[serial] 需要 pyserial：pip install pyserial", file=sys.stderr)
        return 1
    if a.selftest:
        return selftest()

    ports = describe_ports()
    if a.list:
        for p in ports:
            tag = "  <- ST-LINK VCP" if p["is_stlink"] else ""
            print(f"{p['device']:8} {p['vidpid']:10} {p['desc']}{tag}")
        if not ports:
            print("(没有串口)")
        return 0

    cfg = load_serial_config(a.project)
    port = a.port or str(cfg.get("port") or "auto")
    baud = a.baud or int(cfg.get("baud") or 115200)
    if port.lower() == "auto":
        port = pick_port(ports)
        if not port:
            print("[serial] 无法自动确定串口，请用 --port COMx 指定。当前串口：", file=sys.stderr)
            for p in ports:
                print(f"  {p['device']} {p['desc']}", file=sys.stderr)
            return 1

    timeout = max(a.timeout, a.duration)
    matcher = Matcher(a.expect, a.fail)
    print(f"[serial] {port} @ {baud}, timeout {timeout}s, expect={a.expect or '-'}")
    try:
        ser = serial.Serial(port, baud, timeout=0.1)
    except serial.SerialException as e:
        print(f"[serial] 打不开 {port}: {e}\n  常见原因：串口助手/Keil 调试/另一个脚本正占用该口；或者口号不对。", file=sys.stderr)
        return 3
    try:
        if not a.no_reset_flush:
            ser.reset_input_buffer()
        ok = run(ser, matcher, timeout, a.encoding, echo=not a.quiet, send=a.send, min_time=a.duration)
    finally:
        ser.close()

    if not a.expect:
        ok = matcher.failed is None
    result = {
        "ts": datetime.now().isoformat(timespec="seconds"), "port": port, "baud": baud,
        "ok": ok, "hit": matcher.hit, "missing": matcher.missing, "fail_line": matcher.failed,
        "lines": len(matcher.lines),
    }
    if a.log:
        with open(a.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(result, ensure_ascii=False) + "\n")

    if ok:
        print(f"[serial] PASS  命中 {len(matcher.hit)}/{len(a.expect)}，共 {len(matcher.lines)} 行")
        return 0
    if matcher.failed is not None:
        print(f"[serial] FAIL  出现失败标记：{matcher.failed}")
        return 2
    print(f"[serial] FAIL  超时，未命中：{matcher.missing}；共收到 {len(matcher.lines)} 行")
    if not matcher.lines:
        print("  一行都没收到：检查波特率、TX/RX 是否接反、固件是否真的在跑（复位了吗）、printf 是否重定向。")
    return 2


if __name__ == "__main__":
    sys.exit(main())

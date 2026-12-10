#!/usr/bin/env python3
""".ioc（STM32CubeMX 工程文件）小工具：查看摘要 / 比较差异 / 读写键值。纯文本处理，不需要 CubeMX。

    python ioc_tool.py show  board.ioc               # MCU、外设、引脚、时钟、工具链摘要
    python ioc_tool.py diff  old.ioc new.ioc          # 哪些键被删/改/新增（判断 CubeMX 有没有吞掉你的配置）
    python ioc_tool.py get   board.ioc USART2.BaudRate
    python ioc_tool.py set   board.ioc PA5.Signal=GPIO_Output PA5.GPIO_Label=LED   # 原地修改，先备份 .bak
    python ioc_tool.py --selftest

注意：手写的外设参数（如 ADC1.*、TIM1.*）CubeMX 可能静默丢弃，改完务必跑一次生成，看 mx_build 的 ioc diff。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile


def parse(path: str) -> tuple[list[str], dict[str, str]]:
    """返回 (原始行列表, 键值字典)。注释行以 # 开头。CubeMX 对 ':' 等字符用 '\\:' 转义，这里保持原样。"""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    kv: dict[str, str] = {}
    for line in lines:
        if not line or line.lstrip().startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        kv[k.strip()] = v
    return lines, kv


def diff(a: dict[str, str], b: dict[str, str]) -> dict[str, list]:
    return {
        "dropped": sorted(k for k in a if k not in b),
        "changed": sorted((k, a[k], b[k]) for k in a if k in b and a[k] != b[k]),
        "added": sorted(k for k in b if k not in a),
    }


def summary(kv: dict[str, str]) -> dict:
    ips = [kv[k] for k in sorted(kv, key=lambda s: (len(s), s)) if k.startswith("Mcu.IP") and k[6:].isdigit()]
    pins = [kv[k] for k in sorted(kv, key=lambda s: (len(s), s)) if k.startswith("Mcu.Pin") and k[7:].isdigit()]
    pin_rows = []
    for p in pins:
        if p.startswith("VP_"):
            continue
        sig = kv.get(f"{p}.Signal", "")
        label = kv.get(f"{p}.GPIO_Label", "")
        mode = kv.get(f"{p}.Mode", "")
        pin_rows.append((p, sig, mode, label))
    return {
        "mcu": kv.get("Mcu.UserName") or kv.get("Mcu.Name", "?"),
        "package": kv.get("Mcu.Package", "?"),
        "cubemx": kv.get("MxCube.Version", "?"),
        "firmware": kv.get("ProjectManager.FirmwarePackage", "?"),
        "toolchain": kv.get("ProjectManager.TargetToolchain", "?"),
        "project": kv.get("ProjectManager.ProjectName", "?"),
        "sysclk": kv.get("RCC.SYSCLKFreq_VALUE", "?"),
        "ips": ips,
        "pins": pin_rows,
    }


def set_keys(path: str, assignments: list[str], backup: bool = True) -> list[str]:
    lines, kv = parse(path)
    todo: dict[str, str] = {}
    for a in assignments:
        if "=" not in a:
            raise ValueError(f"需要 KEY=VALUE 形式: {a}")
        k, v = a.split("=", 1)
        todo[k.strip()] = v
    changed = []
    out = []
    for line in lines:
        if line and not line.lstrip().startswith("#") and "=" in line:
            k = line.split("=", 1)[0].strip()
            if k in todo:
                new = f"{k}={todo.pop(k)}"
                if new != line:
                    changed.append(new)
                line = new
        out.append(line)
    for k, v in todo.items():
        out.append(f"{k}={v}")
        changed.append(f"{k}={v} (new)")
    if backup:
        shutil.copy2(path, path + ".bak")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    return changed


SAMPLE = """#MicroXplorer Configuration settings - do not modify
Mcu.IP0=NVIC
Mcu.IP1=RCC
Mcu.IP2=USART2
Mcu.IPNb=3
Mcu.Pin0=PA2
Mcu.Pin1=PA5
Mcu.Pin2=VP_SYS_VS_Systick
Mcu.UserName=STM32F411RETx
NVIC.SysTick_IRQn=true\\:15\\:0\\:false\\:false\\:true\\:false\\:true\\:false
PA2.Signal=USART2_TX
PA5.Signal=GPIO_Output
RCC.SYSCLKFreq_VALUE=84000000
USART2.BaudRate=115200
"""


def selftest() -> int:
    ok = True
    d = tempfile.mkdtemp(prefix="ioc_selftest_")
    try:
        a = os.path.join(d, "a.ioc")
        with open(a, "w", encoding="utf-8") as f:
            f.write(SAMPLE)
        _, kv = parse(a)
        ok &= kv["NVIC.SysTick_IRQn"].startswith("true\\:15")
        s = summary(kv)
        ok &= s["mcu"] == "STM32F411RETx" and s["ips"] == ["NVIC", "RCC", "USART2"]
        ok &= [p[0] for p in s["pins"]] == ["PA2", "PA5"]

        ch = set_keys(a, ["USART2.BaudRate=9600", "PA5.GPIO_Label=LED", "PA2.Signal=USART2_TX"])
        ok &= ch == ["USART2.BaudRate=9600", "PA5.GPIO_Label=LED (new)"]
        ok &= os.path.isfile(a + ".bak")
        _, kv2 = parse(a)
        dd = diff(kv, kv2)
        ok &= dd["dropped"] == [] and dd["added"] == ["PA5.GPIO_Label"]
        ok &= dd["changed"] == [("USART2.BaudRate", "115200", "9600")]
        # 第二次设置相同值：幂等，不报告变化
        ok &= set_keys(a, ["USART2.BaudRate=9600"], backup=False) == []
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print("[ioc] selftest", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["--selftest"]:
        return selftest()
    ap = argparse.ArgumentParser(description=".ioc 查看/比较/修改")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("show"); p.add_argument("ioc")
    p = sub.add_parser("diff"); p.add_argument("old"); p.add_argument("new")
    p = sub.add_parser("get"); p.add_argument("ioc"); p.add_argument("keys", nargs="+")
    p = sub.add_parser("set"); p.add_argument("ioc"); p.add_argument("assign", nargs="+")
    p.add_argument("--no-backup", action="store_true")
    a = ap.parse_args(argv)

    if a.cmd == "show":
        s = summary(parse(a.ioc)[1])
        print(f"MCU       : {s['mcu']} ({s['package']})")
        print(f"CubeMX    : {s['cubemx']}   固件包: {s['firmware']}")
        print(f"工具链    : {s['toolchain']}   工程名: {s['project']}")
        print(f"SYSCLK    : {s['sysclk']}")
        print(f"外设      : {', '.join(s['ips'])}")
        print("引脚:")
        for pin, sig, mode, label in s["pins"]:
            extra = " ".join(x for x in (mode and f"mode={mode}", label and f"label={label}") if x)
            print(f"  {pin:10} {sig:24} {extra}")
    elif a.cmd == "diff":
        d = diff(parse(a.old)[1], parse(a.new)[1])
        for k in d["dropped"]:
            print(f"- {k}")
        for k, x, y in d["changed"]:
            print(f"~ {k} : {x} -> {y}")
        for k in d["added"]:
            print(f"+ {k}")
        print(f"dropped={len(d['dropped'])} changed={len(d['changed'])} added={len(d['added'])}")
    elif a.cmd == "get":
        kv = parse(a.ioc)[1]
        for k in a.keys:
            print(f"{k}={kv.get(k, '<missing>')}")
    elif a.cmd == "set":
        for c in set_keys(a.ioc, a.assign, backup=not a.no_backup):
            print(f"set {c}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

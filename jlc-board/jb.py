# -*- coding: utf-8 -*-
"""jb.py - 从一份板子描述 (board.py) 到嘉立创可下单的生产文件。

  jb.py part  C8734 C6186 ...     查料号：名称、封装、基础库/扩展库、价格、引脚数
  jb.py search <关键词>            按型号搜料号（走已登录的嘉立创EDA 器件库，要先 jb.py browser）
  jb.py pins  C8734               列出引脚号和引脚名
  jb.py place <工程目录>           下载封装 -> 解析网络 -> 摆件 -> 查重叠 -> 出预览图
  jb.py route <工程目录>           自动布线 -> 铺地 -> DRC -> 出预览图
  jb.py fab   <工程目录>           Gerber 压缩包 + BOM + 坐标文件（嘉立创格式）
  jb.py all   <工程目录>           place + route + fab
  jb.py ioc   <工程目录> <x.ioc>   核对 CubeMX 引脚配置和板上连线是否一致
  jb.py browser                   打开带调试端口的 Edge（嘉立创EDA 重建、下单用）
  jb.py eda   <工程目录>           在嘉立创EDA 里原样重建一份（用 EDA 专用免费券时需要）
  jb.py order <工程目录> eda|gerber [smt]   把嘉立创下单页填好，停在提交之前（提交、付款由用户自己点）

工程目录里要有 board.py（格式见 examples/ 和 SKILL.md）。输出都在 <工程>/build/。
"""
import csv
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from jlcb import parts as P  # noqa: E402

CFG_DEFAULT = {"kicad_python": "", "kicad_cli": "", "freerouting": "", "java": "java"}   # 留空则自动找，或在 config.json 里填


def _find_kicad():
    for root in [os.environ.get("KICAD_DIR", "")] + [rf"{d}:\Program Files\KiCad\{v}" for d in "CDE" for v in ("10.0", "9.0")] + [r"E:\KiCad", r"D:\KiCad"]:
        if root and os.path.exists(os.path.join(root, "bin", "kicad-cli.exe")):
            return root
    return None


RULES_DEFAULT = {          # 都在嘉立创双面板常规工艺以内（最小线宽线距 0.127，最小过孔 0.3/0.5）
    "track": 0.25, "clearance": 0.16, "min_track": 0.15, "min_clearance": 0.127,
    "via": [0.6, 0.3], "edge": 0.3,
}


def cfg():
    c = dict(CFG_DEFAULT)
    p = os.path.join(HERE, "config.json")
    if os.path.exists(p):
        c.update(json.load(open(p, encoding="utf-8")))
    k = _find_kicad()
    if not c["kicad_python"] or not c["kicad_cli"]:
        if not k:
            sys.exit("找不到 KiCad：装 KiCad 9 或 10，或在 config.json 里填 kicad_python 和 kicad_cli")
        c["kicad_python"] = c["kicad_python"] or os.path.join(k, "bin", "python.exe")
        c["kicad_cli"] = c["kicad_cli"] or os.path.join(k, "bin", "kicad-cli.exe")
    if not c["freerouting"]:
        c["freerouting"] = os.path.join(HERE, "freerouting.jar")
    return c


def say(*a):
    print(*a, flush=True)


def load_spec(proj):
    path = os.path.join(proj, "board.py")
    if not os.path.exists(path):
        sys.exit(f"找不到 {path}")
    sys.path.insert(0, proj)
    spec = importlib.util.spec_from_file_location("board_spec", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


# ------------------------------------------------------------------ prep
def prep(proj):
    """board.py -> build/design.json。返回 (design, 问题列表)。"""
    m = load_spec(proj)
    bd = dict(m.BOARD)
    os.makedirs(os.path.join(proj, "build"), exist_ok=True)
    errs, warns = [], []
    infos, parts = {}, {}
    for ref, pt in m.PARTS.items():
        pt = dict(pt)
        if pt.get("lcsc"):
            try:
                info = P.fetch(pt["lcsc"])
            except Exception as e:
                errs.append(f"{ref}: {e}")
                continue
            infos[ref] = info
            pt["pretty"], pt["footprint"] = info["pretty"], info["footprint"]
            pt.setdefault("value", info.get("mpn") or info.get("title", ""))
        elif not pt.get("fp"):
            errs.append(f"{ref}: 既没有 lcsc 料号也没有 fp 封装")
            continue
        else:
            pt["footprint"] = pt["fp"]
        if "at" not in pt:
            errs.append(f"{ref}: 没有坐标 at")
            continue
        parts[ref] = pt

    nets, seen = {}, {}
    for net, pins in m.NETS.items():
        out = []
        for pin in pins:
            if "." not in pin:
                errs.append(f"网络 {net}: 引脚写法应为 '位号.引脚'，实际是 {pin!r}")
                continue
            ref, key = pin.split(".", 1)
            if ref not in parts:
                errs.append(f"网络 {net}: 没有元件 {ref}")
                continue
            if ref in infos:
                nums = P.resolve_pin(infos[ref], key)
                if not nums:
                    names = ", ".join(sorted(set(infos[ref]["pins"].values())))[:300]
                    errs.append(f"网络 {net}: {ref} 上找不到引脚 {key!r}。可用引脚名: {names}")
                    continue
            else:
                nums = [key]
            for n in nums:
                pad = f"{ref}.{n}"
                if pad in seen and seen[pad] != net:
                    errs.append(f"{pad} 同时接到了 {seen[pad]} 和 {net}")
                elif pad not in seen:
                    seen[pad] = net
                    out.append(pad)
        nets[net] = out
    for net, pads in nets.items():
        if len(pads) < 2:
            warns.append(f"网络 {net} 只接了 {len(pads)} 个焊盘")
    # 没接任何网络的引脚，逐个元件列出来，方便检查有没有漏接电源/地
    for ref, info in infos.items():
        free = [f"{n}({name})" for n, name in info["pins"].items() if f"{ref}.{n}" not in seen]
        if free and len(info["pins"]) > 2:
            warns.append(f"{ref} 未连接的引脚: " + ", ".join(free))
        elif free:
            warns.append(f"{ref} 有引脚没接: " + ", ".join(free))

    if bd["w"] > 100 or bd["h"] > 100:
        warns.append(f"板子 {bd['w']}x{bd['h']}mm 超过 10x10cm，用不了嘉立创免费券")
    rules = dict(RULES_DEFAULT); rules.update(getattr(m, "RULES", {}))
    design = {
        "board": bd, "rules": rules, "parts": parts, "nets": nets,
        "power": dict(getattr(m, "POWER", {})),
        "silk": list(getattr(m, "SILK", [])),
    }
    json.dump(design, open(os.path.join(proj, "build", "design.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump({r: {k: v for k, v in i.items() if k != "pins"} for r, i in infos.items()},
              open(os.path.join(proj, "build", "parts.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return design, errs, warns


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def kicad(proj, stage):
    code, out = run([cfg()["kicad_python"], os.path.join(HERE, "kicad_stage.py"), proj, stage])
    if code != 0:
        sys.exit(f"KiCad 阶段 {stage} 失败:\n{out[-2000:]}")
    return out


def render(proj, name, tag):
    pcb = os.path.join(proj, "build", name + ".kicad_pcb")
    outs = []
    for side in ("top", "bottom"):
        png = os.path.join(proj, "build", f"{tag}_{side}.png")
        code, out = run([cfg()["kicad_cli"], "pcb", "render", "--side", side, "--width", "1600", "--height", "1200",
                         "--quality", "basic", "-o", png, pcb])
        if code == 0:
            outs.append(png)
    return outs


# ------------------------------------------------------------------ commands
def cmd_place(proj):
    design, errs, warns = prep(proj)
    for w in warns:
        say("提示:", w)
    if errs:
        for e in errs:
            say("错误:", e)
        sys.exit(1)
    out = kicad(proj, "place")
    say(out.strip())
    probs = json.loads(re.search(r"PLACE_PROBLEMS: (.*)", out).group(1))
    pngs = render(proj, design["board"]["name"], "place")
    say("预览图:", ", ".join(pngs))
    if probs:
        say(f"摆件有 {len(probs)} 个问题，改 board.py 里的坐标后重跑 place")
        sys.exit(2)
    say("摆件 OK")


def cmd_route(proj, passes=30):
    c = cfg()
    design, errs, _ = prep(proj)               # 重新读 board.py，改了坐标直接跑 route 也生效
    if errs:
        for e in errs:
            say("错误:", e)
        sys.exit(1)
    name = design["board"]["name"]
    base = os.path.join(proj, "build", name)
    out = kicad(proj, "place")                 # 从干净的板子开始，避免重复导入布线
    probs = json.loads(re.search(r"PLACE_PROBLEMS: (.*)", out).group(1))
    if probs:
        say("摆件有问题:", "; ".join(probs))
        sys.exit(2)
    kicad(proj, "dsn")
    if os.path.exists(base + ".ses"):
        os.remove(base + ".ses")
    say("自动布线中 ...")
    env = dict(os.environ)
    code, out = run([c["java"], "-jar", c["freerouting"], "-de", base + ".dsn", "-do", base + ".ses",
                     "-mp", str(passes), "-l", "en", "--gui.enabled=false", "--analytics.enabled=false"], env=env, timeout=1800)
    open(base + ".freerouting.log", "w", encoding="utf-8").write(out)
    if not os.path.exists(base + ".ses"):
        sys.exit(f"自动布线没有产出结果，日志: {base}.freerouting.log\n{out[-1500:]}")
    say(kicad(proj, "finish").strip())
    ok = cmd_drc(proj)
    pngs = render(proj, name, "routed")
    say("预览图:", ", ".join(pngs))
    if not ok:
        sys.exit(3)


def cmd_drc(proj):
    design = json.load(open(os.path.join(proj, "build", "design.json"), encoding="utf-8"))
    base = os.path.join(proj, "build", design["board"]["name"])
    rpt = base + ".drc.json"
    run([cfg()["kicad_cli"], "pcb", "drc", "--format", "json", "--severity-error", "--severity-warning",
         "--all-track-errors", "-o", rpt, base + ".kicad_pcb"])
    r = json.load(open(rpt, encoding="utf-8"))
    ignore = {"lib_footprint_issues", "lib_footprint_mismatch", "silk_overlap", "silk_over_copper", "silk_edge_clearance",
              "text_height", "text_thickness", "footprint_symbol_mismatch", "missing_courtyard", "footprint_type_mismatch",
              "starved_thermal"}      # 花焊盘辐条数：连通性已由"未连通"单独检查
    viol = [v for v in r.get("violations", []) if v["type"] not in ignore]
    # 同一个封装内部焊盘之间的间距（比如 Type-C 座的密脚）是器件本身决定的，不算设计错误
    up = os.path.join(proj, "build", "uuids.json")
    ids = json.load(open(up)) if os.path.exists(up) else {}
    inner = []
    for v in list(viol):
        refs = [ids.get(i.get("uuid")) for i in v.get("items", [])]
        if v["type"] in ("clearance", "solder_mask_bridge") and len(refs) == 2 and refs[0] and refs[0] == refs[1]:
            viol.remove(v); inner.append(refs[0])
    if inner:
        say(f"（封装自带的密脚间距 {len(inner)} 处，属于器件本身: {', '.join(sorted(set(inner)))}）")
    unc = r.get("unconnected_items", [])
    errors = [v for v in viol if v.get("severity") == "error"]
    say(f"DRC: 错误 {len(errors)}  警告 {len(viol) - len(errors)}  未连通 {len(unc)}")
    for v in (errors + [x for x in viol if x not in errors])[:15]:
        its = "; ".join(i.get("description", "") for i in v.get("items", []))[:160]
        say(f"  [{v['severity']}] {v['type']}: {v.get('description', '')} | {its}")
    for u in unc[:15]:
        say("  [未连通] " + " <-> ".join(i.get("description", "") for i in u.get("items", []))[:200])
    return not errors and not unc


def cmd_fab(proj):
    c = cfg()
    design = json.load(open(os.path.join(proj, "build", "design.json"), encoding="utf-8"))
    pinfo = json.load(open(os.path.join(proj, "build", "parts.json"), encoding="utf-8"))
    name = design["board"]["name"]
    base = os.path.join(proj, "build", name)
    pcb = base + ".kicad_pcb"
    fab = os.path.join(proj, "build", "fab")
    gdir = os.path.join(fab, "gerber")
    shutil.rmtree(fab, ignore_errors=True)
    os.makedirs(gdir)
    layers = "F.Cu,B.Cu,F.SilkS,B.SilkS,F.Mask,B.Mask,F.Paste,B.Paste,Edge.Cuts"
    code, out = run([c["kicad_cli"], "pcb", "export", "gerbers", "-o", gdir + os.sep, "--layers", layers,
                     "--subtract-soldermask", "--use-drill-file-origin", pcb])
    if code:
        sys.exit("导出 Gerber 失败:\n" + out[-800:])
    code, out = run([c["kicad_cli"], "pcb", "export", "drill", "-o", gdir + os.sep, "--format", "excellon",
                     "--drill-origin", "plot", "--excellon-units", "mm", "--excellon-separate-th", pcb])
    if code:
        sys.exit("导出钻孔失败:\n" + out[-800:])
    gz = os.path.join(fab, f"{name}_gerber.zip")
    with zipfile.ZipFile(gz, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(os.listdir(gdir)):
            if not f.endswith(".gbrjob"):
                z.write(os.path.join(gdir, f), f)

    # 坐标文件（嘉立创贴片格式）
    pos = os.path.join(fab, "pos_raw.csv")
    run([c["kicad_cli"], "pcb", "export", "pos", "--format", "csv", "--units", "mm", "--side", "both",
         "--use-drill-file-origin", "-o", pos, pcb])
    cpl = os.path.join(fab, f"{name}_CPL.csv")
    rows = list(csv.DictReader(open(pos, encoding="utf-8")))
    pads = json.load(open(os.path.join(proj, "build", "pads.json"), encoding="utf-8"))
    tht = {r for r, v in pads.items() if v.get("tht")}
    with open(cpl, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for r in rows:
            if r["Ref"] in pinfo and r["Ref"] not in tht and not design["parts"][r["Ref"]].get("dnp"):
                w.writerow([r["Ref"], r["PosX"] + "mm", r["PosY"] + "mm", "Top" if r["Side"] == "top" else "Bottom", r["Rot"]])
    os.remove(pos)

    # BOM：同料号合并
    groups = {}
    for ref, pt in sorted(design["parts"].items()):
        if not pt.get("lcsc") or pt.get("dnp"):
            continue
        groups.setdefault(pt["lcsc"], []).append(ref)
    bom = os.path.join(fab, f"{name}_BOM.csv")
    total, ext = 0.0, 0
    with open(bom, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part #", "数量", "库类型", "单价(元)", "贴片"])
        for lcsc, refs in sorted(groups.items(), key=lambda kv: kv[1][0]):
            i = pinfo[refs[0]]
            refs.sort(key=lambda r: (re.sub(r"\d", "", r), int(re.sub(r"\D", "", r) or 0)))
            price = i.get("price") or 0
            total += price * len(refs)
            ext += 0 if i.get("basic") else 1
            vals = {design["parts"][r].get("value") for r in refs}
            comment = vals.pop() if len(vals) == 1 else (i.get("mpn") or i.get("title"))
            w.writerow([comment, ",".join(refs), i.get("package"), lcsc, len(refs),
                        "基础库" if i.get("basic") else "扩展库", price, "插件(手焊)" if refs[0] in tht else "贴片"])
    say(f"生产文件: {fab}")
    say(f"  Gerber 压缩包: {gz}")
    say(f"  BOM: {bom}   （{len(groups)} 种料，其中扩展库 {ext} 种；单板物料约 {total:.2f} 元）")
    say(f"  坐标文件: {cpl}")
    bd = design["board"]
    json.dump({"name": name, "w": bd["w"], "h": bd["h"], "layers": bd.get("layers", 2), "gerber": gz, "bom": bom, "cpl": cpl},
              open(os.path.join(fab, "order.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def cmd_ioc(proj, ioc):
    """核对 CubeMX 的 .ioc 和板子：固件里配了的引脚，板上是不是真的接了线；反过来也查。"""
    design, errs, warns = prep(proj)
    if errs:
        for e in errs:
            say("错误:", e)
        sys.exit(1)
    m = load_spec(proj)
    mcu = m.BOARD.get("mcu") or max((r for r in design["parts"] if design["parts"][r].get("lcsc")),
                                    key=lambda r: len(P.fetch(design["parts"][r]["lcsc"])["pins"]))
    info = P.fetch(design["parts"][mcu]["lcsc"])
    pad_net = {p: n for n, pads in design["nets"].items() for p in pads}
    kv = {}
    for line in open(ioc, encoding="utf-8", errors="replace"):
        if "=" in line and not line.startswith("#"):
            k, v = line.rstrip("\n").split("=", 1)
            kv[k] = v.replace("\\", "")
    chip = kv.get("Mcu.UserName") or kv.get("Mcu.Name", "")
    part = (info.get("mpn") or info.get("title") or "").upper()
    say(f"MCU: 板上 {mcu} = {part}   固件 = {chip}")
    bad = 0
    if chip and part and chip.upper()[:11] != part[:11]:
        say(f"  [不一致] 芯片型号对不上"); bad += 1
    used = {}
    for k, v in kv.items():
        mm = re.fullmatch(r"(P[A-K]\d+)([-_/ ].*)?\.(Signal|GPIO_Label)", k)
        if mm:
            used.setdefault(mm.group(1), {})[mm.group(3)] = v
    say(f"{'引脚':6}{'固件功能':22}{'标签':14}板上网络")
    for pin in sorted(used, key=lambda x: (x[1], int(x[2:]))):
        sig, lab = used[pin].get("Signal", ""), used[pin].get("GPIO_Label", "")
        nums = P.resolve_pin(info, pin)
        net = next((pad_net[f"{mcu}.{n}"] for n in nums if f"{mcu}.{n}" in pad_net), None)
        flag = ""
        if not nums:
            flag = "  [不一致] 这个封装上没有该引脚"; bad += 1
        elif net is None:
            flag = "  [不一致] 固件用了，板上没接线"; bad += 1
        say(f"{pin:6}{sig:22}{lab:14}{net or '-'}{flag}")
    for num, name in info["pins"].items():
        mm = re.match(r"P[A-K]\d+", name)
        if mm and f"{mcu}.{num}" in pad_net and mm.group(0) not in used:
            say(f"{mm.group(0):6}{'(未配置)':22}{'':14}{pad_net[f'{mcu}.{num}']}  [提醒] 板上接了线，固件里没配这个脚")
    say("核对通过" if not bad else f"有 {bad} 处不一致")
    sys.exit(0 if not bad else 4)


def cmd_browser():
    import urllib.request
    try:
        urllib.request.urlopen("http://127.0.0.1:9222/json/version", timeout=3)
        say("调试浏览器已经开着")
        return
    except Exception:
        pass
    exe = next((e for e in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                            r"C:\Program Files\Microsoft\Edge\Application\msedge.exe") if os.path.exists(e)), None)
    if not exe:
        sys.exit("找不到 Edge")
    prof = os.path.join(os.environ["LOCALAPPDATA"], "EdgeDebugProfile")
    subprocess.Popen([exe, "--remote-debugging-port=9222", f"--user-data-dir={prof}", "--no-first-run", "https://pro.lceda.cn/editor"])
    say("已打开调试浏览器。第一次用要在里面登录嘉立创账号。")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2 or (len(sys.argv) < 3 and sys.argv[1] != "browser"):
        sys.exit(__doc__)
    cmd, args = sys.argv[1], sys.argv[2:]
    if cmd == "part":
        for a in args:
            try:
                i = P.fetch(a)
                say(f"{i['lcsc']}  {i.get('title')}  [{i.get('package')}]  {'基础库' if i.get('basic') else '扩展库'}"
                    f"  {i.get('price')}元  库存{i.get('stock')}  {len(i['pins'])}脚  {'贴片' if i.get('smt') else '插件'}")
            except Exception as e:
                say(f"{a}  失败: {str(e).splitlines()[0]}")
    elif cmd == "pins":
        i = P.fetch(args[0])
        say(f"{i['lcsc']} {i.get('title')} [{i.get('package')}]")
        for n, name in sorted(i["pins"].items(), key=lambda kv: (len(kv[0]), kv[0])):
            say(f"  {n:>4}  {name}")
    elif cmd == "search":
        sys.exit(subprocess.call([sys.executable, os.path.join(HERE, "web", "search.py")] + args))
    elif cmd == "browser":
        cmd_browser()
    elif cmd == "ioc":
        cmd_ioc(os.path.abspath(args[0]), args[1])
    else:
        proj = os.path.abspath(args[0])
        if cmd == "place":
            cmd_place(proj)
        elif cmd == "route":
            cmd_route(proj)
        elif cmd == "drc":
            sys.exit(0 if cmd_drc(proj) else 3)
        elif cmd == "fab":
            cmd_fab(proj)
        elif cmd == "order":
            sys.exit(subprocess.call([sys.executable, os.path.join(HERE, "web", "order.py"), proj] + args[1:]))
        elif cmd == "eda":
            code = subprocess.call([sys.executable, os.path.join(HERE, "web", "eda.py"), proj] + args[1:])
            sys.exit(code)
        elif cmd == "all":
            cmd_place(proj); cmd_route(proj); cmd_fab(proj)
        else:
            sys.exit(__doc__)


if __name__ == "__main__":
    main()

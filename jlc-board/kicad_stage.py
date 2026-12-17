# -*- coding: utf-8 -*-
"""在 KiCad 自带的 python 里跑（要用 pcbnew）。由 jb.py 调用，不直接用。
用法: <KiCad>/bin/python.exe kicad_stage.py <工程目录> <place|dsn|finish>
读 <工程>/build/design.json（jb.py 生成：元件、封装路径、坐标、已解析成焊盘号的网络）。
"""
import json
import os
import sys

import pcbnew
from pcbnew import VECTOR2I, FromMM, ToMM

OX, OY = 100.0, 100.0            # 板左上角在 KiCad 坐标里的位置(mm)
KICAD_FP = os.path.join(os.path.dirname(os.path.dirname(pcbnew.__file__ or "")), "..", "..", "share", "kicad", "footprints")


def kicad_fp_dir():
    for c in (os.environ.get("KICAD_FOOTPRINTS", ""), os.path.normpath(os.path.join(os.path.dirname(sys.executable), "..", "share", "kicad", "footprints")),
              r"C:\Program Files\KiCad\10.0\share\kicad\footprints", r"C:\Program Files\KiCad\9.0\share\kicad\footprints"):
        if c and os.path.isdir(c):
            return c
    raise RuntimeError("找不到 KiCad 自带封装库，设环境变量 KICAD_FOOTPRINTS")


def P(x, y):
    return VECTOR2I(FromMM(OX + x), FromMM(OY + y))


def load(proj):
    d = json.load(open(os.path.join(proj, "build", "design.json"), encoding="utf-8"))
    d["pcb"] = os.path.join(proj, "build", d["board"]["name"] + ".kicad_pcb")
    return d


def make_board(d):
    bd = d["board"]
    r = d["rules"]
    b = pcbnew.BOARD()
    ds = b.GetDesignSettings()
    ds.SetCopperLayerCount(bd.get("layers", 2))
    ds.m_TrackMinWidth = FromMM(r["min_track"])
    ds.m_MinClearance = FromMM(r["min_clearance"])
    ds.m_ViasMinSize = FromMM(r["via"][0] - 0.1)
    ds.m_MinThroughDrill = FromMM(0.3)
    ds.m_CopperEdgeClearance = FromMM(r["edge"])
    ns = ds.m_NetSettings
    dflt = ns.GetDefaultNetclass()
    dflt.SetClearance(FromMM(r["clearance"])); dflt.SetTrackWidth(FromMM(r["track"]))
    dflt.SetViaDiameter(FromMM(r["via"][0])); dflt.SetViaDrill(FromMM(r["via"][1]))
    for i, (net, w) in enumerate(sorted(d["power"].items())):
        nc = pcbnew.NETCLASS(f"W{i}")
        nc.SetClearance(FromMM(r["clearance"])); nc.SetTrackWidth(FromMM(w))
        nc.SetViaDiameter(FromMM(max(r["via"][0], 0.8))); nc.SetViaDrill(FromMM(max(r["via"][1], 0.4)))
        ns.SetNetclass(f"W{i}", nc)
        ns.SetNetclassPatternAssignment(net, f"W{i}")

    nets, pad_net = {}, {}
    for name, pads in d["nets"].items():
        ni = pcbnew.NETINFO_ITEM(b, name)
        b.Add(ni); nets[name] = ni
        for p in pads:
            pad_net[p] = name

    used = set()
    stock = None
    for ref, pt in d["parts"].items():
        if pt.get("pretty"):
            fp = pcbnew.FootprintLoad(pt["pretty"], pt["footprint"])
        else:                                    # KiCad 自带封装，写成 "库:封装名"（安装孔之类）
            stock = stock or kicad_fp_dir()
            lib, name = pt["footprint"].split(":")
            fp = pcbnew.FootprintLoad(os.path.join(stock, lib + ".pretty"), name)
        if fp is None:
            raise RuntimeError(f"{ref}: 封装加载失败 {pt['footprint']}")
        fp.SetReference(ref); fp.SetValue(pt.get("value", ""))
        for pad in fp.Pads():                    # 立创封装里的定位孔被转成了"没有焊环的通孔焊盘"，改回非金属化孔
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH and not pad.GetNumber() and pad.GetSizeX() <= pad.GetDrillSizeX() + 1000:
                pad.SetAttribute(pcbnew.PAD_ATTRIB_NPTH)
                pad.SetLayerSet(pcbnew.PAD.UnplatedHoleMask())
        b.Add(fp)
        fp.SetPosition(P(*pt["at"]))
        if pt.get("side") == "bottom":
            fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
        fp.SetOrientationDegrees(pt.get("rot", 0))
        for pad in fp.Pads():
            key = f"{ref}.{pad.GetNumber()}"
            if key in pad_net:
                pad.SetNet(nets[pad_net[key]]); used.add(key)
    missing = sorted(set(pad_net) - used)
    if missing:
        raise RuntimeError(f"网络里的引脚在封装上找不到焊盘: {missing}")

    w, h = bd["w"], bd["h"]
    ds.SetAuxOrigin(P(0, h))
    pts = [(0, 0), (w, 0), (w, h), (0, h)]
    for i in range(4):
        s = pcbnew.PCB_SHAPE(b); s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(P(*pts[i])); s.SetEnd(P(*pts[(i + 1) % 4]))
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(FromMM(0.1)); b.Add(s)
    return b


def save(b, d):
    """存板子，并把规则、网络类写进 .kicad_pro（KiCad 的规则存在工程文件里，不在板子文件里）。"""
    pcbnew.SaveBoard(d["pcb"], b)
    pro = os.path.splitext(d["pcb"])[0] + ".kicad_pro"
    if not os.path.exists(pro):                   # 新目录里 SaveBoard 不一定生成工程文件：用自带模板
        tpl = os.path.join(os.path.dirname(os.path.abspath(__file__)), "jlcb", "template.kicad_pro")
        j = json.load(open(tpl, encoding="utf-8"))
        j.setdefault("meta", {})["filename"] = os.path.basename(pro)
    else:
        j = json.load(open(pro, encoding="utf-8"))
    r = d["rules"]
    rules = j["board"]["design_settings"].setdefault("rules", {})
    rules.update({"min_clearance": r["min_clearance"], "min_track_width": r["min_track"], "min_copper_edge_clearance": r["edge"],
                  "min_via_diameter": r["via"][0] - 0.1, "min_through_hole_diameter": 0.3, "min_hole_clearance": 0.2})
    ns = j["net_settings"]
    base = next(c for c in ns["classes"] if c["name"] == "Default")
    base.update({"clearance": r["clearance"], "track_width": r["track"], "via_diameter": r["via"][0], "via_drill": r["via"][1]})
    classes, pats = [base], []
    for i, (net, w) in enumerate(sorted(d["power"].items())):
        c = dict(base); c.update({"name": f"W{i}", "track_width": w, "priority": i,
                                  "via_diameter": max(r["via"][0], 0.8), "via_drill": max(r["via"][1], 0.4)})
        classes.append(c); pats.append({"netclass": f"W{i}", "pattern": net})
    ns["classes"], ns["netclass_patterns"] = classes, pats
    json.dump(j, open(pro, "w", encoding="utf-8"), indent=2)


def boxes(b):
    out = {}
    for fp in b.GetFootprints():
        layer = pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd
        cy = fp.GetCourtyard(layer)
        bb = fp.GetBoundingBox(False)             # 本体 + 焊盘，不含丝印文字
        if cy.OutlineCount():
            bb.Merge(cy.BBox())
        bb.Inflate(FromMM(0.1))                   # 元件之间至少留 0.2mm
        out[fp.GetReference()] = (bb, fp.IsFlipped())
    return out


def check_place(b, d):
    bd = d["board"]
    bx = boxes(b)
    probs = []
    L, T, R, B = FromMM(OX), FromMM(OY), FromMM(OX + bd["w"]), FromMM(OY + bd["h"])
    for ref, (bb, _) in bx.items():
        if d["parts"][ref].get("overhang"):      # 允许伸出板边的件（USB 座、排针弯脚）
            continue
        if bb.GetLeft() < L or bb.GetTop() < T or bb.GetRight() > R or bb.GetBottom() > B:
            probs.append(f"{ref} 超出板框")
    refs = sorted(bx)
    for i, a in enumerate(refs):
        for c in refs[i + 1:]:
            if bx[a][1] == bx[c][1] and bx[a][0].Intersects(bx[c][0]):
                probs.append(f"{a} 和 {c} 重叠")
    return probs, bx


def dump_pads(b, d, proj):
    """导出每个元件的位置和焊盘坐标（板内坐标, mm）。嘉立创EDA 那边照这个摆件。"""
    out = {}
    for fp in b.GetFootprints():
        pos = fp.GetPosition()
        out[fp.GetReference()] = {
            "x": round(ToMM(pos.x) - OX, 4), "y": round(ToMM(pos.y) - OY, 4),
            "rot": fp.GetOrientationDegrees(), "bottom": fp.IsFlipped(),
            # 插件料：一半以上的焊盘是通孔（Type-C 座那种只有外壳脚是通孔的仍算贴片）
            "tht": sum(p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH for p in fp.Pads()) * 2 > len(fp.Pads()),
            "pads": [[p.GetNumber(), round(ToMM(p.GetPosition().x) - OX, 4), round(ToMM(p.GetPosition().y) - OY, 4),
                      p.GetNetname()] for p in fp.Pads()],
        }
    json.dump(out, open(os.path.join(proj, "build", "pads.json"), "w", encoding="utf-8"), indent=0)


def stage_place(proj):
    d = load(proj)
    b = make_board(d)
    probs, bx = check_place(b, d)
    save(b, d)
    dump_pads(b, d, proj)
    print("元件占位 (x, y, 宽, 高) mm:")
    for ref in sorted(bx):
        bb = bx[ref][0]
        print(f"  {ref:6s} {ToMM(bb.GetLeft()) - OX:7.2f} {ToMM(bb.GetTop()) - OY:7.2f} {ToMM(bb.GetWidth()):6.2f} {ToMM(bb.GetHeight()):6.2f}"
              + ("  [底面]" if bx[ref][1] else ""))
    print("PLACE_PROBLEMS:", json.dumps(probs, ensure_ascii=False))


def stage_dsn(proj):
    d = load(proj)
    b = pcbnew.LoadBoard(d["pcb"])
    dsn = os.path.splitext(d["pcb"])[0] + ".dsn"
    if not pcbnew.ExportSpecctraDSN(b, dsn):
        raise RuntimeError("导出 DSN 失败")
    print("DSN:", dsn)


def add_text(b, s, x, y, size=1.0, bottom=False):
    t = pcbnew.PCB_TEXT(b)
    t.SetText(s); t.SetPosition(P(x, y))
    t.SetLayer(pcbnew.B_SilkS if bottom else pcbnew.F_SilkS)
    t.SetTextSize(VECTOR2I(FromMM(size), FromMM(size))); t.SetTextThickness(FromMM(max(size * 0.15, 0.15)))
    if bottom:
        t.SetMirrored(True)
    b.Add(t)


def _rect(cx, cy, w, h):
    return (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)


def _hit(a, c):
    return a[0] < c[2] and c[0] < a[2] and a[1] < c[3] and c[1] < a[3]


def auto_silk(b, d):
    """位号贴着元件放（上/下/右/左找第一个不压别的元件、不出板的位置，都不行就缩小放到元件中间）；
    元件带 labels 的（排针），在每个焊盘旁边标引脚名。"""
    bd = d["board"]
    W, H = bd["w"], bd["h"]
    SZ = 0.8
    taken = []                                    # 已占用的矩形（板内坐标 mm）
    texts = []                                    # [文字, x, y, 角度, 字高, 是否底面]
    clash = []
    fps = {fp.GetReference(): fp for fp in b.GetFootprints()}
    body = {}
    for ref, fp in fps.items():
        bb = fp.GetBoundingBox(False)
        body[ref] = (ToMM(bb.GetLeft()) - OX, ToMM(bb.GetTop()) - OY, ToMM(bb.GetRight()) - OX, ToMM(bb.GetBottom()) - OY)

    def free(r, me):
        if r[0] < 0.4 or r[1] < 0.4 or r[2] > W - 0.4 or r[3] > H - 0.4:
            return False
        if any(_hit(r, t) for t in taken):
            return False
        return not any(_hit(r, bx) for ref, bx in body.items() if ref != me and fps[ref].IsFlipped() == fps[me].IsFlipped())

    def put(fp, x, y, size, rot=0):
        t = fp.Reference()
        t.SetVisible(True)
        t.SetLayer(pcbnew.B_SilkS if fp.IsFlipped() else pcbnew.F_SilkS)
        t.SetTextSize(VECTOR2I(FromMM(size), FromMM(size))); t.SetTextThickness(FromMM(0.15))
        t.SetPosition(P(x, y)); t.SetTextAngleDegrees(rot)
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER); t.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)

    # 先放引脚标注（位置固定），再放位号（可以挑位置）
    for ref, pt in d["parts"].items():
        labels = pt.get("labels")
        if not labels:
            continue
        fp = fps[ref]
        pads = sorted(fp.Pads(), key=lambda p: (len(p.GetNumber()), p.GetNumber()))
        xs = [ToMM(p.GetPosition().x) - OX for p in pads]; ys = [ToMM(p.GetPosition().y) - OY for p in pads]
        vertical = (max(ys) - min(ys)) > (max(xs) - min(xs))
        cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
        for pad, lab in zip(pads, labels):
            if not lab:
                continue
            px, py = ToMM(pad.GetPosition().x) - OX, ToMM(pad.GetPosition().y) - OY
            tw = len(lab) * SZ * 0.85 + 0.3
            if vertical:                          # 竖排：文字横着写在朝板内的一侧
                side = -1 if cx > W / 2 else 1
                x, y, rot, r = px + side * (1.6 + tw / 2), py, 0, None
                r = _rect(x, y, tw, SZ + 0.3)
            else:                                 # 横排：文字竖着写在朝板内的一侧
                side = -1 if cy > H / 2 else 1
                x, y, rot = px, py + side * (1.6 + tw / 2), 90
                r = _rect(x, y, SZ + 0.3, tw)
            t = pcbnew.PCB_TEXT(b)
            t.SetText(lab); t.SetPosition(P(x, y)); t.SetTextAngleDegrees(rot)
            t.SetLayer(pcbnew.B_SilkS if fp.IsFlipped() else pcbnew.F_SilkS)
            t.SetTextSize(VECTOR2I(FromMM(SZ), FromMM(SZ))); t.SetTextThickness(FromMM(0.15))
            if fp.IsFlipped():
                t.SetMirrored(True)
            b.Add(t); taken.append(r)
            for o, bx in body.items():
                if o != ref and fps[o].IsFlipped() == fp.IsFlipped() and _hit(r, bx):
                    clash.append(f"{ref} 的引脚标注 {lab} 压到了 {o}")
            texts.append([lab, round(x, 3), round(y, 3), rot, SZ, fp.IsFlipped()])

    for s in d.get("silk", []):
        texts.append([s["text"], s["x"], s["y"], 0, s.get("size", 1.0), bool(s.get("bottom"))])
    json.dump(texts, open(os.path.join(os.path.dirname(d["pcb"]), "silk.json"), "w", encoding="utf-8"), ensure_ascii=False)
    for s in d.get("silk", []):
        sz = s.get("size", 1.0)
        taken.append(_rect(s["x"], s["y"], len(s["text"]) * sz * 0.85 + 0.4, sz + 0.4))

    hidden = []
    for ref in sorted(fps, key=lambda r: -(body[r][2] - body[r][0]) * (body[r][3] - body[r][1])):
        fp = fps[ref]
        fp.Value().SetVisible(False)
        x0, y0, x1, y1 = body[ref]
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        tw, th = len(ref) * SZ * 0.85 + 0.2, SZ + 0.2
        cands = [(cx, y0 - th / 2 - 0.1, 0), (cx, y1 + th / 2 + 0.1, 0), (x1 + tw / 2 + 0.1, cy, 0), (x0 - tw / 2 - 0.1, cy, 0),
                 (x1 + th / 2 + 0.1, cy, 90), (x0 - th / 2 - 0.1, cy, 90)]
        for x, y, rot in cands:
            r = _rect(x, y, tw, th) if rot == 0 else _rect(x, y, th, tw)
            if free(r, ref):
                put(fp, x, y, SZ, rot); taken.append(r)
                break
        else:
            fp.Reference().SetVisible(False); hidden.append(ref)
    for c in clash:
        print("SILK_WARN:", c)
    return hidden


def add_zone(b, d, layer, net):
    bd = d["board"]
    z = pcbnew.ZONE(b)
    z.SetLayer(layer); z.SetNet(b.FindNet(net))
    z.SetLocalClearance(FromMM(0.3)); z.SetMinThickness(FromMM(0.25))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    ol = z.Outline(); ol.NewOutline()
    m = 0.3
    for x, y in [(m, m), (bd["w"] - m, m), (bd["w"] - m, bd["h"] - m), (m, bd["h"] - m)]:
        ol.Append(FromMM(OX + x), FromMM(OY + y))
    b.Add(z)


def dump_route(b, proj):
    """导出走线、过孔（板内坐标, mm），给嘉立创EDA 那边原样重画。"""
    tracks, vias = [], []
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            vias.append([round(ToMM(p.x) - OX, 4), round(ToMM(p.y) - OY, 4), ToMM(t.GetWidth(pcbnew.F_Cu)), ToMM(t.GetDrillValue()), t.GetNetname()])
        elif t.GetClass() == "PCB_TRACK":
            s, e = t.GetStart(), t.GetEnd()
            tracks.append([round(ToMM(s.x) - OX, 4), round(ToMM(s.y) - OY, 4), round(ToMM(e.x) - OX, 4), round(ToMM(e.y) - OY, 4),
                           ToMM(t.GetWidth()), "B" if t.GetLayer() == pcbnew.B_Cu else "F", t.GetNetname()])
        else:
            print("WARN: 没导出的走线类型", t.GetClass())
    json.dump({"tracks": tracks, "vias": vias}, open(os.path.join(proj, "build", "route.json"), "w", encoding="utf-8"))
    return len(tracks), len(vias)


def stage_finish(proj):
    d = load(proj)
    b = pcbnew.LoadBoard(d["pcb"])
    ses = os.path.splitext(d["pcb"])[0] + ".ses"
    if not pcbnew.ImportSpecctraSES(b, ses):
        raise RuntimeError("导入布线结果失败: " + ses)
    nt, nv = dump_route(b, proj)
    gnd = d["board"].get("pour", "GND")
    if gnd and b.FindNet(gnd):
        add_zone(b, d, pcbnew.F_Cu, gnd); add_zone(b, d, pcbnew.B_Cu, gnd)
    for s in d.get("silk", []):
        add_text(b, s["text"], s["x"], s["y"], s.get("size", 1.0), s.get("bottom", False))
    hidden = auto_silk(b, d)
    ids = {}
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            ids[pad.m_Uuid.AsString()] = fp.GetReference()
    json.dump(ids, open(os.path.join(proj, "build", "uuids.json"), "w"))
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    save(b, d)
    print(f"ROUTED: tracks={nt} vias={nv}")
    if hidden:
        print("位号丝印放不下、已隐藏:", ", ".join(hidden))


if __name__ == "__main__":
    proj, stage = sys.argv[1], sys.argv[2]
    sys.stdout.reconfigure(encoding="utf-8")
    {"place": stage_place, "dsn": stage_dsn, "finish": stage_finish}[stage](proj)

"""Circuit spec -> PDIF design: device lookup, symbols, placement and routing.

Spec (JSON-able dict):
{
  "title": "LED blinker",
  "components": [
     {"ref": "R1", "part": "RES", "value": "330", "x": 0, "y": 0, "rot": 0,
      "props": {"PROGRAM": "C:/fw.hex"}},
     ...
  ],
  "nets": [ {"name": "VCC", "pins": ["R1.1", "U1.VCC"]}, ... ]
}
Positions are optional (auto-placed). Coordinates in THOU, +y up, rot is CCW degrees.
Pins are "REF.PIN" where PIN is the pin name or pin number.
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from pdif import Design, Element, Net, Part, Symbol, SymPin, Terminal

HERE = Path(__file__).resolve().parent
INDEX_PATH = HERE / "device_index.json"
import config

LIBRARY_DIRS = config.LIBRARY_DIRS
GRID = 100      # placement grid (thou)
STEP = 50       # routing resolution: some library pins end on the 50 grid

_index: dict | None = None
_index_upper: dict | None = None


def index() -> dict:
    global _index, _index_upper
    if _index is None:
        if not INDEX_PATH.exists():
            import libscan
            libscan.build_index(LIBRARY_DIRS, INDEX_PATH)
        _index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        _index_upper = {k.upper(): k for k in _index}
    return _index


def get_device(name: str) -> dict | None:
    idx = index()
    if name in idx:
        return idx[name]
    k = _index_upper.get(name.upper())
    return idx[k] if k else None


def search_devices(keyword: str, limit: int = 30) -> list[dict]:
    idx = index()
    kw = keyword.upper().strip()
    words = kw.split()
    hits = []
    for name, d in idx.items():
        if name.endswith((".DM", ".IEC", ".BUS")):
            continue
        hay = f"{name} {d.get('description', '')} {d.get('category', '')} {d.get('subcategory', '')}".upper()
        if all(w in hay for w in words):
            score = (0 if name.upper() == kw else 1 if name.upper().startswith(kw) else 2 if kw in name.upper() else 3,
                     0 if any(k in d["component_props"] for k in ("PRIMITIVE", "MODFILE", "MODDLL", "SPICEMODEL", "MODEL")) else 1,
                     len(name))
            hits.append((score, name))
    hits.sort()
    out = []
    for _, name in hits[:limit]:
        d = idx[name]
        out.append({"name": name, "lib": d["lib"], "description": d["description"],
                    "category": d["category"], "pins": len(d["pins"]),
                    "simulatable": any(k in d["component_props"] for k in ("PRIMITIVE", "MODFILE", "MODDLL", "SPICEMODEL", "MODEL"))})
    return out


# ------------------------------------------------------------------ geometry helpers
def snap(v: float) -> int:
    return int(round(v / GRID) * GRID)


def rot_pt(x: float, y: float, rot: int) -> tuple[int, int]:
    r = rot % 360
    if r == 0:
        return int(x), int(y)
    if r == 90:
        return int(-y), int(x)
    if r == 180:
        return int(-x), int(-y)
    return int(y), int(-x)


def rot_dir(dx: int, dy: int, rot: int) -> tuple[int, int]:
    return rot_pt(dx, dy, rot)


def inward_vec(p: dict) -> tuple[int, int]:
    vx, vy = 1.0, 0.0
    if p["mirror"] & 1:
        vx = -vx
    if p["mirror"] & 2:
        vy = -vy
    a = math.radians(p["angle"])
    x, y = vx * math.cos(a) - vy * math.sin(a), vx * math.sin(a) + vy * math.cos(a)
    return (int(round(x)), int(round(y)))


STYLE_LEN = {"SHORT": 100, "LONG": 300}


# ------------------------------------------------------------------ device -> symbol
@dataclass
class DevGeom:
    name: str
    dev: dict
    pins: list[dict]                  # name, number, tip(x,y), inward(dx,dy), etype
    body: tuple[int, int, int, int]   # xmin, ymin, xmax, ymax (local)
    bbox: tuple[int, int, int, int]   # including pin tips

    def pin_lookup(self, key: str) -> dict | None:
        for p in self.pins:
            if p["name"] == key:
                return p
        for p in self.pins:
            if p["number"] and p["number"] == key:
                return p
        ku = key.upper()
        for p in self.pins:
            if p["name"].upper() == ku or p["name"].replace("$", "").upper() == ku:
                return p
        for p in self.pins:   # "P1.0" matches "P1.0/AD0"
            parts = [s.replace("$", "").upper() for s in re.split(r"[/,]", p["name"])]
            if ku in parts:
                return p
        return None


def device_geometry(name: str) -> DevGeom:
    dev = get_device(name)
    if dev is None:
        raise KeyError(f"device '{name}' not found in Proteus libraries")
    pins = []
    seen = set()
    for p in dev["pins"]:
        key = (p["name"], p["number"])
        if key in seen:
            continue
        seen.add(key)
        dx, dy = inward_vec(p)
        ln = STYLE_LEN.get(p["style"], 200)
        bx, by = int(round(p["x"])), int(round(p["y"]))     # exact: pins may sit off the 100 grid
        tip = (bx - dx * ln, by - dy * ln)
        pins.append({"name": p["name"], "number": p["number"], "tip": tip, "base": (bx, by),
                     "inward": (dx, dy), "len": ln, "etype": p["etype"]})
    gfx = dev.get("graphics") or []
    gx = [x for poly in gfx for x, _ in poly]
    gy = [y for poly in gfx for _, y in poly]
    if gx:
        xmin, xmax, ymin, ymax = int(min(gx)), int(max(gx)), int(min(gy)), int(max(gy))
    else:
        xs = [p["base"][0] for p in pins] or [0]
        ys = [p["base"][1] for p in pins] or [0]
        xmin, xmax, ymin, ymax = min(xs), max(xs), min(ys), max(ys)
    if xmax - xmin < 80:
        xmin, xmax = xmin - 40, xmax + 40
    if ymax - ymin < 80:
        ymin, ymax = ymin - 40, ymax + 40
    body = (xmin, ymin, xmax, ymax)
    tx = [p["tip"][0] for p in pins] + [xmin, xmax]
    ty = [p["tip"][1] for p in pins] + [ymin, ymax]
    return DevGeom(dev["name"], dev, pins, body, (min(tx), min(ty), max(tx), max(ty)))


def make_symbol(g: DevGeom) -> Symbol:
    many = len(g.pins) > 3
    named = many and any(not p["name"].isdigit() for p in g.pins)
    spins = []
    for i, p in enumerate(g.pins):
        dx, dy = p["inward"]
        rot = {(1, 0): 0, (0, 1): 90, (-1, 0): 180, (0, -1): 270}.get((dx, dy), 0)
        num = p["number"] or str(i + 1)
        spins.append(SymPin(p["name"], num, p["tip"][0], p["tip"][1], rot, p["len"],
                            p["etype"] if p["etype"] in ("PS", "IP", "OP", "IO", "PP", "TS", "PU", "PD") else "PS",
                            show_name=named, show_number=many and bool(p["number"])))
    gfx = g.dev.get("graphics") or []
    if gfx:
        paths = [[(int(round(x)), int(round(y))) for x, y in poly] for poly in gfx if len(poly) >= 2]
    else:
        x0, y0, x1, y1 = g.body
        paths = [[(x0, y1), (x1, y1), (x1, y0), (x0, y0), (x0, y1)]]
    return Symbol("S_" + safe(g.name), spins, paths=paths)


def safe(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", s)


# ------------------------------------------------------------------ nets
POWER_RE = re.compile(r"^(VCC|VDD|VEE|[+-]\d+(\.\d+)?V\d*)$", re.I)


def net_kind(name: str) -> str:
    n = name.upper()
    if n in ("GND", "0", "AGND", "DGND", "VSS", "GROUND"):
        return "GROUND"
    if POWER_RE.match(name):
        return "POWER"
    return "SIGNAL"


# ------------------------------------------------------------------ layout & routing
@dataclass
class Placed:
    ref: str
    geom: DevGeom
    x: int
    y: int
    rot: int

    def abs_pt(self, p):
        rx, ry = rot_pt(p[0], p[1], self.rot)
        return (self.x + rx, self.y + ry)

    def abs_box(self, box):
        a = self.abs_pt((box[0], box[1]))
        b = self.abs_pt((box[2], box[3]))
        return (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))


def _seg_points(a, b):
    """Grid points on an axis-aligned segment (inclusive)."""
    (x0, y0), (x1, y1) = a, b
    if x0 == x1:
        step = STEP if y1 >= y0 else -STEP
        pts = [(x0, y) for y in range(y0, y1 + step, step)]
    else:
        step = STEP if x1 >= x0 else -STEP
        pts = [(x, y0) for x in range(x0, x1 + step, step)]
    if pts[-1] != (x1, y1):
        pts.append((x1, y1))
    return pts


class Router:
    """Grid router. A point may be shared by two different nets only as a perpendicular
    crossing of two wire interiors (Proteus does not join crossing wires)."""

    def __init__(self, placed: list[Placed]):
        self.placed = placed
        self.occ: dict[tuple[int, int], dict[str, set]] = {}   # point -> {net: {"H","V","E"}}
        self.pin_tips: dict[tuple[int, int], str] = {}
        self.blocked: set[tuple[int, int]] = set()             # pin lines (excluding tips)
        self.bodies = []
        for pl in placed:
            self.bodies.append((pl.ref, pl.abs_box(pl.geom.body)))
            for p in pl.geom.pins:
                tip = pl.abs_pt(p["tip"])
                base = pl.abs_pt(p["base"])
                self.pin_tips[tip] = f"{pl.ref}.{p['name']}"
                for q in _seg_points(tip, base)[1:]:
                    self.blocked.add(q)

    def _in_body(self, pt, margin=0):
        for ref, (x0, y0, x1, y1) in self.bodies:
            if x0 - margin <= pt[0] <= x1 + margin and y0 - margin <= pt[1] <= y1 + margin:
                return ref
        return None

    @staticmethod
    def _kinds(pts):
        out: dict[tuple[int, int], set] = {}
        for a, b in zip(pts, pts[1:]):
            k = "V" if a[0] == b[0] else "H"
            seg = _seg_points(a, b)
            for i, q in enumerate(seg):
                out.setdefault(q, set()).add("E" if i in (0, len(seg) - 1) else k)
        return out

    def path_ok(self, pts, net, own_tips):
        allowed_tips = set(own_tips)
        for a, b in zip(pts, pts[1:]):
            if a[0] != b[0] and a[1] != b[1]:
                return False
        for q, kinds in self._kinds(pts).items():
            if q in self.pin_tips and q not in allowed_tips:
                return False
            if q in self.blocked:
                return False
            if q not in allowed_tips and self._in_body(q, margin=60):
                return False
            for onet, okinds in self.occ.get(q, {}).items():
                if onet == net:
                    continue
                # only a clean perpendicular crossing is allowed
                if "E" in kinds or "E" in okinds or kinds == okinds or len(kinds | okinds) != 2:
                    return False
        return True

    def commit(self, pts, net):
        for q, kinds in self._kinds(pts).items():
            self.occ.setdefault(q, {}).setdefault(net, set()).update(kinds)

    def uncommit_net(self, net):
        for q in list(self.occ):
            self.occ[q].pop(net, None)
            if not self.occ[q]:
                del self.occ[q]

    def net_points(self, net):
        return [q for q, d in self.occ.items() if net in d]


def outward(pl: Placed, p) -> tuple[int, int]:
    dx, dy = rot_dir(*p["inward"], pl.rot)
    return (-dx, -dy)


def auto_place(items: list[tuple[str, DevGeom]], nets: list[dict], given: dict) -> dict[str, tuple[int, int, int]]:
    """Row packing in connectivity (BFS) order."""
    adj: dict[str, set] = {r: set() for r, _ in items}
    for n in nets:
        refs = {p.split(".", 1)[0] for p in n["pins"]}
        for a in refs:
            for b in refs:
                if a != b and a in adj and b in adj:
                    adj[a].add(b)
    order, seen = [], set()
    by_deg = sorted(adj, key=lambda r: -len(adj[r]))
    for start in by_deg:
        if start in seen:
            continue
        queue = [start]
        seen.add(start)
        while queue:
            r = queue.pop(0)
            order.append(r)
            for nb in sorted(adj[r], key=lambda x: -len(adj[x])):
                if nb not in seen:
                    seen.add(nb)
                    queue.append(nb)
    geo = dict(items)
    pos = {}
    gap_x, gap_y, max_w = 900, 800, 9000
    x = y = 0
    row_h = 0
    for ref in order:
        if ref in given:
            pos[ref] = given[ref]
            continue
        g = geo[ref]
        x0, y0, x1, y1 = g.bbox
        w, h = x1 - x0, y1 - y0
        if x > 0 and x + w > max_w:
            x = 0
            y -= row_h + gap_y
            row_h = 0
        px = snap(x - x0)
        py = snap(y - y1)
        pos[ref] = (px, py, 0)
        x += w + gap_x
        row_h = max(row_h, h)
    # centre the drawing around the origin
    if pos:
        xs, ys = [], []
        for ref, (px, py, r) in pos.items():
            g = geo[ref]
            xs += [px + g.bbox[0], px + g.bbox[2]]
            ys += [py + g.bbox[1], py + g.bbox[3]]
        cx, cy = snap((min(xs) + max(xs)) / 2), snap((min(ys) + max(ys)) / 2)
        pos = {k: (px - cx if k not in given else px, py - cy if k not in given else py, r)
               for k, (px, py, r) in pos.items()}
    return pos


def _abs_box(box, x, y, rot):
    a = rot_pt(box[0], box[1], rot)
    b = rot_pt(box[2], box[3], rot)
    return (x + min(a[0], b[0]), y + min(a[1], b[1]), x + max(a[0], b[0]), y + max(a[1], b[1]))


def _overlap(a, b, m):
    return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])


def smart_place(items, nets, given, user_rot, margin=350):
    """Anchor-based placement: each part goes next to the pins it connects to."""
    geo = dict(items)
    netpins = []
    for n in nets:
        kind = net_kind(n["name"])
        lst = []
        for ps in n["pins"]:
            if "." not in ps:
                continue
            ref, pin = ps.split(".", 1)
            if ref in geo:
                p = geo[ref].pin_lookup(pin)
                if p:
                    lst.append((ref, p))
        netpins.append((n["name"], kind, lst))
    # local footprint per part: bbox grown towards pins that end in a power/ground/label terminal
    ext_box = {}
    for r, g in geo.items():
        x0, y0, x1, y1 = g.bbox
        for name, kind, lst in netpins:
            for rr, p in lst:
                if rr != r:
                    continue
                if kind == "SIGNAL" and len(lst) <= 6:
                    continue
                ix, iy = p["inward"]
                tx, ty = p["tip"]
                grow = 450
                if (ix, iy) == (1, 0):
                    x0 = min(x0, tx - grow)
                elif (ix, iy) == (-1, 0):
                    x1 = max(x1, tx + grow)
                elif (ix, iy) == (0, 1):
                    y0 = min(y0, ty - grow)
                elif (ix, iy) == (0, -1):
                    y1 = max(y1, ty + grow)
        ext_box[r] = (x0, y0, x1, y1)
    pos: dict[str, tuple[int, int, int]] = dict(given)
    boxes = {r: _abs_box(ext_box[r], *v) for r, v in pos.items()}

    def tip_abs(ref, p, x, y, rot):
        t = rot_pt(*p["tip"], rot)
        return (x + t[0], y + t[1])

    def signal_partners(ref):
        """[(my_pin, [partner tip abs, ...])] over signal nets, partners already placed."""
        out = []
        for name, kind, lst in netpins:
            if kind != "SIGNAL":
                continue
            mine = [p for r, p in lst if r == ref]
            others = []
            for r, p in lst:
                if r != ref and r in pos:
                    tx, ty = tip_abs(r, p, *pos[r])
                    dx, dy = rot_dir(*p["inward"], pos[r][2])
                    others.append((tx - dx * 800, ty - dy * 800))   # stand off from the partner pin
            for p in mine:
                if others:
                    out.append((p, others))
        return out

    def power_pins(ref):
        return [(p, kind) for name, kind, lst in netpins if kind != "SIGNAL" for r, p in lst if r == ref]

    def free(box):
        return all(not _overlap(box, b, margin) for b in boxes.values())

    def spiral(cx, cy, box_local, rot, limit=6000):
        cx, cy = snap(cx), snap(cy)
        for rad in range(0, limit, GRID):
            if rad == 0:
                cand = [(0, 0)]
            else:
                cand = []
                for k in range(-rad, rad + 1, GRID):
                    cand += [(k, -rad), (k, rad), (-rad, k), (rad, k)]
            cand.sort(key=lambda d: abs(d[0]) + abs(d[1]))
            for dx, dy in cand:
                bx = _abs_box(box_local, cx + dx, cy + dy, rot)
                if free(bx):
                    return cx + dx, cy + dy
        return cx, cy + limit

    unplaced = [r for r, _ in items if r not in pos]
    while unplaced:
        def score(r):
            conn = sum(len(o) for _, o in signal_partners(r))
            return (conn, len(geo[r].pins))
        if not pos:
            ref = max(unplaced, key=lambda r: len(geo[r].pins))
        else:
            ref = max(unplaced, key=score)
        unplaced.remove(ref)
        g = geo[ref]
        partners = signal_partners(ref)
        if ref in user_rot:
            rots = [user_rot[ref]]
        elif len(g.pins) <= 3:
            rots = [0, 90, 180, 270]
        else:
            rots = [0]
        best = None
        for rot in rots:
            if not pos:
                x, y = 0, 0
            elif partners:
                # put my connecting pins next to their partners: average the implied origin
                ox = oy = n = 0
                for p, others in partners:
                    t = rot_pt(*p["tip"], rot)
                    for (px, py) in others:
                        ox += px - t[0]
                        oy += py - t[1]
                        n += 1
                x, y = spiral(ox / n, oy / n, ext_box[ref], rot)
            else:
                allb = list(boxes.values())
                x, y = spiral(max(b[2] for b in allb) + 1200, 0, ext_box[ref], rot)
            cost = 0
            for p, others in partners:
                tx, ty = tip_abs(ref, p, x, y, rot)
                cost += min(abs(tx - ox_) + abs(ty - oy_) for ox_, oy_ in others)
            for p, kind in power_pins(ref):
                dx, dy = rot_dir(*p["inward"], rot)
                out_dir = (-dx, -dy)
                if kind == "GROUND" and out_dir != (0, -1):
                    cost += 400
                if kind == "POWER" and out_dir != (0, 1):
                    cost += 400
            if rot in (90, 270) and len(g.pins) == 2 and not partners:
                cost += 50
            if best is None or cost < best[0]:
                best = (cost, x, y, rot)
        _, x, y, rot = best
        pos[ref] = (snap(x), snap(y), rot)
        boxes[ref] = _abs_box(ext_box[ref], *pos[ref])
    return pos


def cluster_place(items, nets, given, user_rot, hubs, gap=1100):
    """Hub parts at the centre; the rest grouped into connected clusters (ignoring hub and power
    nets), each cluster laid out with smart_place and packed in rows around the hub."""
    geo = dict(items)
    others = [r for r, _ in items if r not in hubs]
    adj = {r: set() for r in others}
    local_nets = []
    for n in nets:
        if net_kind(n["name"]) != "SIGNAL":
            local_nets.append(n)
            continue
        refs = [p.split(".", 1)[0] for p in n["pins"] if "." in p]
        rs = [r for r in refs if r in adj]
        for a in rs:
            for b in rs:
                if a != b:
                    adj[a].add(b)
        local_nets.append({"name": n["name"], "pins": [p for p in n["pins"] if p.split(".", 1)[0] not in hubs]})
    clusters, seen = [], set()
    for r in others:
        if r in seen:
            continue
        comp, stack = [], [r]
        seen.add(r)
        while stack:
            x = stack.pop()
            comp.append(x)
            for y in adj[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        clusters.append(comp)
    pos = {}
    # hubs in a row at the origin
    hx = 0
    for h in sorted(hubs):
        g = geo[h]
        pos[h] = given.get(h, (snap(hx - g.bbox[0]), 0, user_rot.get(h, 0)))
        hx += g.bbox[2] - g.bbox[0] + gap
    hub_box = [min(pos[h][0] + geo[h].bbox[0] for h in hubs), min(pos[h][1] + geo[h].bbox[1] for h in hubs),
               max(pos[h][0] + geo[h].bbox[2] for h in hubs), max(pos[h][1] + geo[h].bbox[3] for h in hubs)]
    # lay out each cluster locally
    laid = []
    for comp in clusters:
        sub_items = [(r, geo[r]) for r in comp]
        sub_nets = [{"name": n["name"], "pins": [p for p in n["pins"] if p.split(".", 1)[0] in comp]}
                    for n in local_nets]
        sub_nets = [n for n in sub_nets if n["pins"]]
        lp = smart_place(sub_items, sub_nets, {}, {r: user_rot[r] for r in comp if r in user_rot})
        xs, ys = [], []
        for r, (x, y, rot) in lp.items():
            b = _abs_box(geo[r].bbox, x, y, rot)
            xs += [b[0], b[2]]
            ys += [b[1], b[3]]
        laid.append((comp, lp, (min(xs), min(ys), max(xs), max(ys))))
    # shelf-pack the clusters to the right of the hub; try several row widths and keep the
    # arrangement whose bounding box best fits a landscape sheet (aspect ~1.45)
    pad = 450                                   # room for labels / power symbols around a cluster
    laid.sort(key=lambda t: -(t[2][3] - t[2][1]))
    hub_w, hub_h = hub_box[2] - hub_box[0], hub_box[3] - hub_box[1]
    x0 = hub_box[2] + gap

    def pack(width):
        out, x, y_top, row_h = [], x0, hub_box[3], 0
        max_r = x0
        for comp, lp, (bx0, by0, bx1, by1) in laid:
            w, h = bx1 - bx0 + 2 * pad, by1 - by0 + 2 * pad
            if x > x0 and x + w > x0 + width:
                x = x0
                y_top -= row_h
                row_h = 0
            out.append((comp, lp, snap(x + pad - bx0), snap(y_top - pad - by1)))
            x += w
            max_r = max(max_r, x)
            row_h = max(row_h, h)
        total_w = max_r - hub_box[0] + 900       # hub pin labels stick out on the left
        total_h = max(hub_h, hub_box[3] - (y_top - row_h))
        return out, total_w, total_h

    best = None
    widest = max((t[2][2] - t[2][0] + 2 * pad) for t in laid) if laid else 0
    for width in range(max(widest, 2000), 20001, 500):
        out, tw, th = pack(width)
        score = max(tw / 1.45, th)
        if best is None or score < best[0]:
            best = (score, out)
    for comp, lp, dx, dy in (best[1] if best else []):
        for r, (px, py, rot) in lp.items():
            pos[r] = given.get(r, (px + dx, py + dy, rot))
    return pos


@dataclass
class BuildResult:
    design: Design
    pin_map: dict = field(default_factory=dict)   # "R1.1" -> abs tip
    routed: dict = field(default_factory=dict)    # net -> "wire" | "labels" | "power"
    warnings: list = field(default_factory=list)
    symbols: dict = field(default_factory=dict)   # device name -> Symbol (offline preview only)
    sheet: tuple = ("A4", 10000, 7000)             # smallest sheet that holds the drawing
    extent: tuple = (0, 0)


def build(spec: dict) -> BuildResult:
    comps = spec.get("components", [])
    nets_in = spec.get("nets", [])
    warnings: list[str] = []
    # devices
    geoms: dict[str, DevGeom] = {}
    items = []
    for c in comps:
        part = c["part"]
        if part not in geoms:
            geoms[part] = device_geometry(part)
        items.append((c["ref"], geoms[part]))
    given = {c["ref"]: (snap(c["x"]), snap(c["y"]), int(c.get("rot", 0)) % 360)
             for c in comps if "x" in c and "y" in c}
    user_rot = {c["ref"]: int(c["rot"]) % 360 for c in comps if "rot" in c}
    hubs = set(spec.get("hub") or [r for r, g in items if len(g.pins) >= 20])
    if hubs and len(items) > len(hubs) + 3:
        pos = cluster_place(items, nets_in, given, user_rot, hubs)
    else:
        hubs = set()
        pos = smart_place(items, nets_in, given, user_rot)
    placed = {c["ref"]: Placed(c["ref"], geoms[c["part"]], *pos[c["ref"]]) for c in comps}

    # The PDIF carries no part definitions: the importer places the real library devices by name,
    # so components keep their library symbol, animation ("ACTIVE") and simulation model.
    d = Design(spec.get("title") or "Auto schematic", parts=[])
    preview_symbols = {g.name: make_symbol(g) for g in geoms.values()}

    # elements: VALUE and user properties only (they are merged over the library defaults)
    for c in comps:
        g = geoms[c["part"]]
        attrs = []
        if c.get("value") not in (None, ""):
            attrs.append(("VALUE", str(c["value"])))
        for k, v in (c.get("props") or {}).items():
            if k.upper() == "VALUE":
                if not attrs:
                    attrs.append(("VALUE", str(v)))
                continue
            attrs.append((k.upper(), str(v)))
        pl = placed[c["ref"]]
        d.elements.append(Element(c["ref"], g.name, pl.x, pl.y, pl.rot, attributes=attrs))

    # resolve pins
    router = Router(list(placed.values()))
    res = BuildResult(d, warnings=warnings, symbols=preview_symbols)
    net_pins: dict[str, list[tuple[Placed, dict]]] = {}
    for n in nets_in:
        lst = []
        for ps in n["pins"]:
            if "." not in ps:
                warnings.append(f"net {n['name']}: bad pin ref '{ps}' (use REF.PIN)")
                continue
            ref, pin = ps.split(".", 1)
            pl = placed.get(ref)
            if pl is None:
                warnings.append(f"net {n['name']}: unknown component '{ref}'")
                continue
            p = pl.geom.pin_lookup(pin)
            if p is None:
                warnings.append(f"net {n['name']}: {ref} ({pl.geom.name}) has no pin '{pin}'. "
                                f"Pins: {[q['name'] for q in pl.geom.pins][:40]}")
                continue
            lst.append((pl, p))
            res.pin_map[f"{ref}.{p['name']}"] = pl.abs_pt(p["tip"])
        net_pins[n["name"]] = lst

    pdif_nets: dict[str, Net] = {name: Net(name) for name in net_pins}

    glyphs: list[tuple[int, int, int, int]] = []

    def glyph_box(kind, end, ox, oy, name):
        ex, ey = end
        if kind == "GROUND":
            return (ex - 120, ey - 220, ex + 120, ey)
        if kind == "POWER":
            return (ex - 120, ey, ex + 120, ey + 260)
        ln = 120 + 75 * len(name)
        if ox:
            x0, x1 = sorted((ex, ex + ox * ln))
            return (x0, ey - 60, x1, ey + 60)
        y0, y1 = sorted((ey, ey + oy * ln))
        return (ex - 60, y0, ex + 60, y1)

    def glyph_free(box, name):
        for _, b in router.bodies:
            if _overlap(box, b, 40):
                return False
        for g in glyphs:
            if _overlap(box, g, 20):
                return False
        x0, y0, x1, y1 = box
        for q, nets_ in router.occ.items():
            if x0 <= q[0] <= x1 and y0 <= q[1] <= y1 and any(n != name for n in nets_):
                return False
        for q in router.pin_tips:
            if x0 <= q[0] <= x1 and y0 <= q[1] <= y1:
                return False
        return True

    def add_terminal(name, pl, p, kind):
        tip = pl.abs_pt(p["tip"])
        ox, oy = outward(pl, p)
        # candidate (path, symbol rotation, glyph direction)
        cands = []
        if kind in ("GROUND", "POWER"):
            want = (0, 1) if kind == "POWER" else (0, -1)       # symbols are drawn upright
            if (ox, oy) == want:
                cands = [([tip, (tip[0] + ox * L, tip[1] + oy * L)], 0, want) for L in (200, 300, 400, 500, 600, 800)]
            elif oy == 0:                                         # side pin: go out, then turn up/down
                for a in (100, 200, 300, 400, 600):
                    for bb in (200, 300, 400):
                        mid = (tip[0] + ox * a, tip[1])
                        cands.append(([tip, mid, (mid[0], mid[1] + want[1] * bb)], 0, want))
            else:                                                 # pin points the "wrong" way: flip the symbol
                cands = [([tip, (tip[0], tip[1] + oy * L)], 180, (0, oy)) for L in (200, 300, 400, 500, 600)]
        else:
            cands = [([tip, (tip[0] + ox * L, tip[1] + oy * L)], None, (ox, oy)) for L in (200, 300, 400, 500, 600, 800, 1000)]
        for strict in (True, False):
            for path, srot, gdir in cands:
                end = path[-1]
                if not router.path_ok(path, name, [tip]):
                    continue
                if kind == "GROUND":
                    gb = (end[0] - 120, min(end[1], end[1] + gdir[1] * 220), end[0] + 120, max(end[1], end[1] + gdir[1] * 220))
                elif kind == "POWER":
                    gb = (end[0] - 120, min(end[1], end[1] + gdir[1] * 260), end[0] + 120, max(end[1], end[1] + gdir[1] * 260))
                else:
                    gb = glyph_box(kind, end, ox, oy, name)
                if strict and not glyph_free(gb, name):
                    continue
                router.commit(path, name)
                glyphs.append(gb)
                pdif_nets[name].wires.append(path)
                if kind in ("GROUND", "POWER"):
                    rot = srot
                else:
                    rot = {(1, 0): 0, (0, 1): 90, (-1, 0): 180, (0, -1): 270}.get((ox, oy), 0)
                label = None
                if kind == "DEFAULT":
                    if ox != 0:
                        label = (name, end[0] + ox * 60, end[1], 0, "MIDDLE LEFT" if ox > 0 else "MIDDLE RIGHT")
                    else:
                        label = (name, end[0], end[1] + oy * 60, 90, "MIDDLE LEFT" if oy > 0 else "MIDDLE RIGHT")
                pdif_nets[name].terminals.append(Terminal(end[0], end[1], rot, kind, label))
                return True
        # last resort: terminal sitting directly on the pin end (always connects)
        rot = {(1, 0): 0, (0, 1): 90, (-1, 0): 180, (0, -1): 270}.get((ox, oy), 0)
        label = None
        if kind == "DEFAULT":
            label = ((name, tip[0] + ox * 60, tip[1], 0, "MIDDLE LEFT" if ox > 0 else "MIDDLE RIGHT") if ox
                     else (name, tip[0], tip[1] + oy * 60, 90, "MIDDLE LEFT" if oy > 0 else "MIDDLE RIGHT"))
        router.commit([tip, tip], name)
        pdif_nets[name].terminals.append(Terminal(tip[0], tip[1], 0 if kind in ("GROUND", "POWER") else rot, kind, label))
        return True

    # 1) signal nets with up to `max_tree` pins: wire them as a tree, else fall back to labels
    max_tree = int(spec.get("max_wired_pins", 6))
    cands = [n for n, lst in net_pins.items() if net_kind(n) == "SIGNAL" and 2 <= len(lst) <= max_tree]
    hub_nets = {n for n, lst in net_pins.items() if any(pl.ref in hubs for pl, _ in lst)}
    for name in sorted(cands, key=lambda n: (len(net_pins[n]), _span(net_pins[n]))):
        lst = net_pins[name]
        if name in hub_nets:
            continue
        wires, junctions = _route_tree(router, name, lst)
        if wires is None:
            router.uncommit_net(name)
            continue
        pdif_nets[name].wires += wires
        pdif_nets[name].junctions += junctions
        res.routed[name] = "wire"
    # nets touching a hub (big MCU): hub pins get labels, the rest is wired locally + one label
    for name in sorted(hub_nets):
        if net_kind(name) != "SIGNAL":
            continue
        lst = net_pins[name]
        rest = [(pl, p) for pl, p in lst if pl.ref not in hubs]
        for pl, p in lst:
            if pl.ref in hubs:
                add_terminal(name, pl, p, "DEFAULT")
        if len(rest) >= 2:
            wires, junctions = _route_tree(router, name, rest)
            if wires is not None:
                pdif_nets[name].wires += wires
                pdif_nets[name].junctions += junctions
                add_terminal(name, *rest[0], "DEFAULT")
            else:
                router.uncommit_net(name)
                for pl, p in rest:
                    add_terminal(name, pl, p, "DEFAULT")
        else:
            for pl, p in rest:
                add_terminal(name, pl, p, "DEFAULT")
        res.routed[name] = "hub-labels"
    # 2) everything else: stubs + terminals
    for name, lst in net_pins.items():
        if res.routed.get(name) in ("wire", "hub-labels"):
            continue
        kind = net_kind(name)
        tkind = {"GROUND": "GROUND", "POWER": "POWER"}.get(kind, "DEFAULT")
        if len(lst) == 1 and kind == "SIGNAL":
            warnings.append(f"net {name} has a single pin")
        for pl, p in lst:
            add_terminal(name, pl, p, tkind)
        res.routed[name] = "power" if kind != "SIGNAL" else "labels"
    d.nets = [n for n in pdif_nets.values() if n.wires or n.terminals]
    _fit_to_sheet(res, placed, glyphs)
    return res


# Proteus sheet sizes (work area in thou); the origin is the sheet centre
SHEETS = [("A4", 10000, 7000), ("A3", 15000, 10000), ("A2", 21000, 15000), ("A1", 32000, 21000), ("A0", 44000, 32000)]


def _fit_to_sheet(res, placed, glyphs, margin=400):
    """Centre the drawing on the origin and pick the smallest sheet that holds it."""
    d = res.design
    xs, ys = [], []
    for pl in placed.values():
        x0, y0, x1, y1 = pl.abs_box(pl.geom.bbox)
        xs += [x0, x1]
        ys += [y0 - 150, y1 + 250]          # room for the reference / value text
    for g in glyphs:
        xs += [g[0], g[2]]
        ys += [g[1], g[3]]
    for n in d.nets:
        for w in n.wires:
            xs += [p[0] for p in w]
            ys += [p[1] for p in w]
    if not xs:
        res.sheet = SHEETS[0]
        return
    dx = -snap((min(xs) + max(xs)) / 2)
    dy = -snap((min(ys) + max(ys)) / 2)
    if dx or dy:
        for e in d.elements:
            e.x += dx
            e.y += dy
        for n in d.nets:
            n.wires = [[(x + dx, y + dy) for x, y in w] for w in n.wires]
            n.junctions = [(x + dx, y + dy) for x, y in n.junctions]
            for t in n.terminals:
                t.x += dx
                t.y += dy
                if t.label:
                    txt, lx, ly, lrot, just = t.label
                    t.label = (txt, lx + dx, ly + dy, lrot, just)
        res.pin_map = {k: (x + dx, y + dy) for k, (x, y) in res.pin_map.items()}
    w, h = max(xs) - min(xs) + 2 * margin, max(ys) - min(ys) + 2 * margin
    res.extent = (w, h)
    res.sheet = next((s for s in SHEETS if s[1] >= w and s[2] >= h), SHEETS[-1])
    if res.sheet[1] < w or res.sheet[2] < h:
        res.warnings.append(f"drawing ({w}x{h} thou) is larger than an A0 sheet")


def _span(lst):
    pts = [pl.abs_pt(p["tip"]) for pl, p in lst]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return (max(xs) - min(xs)) + (max(ys) - min(ys))


def _route_pair(router, name, ta, oa, tb, ob, allowed):
    """Best valid orthogonal route between two points: fewest crossings, then bends, then length."""
    best = None
    for la in (100, 200, 300, 400):
        for lb in (100, 200, 300, 400):
            sa = (ta[0] + oa[0] * la, ta[1] + oa[1] * la)
            sb = (tb[0] + ob[0] * lb, tb[1] + ob[1] * lb) if ob else tb
            for path in _l_routes(ta, sa, sb, tb):
                if not router.path_ok(path, name, allowed):
                    continue
                crossings = sum(1 for q in router._kinds(path)
                                if any(n != name for n in router.occ.get(q, {})))
                length = sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a, b in zip(path, path[1:]))
                score = (crossings, len(path), length)
                if best is None or score < best[0]:
                    best = (score, path)
            if ob is None:
                break
    return best[1] if best else None


def _route_tree(router, name, lst):
    """Route a multi-pin net as a tree. Returns (wires, junctions) or (None, None)."""
    tips = [(pl.abs_pt(p["tip"]), outward(pl, p)) for pl, p in lst]
    all_tips = [t for t, _ in tips]
    # closest pair first
    best = None
    for i in range(len(tips)):
        for j in range(i + 1, len(tips)):
            d = abs(tips[i][0][0] - tips[j][0][0]) + abs(tips[i][0][1] - tips[j][0][1])
            if best is None or d < best[0]:
                best = (d, i, j)
    _, i, j = best
    path = _route_pair(router, name, tips[i][0], tips[i][1], tips[j][0], tips[j][1], all_tips)
    if path is None:
        return None, None
    router.commit(path, name)
    wires = [_simplify(path)]
    junctions = []
    done = {i, j}
    while len(done) < len(tips):
        pts = router.net_points(name)
        rest = sorted((k for k in range(len(tips)) if k not in done),
                      key=lambda k: min(abs(tips[k][0][0] - q[0]) + abs(tips[k][0][1] - q[1]) for q in pts))
        k = rest[0]
        tk, ok = tips[k]
        targets = sorted(pts, key=lambda q: abs(tk[0] - q[0]) + abs(tk[1] - q[1]))[:40]
        found = None
        for tq in targets:
            p2 = _route_pair(router, name, tk, ok, tq, None, all_tips + [tq])
            if p2 is not None:
                found = (p2, tq)
                break
        if found is None:
            return None, None
        p2, tq = found
        router.commit(p2, name)
        wires.append(_simplify(p2))
        if tq not in all_tips:
            junctions.append(tq)
        done.add(k)
    return wires, junctions


def _l_routes(ta, sa, sb, tb):
    c1 = (sa[0], sb[1])
    c2 = (sb[0], sa[1])
    out = []
    for c in (c1, c2):
        out.append([ta, sa, c, sb, tb])
    # straight line if aligned
    if ta[0] == tb[0] or ta[1] == tb[1]:
        out.insert(0, [ta, tb])
    # Z-routes through the midpoint
    mx = snap((sa[0] + sb[0]) / 2)
    my = snap((sa[1] + sb[1]) / 2)
    out.append([ta, sa, (mx, sa[1]), (mx, sb[1]), sb, tb])
    out.append([ta, sa, (sa[0], my), (sb[0], my), sb, tb])
    return [_simplify(p) for p in out]


def _simplify(pts):
    out = []
    for p in pts:
        if out and out[-1] == p:
            continue
        out.append(p)
    i = 1
    while i < len(out) - 1:
        a, b, c = out[i - 1], out[i], out[i + 1]
        if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
            out.pop(i)
        else:
            i += 1
    return out

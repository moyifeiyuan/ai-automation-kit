"""Index Proteus device libraries (*.LIB, "DEVICE LIBRARY" format).

Format notes (reverse engineered from Proteus 9.1 libraries):
  header  : "DEVICE LIBRARY\\x1a\\x00", u32 @0x14 = number of directory slots
  dir     : slots of 276 bytes starting at 0x530; name (ASCIIZ) at +24, record offset (u32) at +152
  record  : packed symbol primitives, then u32 len + property text "{*DEVICE}..."
  pin rec : 16 bytes [u8 etype][u8 flags][u16][i32 x][i32 y][i16 angle*10][u16 mirror]
            followed by "$PIN<STYLE>\\0<name>\\0<number>\\0"
            x/y are the body end of the pin, units = 2540 per thou.
"""
from __future__ import annotations

import json
import math
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path

UNIT = 2540.0
ETYPES = {0: "PS", 1: "IP", 2: "OP", 3: "IO", 4: "TS", 5: "PU", 6: "PD", 7: "PP", 8: "NC"}
STYLE_LEN = {"SHORT": 100, "LONG": 300}
PIN_RE = re.compile(rb"\$PIN([A-Z0-9_]*)\x00([^\x00]{0,64})\x00([^\x00]{0,16})\x00")


@dataclass
class LibPin:
    name: str
    number: str
    x: float          # body end (thou)
    y: float
    angle: float      # direction from tip towards body, degrees CCW (y up)
    mirror: int
    style: str
    etype: str
    flags: int

    @property
    def length(self) -> int:
        return STYLE_LEN.get(self.style, 200)

    def inward(self) -> tuple[float, float]:
        vx, vy = 1.0, 0.0
        if self.mirror & 1:
            vx = -vx
        if self.mirror & 2:
            vy = -vy
        a = math.radians(self.angle)
        return (vx * math.cos(a) - vy * math.sin(a), vx * math.sin(a) + vy * math.cos(a))

    def tip(self) -> tuple[int, int]:
        ix, iy = self.inward()
        return (round(self.x - ix * self.length), round(self.y - iy * self.length))


@dataclass
class LibDevice:
    name: str
    lib: str
    offset: int
    stamp: int = 0        # directory time stamp; Proteus resolves duplicate names to the newest
    prefix: str = ""
    category: str = ""
    subcategory: str = ""
    description: str = ""
    device_props: dict = field(default_factory=dict)     # {*DEVICE} section
    component_props: dict = field(default_factory=dict)  # {*COMPONENT} defaults
    pins: list = field(default_factory=list)             # list[LibPin as dict]
    packages: list = field(default_factory=list)
    elements: int = 1
    graphics: list = field(default_factory=list)          # polylines (thou)


def _sections(text: str) -> dict[str, list[str]]:
    secs: dict[str, list[str]] = {}
    cur = "_"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.fullmatch(r"\{\*([A-Z]+)\}", line)
        if m:
            cur = m.group(1)
            continue
        if line.startswith("*"):            # *PINOUT ... blocks
            cur = line
            continue
        secs.setdefault(cur, []).append(line)
    return secs


def _kv(line: str) -> tuple[str, str] | None:
    s = line.strip()
    if s.startswith("{") and s.endswith("}"):
        s = s[1:-1]
    if "=" not in s:
        return None
    k, v = s.split("=", 1)
    return k.strip(), v.strip()


def _bezier(p0, p1, p2, p3, n=8):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def parse_graphics(rec: bytes) -> list[list[tuple[float, float]]]:
    """First graphics state of a symbol as a list of polylines (thou)."""
    polys: list[list[tuple[float, float]]] = []
    if len(rec) < 28:
        return polys
    nprim = struct.unpack_from("<I", rec, 20)[0]
    pos = 28
    for _ in range(min(nprim, 400)):
        if pos + 36 > len(rec):
            break
        ln = struct.unpack_from("<I", rec, pos)[0]
        if ln < 36 or pos + ln > len(rec):
            break
        r = rec[pos:pos + ln]
        pos += ln
        t = r[8]
        j = r.find(b"\x00", 34)
        if j < 0:
            continue
        g = r[j + 1:]
        try:
            if t == 0 and len(g) >= 16:           # line
                x1, y1, x2, y2 = (v / UNIT for v in struct.unpack_from("<4i", g))
                polys.append([(x1, y1), (x2, y2)])
            elif t == 1 and len(g) >= 20:         # box x, y, r, w, h
                x, y, _r, w, h = (v / UNIT for v in struct.unpack_from("<5i", g))
                polys.append([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)])
            elif t == 2 and len(g) >= 12:         # circle cx, cy, r
                cx, cy, rr = (v / UNIT for v in struct.unpack_from("<3i", g))
                if rr > 0:
                    polys.append([(cx + rr * math.cos(a * math.pi / 8), cy + rr * math.sin(a * math.pi / 8))
                                  for a in range(17)])
            elif t == 3 and len(g) >= 32:         # cubic bezier
                v = [x / UNIT for x in struct.unpack_from("<8i", g)]
                polys.append(_bezier((v[0], v[1]), (v[2], v[3]), (v[4], v[5]), (v[6], v[7])))
            elif t == 7 and len(g) >= 22:         # path: n, bbox, u16, points
                n = struct.unpack_from("<I", g)[0]
                if 1 < n < 2000 and len(g) >= 22 + 8 * n:
                    pts = [(struct.unpack_from("<i", g, 22 + 8 * k)[0] / UNIT,
                            struct.unpack_from("<i", g, 26 + 8 * k)[0] / UNIT) for k in range(n)]
                    closed = struct.unpack_from("<H", g, 20)[0] & 1
                    if closed and pts[0] != pts[-1]:
                        pts.append(pts[0])
                    polys.append(pts)
        except struct.error:
            continue
    return [[(round(x, 1), round(y, 1)) for x, y in p] for p in polys]


def parse_record(name: str, lib: str, off: int, rec: bytes) -> LibDevice | None:
    i = rec.find(b"{*DEVICE}")
    if i < 0:
        return None
    tlen = struct.unpack_from("<I", rec, i - 4)[0] if i >= 4 else 0
    if not (0 < tlen < 200000):
        tlen = len(rec) - i
    raw = rec[i:i + tlen]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1", "replace")
    secs = _sections(text)
    dev = LibDevice(name=name, lib=lib, offset=off)
    dev.graphics = parse_graphics(rec[:i])
    for line in secs.get("DEVICE", []):
        kv = _kv(line)
        if kv:
            dev.device_props[kv[0]] = kv[1]
    dev.prefix = dev.device_props.get("PREFIX", "U")
    for line in secs.get("INDEX", []):
        kv = _kv(line)
        if kv:
            if kv[0] == "CAT":
                dev.category = kv[1]
            elif kv[0] == "SUBCAT":
                dev.subcategory = kv[1]
            elif kv[0] == "DESC":
                dev.description = kv[1]
    for line in secs.get("COMPONENT", []):
        kv = _kv(line)
        if kv:
            dev.component_props[kv[0]] = kv[1]
    for k, lines in secs.items():
        if k.startswith("*PINOUT"):
            pk = k.split(None, 1)[1] if " " in k else ""
            el = 1
            for line in lines:
                kv = _kv(line)
                if kv and kv[0] == "ELEMENTS":
                    try:
                        el = int(kv[1])
                    except ValueError:
                        pass
            dev.packages.append(pk)
            dev.elements = max(dev.elements, el)
    for m in PIN_RE.finditer(rec, 0, i):
        if m.start() < 16:
            continue
        et, fl, _c, x, y, ang, mir = struct.unpack_from("<BBHiihH", rec, m.start() - 16)
        pname = m.group(2).decode("latin-1")
        if not pname:
            continue
        pin = LibPin(name=pname, number=m.group(3).decode("latin-1"),
                     x=round(x / UNIT, 1), y=round(y / UNIT, 1), angle=ang / 10.0,
                     mirror=mir, style=m.group(1).decode(), etype=ETYPES.get(et, "PS"), flags=fl)
        dev.pins.append(asdict(pin))
    return dev


def scan_lib(path: Path) -> list[LibDevice]:
    d = path.read_bytes()
    if not d.startswith(b"DEVICE LIBRARY"):
        return []
    slots = struct.unpack_from("<I", d, 0x14)[0]
    ents = []
    for k in range(slots):
        e = d[0x530 + 276 * k:0x530 + 276 * (k + 1)]
        if len(e) < 276:
            break
        nm = e[24:88].split(b"\0")[0]
        if nm:
            ents.append((nm.decode("latin-1"), struct.unpack_from("<I", e, 152)[0],
                         struct.unpack_from("<I", e, 156)[0]))
    offs = sorted({o for _, o, _ in ents}) + [len(d)]
    out = []
    for nm, o, stamp in ents:
        if not (0 < o < len(d)):
            continue
        end = next(x for x in offs if x > o)
        dev = parse_record(nm, path.name, o, d[o:end])
        if dev and dev.pins:
            dev.stamp = stamp
            out.append(dev)
    return out


def build_index(lib_dirs: list[str | Path], out: str | Path) -> dict:
    index: dict[str, dict] = {}
    for ld in lib_dirs:
        ld = Path(ld)
        if not ld.exists():
            continue
        for p in sorted({q.resolve() for q in ld.iterdir() if q.suffix.lower() == ".lib"}):
            try:
                devs = scan_lib(p)
            except Exception:
                continue
            for dv in devs:
                # A name can exist in several libraries with different symbols/models. Proteus picks
                # the entry with the newest time stamp (verified on 9 duplicate names), so do we.
                cur = index.get(dv.name)
                if cur is None or dv.stamp > cur["stamp"]:
                    index[dv.name] = asdict(dv)
    Path(out).write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    return index


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    import config
    idx = build_index(config.LIBRARY_DIRS, Path(__file__).with_name("device_index.json"))
    print(len(idx), "devices")
    for k in ("RES", "NE555", "74LS00", "LED-RED", "2N2222", "AT89C51", "BATTERY", "CAP", "POT-HG"):
        v = idx.get(k)
        if v:
            print(k, v["lib"], v["component_props"], [(p["name"], p["number"], p["etype"]) for p in v["pins"]][:12])

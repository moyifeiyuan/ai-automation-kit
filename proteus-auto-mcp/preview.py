"""Offline PNG preview of a built design (bodies, pins, wires, terminals) for quick layout checks."""
from __future__ import annotations

from PIL import Image, ImageDraw

from builder import BuildResult, rot_pt


def render(res: BuildResult, out: str, scale: float = 0.12, pad: int = 600):
    d = res.design
    syms = res.symbols
    pts = []
    for e in d.elements:
        sym = syms[e.part]
        for path in sym.paths:
            for x, y in path:
                rx, ry = rot_pt(x, y, e.rot)
                pts.append((e.x + rx, e.y + ry))
        for p in sym.pins:
            rx, ry = rot_pt(p.x, p.y, e.rot)
            pts.append((e.x + rx, e.y + ry))
    for n in d.nets:
        for w in n.wires:
            pts += w
        for t in n.terminals:
            pts.append((t.x, t.y))
    if not pts:
        return
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, x1, y0, y1 = min(xs) - pad, max(xs) + pad, min(ys) - pad, max(ys) + pad
    W, H = int((x1 - x0) * scale), int((y1 - y0) * scale)
    img = Image.new("RGB", (max(W, 50), max(H, 50)), (250, 250, 240))
    dr = ImageDraw.Draw(img)

    def T(x, y):
        return ((x - x0) * scale, (y1 - y) * scale)

    for e in d.elements:
        sym = syms[e.part]
        for path in sym.paths:
            P = [T(e.x + rot_pt(x, y, e.rot)[0], e.y + rot_pt(x, y, e.rot)[1]) for x, y in path]
            dr.line(P, fill=(150, 0, 0), width=2)
        for p in sym.pins:
            tx, ty = rot_pt(p.x, p.y, e.rot)
            dx, dy = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[p.rot]
            bx, by = rot_pt(p.x + dx * p.length, p.y + dy * p.length, e.rot)
            dr.line([T(e.x + tx, e.y + ty), T(e.x + bx, e.y + by)], fill=(120, 0, 0), width=1)
        xs_ = [rot_pt(x, y, e.rot) for path in sym.paths for x, y in path]
        cx = sum(a for a, _ in xs_) / max(1, len(xs_))
        top = max(b for _, b in xs_) if xs_ else 0
        dr.text(T(e.x + cx, e.y + top + 120), f"{e.ref} {e.attributes[0][1] if e.attributes else e.part}", fill=(0, 0, 120))
    for n in d.nets:
        for w in n.wires:
            dr.line([T(*p) for p in w], fill=(0, 110, 0), width=2)
        for t in n.terminals:
            X, Y = T(t.x, t.y)
            col = (0, 0, 200) if t.kind == "DEFAULT" else (160, 80, 0)
            dr.ellipse([X - 3, Y - 3, X + 3, Y + 3], outline=col)
            dr.text((X + 4, Y - 6), n.name, fill=col)
    img.save(out)

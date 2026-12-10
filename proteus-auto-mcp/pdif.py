"""PDIF PROJECT 1.0 writer for the Proteus ECAD importer (IMPORTER.dll).

Grammar recovered from IMPORTER.dll (Proteus 9.1):

(PDIF (vendor ..) (version 1 0) (units THOU)
  (library
    (part "NAME" (description ..) (family ..) (prefix ..) (package "PKG")
       (attribute "PROP" "VALUE") ...
       (gate (symbol "SYM") (pin "NAME" NUMBER TYPE) ...))
    (symbol "SYM" (units THOU) (origin (pt 0 0))
       (graphic (stroke 10) (path (pt ..) ..)) ...
       (terminal (body (symbol "PIN") (pt x y) (rot r) (mir 0) (visible true))
                 (name ..) (number ..)))
    (symbol "PIN" ...)
    (package "PKG" (units MM) ... (leg n (pt ..) (padstack k)) (padstack k ...)))
  (design "TITLE" (units THOU)
    (module "ROOT"
      (circuit
        (sheet "S1" (title ".."))
        (element (instance "R1") (part "NAME") (transform (rot 0) (mir 0) (pt x y))
                 (attribute "VALUE" "10k"))
        (net "NAME" (connector (type PP) (transform (rot 0) (pt x y)))
                    (wire (route (pt ..) (pt ..)))
                    (junction (pt x y)))))))

Coordinates are in THOU, origin at sheet centre, +y is up.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field


def qn(s) -> str:
    s = str(s)
    return s if re.fullmatch(r"\d+", s) else q(s)


def q(s: str) -> str:
    return '"' + str(s).replace('\\', '\\\\').replace('"', '\\"') + '"'


# ---------------------------------------------------------------- symbols
@dataclass
class SymPin:
    name: str
    number: str
    x: int          # connection point (THOU, symbol coords)
    y: int
    rot: int        # 0: pin line extends to +x (pin on the LEFT side), 90 up, 180 left, 270 down
    length: int = 100
    etype: str = "PS"
    show_name: bool = False
    show_number: bool = False


@dataclass
class Symbol:
    name: str
    pins: list[SymPin]
    paths: list[list[tuple[int, int]]] = field(default_factory=list)
    circles: list[tuple[int, int, int]] = field(default_factory=list)  # cx, cy, r

    def emit(self, pin_symbols: set[int]) -> str:
        out = [f"  (symbol {q(self.name)}", "   (units THOU)", "   (origin (pt 0 0))"]
        for p in self.paths:
            pts = " ".join(f"(pt {x} {y})" for x, y in p)
            out.append(f"   (graphic (stroke 10) (path {pts}))")
        for cx, cy, r in self.circles:
            out.append(f"   (graphic (stroke 10) (circle (pt {cx} {cy}) {r}))")
        for p in self.pins:
            pin_symbols.add(p.length)
            # name/number positions are relative to the pin origin, in the pin's own frame
            # (the pin points along +x from its connection point towards the body)
            npos, njust, nrot = (p.length + 20, 0), "MIDDLE LEFT", 0
            mpos, mjust = (20, 15), "BOTTOM LEFT"
            out.append(
                "   (terminal\n"
                f'    (body (symbol "PIN{p.length}") (pt {p.x} {p.y}) (rot {p.rot % 360}) (mir 0) (visible true))\n'
                f"    (name (pt {npos[0]} {npos[1]}) (rot {nrot}) (just {njust}) (visible {'true' if p.show_name else 'false'}))\n"
                f"    (number (pt {mpos[0]} {mpos[1]}) (rot 0) (just {mjust}) (visible {'true' if p.show_number else 'false'})))"
            )
        out.append("  )")
        return "\n".join(out)


def pin_symbol(length: int) -> str:
    return (f'  (symbol "PIN{length}"\n   (units THOU)\n   (origin (pt 0 0))\n'
            f"   (graphic (stroke 10) (path (pt 0 0) (pt {length} 0))))")


# ---------------------------------------------------------------- parts
@dataclass
class Part:
    name: str
    symbol: Symbol
    prefix: str = "U"
    description: str = ""
    family: str = ""
    package: str = ""
    attributes: list[tuple[str, str]] = field(default_factory=list)

    def emit(self) -> str:
        out = [f"  (part {q(self.name)}"]
        out.append(f"   (description {q(self.description or self.name)})")
        if self.family:
            out.append(f"   (family {q(self.family)})")
        out.append(f"   (prefix {q(self.prefix)})")
        out.append(f"   (package {q(self.package or 'NOPKG_' + str(len(self.symbol.pins)))})")
        for k, v in self.attributes:
            out.append(f"   (attribute {q(k)} {q(v)})")
        out.append(f"   (gate (symbol {q(self.symbol.name)})")
        for p in self.symbol.pins:
            out.append(f"    (pin {q(p.name)} {qn(p.number)} {p.etype})")
        out.append("   )\n  )")
        return "\n".join(out)


def emit_dummy_package(name: str, numbers: list[str]) -> str:
    """A minimal through-hole footprint so the importer has a package to classify.
    Legs are named by pin number."""
    legs = []
    for i, num in enumerate(numbers):
        legs.append(f"   (leg {qn(num)} (pt {i * 2.54:.2f} 0) (padstack 1))")
    w = max(1, len(numbers)) * 2.54
    return (f"  (package {q(name)}\n   (units MM)\n"
            f"   (layer TASM (graphic (stroke 0.2) (path (closed true) (pt -1.5 1.5) (pt {w:.2f} 1.5) (pt {w:.2f} -1.5) (pt -1.5 -1.5) (pt -1.5 1.5))))\n"
            + "\n".join(legs) + "\n"
            "   (padstack 1 (hole 0.8) (plated true) (pad (layer TCOP) (round 1.5)) (pad (layer INNER) (round 1.5)) (pad (layer BCOP) (round 1.5)))\n"
            "  )")


# ---------------------------------------------------------------- design
@dataclass
class Element:
    ref: str
    part: str
    x: int
    y: int
    rot: int = 0
    mirror: bool = False
    attributes: list[tuple[str, str]] = field(default_factory=list)

    def emit(self) -> str:
        attrs = "".join(f" (attribute {q(k)} {q(v)})" for k, v in self.attributes)
        mir = " (mir 1)" if self.mirror else ""
        return (f"    (element (instance {q(self.ref)}) (part {q(self.part)}) "
                f"(transform (rot {self.rot % 360}){mir} (pt {self.x} {self.y})){attrs})")


@dataclass
class Terminal:
    x: int
    y: int
    rot: int = 0
    kind: str = "DEFAULT"   # DEFAULT | POWER | GROUND | INPUT | OUTPUT | BIDIR
    label: tuple | None = None  # (text, x, y, rot, just) explicit net-label placement


@dataclass
class Net:
    name: str
    wires: list[list[tuple[int, int]]] = field(default_factory=list)
    junctions: list[tuple[int, int]] = field(default_factory=list)
    terminals: list[Terminal] = field(default_factory=list)

    def emit(self) -> str:
        out = [f"    (net {q(self.name)}"]
        for t in self.terminals:
            if t.kind == "DEFAULT":
                sym = ""
            else:
                sym = f" (symbol {q(t.kind)})"
            lab = ""
            if t.label:
                txt, lx, ly, lrot, just = t.label
                lab = f" (label {q(txt)} (pt {lx} {ly}) (rot {lrot}) (just {just}) (visible true))"
            out.append(f"     (connector{sym} (transform (rot {t.rot % 360}) (pt {t.x} {t.y})){lab})")
        for w in self.wires:
            pts = " ".join(f"(pt {x} {y})" for x, y in w)
            out.append(f"     (wire (route {pts}))")
        for x, y in self.junctions:
            out.append(f"     (junction (pt {x} {y}))")
        out.append("    )")
        return "\n".join(out)


@dataclass
class Design:
    title: str
    parts: list[Part] = field(default_factory=list)
    elements: list[Element] = field(default_factory=list)
    nets: list[Net] = field(default_factory=list)

    def emit(self) -> str:
        pin_lengths: set[int] = set()
        syms = []
        seen = set()
        for p in self.parts:
            if p.symbol.name not in seen:
                seen.add(p.symbol.name)
                syms.append(p.symbol.emit(pin_lengths))
        pkgs = []
        seen_pk = set()
        for p in self.parts:
            pk = p.package or "NOPKG_" + str(len(p.symbol.pins))
            if pk not in seen_pk:
                seen_pk.add(pk)
                pkgs.append(emit_dummy_package(pk, [pp.number for pp in p.symbol.pins]))
        lines = [
            "(PDIF",
            ' (vendor "proteus-auto-mcp")',
            " (version 1 0)",
            " (units THOU)",
            " (library",
            *[p.emit() for p in self.parts],
            *syms,
            *[pin_symbol(n) for n in sorted(pin_lengths)],
            *pkgs,
            " )",
            f" (design {q(self.title)}",
            "  (units THOU)",
            '  (module "ROOT"',
            "   (circuit",
            f'    (sheet "SHEET1" (title {q(self.title)}))',
            *[e.emit() for e in self.elements],
            *[n.emit() for n in self.nets],
            "   )",
            "  )",
            " )",
            ")",
        ]
        return "\n".join(lines) + "\n"

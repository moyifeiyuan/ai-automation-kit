"""End-to-end: circuit spec -> .pdsprj opened in Proteus, verified against the native netlist."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import builder
from proteus import Proteus, ProteusError

_P: Proteus | None = None


def proteus() -> Proteus:
    global _P
    if _P is None:
        _P = Proteus()
    return _P


def first_sheet_id(p: Proteus) -> str:
    info = p.native.json_call("schematic_get_design_info", {"id": "1"})
    sheets = info.get("sheets", []) if isinstance(info, dict) else []
    roots = [s for s in sheets if str(s.get("depth")) == "0"] or sheets
    return str(roots[0]["uid"]) if roots else "1"


def native_netlist(p: Proteus) -> dict:
    sid = first_sheet_id(p)
    return p.native.json_call("schematic_get_netlist", {"id": "1", "sheet": sid})


def verify(spec: dict, built: builder.BuildResult, netlist: dict) -> dict:
    """Compare the spec nets with the native netlist."""
    pin_to_net: dict[tuple[str, str], str] = {}
    nets = netlist.get("nets", {}) if isinstance(netlist, dict) else {}
    for kind in ("named", "unnamed"):
        for i, n in enumerate(nets.get(kind, []) or []):
            key = n.get("name") or f"#unnamed{i}"
            for c in n.get("connections", []) or []:
                if c.get("ref") and c.get("name") is not None:
                    pin_to_net[(c["ref"], str(c["name"]))] = key
    notconnected = set()
    for n in nets.get("notconnected", []) or []:
        for c in (n.get("connections", []) if isinstance(n, dict) else []) or []:
            notconnected.add((c.get("ref"), str(c.get("name"))))
    problems = []
    ok_nets = 0
    claimed: dict[str, str] = {}
    for n in spec.get("nets", []):
        got = set()
        for ps in n["pins"]:
            ref, pin = ps.split(".", 1)
            # resolve to the real pin name used in the design
            names = [k for k in built.pin_map if k.startswith(ref + ".")]
            real = next((k.split(".", 1)[1] for k in names if k.split(".", 1)[1] == pin), None)
            if real is None:
                comp = next((c for c in spec["components"] if c["ref"] == ref), None)
                if comp:
                    dg = builder.device_geometry(comp["part"])
                    pp = dg.pin_lookup(pin)
                    real = pp["name"] if pp else pin
                else:
                    real = pin
            nn = pin_to_net.get((ref, real))
            if nn is None:
                problems.append(f"{ref}.{real} ({n['name']}) is not connected")
            got.add(nn)
        got.discard(None)
        if len(got) > 1:
            problems.append(f"net {n['name']} is split across {sorted(got)}")
        elif len(got) == 1:
            g = got.pop()
            if g in claimed and claimed[g] != n["name"]:
                problems.append(f"nets {claimed[g]} and {n['name']} are shorted together ({g})")
            claimed[g] = n["name"]
            ok_nets += 1
    return {"ok": not problems, "nets_checked": len(spec.get("nets", [])), "nets_ok": ok_nets,
            "problems": problems}


def _ascii(s: str) -> bool:
    return all(ord(c) < 128 for c in s)


def localise_files(spec: dict, proj_dir: Path) -> dict:
    """Component properties that point at files (e.g. PROGRAM=...hex) are rewritten relative to the
    project folder. The PDIF importer mangles non-ASCII text, and relative paths keep the project
    portable. Files outside the project folder (or with non-ASCII names) are copied next to it."""
    import copy
    import shutil
    spec = copy.deepcopy(spec)
    for c in spec.get("components", []):
        props = c.get("props") or {}
        for k, v in list(props.items()):
            if not isinstance(v, str) or not v.strip():
                continue
            src = Path(v)
            if not (src.is_absolute() and src.is_file()):
                continue
            try:
                rel = src.resolve().relative_to(proj_dir.resolve()).as_posix()
            except ValueError:
                rel = None
            if rel is None or not _ascii(rel):
                name = src.name if _ascii(src.name) else f"{c['ref']}_{k}".lower() + src.suffix
                dst = proj_dir / name
                if src.resolve() != dst.resolve():
                    shutil.copyfile(src, dst)
                rel = name
            props[k] = rel
    return spec


def build_project(spec: dict, out_path: str, open_after: bool = True, discard_unsaved: bool = False) -> dict:
    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    spec = localise_files(spec, out.parent)
    warnings = []
    title = str(spec.get("title") or "")
    if not _ascii(title):
        # the importer cannot represent non-ASCII text; keep the sheet title readable
        spec["title"] = out.stem if _ascii(out.stem) else "Schematic"
        warnings.append(f"sheet title '{title}' contains non-ASCII characters; using '{spec['title']}' "
                        "(rename the sheet in Proteus if needed)")
    built = builder.build(spec)
    pdif_path = out.with_suffix(".pdif")
    pdif_path.write_text(built.design.emit(), encoding="ascii", errors="replace")
    report = {"pdif": str(pdif_path), "project": str(out), "routing": built.routed,
              "sheet": built.sheet[0], "warnings": warnings + list(built.warnings)}
    p = proteus()
    p.ensure_running()
    p.discard_unsaved = discard_unsaved
    try:
        status = p.import_pdif(str(pdif_path))
        p.discard_unsaved = True   # from here on the open project is our own import
        report["import_status"] = status
        p.save_as(str(out))
        p.ensure_mcp()                     # also needed before a re-open (see sheet size below)
        if built.sheet[0] != "A4":
            # The drawing needs a bigger sheet than the default A4. The size lives in the file
            # header, so: close, patch the two size integers, open again.
            import sheetsize
            p.close_project()
            sheetsize.set_sheet_size(out, built.sheet[1], built.sheet[2])
            for ws in out.parent.glob(out.name + ".*.workspace"):   # saved view belongs to the A4 sheet
                try:
                    ws.unlink()
                except OSError:
                    pass
            p.open_project(str(out))
        if p.ensure_mcp():
            try:
                nl = native_netlist(p)
                report["verification"] = verify(spec, built, nl)
            except Exception as e:  # noqa: BLE001
                report["verification"] = {"ok": None, "error": str(e)}
        else:
            report["verification"] = {"ok": None, "error": "native MCP server not reachable"}
        if not open_after:
            p.close_project()
    finally:
        p.discard_unsaved = False
    report["seconds"] = round(time.time() - t0, 1)
    return report


def run_and_measure(seconds: float = 2.0) -> dict:
    p = proteus()
    p.ensure_mcp()
    p.stop_sim()
    ag = p.agent()
    ag.take_alerts()
    p.run_sim()

    def failed():
        if "VSM Debugger" in p.title() or any("simulation error" in a.get("text", "") for a in ag.take_alerts()):
            time.sleep(1.0)
            return {"state": "failed", "messages": p.sim_messages()}
        return None

    t_end = time.time() + max(seconds, 0.5)
    while time.time() < t_end:
        time.sleep(0.5)
        f = failed()
        if f:
            return f
    f = failed()
    if f:
        return f
    try:
        p.pause_sim()
    except Exception:
        pass
    time.sleep(1.0)
    out = {"state": p.sim_state()}
    try:
        out["log"] = p.native.call("interactive_get_log", {"id": "1"})
    except Exception as e:  # noqa: BLE001
        out["log"] = str(e)
    if "FAILED" in out["log"] or out["state"] not in ("paused", "running"):
        return out
    try:
        op = p.native.json_call("interactive_get_operating_point", {"id": "1"})
        out["operating_point"] = {k: html_table_to_text(v) for k, v in op.items()} if isinstance(op, dict) else op
    except Exception as e:  # noqa: BLE001
        out["operating_point_error"] = str(e)
    return out


def html_table_to_text(h: str) -> dict:
    """Turn ProPilot's HTML operating-point tables into {section: {key: value}}."""
    if not isinstance(h, str):
        return h
    res: dict = {}
    sec = "TERMINALS"
    for row in re.findall(r"<tr>(.*?)</tr>", h, re.S):
        th = re.findall(r"<th[^>]*>(.*?)</th>", row)
        td = re.findall(r"<td[^>]*>(.*?)</td>", row)
        if th and not td:
            sec = th[0] if len(th) == 1 else "TERMINALS"
            continue
        if len(td) >= 2:
            res.setdefault(sec, {})[td[0]] = td[1]
    return res


def sim_time(p: Proteus | None = None) -> float | None:
    """Current simulation time in seconds (None when stopped)."""
    p = p or proteus()
    try:
        st = p.native.json_call("get_current_status").get("status", {}).get("schematic", {})
        return float(st["simulation_time"]) if "simulation_time" in st else None
    except Exception:
        return None


def run_until(sim_seconds: float, timeout: float = 300.0) -> dict:
    """Run the simulation until the SIMULATION clock reaches `sim_seconds`, then leave it paused.

    Proteus only reports the simulation time while paused, so the run is done in slices:
    run a while, pause, read the clock, resume. Slice length adapts to the measured speed
    (MCU + analogue circuits often run much slower than real time)."""
    p = proteus()
    p.ensure_mcp()
    ag = p.agent()
    ag.take_alerts()

    def failed():
        if "VSM Debugger" in p.title() or any("simulation error" in a.get("text", "") for a in ag.take_alerts()):
            time.sleep(1.0)
            return {"state": "failed", "messages": p.sim_messages()}
        return None

    t_end = time.time() + timeout
    t = sim_time(p) if p.sim_state() == "paused" else None
    if t is not None and t >= sim_seconds:
        return {"state": "paused", "simulation_time": t, "reached": True}
    slice_s, speed = 0.6, None
    while time.time() < t_end:
        if p.sim_state() != "running":
            p.run_sim()
        w0 = time.time()
        time.sleep(slice_s)
        f = failed()
        if f:
            return f
        p.pause_sim()
        wall = time.time() - w0
        time.sleep(0.3)
        t2 = sim_time(p)
        if t2 is None:
            f = failed()
            return f or {"state": p.sim_state(), "simulation_time": None, "reached": False}
        if t is not None and wall > 0:
            speed = max((t2 - t) / wall, 1e-6)          # simulated seconds per wall second
        t = t2
        if t >= sim_seconds:
            break
        remaining = sim_seconds - t
        # aim slightly short of the target; the run/pause round trip itself adds ~1 s of simulation
        slice_s = 0.3 if speed is None else min(15.0, max(0.1, (remaining - 1.0) / speed * 0.8))
    return {"state": p.sim_state(), "simulation_time": t, "reached": bool(t is not None and t >= sim_seconds)}


def snapshot(refs: list[str] | None = None) -> dict:
    """Terminal voltages / logic states of components while paused."""
    p = proteus()
    op = p.native.json_call("interactive_get_operating_point", {"id": "1"})
    out = {}
    for k, v in (op.items() if isinstance(op, dict) else []):
        if refs is None or k in refs:
            out[k] = html_table_to_text(v)
    return out

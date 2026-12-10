#!/usr/bin/env python
"""proteus-auto-mcp: MCP (stdio) server that draws and simulates Proteus 9 schematics.

Own tools build complete schematics from a JSON netlist spec (via Proteus's PDIF importer),
run the interactive simulator and read results. All native Proteus MCP tools (ProPilot server,
http://127.0.0.1:8001/mcp) are proxied unchanged when Proteus is running.
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

PROTOCOL = "2025-06-18"
SPEC_DOC = """Circuit spec (JSON object):
{
  "title": "LED blinker",
  "components": [
    {"ref": "U1", "part": "NE555"},
    {"ref": "R1", "part": "RES", "value": "10k"},
    {"ref": "C1", "part": "CAP", "value": "10uF"},
    {"ref": "D1", "part": "LED-RED"},
    {"ref": "U2", "part": "AT89C51", "props": {"PROGRAM": "C:/fw/blink.hex", "CLOCK": "12MHz"}}
  ],
  "nets": [
    {"name": "+5V", "pins": ["U1.VCC", "U1.R", "R1.1"]},
    {"name": "GND", "pins": ["U1.GND", "C1.2", "D1.K"]},
    {"name": "TRIG", "pins": ["U1.TR", "U1.TH", "C1.1"]}
  ]
}
- "part" is a Proteus library device name (use search_parts / part_info to find names and pin names).
- Pins are "REF.PIN" where PIN is the pin name (e.g. U1.VCC, Q1.B, D1.A) or pin number.
- Net "GND" gets ground symbols; "+5V", "-12V", "VCC", "VDD" become power rails (Proteus supplies the
  voltage automatically for named rails like +5V/+12V, VCC=5V), so no battery is needed for simulation.
- Optional per component: "x", "y" (thou, +y up; the drawing is centred on the sheet afterwards),
  "rot" (0/90/180/270 CCW), "props" (component properties merged over the library defaults,
  e.g. PROGRAM for MCU firmware, SETPOINT for a DS18B20). File paths in props are made relative
  to the project folder (files elsewhere are copied next to the project).
- Components are the real library devices (library symbol, animation and simulation model).
- Parts with >= 20 pins (MCUs) are treated as hubs: their pins get net labels, the peripheral
  circuits are wired locally. The sheet size (A4..A0) is chosen automatically.
- Use ASCII for the title, references and net names (the importer cannot represent other text).
"""

TOOLS = [
    {"name": "proteus_start",
     "description": "Start Proteus 9 if needed and enable its native MCP server (ProPilot). Call first.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "proteus_status",
     "description": "Report whether Proteus is running, the open project, native MCP availability and simulator state.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "search_parts",
     "description": "Search the installed Proteus device libraries (37k+ parts) by keyword(s) in name/description/category. "
                    "Results flag whether the part has a simulation model.",
     "inputSchema": {"type": "object", "properties": {
         "keyword": {"type": "string", "description": "e.g. 'NE555', 'LED RED', 'op amp', 'AT89C', 'NPN'"},
         "limit": {"type": "integer", "default": 25}}, "required": ["keyword"]}},
    {"name": "part_info",
     "description": "Pins (name, number, electrical type) and default simulation properties of a library part.",
     "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "build_schematic",
     "description": "Draw a complete Proteus schematic automatically from a component list + netlist, save it as a "
                    ".pdsprj project, open it in Proteus and verify every net against Proteus's own netlist. "
                    "Components keep the real library pin names and full simulation models.\n\n" + SPEC_DOC,
     "inputSchema": {"type": "object", "properties": {
         "spec": {"type": "object", "description": "Circuit spec, see tool description."},
         "project_path": {"type": "string", "description": "Output .pdsprj path, e.g. D:/proteus_work/blink.pdsprj"},
         "open": {"type": "boolean", "default": True},
         "discard_unsaved": {"type": "boolean", "default": False,
                             "description": "Allow discarding unsaved changes of a project the user has open in Proteus"}},
         "required": ["spec", "project_path"]}},
    {"name": "run_simulation",
     "description": "Run the interactive simulation of the open project, pause it, and return the simulator log "
                    "plus the state of every component (terminal voltages / logic levels, currents, power). "
                    "Use `sim_seconds` to run until the SIMULATION clock reaches a value (MCU/analogue circuits "
                    "often run slower than real time), or `seconds` for a wall-clock duration. The simulation is "
                    "left paused so it can be inspected or continued; if it fails to start, the netlist "
                    "compiler / simulator error messages are returned.",
     "inputSchema": {"type": "object", "properties": {
         "sim_seconds": {"type": "number", "description": "run until this simulation time (seconds)"},
         "seconds": {"type": "number", "default": 2, "description": "wall-clock run time when sim_seconds is not given"},
         "timeout": {"type": "number", "default": 300},
         "components": {"type": "array", "items": {"type": "string"},
                        "description": "Optional list of refs to include in the output"}}}},
    {"name": "read_simulation",
     "description": "While the simulation is paused: simulation time and the state of the listed components "
                    "(terminal voltages, logic levels, currents).",
     "inputSchema": {"type": "object", "properties": {
         "components": {"type": "array", "items": {"type": "string"}}}}},
    {"name": "component_image",
     "description": "Save a PNG of an animated component as currently rendered by the running/paused simulation "
                    "(7-segment display, LCD, LED, motor ...). Returns the file path.",
     "inputSchema": {"type": "object", "properties": {
         "ref": {"type": "string"}, "path": {"type": "string", "description": "output .png path"}},
         "required": ["ref", "path"]}},
    {"name": "stop_simulation", "description": "Stop the running simulation.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "open_project", "description": "Open an existing .pdsprj in the running Proteus instance.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
    {"name": "proteus_native_call",
     "description": "Call any native Proteus MCP tool by name (schematic_*, graph_*, interactive_*, firmware_* ...). "
                    "Toolkit *_instructions prerequisites are handled automatically.",
     "inputSchema": {"type": "object", "properties": {
         "tool": {"type": "string"}, "arguments": {"type": "object"}}, "required": ["tool"]}},
    {"name": "rebuild_part_index",
     "description": "Re-scan Proteus library folders (after installing new libraries).",
     "inputSchema": {"type": "object", "properties": {
         "library_dirs": {"type": "array", "items": {"type": "string"}}}}},
]
OWN = {t["name"] for t in TOOLS}


def log(*a):
    print("[proteus-auto-mcp]", *a, file=sys.stderr, flush=True)


# ------------------------------------------------------------------ tool impls
def _p():
    import pipeline
    return pipeline.proteus()


def t_proteus_start(a):
    p = _p()
    p.ensure_running()
    ok = p.ensure_mcp()
    return {"running": True, "title": p.title(), "native_mcp": ok}


def t_proteus_status(a):
    p = _p()
    pid = p.pid()
    if not pid:
        return {"running": False}
    return {"running": True, "pid": pid, "title": p.title(), "native_mcp": p.native.available(),
            "simulation": p.sim_state()}


def t_search_parts(a):
    import builder
    return builder.search_devices(a["keyword"], int(a.get("limit", 25)))


def t_part_info(a):
    import builder
    d = builder.get_device(a["name"])
    if not d:
        return {"error": f"part '{a['name']}' not found", "suggestions": builder.search_devices(a["name"], 10)}
    g = builder.device_geometry(d["name"])
    side = {(1, 0): "left", (-1, 0): "right", (0, 1): "bottom", (0, -1): "top"}
    return {"name": d["name"], "library": d["lib"], "description": d["description"],
            "category": d["category"], "subcategory": d["subcategory"], "prefix": d["prefix"],
            "default_properties": d["component_props"], "elements_in_package": d["elements"],
            "pins": [{"name": p["name"], "number": p["number"], "type": p["etype"],
                      "side": side.get(tuple(p["inward"]), "?")} for p in g.pins],
            "note": ("multi-element part: only the first element's pins are drawn" if d["elements"] > 1 else "")}


def t_build_schematic(a):
    import pipeline
    spec = a["spec"]
    if isinstance(spec, str):
        spec = json.loads(spec)
    return pipeline.build_project(spec, a["project_path"], bool(a.get("open", True)),
                                  bool(a.get("discard_unsaved", False)))


def _filter_op(op, want):
    if not isinstance(op, dict):
        return op
    if want:
        return {k: v for k, v in op.items() if k in want}
    # hide model-internal sub-components (e.g. D1_R1) unless asked for
    return {k: v for k, v in op.items() if "_" not in k and "#" not in k}


def t_run_simulation(a):
    import pipeline
    want = a.get("components")
    if a.get("sim_seconds") is not None:
        res = pipeline.run_until(float(a["sim_seconds"]), float(a.get("timeout", 300)))
        if res.get("state") == "paused":
            p = _p()
            try:
                res["log"] = p.native.call("interactive_get_log", {"id": "1"})
            except Exception as e:  # noqa: BLE001
                res["log"] = str(e)
            res["operating_point"] = pipeline.snapshot(None)
    else:
        res = pipeline.run_and_measure(float(a.get("seconds", 2)))
        res["simulation_time"] = pipeline.sim_time()
    if "operating_point" in res:
        res["operating_point"] = _filter_op(res["operating_point"], want)
    return res


def t_read_simulation(a):
    import pipeline
    p = _p()
    st = p.sim_state()
    if st != "paused":
        return {"state": st, "error": "the simulation must be paused (run_simulation leaves it paused)"}
    return {"state": st, "simulation_time": pipeline.sim_time(p),
            "operating_point": _filter_op(pipeline.snapshot(None), a.get("components"))}


def t_component_image(a):
    import base64
    p = _p()
    if p.sim_state() not in ("running", "paused"):
        return {"error": "the simulation is not running"}
    lc = p.native.json_call("interactive_list_components", {"id": "1"})
    comp = next((c for c in lc.get("components", []) if c.get("ref") == a["ref"]), None)
    if comp is None:
        return {"error": f"{a['ref']} is not an animated component",
                "animated": [c.get("ref") for c in lc.get("components", [])]}
    r = p.native.call_raw("interactive_get_image", {"id": "1", "part_id": comp["id"]})
    for c in r.get("result", {}).get("content", []):
        if c.get("type") == "image":
            out = Path(a["path"])
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(base64.b64decode(c["data"]))
            return {"path": str(out), "state": comp}
    return {"error": "no image returned"}


def t_stop_simulation(a):
    p = _p()
    p.stop_sim()
    return {"simulation": p.sim_state()}


def t_open_project(a):
    p = _p()
    p.ensure_running()
    p.open_project(a["path"])
    p.ensure_mcp()
    return {"title": p.title()}


def t_proteus_native_call(a):
    p = _p()
    if not p.native.available():
        p.ensure_running()
        p.ensure_mcp()
    return p.native.call(a["tool"], a.get("arguments") or {})


def t_rebuild_part_index(a):
    import builder
    import libscan
    dirs = a.get("library_dirs") or builder.LIBRARY_DIRS
    idx = libscan.build_index(dirs, builder.INDEX_PATH)
    builder._index = None
    return {"devices": len(idx)}


IMPL = {k[2:]: v for k, v in globals().items() if k.startswith("t_")}


# ------------------------------------------------------------------ protocol
def native_tools() -> list[dict]:
    try:
        p = _p()
        if p.native.available():
            return [t for t in p.native.tools() if t["name"] not in OWN]
    except Exception as e:  # noqa: BLE001
        log("native list failed:", e)
    return []


def reply(rid, result=None, error=None):
    msg = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        msg["error"] = error
    else:
        msg["result"] = result
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def text_result(obj, is_error=False):
    txt = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=1)
    r = {"content": [{"type": "text", "text": txt}]}
    if is_error:
        r["isError"] = True
    return r


def handle(req):
    m = req.get("method")
    rid = req.get("id")
    if m == "initialize":
        pv = (req.get("params") or {}).get("protocolVersion") or PROTOCOL
        return reply(rid, {"protocolVersion": pv, "capabilities": {"tools": {"listChanged": False}},
                           "serverInfo": {"name": "proteus-auto-mcp", "version": "1.0.0"},
                           "instructions": "Use search_parts/part_info to pick parts, build_schematic to draw a "
                                           "verified schematic, run_simulation to simulate. Native Proteus tools "
                                           "are also available."})
    if m in ("notifications/initialized", "notifications/cancelled"):
        return None
    if m == "ping":
        return reply(rid, {})
    if m == "tools/list":
        return reply(rid, {"tools": TOOLS + native_tools()})
    if m == "tools/call":
        params = req.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        try:
            if name in IMPL:
                return reply(rid, text_result(IMPL[name](args)))
            # proxied native tool
            p = _p()
            if not p.native.available():
                p.ensure_running()
                p.ensure_mcp()
            return reply(rid, text_result(p.native.call(name, args)))
        except Exception as e:  # noqa: BLE001
            log(traceback.format_exc())
            return reply(rid, text_result(f"Error: {e}", is_error=True))
    if rid is not None:
        return reply(rid, error={"code": -32601, "message": f"method not found: {m}"})
    return None


def main():
    for s in (sys.stdin, sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:
            pass
    log("started")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        try:
            handle(req)
        except Exception as e:  # noqa: BLE001
            log("fatal:", e, traceback.format_exc())


if __name__ == "__main__":
    main()

"""TIA Portal V21 Openness MCP server (stdio).

All Openness calls run on one dedicated worker thread (Openness objects are
not thread-safe). Never print to stdout: it carries the MCP protocol.
"""
import os, sys, logging, tempfile, concurrent.futures as cf, datetime
from typing import Optional

HERE = os.path.dirname(os.path.abspath(__file__))


def _find_openness_dir():
    """TIA_OPENNESS_DIR 环境变量优先；否则从注册表找 V21 的 PublicAPI\\V21\\net48 目录。"""
    d = os.environ.get("TIA_OPENNESS_DIR")
    if d:
        return d
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                           r"SOFTWARE\Siemens\Automation\Openness\21.0\PublicAPI\21.0.0.0\net48")
        return os.path.dirname(winreg.QueryValueEx(k, "Siemens.Engineering.Base")[0])
    except OSError:
        return ""


TIA_API = _find_openness_dir()
EXPORT_DIR = os.environ.get("TIA_EXPORT_DIR") or os.path.join(HERE, "exports")
os.makedirs(EXPORT_DIR, exist_ok=True)

logging.basicConfig(filename=os.path.join(HERE, "server.log"),
                    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("tia")

_pool = cf.ThreadPoolExecutor(max_workers=1, thread_name_prefix="openness")
_S = {"init": False, "tia": None, "project": None, "owned": False}


def _init():
    if _S["init"]:
        return
    if not TIA_API or not os.path.exists(os.path.join(TIA_API, "Siemens.Engineering.Base.dll")):
        raise RuntimeError("找不到博途 V21 的 Openness 库。确认装了 TIA Portal V21，"
                           "或把环境变量 TIA_OPENNESS_DIR 设成 ...\\PublicAPI\\V21\\net48 目录。")
    from pythonnet import load
    load("netfx")
    import clr, System

    def resolve(sender, args):
        p = os.path.join(TIA_API, args.Name.split(",")[0] + ".dll")
        return System.Reflection.Assembly.LoadFrom(p) if os.path.exists(p) else None
    System.AppDomain.CurrentDomain.AssemblyResolve += resolve
    for n in ("Siemens.Engineering.Base", "Siemens.Engineering.Step7"):
        clr.AddReference(os.path.join(TIA_API, n + ".dll"))
    _S["init"] = True


def run(fn, *a, **kw):
    def wrapped():
        _init()
        return fn(*a, **kw)
    try:
        return _pool.submit(wrapped).result()
    except Exception as e:  # surface .NET messages cleanly
        log.exception("tool error")
        msg = getattr(e, "Message", None) or str(e)
        raise RuntimeError(f"{type(e).__name__}: {msg}") from None


# ---------------------------------------------------------------- helpers
def _tia():
    if _S["tia"] is None:
        raise RuntimeError("Not attached to TIA Portal. Call tia_attach (or tia_start) first.")
    return _S["tia"]


def _project():
    tia = _tia()
    projs = list(tia.Projects)
    if not projs:
        raise RuntimeError("No project open in the attached TIA Portal. Use project_open.")
    _S["project"] = projs[0]
    return projs[0]


def _all_devices(project):
    out = list(project.Devices)
    stack = list(project.DeviceGroups)
    while stack:
        g = stack.pop()
        out += list(g.Devices)
        stack += list(g.Groups)
    ug = project.UngroupedDevicesGroup
    if ug is not None:
        out += [d for d in ug.Devices if all(d.Name != x.Name for x in out)]
    return out


def _walk_items(items):
    for it in items:
        yield it
        yield from _walk_items(it.DeviceItems)


def _plcs():
    from Siemens.Engineering.HW.Features import SoftwareContainer
    res = []
    for dev in _all_devices(_project()):
        for it in _walk_items(dev.DeviceItems):
            sc = it.GetService[SoftwareContainer]()
            if sc is not None and sc.Software is not None and \
                    sc.Software.GetType().FullName == "Siemens.Engineering.SW.PlcSoftware":
                res.append((dev, it, sc.Software))
    return res


def _plc(name: Optional[str]):
    plcs = _plcs()
    if not plcs:
        raise RuntimeError("No PLC software found in the project.")
    if name is None:
        if len(plcs) > 1:
            raise RuntimeError("Several PLCs; pass plc=one of " + ", ".join(p[2].Name for p in plcs))
        return plcs[0][2]
    for d, it, sw in plcs:
        if name in (sw.Name, d.Name, it.Name):
            return sw
    raise RuntimeError(f"PLC '{name}' not found. Have: " + ", ".join(p[2].Name for p in plcs))


def _walk_blocks(group, path=""):
    for b in group.Blocks:
        yield path, b
    for g in group.Groups:
        yield from _walk_blocks(g, f"{path}/{g.Name}")


def _find_block(sw, name):
    for path, b in _walk_blocks(sw.BlockGroup):
        if b.Name == name:
            return b
    raise RuntimeError(f"Block '{name}' not found.")


def _find_group(sw, group_path):
    g = sw.BlockGroup
    for part in [p for p in (group_path or "").split("/") if p]:
        nxt = next((x for x in g.Groups if x.Name == part), None)
        g = nxt if nxt is not None else g.Groups.Create(part)
    return g


def _attr(o, name, default=None):
    try:
        return o.GetAttribute(name)
    except Exception:
        return default


def _fileinfo(p):
    import System
    return System.IO.FileInfo(p)


def _compile_messages(msg, depth=0, out=None, maxn=300):
    out = [] if out is None else out
    for m in msg.Messages:
        if len(out) >= maxn:
            break
        st = str(m.State)
        if st != "Success" or depth < 2:
            out.append(f"{'  '*depth}[{st}] {m.Path}: {m.Description}".rstrip())
        _compile_messages(m, depth + 1, out, maxn)
    return out


# ---------------------------------------------------------------- impls
def _status():
    from Siemens.Engineering import TiaPortal
    lines = []
    for p in TiaPortal.GetProcesses():
        lines.append(f"pid={p.Id} mode={p.Mode} project={p.ProjectPath.FullName if p.ProjectPath else '-'}")
    att = "not attached"
    if _S["tia"] is not None:
        projs = list(_S["tia"].Projects)
        att = "attached; project=" + (projs[0].Path.FullName if projs else "(none)")
    return "TIA processes:\n  " + ("\n  ".join(lines) or "(none running)") + f"\nThis server: {att}"


def _attach(pid):
    from Siemens.Engineering import TiaPortal
    procs = list(TiaPortal.GetProcesses())
    if not procs:
        raise RuntimeError("No TIA Portal V21 running. Start it (or call tia_start).")
    p = next((x for x in procs if x.Id == pid), None) if pid else procs[0]
    if p is None:
        raise RuntimeError(f"pid {pid} not found")
    _S["tia"] = p.Attach()  # first time: TIA shows an Openness access dialog -> 'Yes to all'
    _S["owned"] = False
    return f"Attached to pid {p.Id}. " + _status()


def _start(with_ui):
    from Siemens.Engineering import TiaPortal, TiaPortalMode
    mode = TiaPortalMode.WithUserInterface if with_ui else TiaPortalMode.WithoutUserInterface
    _S["tia"] = TiaPortal(mode)
    _S["owned"] = True
    return "TIA Portal V21 started " + ("with UI" if with_ui else "headless") + " and attached."


def _open(path, upgrade):
    tia = _tia()
    if list(tia.Projects):
        raise RuntimeError("A project is already open in this TIA instance; close it first (project_close).")
    fi = _fileinfo(path)
    if not fi.Exists:
        raise RuntimeError(f"File not found: {path}")
    ext = fi.Extension.lower()
    if ext != ".ap21" and not upgrade:
        raise RuntimeError(f"{fi.Name} is an older-version project ({ext}). "
                           "Call again with upgrade=true (back the folder up first).")
    pr = tia.Projects.OpenWithUpgrade(fi) if ext != ".ap21" else tia.Projects.Open(fi)
    _S["project"] = pr
    return f"Opened: {pr.Path.FullName}"


def _close(save):
    pr = _project()
    if save:
        pr.Save()
    pr.Close()
    _S["project"] = None
    return "Project closed" + (" (saved)." if save else " (not saved).")


def _info():
    pr = _project()
    out = [f"Project: {pr.Name}  ({pr.Path.FullName})"]
    for dev in _all_devices(pr):
        out.append(f"Device: {dev.Name}  type={_attr(dev, 'TypeIdentifier', '')}")
        for it in _walk_items(dev.DeviceItems):
            oid = _attr(it, "OrderNumber")
            fw = _attr(it, "FirmwareVersion")
            if oid:
                out.append(f"   - {it.Name}  {oid}  {fw or ''}")
    out.append("PLCs: " + ", ".join(sw.Name for _, _, sw in _plcs()))
    return "\n".join(out)


def _blocks(plc):
    sw = _plc(plc)
    rows = []
    for path, b in _walk_blocks(sw.BlockGroup):
        typ = b.GetType().Name
        rows.append(f"{path or '/'}\t{b.Name}\t{typ}#{b.Number}\t{b.ProgrammingLanguage}\tconsistent={b.IsConsistent}")
    return f"PLC {sw.Name}: {len(rows)} blocks\n" + "\n".join(rows)


def _export(plc, block, fmt):
    sw = _plc(plc)
    b = _find_block(sw, block)
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    if fmt == "source":
        ext = {"SCL": ".scl", "STL": ".awl", "DB": ".db"}.get(str(b.ProgrammingLanguage), ".scl")
        if b.GetType().Name in ("GlobalDB", "InstanceDB", "ArrayDB"):
            ext = ".db"
        out = os.path.join(EXPORT_DIR, f"{sw.Name}_{block}_{stamp}{ext}")
        from System.Collections.Generic import List
        from Siemens.Engineering.SW.Blocks import PlcBlock
        from Siemens.Engineering.SW.ExternalSources import GenerateOptions
        lst = List[PlcBlock]()
        lst.Add(b)
        sw.ExternalSourceGroup.GenerateSource(lst, _fileinfo(out), GenerateOptions.WithDependencies)
    else:
        from Siemens.Engineering import ExportOptions
        out = os.path.join(EXPORT_DIR, f"{sw.Name}_{block}_{stamp}.xml")
        b.Export(_fileinfo(out), ExportOptions.WithDefaults)
    with open(out, encoding="utf-8-sig", errors="replace") as f:
        txt = f.read()
    if len(txt) > 60000:
        txt = txt[:60000] + "\n...[truncated; full file on disk]"
    return f"Exported to {out}\n\n{txt}"


def _import_xml(plc, file, group, overwrite):
    from Siemens.Engineering import ImportOptions
    sw = _plc(plc)
    g = _find_group(sw, group)
    opt = ImportOptions.Override if overwrite else getattr(ImportOptions, "None")
    res = g.Blocks.Import(_fileinfo(file), opt)
    return "Imported: " + ", ".join(b.Name for b in res)


def _import_source(plc, file, overwrite):
    sw = _plc(plc)
    esg = sw.ExternalSourceGroup
    name = os.path.basename(file)
    old = esg.ExternalSources.Find(name)
    if old is not None:
        if not overwrite:
            raise RuntimeError(f"External source {name} already exists; pass overwrite=true.")
        old.Delete()
    src = esg.ExternalSources.CreateFromFile(name, file)
    src.GenerateBlocksFromSource()
    return f"Generated blocks from {name}. Run compile to check."


def _compile(plc, what):
    from Siemens.Engineering.Compiler import ICompilable
    if what == "hardware":
        for d, it, sw in _plcs():
            if plc in (None, sw.Name, d.Name, it.Name):
                target = it
                break
        else:
            raise RuntimeError("PLC not found")
    else:
        target = _plc(plc)
    r = target.GetService[ICompilable]().Compile()
    head = f"Compile {what}: state={r.State} errors={r.ErrorCount} warnings={r.WarningCount}"
    return head + "\n" + "\n".join(_compile_messages(r))


def _tags(plc):
    sw = _plc(plc)
    out = []
    stack = [("", sw.TagTableGroup)]
    while stack:
        path, g = stack.pop()
        for t in g.TagTables:
            out.append(f"## {path}/{t.Name}")
            for tag in t.Tags:
                try:
                    cmt = " | ".join(i.Text for i in tag.Comment.Items if i.Text)
                except Exception:
                    cmt = ""
                out.append(f"{tag.Name}\t{tag.DataTypeName}\t{tag.LogicalAddress}\t{cmt}")
        for sg in g.Groups:
            stack.append((f"{path}/{sg.Name}", sg))
    return "\n".join(out) or "(no tags)"


def _set_tags(plc, table, tags, clear_all):
    sw = _plc(plc)
    out = []
    if clear_all:
        stack = [sw.TagTableGroup]
        while stack:
            g = stack.pop()
            for t in list(g.TagTables):
                n = 0
                for tag in list(t.Tags):
                    tag.Delete(); n += 1
                out.append(f"cleared {t.Name}: {n} tags")
            stack.extend(list(g.Groups))
    tt = sw.TagTableGroup.TagTables.Find(table)
    if tt is None:
        tt = sw.TagTableGroup.TagTables.Create(table)
    for d in tags:
        old = tt.Tags.Find(d["name"])
        if old is not None:
            old.Delete()
        tag = tt.Tags.Create(d["name"], d.get("type", "Bool"), d["address"])
        cm = d.get("comment")
        if cm:
            try:
                for it in tag.Comment.Items:
                    it.Text = cm
            except Exception as e:
                out.append(f"comment {d['name']}: {e}")
    out.append(f"{table}: {len(tags)} tags written")
    return "\n".join(out)


def _save():
    _project().Save()
    return "Saved."


# ---------------------------------------------------------------- MCP
try:                                    # mcp 2.x
    from mcp.server.mcpserver import MCPServer
except ImportError:                     # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer
mcp = MCPServer("tia-v21")


@mcp.tool()
def tia_status() -> str:
    """List running TIA Portal V21 processes and what this server is attached to."""
    return run(_status)


@mcp.tool()
def tia_attach(process_id: int = 0) -> str:
    """Attach to a running TIA Portal V21 (first one if process_id=0). First time, the user must click 'Yes to all' in TIA's Openness dialog."""
    return run(_attach, process_id or None)


@mcp.tool()
def tia_start(with_ui: bool = True) -> str:
    """Start a new TIA Portal V21 instance and attach to it (slow, ~1 min)."""
    return run(_start, with_ui)


@mcp.tool()
def project_open(path: str, upgrade: bool = False) -> str:
    """Open a project (.ap21). Older projects (.ap16 etc.) need upgrade=true; back up first."""
    return run(_open, path, upgrade)


@mcp.tool()
def project_close(save: bool = False) -> str:
    """Close the open project, optionally saving."""
    return run(_close, save)


@mcp.tool()
def project_save() -> str:
    """Save the open project."""
    return run(_save)


@mcp.tool()
def project_info() -> str:
    """Devices, modules (order numbers/firmware) and PLC names of the open project."""
    return run(_info)


@mcp.tool()
def list_blocks(plc: Optional[str] = None) -> str:
    """List program blocks (group, name, type#number, language, consistency)."""
    return run(_blocks, plc)


@mcp.tool()
def export_block(block: str, plc: Optional[str] = None, fmt: str = "xml") -> str:
    """Export a block. fmt='xml' (SimaticML, any language) or 'source' (SCL/STL/DB text). Returns file path and content."""
    return run(_export, plc, block, fmt)


@mcp.tool()
def import_block_xml(file: str, plc: Optional[str] = None, group: str = "", overwrite: bool = False) -> str:
    """Import a SimaticML XML block file into a block group (path like 'Motors/Conveyor', created if missing)."""
    return run(_import_xml, plc, file, group, overwrite)


@mcp.tool()
def import_scl_source(file: str, plc: Optional[str] = None, overwrite: bool = False) -> str:
    """Add an .scl/.db/.awl/.udt external source and generate blocks from it."""
    return run(_import_source, plc, file, overwrite)


@mcp.tool()
def compile(plc: Optional[str] = None, what: str = "software") -> str:
    """Compile PLC 'software' or 'hardware'; returns error/warning messages."""
    return run(_compile, plc, what)


@mcp.tool()
def list_tags(plc: Optional[str] = None) -> str:
    """List PLC tag tables and tags (name, type, address, comment)."""
    return run(_tags, plc)


@mcp.tool()
def set_tags(tags: list[dict], table: str = "默认变量表", plc: Optional[str] = None, clear_all: bool = False) -> str:
    """Create/replace PLC tags in a tag table (created if missing). tags=[{name,type,address,comment}]. clear_all=true first deletes every tag in every table."""
    return run(_set_tags, plc, table, tags, clear_all)


if __name__ == "__main__":
    mcp.run()

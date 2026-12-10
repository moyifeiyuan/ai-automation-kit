"""Drive a running Proteus 9 instance (UI Automation) and talk to its native MCP server."""
from __future__ import annotations

import ctypes
import json
import os
import socket
import subprocess
import threading
import time
import winreg
from pathlib import Path

import requests

import config

PDS_EXE = config.PDS_EXE
NATIVE_URL = os.environ.get("PROTEUS_NATIVE_URL", "http://127.0.0.1:8001/mcp")
REG_KEY = r"Software\Labcenter Electronics\Proteus 9 Professional\PROPILOT\MCP Configuration"
u32 = ctypes.windll.user32


class ProteusError(RuntimeError):
    pass


# ------------------------------------------------------------------ native MCP client
class Native:
    def __init__(self, url=NATIVE_URL):
        self.url = url
        self._id = 0
        self._inited = False
        self._instr = set()

    def available(self) -> bool:
        try:
            host = self.url.split("//", 1)[1].split("/", 1)[0]
            h, p = host.split(":")
            with socket.create_connection((h, int(p)), timeout=1):
                return True
        except OSError:
            return False

    def rpc(self, method, params=None, timeout=120):
        self._id += 1
        r = requests.post(self.url, json={"jsonrpc": "2.0", "id": self._id, "method": method,
                                          "params": params or {}},
                          headers={"Content-Type": "application/json",
                                   "Accept": "application/json, text/event-stream"}, timeout=timeout)
        t = r.text
        if not t.lstrip().startswith("{"):
            i = t.find("\r\n\r\n")
            if i >= 0:
                t = t[i + 4:]
            if t.lstrip().startswith(("event:", "data:")):
                t = "\n".join(ln[5:] for ln in t.splitlines() if ln.startswith("data:"))
        return json.loads(t)

    def init(self):
        if not self._inited:
            self.rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                    "clientInfo": {"name": "proteus-auto-mcp", "version": "1.0"}})
            self._inited = True

    def call_raw(self, name, args=None):
        self.init()
        return self.rpc("tools/call", {"name": name, "arguments": args or {}})

    # interactive_* tools crash Proteus (null pointer in PROPILOT.DLL) unless a simulation is active
    sim_state_cb = None

    def call(self, name, args=None) -> str:
        if name.startswith("interactive_") and not name.endswith("_instructions") and self.sim_state_cb:
            st = self.sim_state_cb()
            if st not in ("running", "paused"):
                return ("Error: the simulation is not running. Start it with run_simulation first "
                        "(interactive_* tools need an active simulation).")
        # toolkit instructions are a prerequisite for the toolkit's other tools
        for pre in ("schematic", "graph", "interactive", "firmware"):
            if name.startswith(pre + "_") and not name.endswith("_instructions"):
                key = (pre, (args or {}).get("id", "1"))
                if key not in self._instr:
                    self.call_raw(f"{pre}_instructions", {"id": key[1]})
                    self._instr.add(key)
        res = self.call_raw(name, args)
        if "error" in res:
            raise ProteusError(json.dumps(res["error"], ensure_ascii=False))
        txt = "\n".join(c.get("text", "") for c in res.get("result", {}).get("content", [])
                        if c.get("type") == "text")
        if "must request the instructions" in txt:
            pre = name.split("_", 1)[0]
            self.call_raw(f"{pre}_instructions", {"id": (args or {}).get("id", "1")})
            res = self.call_raw(name, args)
            txt = "\n".join(c.get("text", "") for c in res.get("result", {}).get("content", [])
                            if c.get("type") == "text")
        return txt

    def tools(self) -> list[dict]:
        self.init()
        return self.rpc("tools/list").get("result", {}).get("tools", [])

    def reset(self):
        self._inited = False
        self._instr.clear()

    def json_call(self, name, args=None):
        txt = self.call(name, args)
        i = txt.find("{")
        return json.loads(txt[i:]) if i >= 0 else txt


# ------------------------------------------------------------------ GUI driver
class Proteus:
    def __init__(self):
        from pywinauto import Desktop
        self.U = Desktop(backend="uia")
        self.native = Native()
        self.native.sim_state_cb = self.sim_state

    # ---- process / windows
    _pid_cache = None

    @staticmethod
    def _alive(pid: int) -> bool:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259            # STILL_ACTIVE

    def pid(self) -> int | None:
        if self._pid_cache and self._alive(self._pid_cache):
            return self._pid_cache
        self._pid_cache = None
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq PDS.exe", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True).stdout
        for line in out.splitlines():
            parts = [p.strip('"') for p in line.split('","')]
            if parts and parts[0].strip('"').upper() == "PDS.EXE":
                self._pid_cache = int(parts[1])
                return self._pid_cache
        return None

    def frame(self):
        from pywinauto import Application
        app = Application(backend="uia").connect(process=self.pid())
        return app.window(class_name="Appln::FrameWindow")

    def main_hwnd(self) -> int:
        """Top-level frame window of Proteus (plain Win32; works when minimised or busy)."""
        pid = self.pid()
        found = []

        def cb(h, _):
            p = ctypes.c_ulong()
            u32.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and u32.IsWindowVisible(h):
                b = ctypes.create_unicode_buffer(400)
                u32.GetWindowTextW(h, b, 400)
                if "Proteus Professional" in b.value:
                    found.append(h)
            return True
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb)
        u32.EnumWindows(proc, 0)
        return found[0] if found else 0

    def title(self) -> str:
        h = self.main_hwnd() if self.pid() else 0
        if not h:
            return ""
        b = ctypes.create_unicode_buffer(400)
        u32.GetWindowTextW(h, b, 400)
        return b.value

    def _windows_to_back(self):
        """Push every visible Proteus window (incl. the splash screen) behind the other windows."""
        pid = self._pid_cache

        def cb(h, _):
            p = ctypes.c_ulong()
            u32.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and u32.IsWindowVisible(h):
                u32.SetWindowPos(h, 1, 0, 0, 0, 0, 0x0013)
            return True
        proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb)
        u32.EnumWindows(proc, 0)

    def send_to_back(self):
        """Put the Proteus window behind everything else (it was started for background use)."""
        h = self.main_hwnd()
        if h and not self._fg_is_proteus():
            u32.SetWindowPos(h, 1, 0, 0, 0, 0, 0x0013)   # HWND_BOTTOM, NOSIZE|NOMOVE|NOACTIVATE

    def unminimise(self):
        """UI Automation needs a non-minimised window; restore it without activating."""
        h = self.main_hwnd()
        if h and u32.IsIconic(h):
            u32.ShowWindow(h, 4)      # SW_SHOWNOACTIVATE
            time.sleep(0.5)

    def ensure_registry(self):
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY)
        winreg.SetValueEx(k, "enabled", 0, winreg.REG_SZ, "true")
        try:
            winreg.QueryValueEx(k, "port")
        except OSError:
            winreg.SetValueEx(k, "port", 0, winreg.REG_DWORD, 8001)
        winreg.CloseKey(k)

    def ensure_running(self, timeout=90):
        if self.pid():
            return
        self.ensure_registry()
        prev = u32.GetForegroundWindow()
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 4            # SW_SHOWNOACTIVATE: show without taking focus
        proc = subprocess.Popen([PDS_EXE], close_fds=True, startupinfo=si)
        self._pid_cache = proc.pid
        end = time.time() + timeout
        ready_at = None
        while time.time() < end:
            if self.pid():
                # splash screen / main window activate themselves: hand focus straight back
                if prev and self._fg_is_proteus():
                    self.restore_focus(prev)
                self._windows_to_back()
                if ready_at is None and "Proteus Professional" in self.title():
                    ready_at = time.time()
                if ready_at and time.time() - ready_at > 3.0:
                    self.unminimise()
                    self.restore_focus(prev)
                    self.send_to_back()
                    return
            time.sleep(0.03)
        raise ProteusError("Proteus did not start")

    def button(self, title, index=0):
        self.unminimise()
        return self.frame().child_window(title=title, control_type="Button", found_index=index)

    def invoke_async(self, title, index=0):
        """Invoke a toolbar button that opens a modal dialog (Invoke would block)."""
        b = self.button(title, index)

        def run():
            try:
                b.invoke()
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def ensure_mcp(self, timeout=20):
        """Start the native MCP server: it only starts once the ProPilot panel has been shown,
        and the panel needs an open project. Shown through core command 0x10802 (no click)."""
        self.ensure_registry()
        if self.native.available():
            return True
        if not self.pid() or "Home Page" in self.title():
            return False
        with self.background():
            try:
                self.agent().command(None, 0x10802, timeout=15)
            except Exception:
                pass
            end = time.time() + timeout
            while time.time() < end:
                if self.native.available():
                    self.native.reset()
                    return True
                time.sleep(0.3)
        return False

    # ---- in-process agent (all project operations run in the background through it)
    _agent = None

    def agent(self):
        import agent as _ag
        pid = self.pid()
        if pid is None:
            raise ProteusError("Proteus is not running")
        if self._agent is None:
            bad = config.check_build()
            if bad and not os.environ.get("PROTEUS_AUTO_SKIP_BUILD_CHECK"):
                raise ProteusError(
                    f"This tool only supports {config.SUPPORTED_BUILD}; these files differ: {', '.join(bad)}. "
                    "It calls Proteus internals by address, so running it on another build would crash Proteus.")
            self._agent = _ag.Agent()
        if self._agent.pid != pid or self._agent.sess is None:
            self._agent.attach(pid)
        return self._agent

    def _fg_is_proteus(self) -> bool:
        pid = ctypes.c_ulong()
        u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(pid))
        return pid.value == self.pid()

    def give_focus(self, hwnd: int) -> bool:
        """Make `hwnd` the foreground window (AttachThreadInput method; no key presses)."""
        k32 = ctypes.windll.kernel32
        fg = u32.GetForegroundWindow()
        me = k32.GetCurrentThreadId()
        t_fg = u32.GetWindowThreadProcessId(fg, None) if fg else 0
        t_to = u32.GetWindowThreadProcessId(hwnd, None)
        for t in (t_fg, t_to):
            if t and t != me:
                u32.AttachThreadInput(me, t, True)
        try:
            u32.SetForegroundWindow(hwnd)
            u32.BringWindowToTop(hwnd)
        finally:
            for t in (t_fg, t_to):
                if t and t != me:
                    u32.AttachThreadInput(me, t, False)
        return u32.GetForegroundWindow() == hwnd

    def restore_focus(self, prev: int):
        """If Proteus grabbed the foreground, hand it back to the window that had it."""
        try:
            if prev and u32.IsWindow(prev) and self._fg_is_proteus():
                pid = ctypes.c_ulong()
                u32.GetWindowThreadProcessId(prev, ctypes.byref(pid))
                if pid.value != self.pid():
                    self.give_focus(prev)
        except Exception:
            pass

    class _Bg:
        def __init__(self, p):
            self.p = p

        def __enter__(self):
            self.prev = u32.GetForegroundWindow()
            return self

        def __exit__(self, *exc):
            self.p.restore_focus(self.prev)
            return False

    def background(self):
        return Proteus._Bg(self)

    # ---- unsaved-work protection
    discard_unsaved = False   # set True to allow discarding a user's unsaved project

    def current_project(self) -> str | None:
        t = self.title()
        if " - Proteus Professional" not in t:
            return None
        p = t.split(" - Proteus Professional", 1)[0].strip()
        return None if p.lower().startswith("untitled") else p

    def _rules(self) -> dict:
        """Answers for Proteus prompts: discard only our own generated projects."""
        cur = self.current_project()
        ours = bool(cur) and Path(cur).with_suffix(".pdif").exists()
        return {"accept the import": "Yes",
                "View the simulation log": "Yes",      # shows the error list as a tab (no window)
                "Save changes": "No" if (ours or self.discard_unsaved) else "Cancel"}

    def _wait_title(self, pred, timeout=30.0) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            if pred(self.title()):
                return True
            time.sleep(0.3)
        return False

    # ---- project operations (no dialogs, no foreground)
    def close_project(self):
        if "Untitled - Proteus Professional - Home Page" in self.title():
            return
        ag = self.agent()
        rules = self._rules()
        ag.set_rules(rules)
        with self.background():
            ag.command(None, 0x10209)
            closed = self._wait_title(lambda t: t.startswith("Untitled - Proteus Professional"), 10)
        if not closed:
            if rules["Save changes"] == "Cancel" and any("Save changes" in a.get("text", "") for a in ag.take_alerts()):
                raise ProteusError("The project open in Proteus has unsaved changes. Save or close it in "
                                   "Proteus first, or call again with discard_unsaved=true.")
            raise ProteusError("could not close the current project")
        ag.take_alerts()

    def open_project(self, path: str, timeout=60):
        self.stop_sim()
        self.close_project()
        ag = self.agent()
        ag.set_rules(self._rules())
        name = Path(path).name.lower()
        with self.background():
            ag.command(None, 0x10205, str(path), timeout=timeout)
            ok = self._wait_title(lambda t: name in t.lower(), timeout)
        if not ok:
            raise ProteusError(f"project did not open: {path} ({ag.take_alerts()})")
        time.sleep(1.0)

    def save_as(self, path: str):
        if Path(path).exists():
            Path(path).unlink()
        ag = self.agent()
        ag.set_rules(self._rules())
        ag.set_file(str(path))
        with self.background():
            ag.command(None, 0x10208)
            end = time.time() + 20
            while time.time() < end and not Path(path).exists():
                time.sleep(0.3)
        ag.set_file(None)
        if not Path(path).exists():
            raise ProteusError(f"save failed ({ag.take_alerts()})")
        time.sleep(0.5)

    def import_pdif(self, path: str, timeout=120) -> str:
        """Import a PDIF project in the background via the in-process agent."""
        self.stop_sim()
        self.close_project()                 # the importer needs an untitled design
        ag = self.agent()
        ag.set_rules(self._rules())
        with self.background():
            r = ag.import_pdif(None, str(path), timeout)
            end = time.time() + 6
            status = None
            while time.time() < end and not status:
                try:
                    labels = [c.window_text() for c in self.frame().descendants(control_type="Text")]
                except Exception:
                    labels = []
                st = [x for x in labels if x.startswith("Netlist verification") or "FAILED" in x]
                status = st[0] if st else None
                if not status:
                    time.sleep(0.3)
        if "ECAD Importer" not in self.title():
            raise ProteusError(f"import failed (importer returned {r}; alerts {ag.take_alerts()})")
        # the status line is read through UI Automation, which is unavailable when the window is minimised
        return status or "imported (importer status line not readable)"

    SIM_CMD = {"Run": 0x10C01, "Pause": 0x10C06, "Stop": 0x10C07}   # VSMDEBUG module commands

    def _sim_button(self, name):
        """Run / Pause / Stop through the VSMDEBUG command table (no button click, no focus change)."""
        ag = self.agent()
        ag.set_rules(self._rules())
        with self.background():
            ag.module_command(None, "VSMDEBUG", self.SIM_CMD[name])
            time.sleep(0.3)

    def _sim_until(self, name, want, timeout=25.0) -> bool:
        """Issue a simulation command and wait until the state is reached.

        Run is issued once (start-up compiles the netlist and can take several seconds);
        Pause is re-issued if it was ignored (it is ignored while a Run is still starting)."""
        end = time.time() + timeout
        self._sim_button(name)
        last = time.time()
        while time.time() < end:
            if self.sim_state() in want:
                return True
            if name == "Run" and "VSM Debugger" in self.title():
                return False                         # start-up failed: error list is showing
            if name != "Run" and time.time() - last > 2.5:
                self._sim_button(name)
                last = time.time()
            time.sleep(0.25)
        return False

    def run_sim(self):
        if self.sim_state() != "running":
            self._sim_until("Run", ("running",))

    def pause_sim(self):
        if self.sim_state() == "running":
            self._sim_until("Pause", ("paused",))

    def stop_sim(self):
        try:
            st = self.sim_state()
        except Exception:
            st = None
        if st in ("running", "paused"):
            try:
                self._sim_button("Stop")
                time.sleep(1)
            except Exception:
                pass

    def sim_messages(self) -> list[str]:
        """Messages from the VSM Debugger / compiler-errors tab, if shown."""
        try:
            w = self.frame()
            tbl = w.child_window(title="Log message table", control_type="Table")
            if not tbl.exists(timeout=0.5):
                return []
            items = [c.window_text() for c in tbl.descendants(control_type="DataItem")]
            out = []
            for m in items:                      # cells alternate message / source ("N/A" or a part ref)
                if not m or m == "N/A":
                    continue
                if len(m) <= 12 and " " not in m and out:
                    out[-1] = f"{out[-1]} [{m}]"
                else:
                    out.append(m)
            return out
        except Exception:
            return []

    def sim_state(self) -> str | None:
        """'running' / 'paused' / 'stopped' (None if the native server is not reachable).

        Uses get_current_status: Proteus's own interactive_get_status dereferences a null pointer
        (fatal error) when the simulation has never been started in this session."""
        if not self.native.available():
            return None
        try:
            js = self.native.json_call("get_current_status")
            st = (js.get("status", {}).get("schematic", {}) or {}).get("simulation_state")
            return (st or "stopped").lower()
        except Exception:
            return None

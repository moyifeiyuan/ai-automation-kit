"""In-process agent for Proteus (Frida): everything runs in the background, no windows, no keys.

What it does inside PDS.exe:
  * runs jobs on the GUI thread (user APC; Qt's event loop waits alertably)
  * core commands via Appln::Module::triggerCommand on the core module
        0x10205 open project (QVariant string = path), 0x10207 save, 0x10208 save as, 0x10209 close
  * PDIF import via the IMPORTER module interface (same call PDS makes for "Import ECAD Files")
  * QFileDialog::getOpenFileName / getSaveFileName are answered with a preset path (no dialog shown)
  * Appln::ErrorHandler::showAlert (all Proteus message boxes) is answered by rules (no box shown)
  * the importer's component-property bug is fixed at the source (see 'importer property fix')
  * SetForegroundWindow / BringWindowToTop from Proteus are suppressed while `quiet` is on

NOTE: native calls made from JS must use {traps: 'all'}, otherwise Frida bypasses its own
hooks for the duration of the call and the dialogs/alerts would really appear.
"""
from __future__ import annotations

import ctypes
import time

BTN = {"Ok": 0x400, "Yes": 0x4000, "No": 0x10000, "Cancel": 0x400000, "Discard": 0x800000, "Save": 0x800}

JS = r"""
const pds = Process.getModuleByName('PDS.exe');
const qtcore = Process.getModuleByName('Qt5Core.dll');
const qtwidgets = Process.getModuleByName('Qt5Widgets.dll');
const appframe = Process.getModuleByName('AppFrame.dll');
const user32 = Process.getModuleByName('user32.dll');
function exp(mod, name) {
  const e = mod.enumerateExports().find(x => x.name === name);
  if (!e) throw new Error('export not found: ' + name);
  return e.address;
}
const fromUtf16 = new NativeFunction(exp(qtcore, '?fromUtf16@QString@@SA?AV1@PEBGH@Z'), 'pointer', ['pointer', 'pointer', 'int']);
const qvFromStr = new NativeFunction(exp(qtcore, '??0QVariant@@QEAA@AEBVQString@@@Z'), 'pointer', ['pointer', 'pointer']);
const qvDefault = new NativeFunction(exp(qtcore, '??0QVariant@@QEAA@XZ'), 'pointer', ['pointer']);
const procGet = new NativeFunction(exp(appframe, '?get@Process@Appln@@SAPEAV12@XZ'), 'pointer', []);
const getCore = new NativeFunction(exp(appframe, '?getCoreModule@Process@Appln@@QEBAPEAVModule@2@XZ'), 'pointer', ['pointer']);
const trigger = new NativeFunction(exp(appframe, '?triggerCommand@Module@Appln@@UEAA_NIVQVariant@@_N1@Z'), 'uint8', ['pointer', 'uint', 'pointer', 'uint8', 'uint8'], {traps: 'all'});
const procTrigger = new NativeFunction(exp(appframe, '?triggerCommand@Process@Appln@@SA_NAEBVQString@@IVQVariant@@_N@Z'), 'uint8', ['pointer', 'uint', 'pointer', 'uint8'], {traps: 'all'});
const getIface = new NativeFunction(exp(appframe, '?getModuleInterface@Module@Appln@@SAPEAVIModule@2@AEBVQString@@I@Z'), 'pointer', ['pointer', 'uint']);
const dynCast = new NativeFunction(pds.base.add(0x77298), 'pointer', ['pointer', 'long', 'pointer', 'pointer', 'int']);
const TYPE_SRC = pds.base.add(0x1e1738), TYPE_DST = pds.base.add(0x1e1a20);

// Memory handed to native code must stay referenced until the native call has returned:
// Memory.alloc() blocks are freed as soon as the JS garbage collector sees no reference.
let keep = [];
function alloc(n) { const p = Memory.alloc(n); keep.push(p); return p; }
function qstrInto(slot, s) {
  const buf = Memory.allocUtf16String(s); keep.push(buf);
  fromUtf16(slot, buf, s.length);
  return slot;
}
function qstr(s) { return qstrInto(alloc(8), s); }
function readQ(p) {
  try { const d = p.readPointer(); return d.add(d.add(16).readS64()).readUtf16String(d.add(4).readS32()); }
  catch (e) { return ''; }
}
function variant(s) {
  const v = alloc(32);
  if (s === null || s === undefined) qvDefault(v); else qvFromStr(v, qstr(s));
  return v;
}

// ---------------------------------------------------------------- state
let filePath = null;          // answer for the next QFileDialog
let rules = [];               // [[substring, buttonCode], ...]
let alerts = [];              // log of message boxes
let quiet = true;
const jobs = [];
const results = {};
let busy = false;

// ---------------------------------------------------------------- file dialogs
function hookFileDialog(name) {
  const addr = exp(qtwidgets, name);
  const orig = new NativeFunction(addr, 'pointer', ['pointer', 'pointer', 'pointer', 'pointer', 'pointer', 'pointer', 'int']);
  Interceptor.replace(addr, new NativeCallback(function (ret, parent, caption, dir, filter, sel, opts) {
    if (filePath !== null) {
      const p = filePath; filePath = null;
      alerts.push({kind: 'filedialog', text: readQ(caption), answer: p});
      qstrInto(ret, p);
      return ret;
    }
    if (quiet) {                       // never show a dialog in quiet mode: behave like Cancel
      alerts.push({kind: 'filedialog', text: readQ(caption), answer: null});
      qstrInto(ret, '');
      return ret;
    }
    return orig(ret, parent, caption, dir, filter, sel, opts);
  }, 'pointer', ['pointer', 'pointer', 'pointer', 'pointer', 'pointer', 'pointer', 'int']));
}
hookFileDialog('?getOpenFileName@QFileDialog@@SA?AVQString@@PEAVQWidget@@AEBV2@11PEAV2@V?$QFlags@W4Option@QFileDialog@@@@@Z');
hookFileDialog('?getSaveFileName@QFileDialog@@SA?AVQString@@PEAVQWidget@@AEBV2@11PEAV2@V?$QFlags@W4Option@QFileDialog@@@@@Z');

// ---------------------------------------------------------------- message boxes
// All Proteus prompts (yesNo, confirm, errBox, yesNoCancel ...) funnel into
// Appln::ErrorHandling::alert(type, id, text, buttons, b1..b4) in LxlQt.dll.
function decide(t, buttons, dflt) {
  for (const [sub, code] of rules) {
    if (t.indexOf(sub) >= 0) { alerts.push({kind: 'alert', text: t, answer: code, buttons: buttons}); return code; }
  }
  if (quiet) {
    // unknown box in quiet mode: take the safest available button (Cancel > No > Ok > default)
    let code = dflt;
    for (const c of [0x400000, 0x10000, 0x400]) { if (buttons & c) { code = c; break; } }
    alerts.push({kind: 'alert', text: t, answer: code, buttons: buttons, auto: true});
    return code;
  }
  alerts.push({kind: 'alert', text: t, answer: null, buttons: buttons});
  return null;
}
{
  const lxlqt = Process.getModuleByName('LxlQt.dll');
  const name = '?alert@ErrorHandling@Appln@@YAHW4AlertType@12@HAEBVQString@@V?$QFlags@W4StandardButton@QMessageBox@@@@W4StandardButton@QMessageBox@@111@Z';
  const addr = exp(lxlqt, name);
  const sig = ['int', 'int', 'pointer', 'int', 'int', 'int', 'int', 'int'];
  const orig = new NativeFunction(addr, 'int', sig);
  Interceptor.replace(addr, new NativeCallback(function (type, a, text, buttons, b1, b2, b3, b4) {
    const r = decide(readQ(text), buttons, b1);
    return r !== null ? r : orig(type, a, text, buttons, b1, b2, b3, b4);
  }, 'int', sig));
}
{
  const name = '?showAlert@ErrorHandler@Appln@@UEAAHW4AlertType@ErrorHandling@2@HAEBVQString@@V?$QFlags@W4StandardButton@QMessageBox@@@@W4StandardButton@QMessageBox@@111@Z';
  const addr = exp(appframe, name);
  const sig = ['pointer', 'int', 'int', 'pointer', 'int', 'int', 'int', 'int', 'int'];
  const orig = new NativeFunction(addr, 'int', sig);
  Interceptor.replace(addr, new NativeCallback(function (self, type, a, text, buttons, b1, b2, b3, b4) {
    const r = decide(readQ(text), buttons, b1);
    return r !== null ? r : orig(self, type, a, text, buttons, b1, b2, b3, b4);
  }, 'int', sig));
}

// ---------------------------------------------------------------- importer property fix
// The PDIF importer stores element attributes under a "{*COMPONENT}" sub-section, which hides
// them from the netlister ("No model specified"). Passing an empty section name to
// PROPTEXT::setprops makes it write plain component properties instead.
{
  const imp = Process.getModuleByName('IMPORTER.dll');
  const lcore = Process.getModuleByName('LxlCore.dll');
  const sp = exp(lcore, '?setprops@PROPTEXT@@QEAAXPEBDAEAV?$GDIDX@VPROPITEM@@@@_N@Z');
  const emptyStr = Memory.allocUtf8String('');
  Interceptor.attach(sp, {
    onEnter(a) {
      const ra = this.returnAddress;
      if (ra.compare(imp.base) >= 0 && ra.compare(imp.base.add(imp.size)) < 0 &&
          !a[1].isNull() && a[1].readCString() === 'COMPONENT') {
        a[1] = emptyStr;
      }
    }
  });
}

// ---------------------------------------------------------------- foreground guard
const origFg = {};
for (const fn of ['SetForegroundWindow', 'BringWindowToTop']) {
  const addr = user32.getExportByName(fn);
  const orig = new NativeFunction(addr, 'int', ['pointer']);
  origFg[fn] = orig;
  Interceptor.replace(addr, new NativeCallback(function (h) {
    if (quiet) return 1;
    return orig(h);
  }, 'int', ['pointer']));
}

// ---------------------------------------------------------------- GUI-thread jobs
function core() { return getCore(procGet()); }
function runJob(j) {
  if (j.kind === 'cmd') {
    // Module::triggerCommand lives on a base sub-object at Module+0xf8 (see Process::triggerCommand)
    return trigger(core().add(0xf8), j.cmd, variant(j.arg), 0, 0) ? 'ok' : 'false';
  }
  if (j.kind === 'modcmd') {
    return procTrigger(qstr(j.module), j.cmd, variant(j.arg), 0) ? 'ok' : 'false';
  }
  if (j.kind === 'import') {
    const m = getIface(qstr('IMPORTER'), 0x36);
    if (m.isNull()) return 'no IMPORTER module';
    const imp = dynCast(m, 0, TYPE_SRC, TYPE_DST, 0);
    if (imp.isNull()) return 'cast failed';
    const fn = new NativeFunction(imp.readPointer().add(8).readPointer(), 'uint8', ['pointer', 'pointer'], {traps: 'all'});
    return fn(imp, qstr(j.path)) ? 'ok' : 'false';
  }
  if (j.kind === 'focus') {
    return origFg['SetForegroundWindow'](ptr(j.hwnd)) ? 'ok' : 'false';
  }
  return 'unknown job';
}
// Jobs run on the GUI thread through a user APC (Qt's event loop waits alertably).
// They must NOT run from inside an Interceptor callback: there Frida bypasses its own hooks.
const kernel32 = Process.getModuleByName('kernel32.dll');
const OpenThread = new NativeFunction(kernel32.getExportByName('OpenThread'), 'pointer', ['uint', 'int', 'uint']);
const QueueUserAPC = new NativeFunction(kernel32.getExportByName('QueueUserAPC'), 'uint', ['pointer', 'pointer', 'pointer']);
const CloseHandle = new NativeFunction(kernel32.getExportByName('CloseHandle'), 'int', ['pointer']);
const apc = new NativeCallback(function (param) {
  if (busy || jobs.length === 0) return;
  const j = jobs.shift();
  busy = true;
  try { results[j.id] = runJob(j); } catch (e) { results[j.id] = 'error: ' + e; }
  busy = false;
  if (keep.length > 64) keep = keep.slice(-64);   // bounded: never free what a nested call may still use
}, 'void', ['pointer']);
function kick(tid) {
  const h = OpenThread(0x0010, 0, tid);          // THREAD_SET_CONTEXT
  if (h.isNull()) return 'OpenThread failed for tid ' + tid;
  const ok = QueueUserAPC(apc, h, ptr(0));
  CloseHandle(h);
  return ok !== 0 ? 'ok' : 'QueueUserAPC failed';
}

rpc.exports = {
  submit(job, tid) { jobs.push(job); return kick(tid); },
  kick(tid) { return kick(tid); },
  poll(id) { if (id in results) { const r = results[id]; delete results[id]; return r; } return null; },
  setFile(p) { filePath = p; return true; },
  setRules(r) { rules = r; return true; },
  setQuiet(q) { quiet = q; return true; },
  // hand the foreground back to another window (works because Proteus owns it at that moment)
  giveFocus(h) { return origFg['SetForegroundWindow'](ptr(h)); },
  takeAlerts() { const a = alerts; alerts = []; return a; },
};
"""


class AgentError(RuntimeError):
    pass


class Agent:
    def __init__(self):
        self.pid = None
        self.sess = None
        self.sc = None
        self._n = 0
        self._tid = 0

    def attach(self, pid: int):
        if self.sess is not None and self.pid == pid:
            try:
                self.sc.exports_sync.take_alerts
                return
            except Exception:
                pass
        import frida
        self.detach()
        self.sess = frida.attach(pid)
        self.sc = self.sess.create_script(JS)
        self.sc.load()
        self.pid = pid
        self._tid = 0

    def detach(self):
        try:
            if self.sc is not None:
                self.sc.exports_sync.set_quiet(False)
        except Exception:
            pass
        try:
            if self.sess is not None:
                self.sess.detach()
        except Exception:
            pass
        self.sess = self.sc = self.pid = None
        self._tid = 0

    def gui_tid(self, hwnd=None) -> int:
        """Thread id of Proteus's GUI thread (cached: the main window handle changes over time)."""
        if getattr(self, "_tid", 0):
            return self._tid
        u = ctypes.windll.user32
        tid = u.GetWindowThreadProcessId(hwnd, None) if hwnd else 0
        if not tid:
            found = []

            def cb(h, _):
                pid = ctypes.c_ulong()
                t = u.GetWindowThreadProcessId(h, ctypes.byref(pid))
                if pid.value == self.pid:
                    b = ctypes.create_unicode_buffer(300)
                    u.GetWindowTextW(h, b, 300)
                    if "Proteus Professional" in b.value:      # the main frame window
                        found.append(t)
                return True
            proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)(cb)
            u.EnumWindows(proc, 0)
            tid = found[0] if found else 0
        if not tid:
            raise AgentError("cannot find the Proteus GUI thread")
        self._tid = tid
        return tid

    # ---- primitives
    def _run(self, job: dict, hwnd: int, timeout: float) -> str:
        self._n += 1
        job = dict(job, id=str(self._n))
        tid = self.gui_tid(hwnd)
        k = self.sc.exports_sync.submit(job, tid)
        if k != "ok":
            raise AgentError(f"could not queue job on the Proteus GUI thread: {k}")
        end = time.time() + timeout
        while time.time() < end:
            r = self.sc.exports_sync.poll(job["id"])
            if r is not None:
                if r.startswith("error"):
                    raise AgentError(r)
                return r
            ctypes.windll.user32.PostThreadMessageW(tid, 0, 0, 0)   # nudge the message loop
            time.sleep(0.15)
        raise AgentError(f"timeout running {job}")

    def set_rules(self, rules: dict):
        self.sc.exports_sync.set_rules([[k, BTN[v]] for k, v in rules.items()])

    def set_file(self, path: str | None):
        self.sc.exports_sync.set_file(path)

    def give_focus(self, hwnd: int) -> bool:
        """Hand the foreground to `hwnd`; must run on the GUI thread (it owns the foreground)."""
        try:
            return self._run({"kind": "focus", "hwnd": str(hwnd)}, None, 5.0) == "ok"
        except AgentError:
            return False

    def take_alerts(self) -> list:
        return self.sc.exports_sync.take_alerts()

    def command(self, hwnd, cmd: int, arg: str | None = None, timeout=60.0) -> str:
        return self._run({"kind": "cmd", "cmd": cmd, "arg": arg}, hwnd, timeout)

    def module_command(self, hwnd, module: str, cmd: int, arg: str | None = None, timeout=60.0) -> str:
        return self._run({"kind": "modcmd", "module": module, "cmd": cmd, "arg": arg}, hwnd, timeout)

    def import_pdif(self, hwnd, path: str, timeout=120.0) -> str:
        return self._run({"kind": "import", "path": path}, hwnd, timeout)

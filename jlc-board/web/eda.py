# -*- coding: utf-8 -*-
"""嘉立创EDA（专业版网页）后端：把 KiCad 做好的板子在嘉立创EDA 里原样重建一份。
元件用立创料号从官方库放（所以是嘉立创EDA 原生工程，能用 EDA 专用券），
位置、走线、过孔照抄 build/pads.json 和 build/route.json。

靠调试端口 9222 上已登录嘉立创账号的 Edge。脚本通过编辑器的「高级 -> 运行脚本」执行。
"""
import json
import os
import random
import sys
import time

from playwright.sync_api import sync_playwright

CDP = "http://127.0.0.1:9222"
EDITOR = "https://pro.lceda.cn/editor"
MIL = 1 / 0.0254

FIND = """n=>{const r=[];document.querySelectorAll('#extapiDialogInformationMessageDlg p').forEach(e=>{const t=e.textContent; if(t.startsWith('@@'+n+':'))r.push(t)});return r}"""
VIS = """()=>[...document.querySelectorAll('#extapiDialogInformationMessageDlg, #extapiDialogInformationMessageDlg_dialog_box')].filter(d=>d.getBoundingClientRect().width>0&&getComputedStyle(d).display!='none'&&getComputedStyle(d).visibility!='hidden').length"""


class Eda:
    def __init__(self, pw):
        try:
            self.b = pw.chromium.connect_over_cdp(CDP)
        except Exception:
            raise SystemExit("连不上调试浏览器(9222)。先运行 jb.py browser 打开，并在里面登录嘉立创账号。")
        pages = [pg for c in self.b.contexts for pg in c.pages if "lceda.cn/editor" in pg.url]
        if not pages:
            # 编辑器要由浏览器自己打开；用 playwright 导航过去会一直转圈（它改不了 window.fetch）
            import urllib.request
            self.b.close()
            op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            op.open(urllib.request.Request(CDP + "/json/new?" + EDITOR, method="PUT")).read()
            time.sleep(40)
            self.b = pw.chromium.connect_over_cdp(CDP)
            pages = [pg for c in self.b.contexts for pg in c.pages if "lceda.cn/editor" in pg.url]
        self.pg = pages[-1]

    def logged_in(self):
        head = self.pg.evaluate("document.body.innerText.slice(0,200)")
        return not ("登录" in head and "注册" in head)

    def _close_boxes(self):
        pg = self.pg
        for _ in range(6):
            if not pg.evaluate(VIS):
                break
            for el in pg.locator("#extapiDialogInformationMessageDlg [class*=header_right_close], #extapiDialogInformationMessageDlg_dialog_box [class*=header_right_close]").all():
                try:
                    if el.is_visible():
                        el.click(force=True, timeout=2000)
                except Exception:
                    pass
            pg.wait_for_timeout(300)
        for _ in range(4):                        # 内容太长时普通点击点不到：按坐标点，再不行按 Esc
            if not pg.evaluate(VIS):
                break
            xy = pg.evaluate("()=>{const e=document.querySelector('#extapiDialogInformationMessageDlg [class*=header_right_close], #extapiDialogInformationMessageDlg_dialog_box [class*=header_right_close]'); if(!e) return null; const r=e.getBoundingClientRect(); return [r.x+r.width/2, r.y+r.height/2, innerWidth, innerHeight]}")
            if xy and 0 < xy[0] < xy[2] and 0 < xy[1] < xy[3]:
                pg.mouse.click(xy[0], xy[1])
            else:
                pg.keyboard.press("Escape")
            pg.wait_for_timeout(500)

    def run(self, js, wait=60):
        """在编辑器里跑一段 async 脚本（可以用 eda.* 和 return），返回它的返回值。"""
        pg = self.pg
        nonce = "N%06d" % random.randint(0, 999999)
        wrapped = ("const sleep=ms=>new Promise(r=>setTimeout(r,ms));"
                   "const __send=(t)=>eda.sys_MessageBox.showInformationMessage('@@'+'" + nonce + ":'+t,'JBOUT');"
                   "(async()=>{try{const __r=await (async()=>{\n" + js + "\n})();__send('OUT'+JSON.stringify(__r===undefined?null:__r));}"
                   "catch(e){__send('ERR'+(e&&e.stack||e));}})();")
        self._close_boxes()
        self.apply_import()                       # 上一步留下的"确认导入信息"框会挡住按钮
        if pg.locator(".cm-content").count() == 0 or not pg.locator(".cm-content").first.is_visible():
            pg.locator("span", has_text="高级").first.click()
            pg.wait_for_timeout(500)
            pg.get_by_text("运行脚本(S)...").click()
            pg.wait_for_timeout(1500)
        pg.evaluate("c=>{const v=document.querySelector('.cm-content').cmView.view; v.dispatch({changes:{from:0,to:v.state.doc.length,insert:c}})}", wrapped)
        pg.get_by_text("运行(F9)").click()
        t0, res = time.time(), []
        while time.time() - t0 < wait:
            pg.wait_for_timeout(400)
            res = pg.evaluate(FIND, nonce)
            if res:
                break
        self._close_boxes()
        if not res:
            raise RuntimeError("脚本没有返回（超时）")
        out = res[-1][len(nonce) + 3:]
        if out.startswith("ERR"):
            raise RuntimeError("脚本出错: " + out[3:800])
        return json.loads(out[3:])

    def apply_import(self):
        btn = self.pg.locator("#dlgShowImportChanges button[data-test='Apply Changes']")
        if btn.count() and btn.first.is_visible():
            btn.first.click()
            self.pg.wait_for_timeout(3000)
            return True
        return False

    def shot(self, path):
        self.pg.screenshot(path=path)


# ---------------------------------------------------------------- JS 片段
JS_SCH = r"""
const old = await eda.sch_PrimitiveComponent.getAllPrimitiveId();
if (old.length) await eda.sch_PrimitiveComponent.delete(old);
const ow = await eda.sch_PrimitiveWire.getAllPrimitiveId();
if (ow.length) await eda.sch_PrimitiveWire.delete(ow);
const cache = {}; const miss = []; const nodev = []; let nw = 0;
for (const [ref, lc, val, x, y, pm] of DATA) {
  if (!cache[lc]) cache[lc] = await eda.lib_Device.getByLcscIds(lc);
  const dev = Array.isArray(cache[lc]) ? cache[lc][0] : cache[lc];
  if (!dev) { nodev.push(ref + ':' + lc); continue; }
  const c = await eda.sch_PrimitiveComponent.create(dev, x, y);
  const id = c.getState_PrimitiveId();
  await eda.sch_PrimitiveComponent.modify(id, {designator: ref});
  const pins = await eda.sch_PrimitiveComponent.getAllPinsByPrimitiveId(id);
  const seen = new Set();
  for (const p of pins) {
    const num = p.getState_PinNumber(); const net = pm[num];
    if (!net) continue;
    seen.add(num);
    const a = (p.getState_Rotation() || 0) * Math.PI / 180;
    const px = p.getState_X(), py = p.getState_Y();
    await eda.sch_PrimitiveWire.create([px, py, px + Math.round(20*Math.cos(a)), py + Math.round(20*Math.sin(a))], net);
    nw++;
  }
  for (const k of Object.keys(pm)) if (!seen.has(k)) miss.push(ref + '.' + k);
}
await eda.sch_Document.save();
return {parts: DATA.length, wires: nw, miss, nodev};
"""

JS_PLACE = r"""
const MIL = 1/0.0254;
const comps = await eda.pcb_PrimitiveComponent.getAll();
const res = {}; const err = {1:0, [-1]:0}; const best = {}; const extra = [];
const cen = a => [a.reduce((s,p)=>s+p[1],0)/a.length, a.reduce((s,p)=>s+p[2],0)/a.length];
const uniq = a => { const m = {}; a.forEach(p => { m[p[0]] = (m[p[0]]||0) + 1; }); return a.filter(p => p[0] !== '' && p[0] != null && m[p[0]] === 1); };
const KU = {};   // 只用两边都有、编号唯一的焊盘对位（定位孔、同名外壳脚不参与）
const padsOf = async (id, ref) => { const a = uniq((await eda.pcb_PrimitiveComponent.getAllPinsByPrimitiveId(id)).map(p => [p.getState_PadNumber(), p.getState_X(), p.getState_Y()]));
  if (!KU[ref]) { const ku = uniq(K[ref].pads); KU[ref] = ku.filter(q => a.find(p => p[0] == q[0])); }
  return a.filter(p => KU[ref].find(q => q[0] == p[0])); };
for (const c of comps) {
  const ref = c.getState_Designator(); const id = c.getState_PrimitiveId();
  const kp = K[ref]; if (!kp) { extra.push(ref); continue; }
  if (kp.bottom) await eda.pcb_PrimitiveComponent.modify(id, {layer: 2});
  let kc = null;
  best[ref] = {};
  for (const rot of [0, 90, 180, 270]) {
    await eda.pcb_PrimitiveComponent.modify(id, {rotation: rot});
    const pads = await padsOf(id, ref);
    if (!kc) kc = cen(KU[ref]);
    const ec = cen(pads);
    for (const fl of [1, -1]) {
      let e = 0;
      for (const [num, x, y] of pads) {
        const t = kp.pads.find(q => q[0] == num); if (!t) continue;
        e = Math.max(e, Math.hypot(x-ec[0]-(t[1]-kc[0])*MIL, y-ec[1]-fl*(t[2]-kc[1])*MIL));
      }
      const b = best[ref][fl];
      if (!b || e < b.e) best[ref][fl] = {e, rot, kc};
    }
  }
  err[1] += best[ref][1].e; err[-1] += best[ref][-1].e;
}
const fl = err[1] < err[-1] ? 1 : -1;
let worst = 0;
for (const c of comps) {
  const ref = c.getState_Designator(); const b = best[ref]?.[fl]; if (!b) continue;
  const id = c.getState_PrimitiveId();
  await eda.pcb_PrimitiveComponent.modify(id, {rotation: b.rot});
  const c2 = await eda.pcb_PrimitiveComponent.get(id);
  const ec = cen(await padsOf(id, ref));
  await eda.pcb_PrimitiveComponent.modify(id, {x: c2.getState_X() + b.kc[0]*MIL - ec[0], y: c2.getState_Y() + fl*b.kc[1]*MIL - ec[1]});
  // 逐个焊盘核对最终位置（mil）
  let e = 0;
  for (const [num, x, y] of await padsOf(id, ref)) {
    const t = K[ref].pads.find(q => q[0] == num); if (!t) continue;
    e = Math.max(e, Math.hypot(x - t[1]*MIL, y - fl*t[2]*MIL));
  }
  res[ref] = [b.rot, Math.round(e*100)/100]; worst = Math.max(worst, e);
}
const missing = Object.keys(K).filter(r => !res[r]);
return {fl, worst_mil: Math.round(worst*100)/100, missing, extra, res};
"""

JS_COPPER = r"""
const MIL = 1/0.0254; const Y = v => FL * v * MIL; const X = v => v * MIL;
// 清掉上一次画的线、孔、铺铜、板框，方便重跑
for (const api of [eda.pcb_PrimitiveLine, eda.pcb_PrimitiveVia, eda.pcb_PrimitivePour, eda.pcb_PrimitivePolyline, eda.pcb_PrimitiveString]) {
  try { const ids = await api.getAllPrimitiveId(); if (ids && ids.length) await api.delete(ids); } catch (e) {}
}
const outline = eda.pcb_MathPolygon.createPolygon([X(0), Y(0), 'L', X(W), Y(0), X(W), Y(H), X(0), Y(H), X(0), Y(0)]);
await eda.pcb_PrimitivePolyline.create('', 11, outline, 10, false);
let nt = 0, nv = 0, bad = [];
for (const [x1, y1, x2, y2, w, ly, net] of R.tracks) {
  const l = await eda.pcb_PrimitiveLine.create(net, ly == 'B' ? 2 : 1, X(x1), Y(y1), X(x2), Y(y2), w * MIL, false);
  if (l) nt++; else bad.push(['T', x1, y1, net]);
}
for (const [x, y, d, drill, net] of R.vias) {
  const v = await eda.pcb_PrimitiveVia.create(net, X(x), Y(y), drill * MIL, d * MIL);
  if (v) nv++; else bad.push(['V', x, y, net]);
}
let ns = 0;
for (const [text, x, y, rot, size, bottom] of S) {
  try { await eda.pcb_PrimitiveString.create(bottom ? 4 : 3, X(x), Y(y), text, undefined, size * MIL, 6, 5, rot, bottom); ns++; } catch (e) { bad.push(['S', text, String(e).slice(0, 80)]); }
}
let np = 0;
if (POUR) {
  const m = 0.3;
  for (const ly of [1, 2]) {
    const pg = eda.pcb_MathPolygon.createPolygon([X(m), Y(m), 'L', X(W-m), Y(m), X(W-m), Y(H-m), X(m), Y(H-m), X(m), Y(m)]);
    const p = await eda.pcb_PrimitivePour.create(POUR, ly, pg, 'solid', false, 'GND_' + ly, 1, 10, false);
    if (p) np++;
  }
  try { await eda.pcb_PrimitivePour.rebuildAllCopperRegions(); } catch (e) { bad.push(['P', String(e).slice(0, 120)]); }
}
await eda.pcb_Document.save();
return {tracks: nt, vias: nv, pours: np, texts: ns, bad: bad.slice(0, 10)};
"""


def sch_data(proj):
    d = json.load(open(os.path.join(proj, "build", "design.json"), encoding="utf-8"))
    pinmap = {}
    for net, pads in d["nets"].items():
        for p in pads:
            ref, num = p.split(".", 1)
            pinmap.setdefault(ref, {})[num] = net
    parts = [(r, pt) for r, pt in d["parts"].items() if pt.get("lcsc")]
    big = [x for x in parts if len(pinmap.get(x[0], {})) > 8]
    small = [x for x in parts if x not in big]
    data = []
    for i, (r, pt) in enumerate(big):
        data.append([r, pt["lcsc"], pt.get("value", ""), i * 900, 900, pinmap.get(r, {})])
    for i, (r, pt) in enumerate(small):
        data.append([r, pt["lcsc"], pt.get("value", ""), (i % 8) * 300, -(i // 8) * 250, pinmap.get(r, {})])
    return d, data


def J(v):
    return json.dumps(v, ensure_ascii=False)


# ---------------------------------------------------------------- 流程
def build(proj, step="all"):
    sys.stdout.reconfigure(encoding="utf-8")
    bdir = os.path.join(proj, "build")
    st_path = os.path.join(bdir, "eda.json")
    st = json.load(open(st_path, encoding="utf-8")) if os.path.exists(st_path) else {}
    design, data = sch_data(proj)
    name = design["board"]["name"]
    pads = json.load(open(os.path.join(bdir, "pads.json"), encoding="utf-8"))
    pads = {r: v for r, v in pads.items() if design["parts"][r].get("lcsc")}
    route = json.load(open(os.path.join(bdir, "route.json"), encoding="utf-8"))
    silk_p = os.path.join(bdir, "silk.json")
    silk = json.load(open(silk_p, encoding="utf-8")) if os.path.exists(silk_p) else []

    def save():
        json.dump(st, open(st_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)

    with sync_playwright() as pw:
        e = Eda(pw)
        if not e.logged_in():
            raise SystemExit("嘉立创EDA 还没登录：在调试浏览器里点右上角「登录」，登好后重跑。")
        if not st.get("project"):
            stamp = time.strftime("%m%d_%H%M")
            st["project"] = e.run(f"return await eda.dmt_Project.createProject({J(name + '_' + stamp)}, undefined, undefined, undefined, 'jlc_board');", 60)
            if not st["project"]:
                raise SystemExit("建工程失败")
            save()
            print("新建工程:", st["project"])
        cur = e.run("const c = await eda.dmt_Project.getCurrentProjectInfo(); return c ? c.uuid : null;")
        if cur != st["project"]:
            try:
                e.run(f"eda.dmt_Project.openProject({J(st['project'])}); await sleep(500); return 1;", 20)
            except Exception:
                pass
            e.pg.wait_for_timeout(8000)
            cur = e.run("const c = await eda.dmt_Project.getCurrentProjectInfo(); return c ? c.uuid : null;")
            if cur != st["project"]:
                raise SystemExit(f"打不开工程 {st['project']}（当前 {cur}）")
        if not st.get("pcb"):
            info = e.run(r"""
let boards = await eda.dmt_Board.getAllBoardsInfo();
if (!boards || !boards.length) {
  const s = await eda.dmt_Schematic.createSchematic(); await sleep(1500);
  const p = await eda.dmt_Pcb.createPcb(); await sleep(1500);
  await eda.dmt_Board.createBoard(s, p); await sleep(1500);
  boards = await eda.dmt_Board.getAllBoardsInfo();
}
const b = boards[0];
return {board: b.name, sch: b.schematic.uuid, page: b.schematic.page[0].uuid, pcb: b.pcb.uuid};
""", 60)
            st.update(info); save()
            print("板子:", info)

        if step in ("all", "sch"):
            e.run(f"await eda.dmt_EditorControl.openDocument({J(st['page'])}); await sleep(3000); return 1;", 40)
            r = e.run("const DATA=" + J(data) + ";\n" + JS_SCH, 600)
            print("原理图:", r)
            e.shot(os.path.join(bdir, "eda_sch.png"))
            if r["miss"] or r["nodev"]:
                raise SystemExit("原理图有引脚/器件没对上，见上")
        if step in ("all", "pcb"):
            e.run(f"await eda.dmt_EditorControl.openDocument({J(st['pcb'])}); await sleep(4000); return 1;", 40)
            n = e.run("return (await eda.pcb_PrimitiveComponent.getAll()).length;")
            if n < len(pads):
                # importChanges 会弹"确认导入信息"框，脚本要等框关掉才返回，所以不等它，自己去点"应用修改"
                if not e.apply_import():
                    e.run("eda.pcb_Document.importChanges(); await sleep(500); return 1;", 30)
                    e.pg.wait_for_timeout(3000)
                    e.apply_import()
                ok = True
                e.pg.wait_for_timeout(5000)
                e.shot(os.path.join(bdir, "eda_import.png"))
                n = e.run("return (await eda.pcb_PrimitiveComponent.getAll()).length;")
                print(f"从原理图导入: {ok}，PCB 上元件 {n}/{len(pads)}")
                if n < len(pads):
                    raise SystemExit("导入 PCB 不完整（可能弹了确认框），看 build/eda_import.png")
            r = e.run("const K=" + J(pads) + ";\n" + JS_PLACE, 900)
            res = r.pop("res")
            print("摆件:", r)
            off = {k: v for k, v in res.items() if v[1] > 1.0}
            if off or r["missing"]:
                raise SystemExit(f"有元件焊盘和 KiCad 对不上(>1mil): {off}  缺: {r['missing']}")
            st["fl"] = r["fl"]; save()
            bd = design["board"]
            head = f"const FL={st['fl']}, W={bd['w']}, H={bd['h']}, POUR={J(bd.get('pour', 'GND') or '')};\nconst R={J(route)};\nconst S={J(silk)};\n"
            r = e.run(head + JS_COPPER, 1200)
            print("走线/过孔/铺铜:", r, f"(应为 {len(route['tracks'])} 线 {len(route['vias'])} 孔)")
            e.run("await eda.dmt_EditorControl.zoomToAllPrimitives(); await sleep(1500); return 1;", 30)
            e.shot(os.path.join(bdir, "eda_pcb.png"))
        if step in ("all", "pcb", "drc"):
            # 删掉重画之后编辑器里的连通性不会立刻刷新，会误报一堆"连接错误"；刷新页面重新打开再查
            e.pg.reload(wait_until="domcontentloaded")
            e.pg.wait_for_timeout(15000)
            e.run(f"await eda.dmt_EditorControl.openDocument({J(st['pcb'])}); await sleep(4000); await eda.dmt_EditorControl.zoomToAllPrimitives(); await sleep(1500); return 1;", 60)
            r = e.run(r"""
const r = await eda.pcb_Drc.check(true, false, true);
if (!Array.isArray(r)) return r;
return r.map(g => ({name: g.name, list: (g.list || []).map(s => ({name: s.name, count: s.count ?? (s.list || []).length,
  list: (s.list || []).slice(0, 8).map(i => (i.obj1?.suffix || '') + ' <-> ' + (i.obj2?.suffix || '') + ' ' + (i.explanation?.param?.minDistance || '') + ' / ' + (i.explanation?.param?.shouldBe || ''))}))}));
""", 180)
            n, kinds = r, []
            if isinstance(r, list):
                n = 0
                for g in r:
                    for sub in g.get("list", []):
                        c = sub.get("count", len(sub.get("list", [])))
                        n += c; kinds.append(f"{g.get('name')}/{sub.get('name')} x{c}")
            print("嘉立创EDA DRC:", f"{n} 处", "; ".join(kinds))
            json.dump(r, open(os.path.join(bdir, "eda_drc.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            st["drc"] = n; save()
            e._close_boxes()
            try:
                e.pg.locator("#runScriptDlg [class*=header_right_close]").first.click(timeout=3000)
            except Exception:
                pass
            e.pg.wait_for_timeout(800)
            e.shot(os.path.join(bdir, "eda_pcb.png"))


if __name__ == "__main__":
    build(os.path.abspath(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "all")

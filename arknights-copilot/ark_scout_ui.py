"""Local preview of terrain, sampled lanes and encounter mechanics."""
import queue
import threading
import tkinter as tk
from tkinter import ttk

import ark_scout as scout

BG, CARD, TEXT, MUTED = "#0C1929", "#142840", "#F0F6FE", "#A5BBD1"
MINT, GOLD, AIR = "#69E2BF", "#FFD280", "#86C4FF"
FONT = "Microsoft YaHei UI"


def describe(o):
    holds = o["holds"]
    if holds:
        yield "h", "地面拦截  /  全关"
        for i, (p, count) in enumerate(holds, 1):
            yield "t", f"{i}    {p}    预计经过 {count} 个地面单位"
    if o["ranged"]:
        p, arrow = o["ranged"]
        yield "h", f"对空候选    {p}  {arrow}"
        yield "t", "按正前方 3 × 3 估算。请核对干员攻击范围和对空能力。"
    for line in sorted(o["notes"], key=lambda s: not s.startswith(("阶段应对", "整行伤害"))):
        if "使用本地缓存" not in line:
            yield "warn", line
    units = o["units"]
    for u in sorted(units.values(), key=lambda u: 0 if u["special"] else 1 if u["boss"] else 2):
        if u["boss"] or u["special"]:
            yield "h", ("机制单位" if u["special"] else "首领") + "   " + u["name"]
            for text in u["skills"]:
                yield "t", text
    if units:
        yield "h", "主波次  /  生成指令"
        yield "t", "含条件生成与机制单位。实机击杀数可能不同。"
        for i, wave in enumerate(o["waves"], 1):
            yield "t", f"{i:02}    " + ("、".join(units[k]["name"] + " × " + str(v)
                                                for k, v in wave.items()) or "未记录生成")
        for u in units.values():
            if not u["boss"] and not u["special"] and u["skills"]:
                yield "h", u["name"]
                for text in u["skills"]:
                    yield "t", text
    yield "h", "分析范围"
    yield "t", "基础地图，未模拟突袭词条、干员阻挡、动态障碍或特殊装置。地面按途经点间四向可行路径估算，空中按直线插值。数字是候选排序，部署前请先演习。"
    yield "t", "地图来自本机 MAA。波次与图鉴来自 Kengxxiao / ArknightsGameData。"
    for note in o["notes"]:
        if "使用本地缓存" in note:
            yield "t", note


class Panel:
    def __init__(self, win, maa, cache, code, exercise=None):
        self.win, self.maa, self.cache = win, maa, cache
        self.data = None
        win.title("小白方舟助手   /   开荒分析")
        win.configure(bg=BG)
        win.geometry(f"{min(1220, win.winfo_screenwidth()-40)}x{min(770, win.winfo_screenheight()-90)}")
        win.minsize(830, 510)
        top = tk.Frame(win, bg=BG)
        top.pack(fill="x", padx=20, pady=(16, 10))
        tk.Label(top, text="开荒分析", font=(FONT, 15, "bold"), bg=BG, fg=TEXT).pack(side="left")
        self.code = tk.StringVar(win, value=code)
        tk.Entry(top, textvariable=self.code, font=(FONT, 12), width=11, bg=CARD,
                 fg=MINT, insertbackground=TEXT, relief="flat").pack(side="left", padx=14, ipady=5)
        self.buttons = []
        for name, online in (("读本地", False), ("更新公开数据", True)):
            btn = tk.Button(top, text=name, font=(FONT, 10, "bold"), bg=MINT if online else CARD,
                            fg=BG if online else TEXT, relief="flat", padx=11, pady=5,
                            command=lambda b=online: self.start(b))
            btn.pack(side="left", padx=3)
            self.buttons.append(btn)
        self.exercise = exercise
        self.try_stage = tk.Button(top, text="OS-10 演习 · 实验", font=(FONT, 10, "bold"),
                                   bg=GOLD, fg=BG, relief="flat", padx=10, pady=5,
                                   command=lambda: exercise(win, self.data["map"]["code"]))
        self.code.trace_add("write", lambda *_: self.try_stage.pack_forget())
        tk.Label(top, text="分析不调用模型", font=(FONT, 10), bg=BG, fg=MUTED).pack(side="right")
        self.status = tk.Label(win, font=(FONT, 10), anchor="w", bg=BG, fg=MUTED, wraplength=780, justify="left")
        self.status.pack(fill="x", padx=20, pady=(0, 12))
        main = tk.Frame(win, bg=BG)
        main.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        right = tk.Frame(main, bg=CARD)
        right.pack(side="right", fill="y", padx=(14, 0))
        scroll = ttk.Scrollbar(right)
        scroll.pack(side="right", fill="y")
        self.notes = tk.Text(right, width=36, height=4, wrap="char", bg=CARD, fg=TEXT, font=(FONT, 11),
                             relief="flat", padx=16, pady=8, spacing2=3, spacing3=5, yscrollcommand=scroll.set)
        self.notes.pack(fill="both", expand=True)
        self.notes.tag_configure("h", foreground=MINT, font=(FONT, 12, "bold"), spacing1=10)
        self.notes.tag_configure("warn", foreground=GOLD, spacing1=5)
        scroll.configure(command=self.notes.yview)
        left = tk.Frame(main, bg=CARD)
        left.pack(fill="both", expand=True)
        bar = tk.Frame(left, bg=CARD)
        bar.pack(fill="x", padx=14, pady=(14, 0))
        self.which = ttk.Combobox(bar, state="readonly", width=10, font=(FONT, 10))
        self.which.pack(side="right")
        self.which.bind("<<ComboboxSelected>>", lambda _: self.draw())
        self.title = tk.Label(bar, bg=CARD, fg=TEXT, font=(FONT, 13, "bold"))
        self.title.pack(side="left")
        for name, color, size in (("左上为 (0, 0)   ·   横向 x，纵向 y   ·   路线为估算", MUTED, 9),
                                  ("入 / 空   出生点      终   蓝门      ×   预置或禁放      浅蓝格   高台", MUTED, 10)):
            tk.Label(left, bg=CARD, fg=color, font=(FONT, size), text=name).pack(side="bottom", pady=(0, 9))
        self.detail = tk.Label(left, bg=CARD, fg=TEXT, font=(FONT, 10))
        self.detail.pack(side="bottom", pady=(0, 12))
        self.canvas = tk.Canvas(left, bg=CARD, bd=0, highlightthickness=0, width=100, height=100)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda _: self.draw())
        self.canvas.bind("<Motion>", self.hover)
        self.canvas.bind("<Leave>", lambda _: self.detail.config(text=self.legend))
        self.legend = ""
        self.start(False)

    def start(self, online):
        self.try_stage.pack_forget()
        for b in self.buttons:
            b.configure(state="disabled")
        self.data = None
        self.canvas.delete("all")
        self.title.config(text="")
        self.legend = ""
        self.detail.config(text="")
        self.which.set("")
        self.which.configure(values=[])
        self.notes.config(state="normal")
        self.notes.delete("1.0", "end")
        self.notes.config(state="disabled")
        self.status.config(text="正在获取公开关卡与图鉴…" if online else "正在读取本机地图…", fg=MUTED)
        q = queue.Queue()
        code = self.code.get()

        def work():
            try:
                q.put(scout.load(self.maa or "", self.cache, code, online))
            except Exception as e:
                q.put(str(e) if type(e) is ValueError else "无法读取地图或公开数据，请核对 MAA 资源和网络。")

        def check():
            try:
                result = q.get_nowait()
            except queue.Empty:
                self.win.after(80, check)
                return
            for b in self.buttons:
                b.configure(state="normal")
            if isinstance(result, str):
                self.status.config(text=result, fg=GOLD)
                return
            self.data = result
            m = result["map"]
            code = m["code"]
            known = {"OS-10": "act46side_10", "OS-EX-2": "act46side_ex02",
                     "OS-EX-3": "act46side_ex03", "OS-EX-5": "act46side_ex05"}
            if (self.exercise and code in known and m["stageId"] == known[code]
                    and self.code.get().strip().upper() == code):
                self.try_stage.config(text="OS-10 演习 · 实验" if code == "OS-10" else "演习与复盘")
                self.try_stage.pack(side="left", padx=6)
            self.title.config(text=m["code"] + "   " + m["name"])
            self.status.config(text="基础关卡    /    “更新公开数据”从 GitHub 获取对应关卡和图鉴，只请求公开文件，不上传游戏画面。")
            self.which.config(values=["全部波次"] + [f"第 {i+1} 波" for i in range(len(result["waves"]))])
            self.which.current(0)
            self.notes.config(state="normal")
            for tag, line in describe(result):
                self.notes.insert("end", line + "\n", tag)
            self.notes.config(state="disabled")
            self.draw()
        threading.Thread(target=work, daemon=True).start()
        self.win.after(60, check)

    def hover(self, event):
        if not self.data:
            return
        x, y = (event.x-self.x)//self.s, (event.y-self.y)//self.s
        m = self.data["map"]
        if 0 <= x < m["width"] and 0 <= y < m["height"]:
            t = m["tiles"][y][x]
            desc = "预置或禁放" if (x, y) in self.data["occupied"] else {
                0:"不可部署", 1:"地面", 2:"高台", 3:"地面或高台"}.get(t["buildableType"], "未知")
            self.detail.config(text=f"({x}, {y})     {desc}     /     {t['tileKey']}")
        else:
            self.detail.config(text=self.legend)

    def draw(self):
        if not self.data:
            return
        o, c = self.data, self.canvas
        m = o["map"]
        w, h = m["width"], m["height"]
        cw, ch = c.winfo_width(), c.winfo_height()
        s = self.s = max(1, min((cw-46)//w, (ch-46)//h, 60))
        self.x, self.y = (cw-s*w)//2+7, (ch-s*h)//2+5
        c.delete("all")

        def mid(p):
            return self.x+s*p[0]+s//2, self.y+s*p[1]+s//2

        symbols = {}
        for j, row in enumerate(m["tiles"]):
            for i, t in enumerate(row):
                x, y = mid((i, j))
                if not j and (s >= 18 or i % 2 == 0):
                    c.create_text(x, self.y-13, text=i, fill=MUTED)
                if not i:
                    c.create_text(self.x-13, y, text=j, fill=MUTED)
                color = {1:"#32516B", 2:"#6689A7", 3:"#567F89"}.get(t["buildableType"], "#22384D")
                if t["tileKey"] == "tile_forbidden":
                    color = "#102136"
                c.create_rectangle(x-s//2+1, y-s//2+1, x+s//2, y+s//2, fill=color, outline="")
                symbol = {"tile_start":("入", "#F37C7E"), "tile_end":("终", AIR),
                          "tile_flystart":("空", "#F37C7E")}.get(t["tileKey"])
                if symbol:
                    symbols[i, j] = symbol
        routes = [r for r in o["routes"] if self.which.current() in (0, r["wave"])]
        for fly, color in ((False, GOLD), (True, AIR)):
            for path in {r["path"] for r in routes if r["fly"] == fly}:
                c.create_line(*[n for p in path for n in mid(p)], fill=color,
                              width=max(2, s//10), dash=(6, 4) if fly else ())
        for p in o["occupied"]:
            symbols.setdefault(p, ("×", MUTED))
        for i, (p, _) in enumerate(o["holds"], 1):
            symbols[p] = (str(i), MINT)
        if o["ranged"]:
            p, arrow = o["ranged"]
            symbols.setdefault(p, (arrow, AIR))
        for p, (label, color) in symbols.items():
            x, y = mid(p)
            r = s*.40
            c.create_oval(x-r,y-r,x+r,y+r, fill=color, outline=BG)
            c.create_text(x, y, text=label, fill=BG, font=(FONT, min(13, max(7, s//3)), "bold"))
        air = sum(r["count"] for r in routes if r["fly"])
        land = sum(r["count"] for r in routes) - air
        self.legend = f"黄线   地面 {land}       蓝虚线   飞行 {air}       数字   全关拦截候选" if routes else "本视图没有可推算的普通路线"
        self.detail.config(text=self.legend)


def open_panel(root, maa, cache, code, exercise=None):
    return Panel(tk.Toplevel(root), maa, cache, code, exercise)


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    parser = argparse.ArgumentParser()
    parser.add_argument("maa", type=Path)
    parser.add_argument("cache", type=Path)
    parser.add_argument("stage")
    args = parser.parse_args()
    root = tk.Tk()
    panel = Panel(root, args.maa, args.cache, args.stage)
    root.mainloop()

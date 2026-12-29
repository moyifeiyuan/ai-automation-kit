"""小白方舟助手 · Windows 本机控制台。"""

import ctypes
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_advisor as ai
import ark_jobs as jobs
import ark_route as route
import ark_daily as daily
import ark_daily_ui
import ark_pilot as pilot
import ark_pilot_ui
import ark_scout_ui
import ark_meter
import ark_memory
import ark_meter_ui
import ark_discover as discover
import ark_updates as updates

BG = "#F0F4F8"
WHITE = "#FFFFFF"
INK = "#122743"
NAV = "#142D48"
SUB = "#53687E"
BLUE = "#1C5ECB"
MINT = "#60E0BE"
PANEL = "#E4ECF7"
FONT = "Microsoft YaHei UI"
SETTINGS = jobs.HOME / "device.json"
VERSION = "1.4.0"


def sample_rows():
    return [
        {
            "title": "示例 A · 双医疗",
            "team": "先锋 × 2   重装 × 2   医疗 × 2   输出 × 4",
            "notes": "合成示例 · 练度满足，部署较多。",
            "stats": dict(zip(ai.FIELDS, [10, 17, 10, 3, 1, 0, 0, 2, 2, 0], strict=True)),
        },
        {
            "title": "示例 B · 小队",
            "team": "先锋 × 1   重装 × 1   医疗 × 1   输出 × 3",
            "notes": "合成示例 · 需核对一次技能等级。",
            "stats": dict(zip(ai.FIELDS, [6, 9, 6, 1, 0, 0, 1, 1, 1, 0], strict=True)),
        },
    ]


def frame(parent, color=WHITE, **kw):
    return tk.Frame(parent, bg=color, **kw)


def label(parent, txt, size=10, color=INK, bold=False, **kw):
    return tk.Label(
        parent,
        text=txt,
        bg=parent["bg"],
        fg=color,
        font=(FONT, size, "bold" if bold else "normal"),
        anchor="w",
        **kw,
    )


def button(parent, txt, command, primary=False, **kw):
    return tk.Button(
        parent,
        text=txt,
        command=command,
        font=(FONT, 10, "bold"),
        bd=0,
        relief="flat",
        cursor="hand2",
        fg=WHITE if primary else INK,
        bg=BLUE if primary else PANEL,
        padx=14,
        pady=7,
        activebackground="#C8DDFB",
        activeforeground=INK,
        **kw,
    )


def entry(parent, var, mask=False, width=28):
    return ttk.Entry(parent, textvariable=var, show="●" if mask else "", width=width, font=(FONT, 10))


def combo(parent, var, values, width=14, edit=False):
    return ttk.Combobox(
        parent,
        textvariable=var,
        values=list(values),
        width=width,
        state="normal" if edit else "readonly",
        font=(FONT, 10),
    )


def card(parent, expand=False):
    f = frame(parent, padx=20, pady=15)
    f.pack(fill="both" if expand else "x", expand=expand, pady=(0, 12))
    return f


def worker_command(folder):
    cmd = [sys.executable]
    if not getattr(sys, "frozen", False):
        cmd += ["-I", "-X", "utf8", str(Path(__file__).resolve())]
    return [*cmd, "--worker", str(folder)]


def read_json(path):
    return json.loads(path.read_text("utf-8"))


def launch_worker(job, status, stop):
    with tempfile.TemporaryDirectory(prefix="ark-", dir=jobs.HOME) as d:
        folder = Path(d)
        (folder / "input.json").write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.Popen(
            worker_command(folder),
            cwd=d,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        progress = folder / "progress.json"
        previous = None
        while proc.poll() is None:
            if stop.wait(0.3):
                proc.terminate()
                proc.wait(timeout=10)
                raise ValueError("本地任务已中止，请检查模拟器。已发生的操作不会撤销。")
            if progress.is_file():
                try:
                    msg = read_json(progress)
                    if msg != previous:
                        status(msg)
                        previous = msg
                except (OSError, ValueError):
                    pass
        if not (folder / "output.json").is_file():
            if job.get("task") in ("daily", "diagnose", "scan", "run"):
                raise ValueError(f"本地进程意外结束（{proc.returncode}）。请核对游戏和消耗，退出其他 MAA 后运行「连接诊断」。")
            raise ValueError(f"本地进程意外结束（{proc.returncode}），请检查 MAA、运行库和安装目录。")
        return worker_result(read_json(folder / "output.json"))


def worker_result(result):
    # 日常任务自带 ok/error 字段，失败时仍需保留掉落、局数等证据。
    if not isinstance(result, dict):
        raise ValueError("本地任务没有返回有效结果。")
    if "error" in result and type(result.get("ok")) is not bool:
        raise ValueError(result["error"] or "本地进程返回未知错误。")
    return result


class App:
    def __init__(self, root):
        self.root = root
        root.title("小白方舟助手   /   Arknights Copilot")
        root.geometry(
            f"{min(1100, root.winfo_screenwidth() - 38)}x{min(748, root.winfo_screenheight() - 80)}"
        )
        root.minsize(932, 635)
        root.configure(bg=BG)
        root.option_add("*TCombobox*Listbox.font", (FONT, 10))
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=(FONT, 10))
        style.configure("TEntry", padding=7, bordercolor="#CED9E8", lightcolor=WHITE, darkcolor=WHITE)
        style.configure("TCombobox", padding=6, bordercolor="#CED9E8", arrowcolor=SUB)
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)])
        style.configure("Treeview", rowheight=31, borderwidth=0, font=(FONT, 10), foreground=INK)
        style.configure(
            "Treeview.Heading", background="#EDF3FA", foreground=SUB, relief="flat", padding=6
        )
        style.map("Treeview", background=[("selected", "#DCEAFF")], foreground=[("selected", BLUE)])
        jobs.HOME.mkdir(exist_ok=True, parents=True)
        try:
            saved = read_json(SETTINGS)
            if not isinstance(saved, dict):
                saved = {}
        except (OSError, ValueError):
            saved = {}
        self.device = {
            key: tk.StringVar(value=saved.get(key, default))
            for key, default in [
                ("maa", ""),
                ("adb", ""),
                ("address", ""),
                ("box", str(jobs.BOX) if jobs.BOX.exists() else ""),
            ]
        }
        self.first_device = True
        self.provider = tk.StringVar(value="DeepSeek")
        self.base = tk.StringVar()
        self.model = tk.StringVar()
        self.key = tk.StringVar()
        self.direct = tk.BooleanVar()
        self.stage = tk.StringVar(value="17-9")
        self.mode = tk.StringVar(value=jobs.MODES["Adverse"])
        self.goal = tk.StringVar(value=ai.GOALS[0])
        self.costs = {n: tk.StringVar() for n in jobs.COSTS}
        self.observe = tk.BooleanVar()
        self.smart = tk.BooleanVar()
        self.pool = tk.BooleanVar()
        self.route_first = tk.StringVar(value=self.stage.get())
        self.route_end = tk.StringVar()
        self.skip_story = tk.BooleanVar(value=False)
        self.retries = tk.StringVar(value="1")
        self.budget = tk.StringVar(value="90")
        self.route_data = None
        self.status = tk.StringVar(value="准备就绪   ·   点击右侧查看用量，设置每日上限")
        self.rows = []
        self.snapshot = None
        self.demo = False
        self.busy = False
        self.operation = ""
        self.sequence = 0
        self.closing = False
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.pages = {}
        self.menu = {}
        self.meter = ark_meter.Meter(SETTINGS.parent)
        self.usage = tk.StringVar()
        self.refresh_meter()
        rail = frame(root, NAV, width=182)
        rail.pack(side="left", fill="y")
        rail.pack_propagate(False)
        logo = tk.Canvas(rail, width=55, height=54, bg=NAV, highlightthickness=0)
        logo.pack(anchor="w", padx=22, pady=(15, 5))
        logo.create_polygon(3, 41, 25, 3, 48, 41, 36, 41, 25, 22, 14, 41, fill=MINT)
        logo.create_polygon(25, 30, 32, 42, 19, 42, fill=WHITE)
        label(rail, "小白方舟助手", 15, WHITE, True).pack(anchor="w", padx=19)
        label(rail, "ARK   /   COPILOT", 9, MINT, True).pack(anchor="w", padx=20, pady=(2, 14))
        self.menu["小白助手"] = button(rail, "小白助手", lambda: self.show("小白助手"), anchor="w")
        self.menu["小白助手"].config(padx=18)
        self.menu["小白助手"].pack(fill="x", padx=8, pady=3)
        self.advanced_toggle = button(rail, "＋ 高级设置", self.toggle_advanced, anchor="w")
        self.advanced_toggle.config(bg="#213E5C", fg=MINT, padx=18)
        self.advanced_toggle.pack(fill="x", padx=8, pady=3)
        self.advanced = frame(rail, NAV)
        for i, name in enumerate(("单关作战", "模型服务", "本机设备", "预防补位", "连续推关", "智能日常")):
            b = button(self.advanced, f"0{i + 1}    {name}", lambda n=name: self.show(n), anchor="w")
            b.config(pady=5, padx=18)
            b.pack(fill="x", padx=8, pady=2)
            self.menu[name] = b
        label(rail, "桌面版    v" + VERSION, 9, "#A6BED8").pack(
            side="bottom", padx=18, pady=22, anchor="w"
        )
        self.update_btn = button(rail, "检查更新", self.check_update)
        self.update_btn.config(bg="#213E5C", fg=MINT)
        self.update_btn.pack(side="bottom", fill="x", padx=15, pady=4)
        self.stop_btn = button(rail, "停止本地任务", self.abort)
        self.stop_btn.pack(side="bottom", fill="x", padx=15, pady=4)
        self.stop_btn.config(state="disabled", bg="#213E5C", fg=WHITE, disabledforeground="#7993AD")
        foot = frame(root, WHITE, padx=21, pady=10)
        foot.pack(side="bottom", fill="x")
        usage_button = button(foot, "用量与预算", lambda: ark_meter_ui.panel(self, sys.modules[__name__]))
        usage_button.config(pady=1, padx=9)
        usage_button.pack(side="right")
        memory = button(foot, "内存助手", self.memory_tool)
        memory.config(pady=1, padx=9)
        memory.pack(side="right", padx=(0, 8))
        self.indicator = label(foot, "●", 10, "#108168")
        self.indicator.pack(side="left")
        label(foot, "", 9, SUB, textvariable=self.status).pack(side="left", fill="x", expand=True, padx=8)
        area = frame(root, BG)
        area.pack(fill="both", expand=True)
        for name, title, hint, build in [
            (
                "单关作战",
                "单关作战",
                "暂无作业时点「开荒分析」查看路线。OS-10 可在分析页试用单局演习。",
                self.home_page,
            ),
            (
                "模型服务",
                "连接你的 AI",
                "选择服务商，填写自己的 API Key。模型 ID 可以从列表选，也可以直接填。",
                self.ai_page,
            ),
            (
                "本机设备",
                "连接本机 MAA",
                "首次打开自动识别。请核对安装目录和模拟器，确认可信后再自检或扫描。",
                self.device_page,
            ),
            (
                "预防补位",
                "险地后备",
                "按卡面填写首次部署费用。留空就不带该干员。后备也占编队名额。",
                self.rescue_page,
            ),
            (
                "连续推关",
                "连续推关与失败复盘",
                "主线险地首通   /   同章最多 10 关   /   先预检，确认后改动第四队并消耗理智",
                self.route_page,
            ),
            (
                "智能日常",
                "智能日常",
                "本机计划  /  任务完成后记录断点，失败时先核对消耗。定时由 Windows 任务计划执行。",
                self.build_daily,
            ),
            ("小白助手", "小白助手", "告诉小白你想做什么。涉及游戏操作时，小白会先和你核对。", self.build_pilot),
        ]:
            page = frame(area, BG, padx=24, pady=17)
            self.pages[name] = page
            label(page, title, 19, INK, True).pack(anchor="w")
            label(page, hint, 10, SUB).pack(anchor="w", pady=(3, 15))
            build(page)
        self.switch()
        for v in (self.stage, self.mode, *self.device.values(), *self.costs.values(), self.observe, self.pool, self.smart):
            v.trace_add("write", self.invalidate_plan)
        for v in (self.provider, self.key, self.base, self.model, self.goal, self.direct):
            v.trace_add("write", self.invalidate_advice)
        for v in (self.route_first, self.route_end, self.skip_story, self.retries, self.budget, *self.device.values(),
                  *self.costs.values(), self.observe, self.pool, self.smart):
            v.trace_add("write", self.route_invalidate)
        self.show("小白助手")
        root.after(120, self.poll)
        root.after(2000, self.meter_tick)
        root.protocol("WM_DELETE_WINDOW", self.close)

    def memory_tool(self):
        try:
            ark_memory.launch(jobs.HOME)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            messagebox.showerror("内存助手", "未能打开内存助手，请检查 .NET Framework 和程序文件。\n" + str(exc))

    def refresh_meter(self):
        try:
            self.usage.set(ark_meter_ui.summary(self.meter, self.meter.read()))
        except (ValueError, TypeError, KeyError):
            self.usage.set("用量记录异常，请检查用量与预算。")

    def meter_tick(self):
        if not self.closing:
            self.refresh_meter()
            self.root.after(2000, self.meter_tick)

    def build_daily(self, page):
        self.daily = ark_daily_ui.Panel(self, page, sys.modules[__name__])

    def build_pilot(self, page):
        self.pilot = ark_pilot_ui.Assistant(self, page, sys.modules[__name__])

    def toggle_advanced(self):
        if self.advanced.winfo_manager():
            self.advanced.pack_forget()
            self.advanced_toggle.config(text="＋ 高级设置")
        else:
            self.advanced.pack(fill="x", after=self.advanced_toggle)
            self.advanced_toggle.config(text="－ 高级设置")

    def show(self, name):
        if name != "小白助手" and not self.advanced.winfo_manager():
            self.toggle_advanced()
        for key, page in self.pages.items():
            page.pack_forget()
            active = key == name
            self.menu[key].config(bg="#234A6F" if active else NAV, fg=MINT if active else "#CDDEEF")
        self.pages[name].pack(fill="both", expand=True)
        if name == "智能日常" and not self.busy:
            self.daily.refresh()
        if name == "本机设备" and self.first_device and not self.busy:
            self.first_device = False
            self.detect_device(initial=True)

    def home_page(self, page):
        row = card(page)
        label(row, "关卡", 10, SUB).pack(side="left")
        entry(row, self.stage, width=11).pack(side="left", padx=(8, 12))
        combo(row, self.mode, jobs.MODES.values(), width=9).pack(side="left")
        button(row, "查作业站", lambda: self.prepare("find"), True).pack(side="right")
        button(row, "导入 JSON", lambda: self.prepare("files")).pack(side="right", padx=8)
        button(row, "试用示例", self.samples).pack(side="right")
        info = card(page, True)
        bar = frame(info)
        bar.pack(fill="x", pady=(0, 9))
        self.caption = label(bar, "候选作业", 12, INK, True)
        self.caption.pack(side="left")
        button(bar, "开荒分析", lambda: ark_scout_ui.open_panel(
            self.root, self.device_config().get("maa"), jobs.HOME / "scout", self.stage.get(), self.practice
        )).pack(side="left", padx=10)
        button(bar, "AI 推荐", self.recommend, True).pack(side="right")
        combo(bar, self.goal, ai.GOALS, width=10).pack(side="right", padx=10)
        label(bar, "", 10, SUB, textvariable=self.provider).pack(side="right")
        self.tree = ttk.Treeview(
            info,
            columns=("name", "members", "actions", "manual", "checks", "reserves"),
            show="headings",
            height=4,
            selectmode="browse",
        )
        for key, title, w in zip(
            self.tree["columns"],
            ("作业", "人数", "动作", "开技能", "待核对", "后备"),
            (220, 64, 64, 82, 80, 64),
            strict=True,
        ):
            self.tree.heading(key, text=title)
            self.tree.column(key, anchor="w" if key == "name" else "center", width=w, minwidth=44)
        self.tree.pack(fill="x")
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.details())
        self.detail = tk.Text(
            info,
            height=2,
            wrap="char",
            font=(FONT, 10),
            bg="#F6F9FD",
            fg=INK,
            bd=0,
            padx=13,
            pady=10,
            spacing1=3,
            spacing3=3,
        )
        scroller = ttk.Scrollbar(info, command=self.detail.yview)
        scroller.pack(side="right", fill="y", pady=(10, 0))
        self.detail.configure(yscrollcommand=scroller.set)
        self.detail.pack(fill="both", expand=True, pady=(10, 0))
        self.write(
            "快速上手\n点「试用示例」比较两份虚拟作业，无需连接游戏。\n使用自己的账号时，先到「本机设备」识别模拟器，扫描或导入干员库。"
        )
        self.bottom = frame(page, BG)
        self.bottom.pack(fill="x")
        self.run_button = button(self.bottom, "开始一局", self.run, True)
        self.run_button.pack(side="right")
        self.run_button.config(state="disabled")
        button(self.bottom, "查看作业", self.view).pack(side="right", padx=8)
        self.summary = label(self.bottom, "尚未预检    /    不会自动开战", 10, SUB)
        self.summary.pack(side="left")

    def practice(self, window, code, reply=None, resume=False):
        if code == "OS-10":
            return self.os10(window)
        if self.busy_check() or code not in ("OS-EX-2", "OS-EX-3", "OS-EX-5"):
            return
        device = "落雪防护装置" if code == "OS-EX-2" else "积雪固定装置"
        panel = tk.Toplevel(window)
        panel.title(code + " · 演习与复盘")
        panel.configure(bg=WHITE, padx=24, pady=20)
        panel.transient(window)
        panel.grab_set()
        label(panel, code + "   /   普通演习", 16, INK, True).pack(anchor="w")
        for line in (
            "先退出其他 MAA，在国服游戏打开本关普通详情页，保留「演习」按钮。",
            "左侧装置选「" + device + "」。预先选好队伍，前七位按以下顺序排列。",
            "德克萨斯 S1、圣聆初雪 S2、夜莺 S2、缄默德克萨斯 S3、",
            "逻各斯 S1、Mon3tr S1、塔露拉 S3。其余位置留空。",
            "请自行核对技能、顺序和练度。不会重组编队或改装置。",
            "可能消耗演习券。识别失败即停，请留意模拟器。",
        ):
            label(panel, line, 10, SUB).pack(anchor="w", pady=(8, 0))
        retry = tk.BooleanVar(panel, False)
        if resume:
            label(panel, "采用上次复盘建议，只演习一局。", 10, BLUE, True).pack(anchor="w", pady=15)
        else:
            tk.Checkbutton(
                panel,
                text="明确战败后调整本关作业，再演习一次（合计最多两局）",
                variable=retry,
                bg=WHITE,
                fg=INK,
                font=(FONT, 10, "bold"),
            ).pack(anchor="w", pady=15)

        def done(result):
            self.status.set(code + " 演习已结束，复盘已保存。")
            if reply:
                reply(result["info"])
                self.pilot.action("查看复盘", self.pilot.recap)
            else:
                messagebox.showinfo(code + " 演习复盘", result["info"])

        def start():
            if self.busy_check():
                return
            job = {
                **self.device_config(),
                "task": "practice",
                "code": code,
                "mode": "Exercise",
                "retry": retry.get(),
                "resume": resume,
            }
            if reply:
                panel.destroy()
                self.pilot.action()
                reply("正在核对游戏画面。识别通过后会开始演习，请先不要操作模拟器。")
            else:
                window.destroy()
            self.local(job, done)

        button(panel, "确认并开始演习", start, True).pack(side="right")
        button(panel, "取消", panel.destroy).pack(side="right", padx=8)

    def os10(self, window):
        if self.busy_check():
            return
        if not messagebox.askyesno(
            "OS-10 单局演习 · 实验功能",
            "确认已在国服 OS-10 普通演习的蓝色 PLAN 编队页。\n"
            "请按顺序放在前七位，核对技能后再继续。\n\n"
            "德克萨斯 S1、圣聆初雪 S2、夜莺 S2、缄默德克萨斯 S3、"
            "逻各斯 S1、Mon3tr S1、塔露拉 S3。\n\n"
            "请退出其他 MAA。仅运行一次，可能消耗演习券。不会改队、用药、碎石或重开。"
            "编队页不能核对关卡号，识别异常可能需要手动接管。\n\n"
            "已确认关卡、队伍和技能，开始这局演习吗？",
            parent=window, default="no"
        ):
            return
        window.destroy()
        def done(result):
            self.status.set("OS-10 演习已结束，请核对模拟器。")
            messagebox.showinfo("OS-10 演习", result["info"])
        self.local({**self.device_config(), "task":"os10", "code":"OS-10", "mode":"Exercise"}, done)

    def field(self, parent, title, var, act=None, mask=False):
        row = frame(parent)
        row.pack(fill="x", pady=6)
        label(row, title, 10, SUB, width=12).pack(side="left")
        if act:
            button(row, *act).pack(side="right", padx=(10, 0))
        widget = entry(row, var, mask)
        widget.pack(side="left", fill="x", expand=True)
        return widget

    def ai_page(self, page):
        pane = card(page)
        quick = frame(pane)
        quick.pack(fill="x", pady=(0, 10))
        self.quick = {}
        for name in ai.MODELS:
            b = button(quick, name, lambda n=name: self.switch(n))
            b.pack(side="left", padx=(0, 7))
            self.quick[name] = b
        providers = combo(quick, self.provider, ai.PRESETS, width=22)
        providers.pack(side="right")
        providers.bind("<<ComboboxSelected>>", lambda _: self.switch())
        self.url_entry = self.field(pane, "API 地址", self.base)
        self.field(pane, "API Key", self.key, ("清空", lambda: self.key.set("")), True)
        r = frame(pane)
        r.pack(fill="x", pady=6)
        label(r, "模型 ID", 10, SUB, width=12).pack(side="left")
        button(r, "读取模型", self.list_models).pack(side="right", padx=(10, 0))
        self.model_combo = combo(r, self.model, (), edit=True)
        self.model_combo.pack(fill="x", expand=True)
        tk.Checkbutton(
            pane,
            text="直连模型服务，不使用系统 HTTP 代理",
            variable=self.direct,
            font=(FONT, 9),
            fg=INK,
            bg=WHITE,
            activebackground=WHITE,
        ).pack(anchor="w")
        self.api_hint = label(pane, "", 9, SUB, wraplength=653, justify="left")
        self.api_hint.pack(anchor="w", pady=(5, 0))
        self.base.trace_add("write", lambda *_: self.key.set(""))
        tips = card(page)
        label(tips, "发送前请核对服务地址", 11, INK, True).pack(anchor="w")
        label(
            tips,
            "密钥仅在本次窗口中使用，切换服务或修改地址会清空。读取模型会向所填地址发送密钥。\nAPI 可能计费。对话发送输入和上个目标，推荐发送关卡、目标与统计，不上传干员库或截图。",
            10,
            SUB,
            justify="left",
            wraplength=660,
        ).pack(anchor="w", pady=10)
        actions = frame(tips)
        actions.pack(fill="x")
        button(actions, "测试连接", self.test_api, True).pack(side="left")
        button(actions, "返回作战台", lambda: self.show("单关作战")).pack(side="left", padx=9)
        self.api_info = label(actions, "", 10, BLUE)
        self.api_info.pack(side="left", fill="x", expand=True)

    def switch(self, name=None):
        if name:
            self.provider.set(name)
        name = self.provider.get()
        self.base.set(ai.PRESETS[name][1])
        models = ai.MODELS.get(name, ())
        self.model_combo.config(values=models)
        self.direct.set(name in ai.MODELS)
        self.model.set(models[0] if models else "")
        for k, b in self.quick.items():
            b.config(bg=BLUE if k == name else PANEL, fg=WHITE if k == name else INK)
        self.api_info.config(text="")
        self.api_hint.config(
            text={
                "DeepSeek": "官方接口   /   可点「读取模型」获取账号可见的模型 ID，选择对话模型。",
                "Kimi": "月之暗面国内开放平台   /   使用开放平台的 API Key。海外版可修改地址。",
                "Qwen · 通义千问": "阿里云百炼北京地域   /   其他地域或业务空间请粘贴对应的完整兼容地址，通常以 /compatible-mode/v1 结尾。",
            }.get(name, "请核对地址。兼容接口可填基础地址或完整的 /chat/completions 路径。")
        )

    def device_page(self, page):
        pane = card(page)
        for k, title in [
            ("maa", "MAA 目录"),
            ("adb", "ADB 程序"),
            ("address", "模拟器地址"),
            ("box", "干员库 JSON"),
        ]:
            if k == "address":
                row = frame(pane)
                row.pack(fill="x", pady=6)
                label(row, title, 10, SUB, width=12).pack(side="left")
                button(row, "自动识别", self.detect_device, True).pack(side="right", padx=(10, 0))
                self.address_combo = combo(row, self.device[k], (), edit=True)
                self.address_combo.pack(fill="x", expand=True)
            else:
                self.field(pane, title, self.device[k], ("选择", lambda n=k: self.browse(n)))
        bar = frame(pane)
        bar.pack(fill="x", pady=(12, 0))
        button(bar, "保存设备", self.save_device, True).pack(side="left")
        button(bar, "离线自检", lambda: self.device_task("probe")).pack(side="left", padx=9)
        button(bar, "扫描干员", lambda: self.device_task("scan")).pack(side="left")
        button(bar, "连接诊断", lambda: self.device_task("diagnose")).pack(side="left", padx=9)
        button(bar, "打开数据目录", lambda: os.startfile(jobs.HOME)).pack(side="right")
        pane = card(page)
        heading = frame(pane)
        heading.pack(fill="x")
        label(heading, "第一次使用", 11, INK, True).pack(side="left")
        button(heading, "返回作战台", lambda: self.show("单关作战")).pack(side="right")
        label(
            pane,
            "1    自动读取 MAA 的连接配置和本机在线设备。多开时从地址列表选择，核对后保存。\n2    没识别到？选含 MaaCore.dll 和 resource 的目录再点自动识别，也可以手动填。\n3    简中官服游戏停在首页，关闭其他自动化任务，扫描干员或导入自己的 operbox.json。\n4    回到单关作战。可以用作业站查询，也可以一次导入多份完整作业。",
            10,
            SUB,
            justify="left",
            wraplength=685,
        ).pack(anchor="w", pady=(8, 3))

    def rescue_page(self, page):
        pane = card(page)
        for (name, var), skill in zip(
            self.costs.items(),
            ("医疗  /  S2", "重装  /  S2", "重装  /  S1", "快速复活  /  S3", "快速复活  /  S2"),
            strict=True,
        ):
            r = frame(pane)
            r.pack(fill="x", pady=2)
            label(r, name, 10, INK, True, width=18).pack(side="left")
            label(r, skill, 10, SUB, width=22).pack(side="left")
            entry(r, var, width=8).pack(side="left")
            label(r, "首次费用", 9, SUB).pack(side="left", padx=10)
        tk.Checkbutton(
            pane,
            text="只观察补位建议，主作业仍会实战、改动第四队并消耗理智",
            variable=self.observe,
            font=(FONT, 10),
            fg=INK,
            bg=WHITE,
            activebackground=WHITE,
        ).pack(anchor="w", pady=(9, 0))
        for text, var in (
            ("智能挑选 · 从已填费用的人选里选至多两名，无法适配时仍按主作业出战", self.pool),
            ("险地技能 · 塔露拉 S3 等适配技能就绪即开，保留手动时序，详见预检", self.smart),
        ):
            tk.Checkbutton(pane, text=text, variable=var, font=(FONT, 10), fg=INK,
                           bg=WHITE, activebackground=WHITE).pack(anchor="w")
        note = card(page)
        label(
            note,
            "补位仅用于 17-7、17-9、17-10、17-11、17-12、17-13、17-15、17-17 的险地首通。\n需要固定镜头、最后一步摆完挂机、后备已精二且有合适落点。改动后请重新预检。",
            10,
            SUB,
            justify="left",
            wraplength=665,
        ).pack(anchor="w")
        actions = frame(page, BG)
        actions.pack(fill="x")
        button(actions, "重置设置", self.reset_rescue).pack(side="left")
        button(actions, "连续推关", lambda: self.show("连续推关")).pack(side="left", padx=8)
        button(actions, "返回作战台", lambda: self.show("单关作战"), True).pack(side="right")

    def route_page(self, page):
        pane = card(page)
        line = frame(pane)
        line.pack(fill="x")
        for text, var, width in (("起始关", self.route_first, 8), ("结束关", self.route_end, 8),
                                 ("每关重试", self.retries, 3), ("理智上限", self.budget, 5)):
            label(line, text, 10, SUB).pack(side="left", padx=(0, 5))
            widget = combo(line, var, ("0", "1", "2"), 3) if var is self.retries else entry(line, var, width=width)
            widget.pack(side="left", padx=(0, 14))
        options = frame(pane)
        options.pack(fill="x", pady=(8, 0))
        tk.Checkbutton(options, text="自动跳过战后剧情", variable=self.skip_story, font=(FONT, 10),
                       fg=INK, bg=WHITE, activebackground=WHITE).pack(side="left")
        label(options, "结束关留空只打一关。失败按全额计预算，不用药、不碎石。", 9, SUB).pack(side="left", padx=8)
        actions = frame(pane)
        actions.pack(fill="x", pady=(10, 0))
        button(actions, "查询并预检", lambda: self.prepare_route(False), True).pack(side="left")
        button(actions, "导入多关 JSON", lambda: self.prepare_route(True)).pack(side="left", padx=8)
        button(actions, "后备与技能", lambda: self.show("预防补位")).pack(side="left")
        button(actions, "打开记录", lambda: os.startfile(jobs.HOME)).pack(side="right")
        pane = card(page, True)
        bar = frame(pane)
        bar.pack(fill="x")
        label(bar, "阵容与复盘", 11, INK, True).pack(side="left")
        self.route_start = button(bar, "启动队列", self.run_route, True)
        self.route_start.pack(side="right")
        self.route_start.config(state="disabled")
        button(bar, "AI 失败复盘", lambda: ark_meter_ui.review(self, jobs.HOME)).pack(side="right", padx=8)
        self.route_text = tk.Text(pane, wrap="char", height=4, bg=BG, fg=INK, relief="flat",
                                  font=(FONT, 10), padx=12, pady=10, spacing2=3)
        scroll = ttk.Scrollbar(pane, command=self.route_text.yview)
        scroll.pack(side="right", fill="y", pady=(10, 0))
        self.route_text.config(yscrollcommand=scroll.set)
        self.route_text.pack(fill="both", expand=True, pady=(10, 0))
        self.route_write(
            "先在「本机设备」核对模拟器、MAA 和干员库。填写起止关，再查询或导入各关作业。\n\n"
            "每关第一套阵容先上。确认失败后，根据动作进度、掉血和后备记录换一套不同阵容。"
            "没有新阵容就停。通过后只点地图上能核对的下一关。\n\n"
            "勾选后仅跳过核实为本关「行动后」的剧情。需要手动处理时请停在结算页，最多等 3 分钟。\n"
            "运行期间请勿切号或操作模拟器。"
        )

    def route_write(self, text):
        self.route_text.config(state="normal")
        self.route_text.delete("1.0", "end")
        self.route_text.insert("1.0", text)
        self.route_text.config(state="disabled")

    def route_settings(self):
        if not self.budget.get().strip().isascii() or not self.budget.get().strip().isdigit():
            raise ValueError("请输入 1 到 999 的整数理智上限。")
        settings = dict(self.inputs("Adverse"), code=self.route_first.get().strip().upper(), end=self.route_end.get().strip(),
                        retries=int(self.retries.get()), budget=int(self.budget.get()), skip_story=self.skip_story.get())
        route.limits(settings["retries"], settings["budget"])
        route.stages(settings["code"], settings["end"])
        return settings

    def route_invalidate(self, *_):
        if self.route_data is not None:
            self.route_data = None
            self.route_start.config(state="disabled")
            self.route_write("设置已改变，请重新预检队列。")

    def route_task(self, action, callback):
        def background():
            ticket = self.sequence
            def emit(text):
                self.events.put((ticket, "progress", text))
            def call(job, progress):
                if self.stop.is_set():
                    raise ValueError("队列已停止。")
                return launch_worker(job, progress, self.stop)
            return action(call, emit)
        self.route_running = True
        def finished(data):
            self.route_running = False
            callback(data)
        self.submit("正在处理险地队列…", background, finished, local=True)

    def prepare_route(self, files, goal=None, overrides=None):
        if self.busy_check():
            return
        try:
            baseline = self.route_settings()
            settings = dict(baseline, **(overrides or {}))
        except ValueError as e:
            messagebox.showwarning("请检查队列", str(e))
            return
        if not settings["maa"] or not (settings["box"] or jobs.BOX.is_file()):
            self.show("本机设备")
            self.status.set("请先确认 MAA 和干员库。")
            return
        paths = filedialog.askopenfilenames(filetypes=[("各关完整作业", "*.json")]) if files else []
        if files and not paths:
            return
        self.route_invalidate()
        self.route_write("逐关加载本机 MaaCore 预检。不会开战。")
        def ready(queue):
            try:
                same = self.route_settings() == baseline
            except ValueError:
                same = False
            if not same:
                self.route_write("设置已改变，请重新预检。")
                self.status.set("队列预检结果已失效。")
                return
            if goal:
                for _, rows in queue:
                    rows.sort(key=lambda r: pilot.rank(r, goal))
            self.route_baseline = baseline
            self.route_data = settings, queue
            lines = []
            for code, rows in queue:
                extra = min(len(rows) - 1, settings["retries"])
                lines.append(f"{code}   ·   最多 {extra+1} 局" + ("   ·   无替换阵容" if not extra else ""))
                for i, row in enumerate(rows if extra else rows[:1]):
                    lines.append(("首选" if not i else "备选") + "   " + row["title"] + "   " + row["team"])
                    if row["notes"]:
                        lines.append(row["notes"])
                lines.append("")
            if overrides:
                lines.insert(0, "本次队列独立启用适配技能与后备策略，单关设置保持不变。")
            self.route_write("\n".join(lines))
            self.route_start.config(state="normal")
            self.status.set(f"{len(queue)} 关预检通过，请检查阵容、后备和技能后再开战。")
        self.route_task(lambda call, emit: route.prepare(settings, paths, call, emit), ready)

    def run_route(self):
        if self.busy_check() or not self.route_data:
            return
        settings, queue = self.route_data
        if self.route_baseline != self.route_settings():
            self.route_invalidate()
            return
        count = sum(min(len(rows), settings["retries"] + 1) for _, rows in queue)
        note = ("只观察后备，不拖卡。" if settings["observe"] else
                "允许按预检自动补位。" if settings["rescue"] else "未配置后备。")
        if settings["smart"]:
            note += "允许预检标出的技能就绪即开。"
        note += ("\n允许自动跳过核实为本关「行动后」的剧情。" if settings["skip_story"]
                 else "\n不自动跳过剧情。提示时请手动处理并停在结算页。")
        if not messagebox.askyesno(
            "确认险地队列",
            f"{queue[0][0]} 至 {queue[-1][0]}，共 {len(queue)} 关，最多 {count} 局。\n"
            f"每关最多重试 {settings['retries']} 次，合计预算 {settings['budget']} 理智。\n\n"
            f"{note}\n确认失败才换阵容。实战修改第四队并消耗理智，不自动补充。\n\n"
            "请核对全部候选，将游戏停在首关红色险地详情页，关闭其他控制程序。确认启动？",
            default="no",
        ):
            return
        self.route_invalidate()
        self.route_write("正在执行已确认的队列，请看底部进度。可用左下角停止本地任务。")
        def done(report):
            self.route_write(report)
            self.status.set(report.splitlines()[0])
            messagebox.showinfo("队列结束", report.splitlines()[0])
        self.route_task(lambda call, emit: route.execute(settings, queue, call, emit, self.stop, jobs.HOME), done)

    def reset_rescue(self):
        for var in self.costs.values():
            var.set("")
        self.observe.set(False)
        self.smart.set(False)
        self.pool.set(False)

    def detect_device(self, initial=False):
        if self.busy_check():
            return
        current = self.device_config()
        result, addresses, message = discover.detect(current)
        self.address_combo.config(values=addresses)
        if initial and current["address"]:
            if current["address"] not in addresses:
                self.address_combo.config(values=[current["address"], *addresses])
            if current["maa"] and current["adb"]:
                if addresses and current["address"] not in addresses:
                    self.status.set("已保留原地址。检测到其他地址，可点自动识别或从下拉框切换。")
                else:
                    self.status.set("已读取上次保存的设备。如需切换，可点自动识别或从下拉框选择。")
                return
        if len(addresses) > 1 and not initial:
            result["address"] = ""
        for k, value in result.items():
            if current[k] != value and not (initial and current[k]):
                self.device[k].set(value)
        self.status.set(message)
        if len(addresses) > 1:
            self.address_combo.focus_set()

    def browse(self, k):
        path = (
            filedialog.askdirectory()
            if k == "maa"
            else filedialog.askopenfilename(
                filetypes=[("ADB", "*adb.exe")] if k == "adb" else [("干员库", "*.json")]
            )
        )
        if path:
            self.device[k].set(path)

    def device_config(self):
        return {k: v.get().strip() for k, v in self.device.items()}

    def save_device(self):
        jobs.ark.save(SETTINGS, self.device_config())
        self.status.set("设备路径已保存在本机。模型配置和密钥不会写入文件。")

    def config(self):
        return ai.Config(
            ai.PRESETS[self.provider.get()][0],
            self.base.get().strip(),
            self.model.get().strip(),
            self.key.get().strip(),
            self.direct.get(), self.meter,
        )

    def busy_check(self):
        if self.busy:
            messagebox.showinfo("正在处理", "请等当前任务结束后再操作。")
        return self.busy

    def check_update(self):
        if self.busy_check():
            return

        def ready(release):
            if release is None:
                self.status.set("当前版本已是最新稳定版。")
                messagebox.showinfo("检查更新", f"当前版本 v{VERSION}，已经是最新稳定版。")
                return
            self.status.set("可更新到 v" + release.version)
            program = Path(sys.executable)
            if (
                not getattr(sys, "frozen", False)
                or program.name.lower() != updates.EXE.lower()
                or not release.url
            ):
                if messagebox.askyesno(
                    "发现新版本", f"发现 v{release.version}。当前安装需要手动更新，打开 GitHub 发布页吗？"
                ):
                    webbrowser.open(release.page)
                return
            if not messagebox.askyesno(
                "更新小白方舟助手",
                f"v{VERSION}  →  v{release.version}    约 {release.size / 1048576:.1f} MB\n\n"
                "从项目 GitHub 下载并核对补丁，替换程序和说明文件。旧文件备份在原目录。"
                "更新成功后窗口会关闭，请手动重新打开。设备设置与干员库会保留，密钥需重新填写。\n\n现在更新吗？",
                default="no",
            ):
                return

            def installed(backup):
                messagebox.showinfo(
                    "补丁已安装",
                    f"已更新到 v{release.version}。\n旧版保存在 {backup}。\n请重新双击 XiaobaiArk.exe。",
                )
                self.key.set("")
                self.closing = True
                self.root.destroy()

            self.submit(
                "正在校验和安装补丁，请勿关闭窗口…",
                lambda: updates.install(program.parent, VERSION, release),
                installed,
                update=True,
            )

        self.submit("正在查询 GitHub 稳定版…", lambda: updates.latest(VERSION), ready, update=True)

    def invalidate_plan(self, *_):
        if self.rows and not self.demo and self.snapshot != self.inputs():
            self.clear_rows()
            self.write("设置已经改变。请重新查询或导入作业，以便核对当前关卡、阵容和后备。")
            self.status.set("旧预检已清除，请重新预检。")

    def invalidate_advice(self, *_):
        if self.rows and self.recommendation is not None:
            self.recommendation = None
            self.details()
            self.status.set("偏好或服务已变更，旧推荐已清除。")

    def submit(self, message, func, done, local=False, update=False):
        self.busy = True
        self.operation = "local" if local else "update" if update else "model"
        self.sequence += 1
        ticket = self.sequence
        self.stop.clear()
        self.status.set(message)
        self.indicator.config(fg=BLUE)
        self.stop_btn.config(
            state="disabled" if update else "normal",
            text="停止等待" if self.operation == "model" else "停止本地任务",
        )

        def task():
            try:
                value = func()
                self.events.put((ticket, "done", (done, value)))
            except Exception as exc:  # noqa: BLE001  后台任务统一转为 UI 状态
                msg = (
                    str(exc)
                    if local or isinstance(exc, ai.AdvisorError)
                    else "请求失败，请检查网络或服务设置。"
                )
                if update:
                    msg = (
                        str(exc)
                        if isinstance(exc, ValueError)
                        else "更新失败，请检查安装目录权限或从 GitHub 发布页手动下载。"
                    )
                self.events.put((ticket, "error", msg))

        threading.Thread(target=task, daemon=True).start()

    def finish_busy(self):
        self.refresh_meter()
        self.busy = False
        self.operation = ""
        self.indicator.config(fg="#108168")
        self.stop_btn.config(state="disabled", text="停止本地任务")

    def poll(self):
        try:
            while True:
                ticket, kind, value = self.events.get_nowait()
                if ticket != self.sequence:
                    continue
                if kind == "progress":
                    self.status.set(value)
                    continue
                was_update = self.operation == "update"
                self.finish_busy()
                if kind == "error":
                    self.status.set(value.split("\n")[0][:82])
                    if getattr(self, "route_running", False):
                        self.route_running = False
                        self.route_write(value)
                    if was_update:
                        if messagebox.askyesno("更新未完成", value + "\n\n打开 GitHub 发布页吗？"):
                            webbrowser.open(updates.ROOT)
                    else:
                        messagebox.showwarning("未完成", value)
                else:
                    callback, data = value
                    callback(data)
        except queue.Empty:
            pass
        finally:
            if not self.closing:
                self.root.after(120, self.poll)

    def abort(self):
        if self.operation == "model":
            self.sequence += 1
            self.finish_busy()
            self.status.set("已停止等待。已发出的 API 请求仍可能计费，迟到的回复会被丢弃。")
        elif self.operation == "local" and messagebox.askyesno(
            "停止本地任务", "立即结束当前任务？已发生的操作和消耗无法撤销，请手动接管游戏。"
        ):
            self.stop.set()

    def close(self):
        if self.operation == "update":
            messagebox.showinfo("正在更新", "请等待本次更新操作完成。")
            return
        if self.operation == "local":
            self.abort()
            return
        self.closing = True
        self.key.set("")
        self.root.destroy()

    def local(self, job, done):
        def run():
            return launch_worker(
                job, lambda s: self.events.put((self.sequence, "progress", s)), self.stop
            )

        self.submit("正在启动独立的本地任务…", run, done, True)

    def device_task(self, kind):
        if self.busy_check():
            return
        if kind == "diagnose" and not messagebox.askyesno(
            "连接诊断", "确认本机 MAA 和 ADB 路径可信，退出 MAA，并让游戏停在首页。"
            "将连接模拟器检查画面和触控配置，不发送点击，不开战。继续吗？", default="no"
        ):
            return
        if kind == "scan" and not messagebox.askyesno(
            "扫描干员", "请将游戏停在首页。扫描会操作模拟器，成功后替换桌面版的干员库。继续吗？"
        ):
            return

        def done(result):
            if "box" in result:
                self.device["box"].set(result["box"])
                self.save_device()
            self.status.set(result["info"])

        self.local({"task": kind, **self.device_config()}, done)

    def api(self, kind):
        if self.busy_check():
            return
        self.api_info.config(text="")
        cfg = self.config()
        try:
            check = ai.Config(cfg.protocol, cfg.base, "list", cfg.key) if kind == "list" else cfg
            host = urlsplit(check.endpoint()).netloc
        except ai.AdvisorError as exc:
            messagebox.showinfo("检查模型服务", str(exc))
            return
        desc = "读取模型列表" if kind == "list" else "发送一条简短的测试消息，可能计费"
        if not messagebox.askyesno("确认服务", f"将向 {host} 发送鉴权信息并{desc}。继续吗？"):
            return

        def done(result):
            if cfg != self.config():
                self.status.set("设置已更改，本次结果已丢弃。")
                return
            if kind == "list":
                self.model_combo.config(values=result)
                if cfg.model not in result:
                    self.model.set("")
                text = f"已读取 {len(result)} 个模型，请从下拉框选对话模型。"
            else:
                text = "连接成功，模型已返回文本。"
            self.status.set(text)
            self.api_info.config(text=text)

        self.submit(
            "正在连接 " + host,
            lambda: ai.available(cfg) if kind == "list" else ai.ask(cfg, "只回复 OK。"),
            done,
        )

    def test_api(self):
        self.api("test")

    def list_models(self):
        self.api("list")

    def recommend(self):
        if self.busy_check():
            return
        if not self.rows:
            messagebox.showinfo("准备候选", "请先点试用示例、查询作业站或导入作业。")
            return
        cfg = self.config()
        try:
            host = urlsplit(cfg.endpoint()).netloc
            s = self.snapshot
            if not self.demo and s != self.inputs():
                raise ValueError("设置已变更，请重新预检。")
            prompt = ai.prompt_for(s["code"], s["mode"], self.goal.get(), self.rows)
        except ai.AdvisorError as exc:
            self.show("模型服务")
            self.status.set(str(exc))
            return
        except ValueError as exc:
            messagebox.showinfo("预检", str(exc))
            return
        count = len(self.rows)
        goal = self.goal.get()
        if not messagebox.askyesno(
            "确认发送",
            f"服务地址   {host}\n模型   {cfg.model}\n\n发送 {s['code']} 的模式、目标和 {count} 份候选的数字统计。不会发送名字、作业文件或截图。可能产生 API 费用。继续吗？",
        ):
            return

        def done(reply):
            if cfg != self.config() or self.goal.get() != goal or (not self.demo and self.inputs() != s):
                self.status.set("设置已更改，未采用模型建议。")
                return
            i, reason, risk = reply
            self.recommendation = (str(i), reason, risk)
            self.tree.selection_set(str(i))
            self.tree.see(str(i))
            self.details()
            self.status.set("AI 建议已标出，可以手动改选。没有启动游戏。")

        self.submit("模型正在比较候选作业…", lambda: ai.decide(cfg, prompt, count), done)

    def inputs(self, mode=None):
        mode = mode or next(k for k, v in jobs.MODES.items() if v == self.mode.get())
        costs = (
            [[k, v.get().strip()] for k, v in self.costs.items() if v.get().strip()]
            if mode == "Adverse"
            else []
        )
        return {
            **self.device_config(),
            "code": self.stage.get().strip().upper(),
            "mode": mode,
            "rescue": costs,
            "observe": self.observe.get() and mode == "Adverse",
            "pool": self.pool.get() and mode == "Adverse",
            "smart": self.smart.get() and mode == "Adverse",
        }

    def prepare(self, kind, goal=None):
        if self.busy_check():
            return
        snapshot = self.inputs()
        if not snapshot["maa"] or not (snapshot["box"] or jobs.BOX.is_file()):
            self.show("本机设备")
            self.status.set("请先选择 MAA 目录并扫描干员，或选择已有的干员库。")
            return
        paths = (
            filedialog.askopenfilenames(filetypes=[("完整 MAA 作业", "*.json")])
            if kind == "files"
            else []
        )
        if kind == "files" and not paths:
            return
        self.clear_rows()

        def ready(result):
            if snapshot != self.inputs():
                self.write("预检期间设置有变动，请重新查询或导入。")
                self.status.set("已忽略旧设置的预检结果。")
                return
            if goal:
                result["rows"].sort(key=lambda r: pilot.rank(r, goal))
            self.load_rows(result["rows"], snapshot)
            if result["skipped"]:
                self.status.set(f"已通过 {len(self.rows)} 份，另有 {len(result['skipped'])} 份不匹配。")

        self.local({**snapshot, "task": kind, "paths": paths}, ready)

    def clear_rows(self):
        self.rows = []
        self.recommendation = None
        self.tree.delete(*self.tree.get_children())
        self.run_button.config(state="disabled")
        self.caption.config(text="候选作业")
        self.summary.config(text="尚未预检    /    不会自动开战")
        self.write("正在准备作业…")

    def samples(self):
        if not self.busy_check():
            self.load_rows(sample_rows(), {"code": "17-9", "mode": "Demo"})

    def load_rows(self, rows, snapshot):
        self.clear_rows()
        self.rows, self.snapshot = rows, snapshot
        self.demo = snapshot["mode"] == "Demo"
        for i, row in enumerate(rows):
            st = row["stats"]
            self.tree.insert(
                "",
                "end",
                iid=str(i),
                values=[
                    row["title"],
                    *[st[k] for k in ("members", "actions", "manual", "checks", "reserves")],
                ],
            )
        self.caption.config(
            text="示例 · 17-9" if self.demo else f"{snapshot['code']}  /  {jobs.MODES[snapshot['mode']]}"
        )
        self.run_button.config(state="disabled" if self.demo else "normal")
        self.summary.config(
            text="演示数据    /    无法开战"
            if self.demo
            else (
                "仅观察补位    /    实战"
                if snapshot["observe"]
                else f"本地预检通过    /    {len(rows)} 份"
            )
        )
        self.tree.selection_set("0")
        self.details()
        self.status.set("候选已就绪，点击 AI 推荐或手动选择。")

    def selected(self):
        sel = self.tree.selection()
        return self.rows[int(sel[0])] if sel else None

    def write(self, text):
        self.detail.config(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("1.0", text)
        self.detail.config(state="disabled")

    def details(self):
        r = self.selected()
        if not r:
            return
        info = []
        if self.recommendation and self.recommendation[0] == self.tree.selection()[0]:
            _, reason, risk = self.recommendation
            info.extend(["AI 推荐    " + reason, "开战前核对    " + risk])
        info.append("编队    " + r["team"])
        if r["notes"]:
            info.append(r["notes"])
        if r.get("guide"):
            info.append("作业原文    " + r["guide"])
        self.write("\n".join(info))

    def view(self):
        r = self.selected()
        if not r or self.demo:
            messagebox.showinfo("本地作业", "请先预检真实作业。演示数据只有统计摘要。")
            return
        try:
            content = Path(r["file"]).read_text("utf-8")
        except (OSError, UnicodeError):
            self.clear_rows()
            self.write("作业副本已移走或无法读取，请重新预检。")
            self.status.set("原候选已失效。")
            return
        win = tk.Toplevel(self.root)
        win.title("完整作业副本  /  " + r["title"])
        text = tk.Text(win, wrap="char", font=("Consolas", 10))
        text.pack(fill="both", expand=True)
        text.insert("1.0", content)
        text.config(state="disabled")

    def run(self):
        row = self.selected()
        if self.busy_check() or self.demo or not row:
            return
        data = self.inputs()
        if self.snapshot != data:
            messagebox.showwarning("设置已变更", "请重新预检作业。")
            return
        kind = data["mode"]
        note = (
            "请停在尚未通过的红色险地详情页。会改动第四队并消耗理智。"
            if kind == "Adverse"
            else "请自行核对关卡并按作业配好队，停在编队页。这里只能识别模式。"
            + ("将消耗演习券。" if kind == "Exercise" else "实战会消耗理智。")
        )
        if data["smart"]:
            note += "\n按预检启用适配技能就绪即开。"
        if row["stats"]["reserves"]:
            note += "\n" + (
                "仅记录补位建议，主作业照常实战。" if data["observe"] else "允许按设置自动部署后备。"
            )
        if not messagebox.askyesno(
            "确认启动一局",
            f"{data['code']}    {jobs.MODES[kind]}    {row['title']}\n\n{row['team']}\n\n{note}\n请确认已查看作业并关闭其他控制程序。只打一局，不自动补充理智。",
            default="no",
        ):
            return

        def done(result):
            self.status.set(result["info"])
            self.run_button.config(state="disabled")
            messagebox.showinfo("本局结束", result["info"])

        self.local({**data, "task": "run", "row": row}, done)


def main():
    if sys.argv[1:] == ["--daily-prepare"]:
        import ark_schedule
        raise SystemExit(ark_schedule.prepare())
    if sys.argv[1:] == ["--daily-auto"]:
        raise SystemExit(daily.scheduled(launch_worker))
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        jobs.worker(sys.argv[2])
        return
    handle = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\XiaobaiArkDesktop")
    if not handle or ctypes.windll.kernel32.GetLastError() == 183:
        messagebox.showinfo("小白方舟助手", "已有一个窗口正在运行。")
        return
    root = tk.Tk()
    app = App(root)
    if sys.argv[1:] == ["--devices"]:
        app.show("本机设备")
    elif sys.argv[1:] == ["--route"]:
        app.show("连续推关")
    elif sys.argv[1:] == ["--daily"]:
        app.show("智能日常")
    root.mainloop()


if __name__ == "__main__":
    main()

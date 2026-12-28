"""智能日常页面。"""
from pathlib import Path
import os
import sys
import ark_schedule
import tkinter as tk
from tkinter import messagebox, filedialog, ttk

import ark_daily as d
import ark_materials as materials


class Panel:
    def __init__(self, app, page, ui):
        self.app, self.ui = app, ui
        self.saved = d.read(d.PROFILE, {})
        self.catalog = self.saved.get("catalog", "")
        self.configured = self.saved.get("device", {})
        self.tasks = {}
        self.monitor = tk.BooleanVar(value=self.saved.get("enabled", False))
        self.event = tk.BooleanVar(value=self.saved.get("event", False))
        self.stage = tk.StringVar(value=self.saved.get("stage", ""))
        self.limit = tk.StringVar(value=str(self.saved.get("limit", 40)))
        pane = ui.card(page)
        line = ui.frame(pane)
        line.pack(fill="x")
        for name, label in d.LABEL.items():
            on = name in self.saved.get("tasks", ["StartUp", "Recruit", "Infrast", "Mall", "Award"])
            var = self.tasks[name] = tk.BooleanVar(value=on or name == "StartUp")
            tk.Checkbutton(line, text=label, bg="white", fg=ui.INK, activebackground="white",
                           font=(ui.FONT, 10), variable=var,
                           state="disabled" if name == "StartUp" else "normal").pack(side="left", padx=(0, 6))
        line = ui.frame(pane)
        line.pack(fill="x", pady=(8, 0))
        ui.label(line, "日常关卡", 10, ui.SUB).pack(side="left")
        self.stage_input = ui.entry(line, self.stage, width=9)
        self.stage_input.pack(side="left", padx=8)
        self.event.trace_add("write", self.stage_enabled)
        self.stage_enabled()
        tk.Checkbutton(line, text="优先活动", variable=self.event, font=(ui.FONT, 9), bg="white").pack(side="left")
        ui.label(line, "每日上限", 10, ui.SUB).pack(side="left", padx=(16, 6))
        ui.entry(line, self.limit, width=4).pack(side="left")
        ui.label(line, "局", 10, ui.SUB).pack(side="left", padx=4)
        tk.Checkbutton(line, text="允许定时执行", variable=self.monitor, font=(ui.FONT, 10),
                       bg="white", activebackground="white").pack(side="right")
        pane = ui.card(page, True)
        line = ui.frame(pane)
        line.pack(fill="x")
        ui.button(line, "养成需求", self.growth).pack(side="left")
        ui.button(line, "材料规划", self.preview).pack(side="left", padx=7)
        ui.button(line, "今日战报", self.refresh).pack(side="left")
        ui.button(line, "历史记录", self.history).pack(side="right")
        ui.label(pane, "目标库存，每行一项，如「固源岩 100 1-7」。有目标时只刷指定关，省略关卡仅计算缺口。",
                 9, ui.SUB).pack(anchor="w", pady=(6, 4))
        self.text = tk.Text(pane, height=3, bg=ui.BG, relief="flat", font=(ui.FONT, 10), padx=8, pady=4)
        self.text.pack(fill="x")
        self.text.insert("1.0", self.saved.get("targets", ""))
        self.output = tk.Text(pane, height=2, wrap="char", relief="flat", bg="white", fg=ui.INK,
                              font=(ui.FONT, 10), spacing1=2)
        scroll = ttk.Scrollbar(pane, command=self.output.yview)
        scroll.pack(side="right", fill="y", pady=(9, 0))
        self.output.config(yscrollcommand=scroll.set)
        self.output.pack(fill="both", expand=True, pady=(9, 0))
        line = ui.frame(page, ui.BG)
        line.pack(fill="x")
        ui.button(line, "保存日常", self.save).pack(side="left")
        ui.button(line, "停止托管", self.stop).pack(side="left", padx=7)
        ui.button(line, "定时管理", self.manage).pack(side="left")
        ui.button(line, "执行 / 续跑", self.start, True).pack(side="right")
        self.write("没有计划时先到本机设备核对路径。任务运行期间不要启动 MAA 或手动操作模拟器。")

    def write(self, text):
        self.output.config(state="normal")
        self.output.delete("1.0", "end")
        self.output.insert("1.0", text)
        self.output.config(state="disabled")

    def device(self):
        values = self.app.device_config()
        return values if values.get("maa") else self.configured

    def stage_enabled(self, *_):
        self.stage_input.configure(state="disabled" if self.event.get() else "normal")
        if self.event.get():
            self.tasks["Fight"].set(True)

    def profile(self):
        p = dict(tasks=[k for k, v in self.tasks.items() if v.get()], device=self.device(),
                 stage="" if self.event.get() else self.stage.get().strip(), limit=int(self.limit.get()), catalog=self.catalog,
                 targets=self.text.get("1.0", "end").strip(), enabled=self.monitor.get())
        if self.event.get():
            p["event"] = True
        d.build(p)
        return p

    def history(self):
        d.BASE.mkdir(exist_ok=True, parents=True)
        os.startfile(d.BASE)

    def refresh(self):
        try:
            report = d.report(self.device().get("maa", ""))
            status = d.read(d.BASE / "scheduler.json", {})
            if status.get("at", "").startswith(d.stamp()[:10]):
                report += "\n最近调度  " + status["at"][-8:] + "  " + status["info"]
            self.write(report)
        except Exception as exc:
            self.write(str(exc))

    def save(self, proposal=None):
        try:
            p = self.profile() if proposal is None else proposal
            d.build(p)
            if p.get("enabled") and p != self.saved:
                if not messagebox.askyesno("更改托管计划", "保存后，已安装的定时将使用这些设置，可能消耗理智、信用、无人机和招聘许可。确认更改？", default="no"):
                    return
            d.BASE.mkdir(exist_ok=True, parents=True)
            d.ark.save(d.PROFILE, p)
            self.saved = p
            if proposal is not None:
                for name, var in self.tasks.items():
                    var.set(name in p["tasks"])
                self.stage.set(p["stage"])
                self.limit.set(str(p["limit"]))
                self.event.set(p.get("event", False))
                self.monitor.set(p["enabled"])
                self.text.delete("1.0", "end")
                self.text.insert("1.0", p["targets"])
                self.app.show("智能日常")
            self.app.status.set("已保存本机计划。当天开始后修改的目标下次生效。")
            self.preview()
            return True
        except Exception as exc:
            messagebox.showwarning("未保存", str(exc))

    def preview(self):
        try:
            p = self.profile()
            tasks, plans, goals = d.build(p)
            msg = " → ".join(d.LABEL[t] for t in tasks)
            if "Fight" in tasks:
                msg += f"\n最多 {p['limit']} 局 · 不用药，不碎石"
                if p.get("event"):
                    msg += " · 优先活动，无有效活动时跳过作战"
                elif not goals:
                    msg += " · " + (plans["Fight"]["stage"] or "上次作战")
            if goals:
                cache = d.BASE / "inventory.json"
                if not cache.exists():
                    cache = Path(p["device"]["maa"]) / "data/DepotData.json"
                inventory = d.read(cache, {})
                stock = materials.inventory(inventory) if inventory.get("done") else None
                msg += "\n本地缓存仅供参考，执行时先扫描仓库。备选关按单局理智排序，不代表掉率。"
                msg += "\n" + materials.plan_text(goals, stock)
            self.write(msg)
        except Exception as exc:
            self.write("请核对设备、关卡和目标。\n" + str(exc))

    def manage(self, proposal=None):
        if self.app.busy_check():
            return
        try:
            if ark_schedule.MARKER.exists():
                if proposal is not None:
                    return self.save(proposal)
                info = d.read(ark_schedule.MARKER)
                prep = "08:57 提前准备，" if info.get("external") or ark_schedule.PREP in info["tasks"] else ""
                if messagebox.askyesno("管理日常定时", f"当前已安装，{prep}09:00 开打。\n\n要移除小白定时，并恢复安装时停用的 MAA 定时吗？", default="no"):
                    ark_schedule.uninstall()
                    self.write("已移除定时，已恢复原有的 MAA 09:00 开关。")
                return
            p = self.profile() if proposal is None else proposal
            if (proposal is None and p != self.saved) or not p.get("enabled"):
                raise ValueError("请先勾选允许定时执行并保存日常。")
            index = ""
            if (Path(p["device"]["adb"]).parent / "MuMuManager.exe").is_file():
                from tkinter.simpledialog import askstring
                index = askstring("MuMu 提前准备", "08:57 自动启动的多开编号（主实例通常为 0）。留空则自行启动模拟器。")
                if index is None:
                    return
                index = index.strip()
            if messagebox.askyesno("安装小白定时", "退出 MAA 后继续。小白会备份配置并关闭 MAA 的 09:00 定时，创建当前用户的 Windows 任务。\n"
                                   + ("08:57 启动 MuMu 实例 " + index + "，" if index else "请自行提前启动模拟器，")
                                   + "每天 09:00 执行已保存计划，错过后登录补跑。可能消耗理智、信用、无人机和招聘许可。是否安装？", default="no"):
                if proposal is not None and not self.save(proposal):
                    return
                ark_schedule.install(p, sys.executable, index)
                self.write("已安装小白 09:00 定时。移动程序前请先移除定时。")
        except Exception as exc:
            messagebox.showwarning("定时未修改完成", str(exc))

    def stop(self):
        if messagebox.askyesno("停止日常", "立即中止当前托管？已发生的消耗不会撤销。"):
            d.BASE.mkdir(exist_ok=True, parents=True)
            (d.BASE / "stop").touch()
            self.app.status.set("已请求停止本轮日常，下一次定时不受影响。")

    def start(self, proposal=None):
        if self.app.busy_check():
            return
        try:
            p = self.profile() if proposal is None else proposal
            steps, plans, goals = d.build(p)
            q = " → ".join(d.LABEL[k] for k in steps)
            if "Fight" in steps:
                q += "\n" + ("优先活动，无有效活动时跳过作战" if p.get("event") else
                            p["targets"] or p["stage"] or "上次作战")
                q += f"\n实战上限 {p['limit']} 局，不用药、不碎石。"
            if "Mall" in steps and plans["Mall"]["shopping"]:
                q += "\n将按 MAA 设置使用信用购物。"
            if not messagebox.askyesno("确认执行", q + "\n可能使用招聘许可、无人机和理智。已完成的步骤会跳过。继续吗？", default="no"):
                return
        except Exception as exc:
            messagebox.showwarning("请核对设置", str(exc))
            return
        if proposal is not None:
            self.app.show("智能日常")
        def work():
            return d.supervise(p, self.ui.launch_worker, lambda s: self.app.events.put(
                (self.app.sequence, "progress", s)), self.app.stop)
        def done(text):
            self.write(text)
            self.app.status.set(text.splitlines()[0])
        self.app.submit("正在读取日常断点…", work, done, local=True)

    def growth(self, preset=None):
        if not self.catalog or not (Path(self.catalog) / "character.json").exists():
            directory = filedialog.askdirectory(title="选择含 character.json、items_cn.json 和 level_table.json 的资料目录")
            if not directory:
                return
            self.catalog = directory
        win = tk.Toplevel(self.app.root)
        win.title("养成需求 · 仅计算")
        win.geometry("640x530")
        u = self.ui
        pane = u.card(win, True)
        fields = []
        for key, initial in (("干员全名", ""), ("当前  精英 / 等级 / 技能", ""), ("目标  精英 / 等级 / 技能", "2 90 7"),
                             ("技能号 / 当前专精 / 目标专精", "0 0 0")):
            row = u.frame(pane)
            row.pack(fill="x", pady=5)
            u.label(row, key, 10, u.SUB, width=26).pack(side="left")
            var = tk.StringVar(value=preset[len(fields)] if preset else initial)
            u.entry(row, var, width=15).pack(side="left")
            fields.append(var)
        u.label(pane, "用空格分隔数字。例：当前 1 60 6，三技能专三填 3 0 3。\n不会升级、合成、专精或自动改写刷取关卡。",
                10, u.SUB, justify="left").pack(anchor="w", pady=10)
        msg = u.label(pane, "", 10, u.INK, justify="left", wraplength=530)
        msg.pack(fill="x")
        def calculate():
            try:
                name, now, target, mastery = [var.get().strip() for var in fields]
                parse = lambda t: list(map(int, t.split()))
                costs, xp = materials.training(self.catalog, name, parse(now), parse(target), *parse(mastery))
                if not costs and not xp:
                    msg.config(text="无需补充。")
                    return
                note = f"约需 {xp} 经验，未抵扣当前经验条。\n" + "、".join(f"{n} ×{q}" for n, q in costs.items())
                msg.config(text=note)
                if costs and messagebox.askyesno("导入目标库存", note + "\n替换当前编辑区的目标？确认后还需保存。", parent=win):
                    self.text.delete("1.0", "end")
                    self.text.insert("1.0", "\n".join(f"{n} {q}" for n, q in costs.items()))
                    self.preview()
                    win.destroy()
            except Exception as exc:
                msg.config(text="请检查资料、练度和技能编号。 " + str(exc)[:120])
        u.button(pane, "计算并预览", calculate, True).pack(side="bottom")

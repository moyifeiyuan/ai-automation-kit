"""小白模型用量和每日预算。"""
import re
import tkinter as tk
from dataclasses import replace
from tkinter import messagebox
from urllib.parse import urlsplit

import ark_advisor as ai
import ark_meter as met
import ark_pilot as pilot


def number(text, places):
    value = text.strip()
    if not re.fullmatch(r"[0-9]{1,9}" + (r"(?:\.[0-9]{1," + str(places) + "})?" if places else ""), value):
        raise ValueError("请填非负数字，Token 填整数，单价最多三位小数。")
    whole, _, frac = value.partition(".")
    return int(whole + frac.ljust(places, "0"))


def summary(meter, state):
    last = state.get("last")
    if meter.local:
        now = "本机 0 Token"
    elif not last:
        now = "暂无模型调用"
    else:
        now = ("预留 " if last["estimated"] else "上次 ") + f"{last['tokens']:,} Token · {met.amount(last)}"
    limit = f" / {state['limit']:,}" if state["limit"] else ""
    day = f"今日 {state['tokens']:,}{limit} Token · {met.amount(state)}"
    if state["estimated"]:
        day += "（含预留）"
    return now + "     |     " + day


def panel(app, ui):
    if app.busy_check():
        return
    cfg = app.config()
    try:
        data = app.meter.read()
        rates = met.rates(cfg, data)
    except ValueError as e:
        messagebox.showwarning("用量不可用", str(e))
        return
    win = tk.Toplevel(app.root)
    win.title("用量与预算 · 小白方舟助手")
    win.configure(bg=ui.WHITE)
    win.transient(app.root)
    win.grab_set()
    body = ui.frame(win, padx=22, pady=16)
    body.pack(fill="both", expand=True)

    def line(text, bold=False, color=ui.INK):
        ui.label(body, text, 11 if bold else 9, color, bold, justify="left",
                 wraplength=585).pack(fill="x", pady=3)

    line(f"{data['day']}   ·   {data['calls']} 次模型调用   ·   {met.amount(data)}", True)
    for title, row in (("今日", data), ("上次联网", data.get("last"))):
        if row:
            i, o, cache, think = row["values"]
            line(f"{title}    输入 {i:,}（缓存 {cache:,}）    输出 {o:,}（思考 {think:,}）    合计 {i+o:,} Token")
    if data["estimated"] or data["unknown"]:
        line(f"{data['estimated']} 笔用量待确认，按预留计入。{data['unknown']} 笔未定价，金额仅含已定价部分。"
             f"已计 ¥{data['amount']/met.UNIT:.7f}", color="#A14C16")
    line("每日上限", True)
    line("本机所有模型共享，按本地日期重置。0 表示不限。上限不足以预留整次请求时暂停模型调用。", color=ui.SUB)

    def inputs(values):
        bar = ui.frame(body)
        bar.pack(fill="x", pady=6)
        variables = []
        for label, val in values:
            ui.label(bar, label, 9, ui.SUB).pack(side="left")
            var = tk.StringVar(value=str(val))
            ui.entry(bar, var, width=11).pack(side="left", padx=(6, 13))
            variables.append(var)
        return variables

    limit, cap = inputs([("Token", data["limit"]), ("金额（元）", f"{data['cap']/met.UNIT:.9f}".rstrip("0").rstrip(".") or "0")])
    line("当前模型单价    ·    " + (cfg.model[:42] if cfg.model else "请先指定模型"), True)
    custom = met.price_id(cfg) in data["prices"]
    if rates:
        source = "自填" if custom else "内置估算"
        if not custom and urlsplit(cfg.base).hostname == "api.deepseek.com":
            source += " · 高峰 2×" if met.peak_time() else " · 空闲"
        line(source + "（元 / 百万 Token）    输入 %.3f    输出 %.3f    缓存 %.3f"
             % tuple(x/1000 for x in rates), color="#127062")
    else:
        line("无内置单价。启用金额上限前需先填单价，免费本机服务可填三个 0。", color="#A14C16")
    overrides = [str(v/1000) for v in rates] if custom else ["", "", ""]
    prices = inputs(list(zip(["输入", "输出", "缓存"], overrides)))
    line("自填单价只适用于当前接口与模型。三项留空恢复默认。改价只作用于后续请求。", color=ui.SUB)
    line("按接口用量估算，可能有延迟、优惠或额外收费。未返回用量时按预留值记账。"
         "仅统计小白发出的模型请求，实际扣款以服务商账单为准。", color=ui.SUB)

    def save():
        try:
            values = [v.get().strip() for v in prices]
            override = [number(t, 3) for t in values] if any(values) else None
            app.meter.configure(cfg, number(limit.get(), 0), number(cap.get(), 9), override)
        except ValueError as exc:
            messagebox.showwarning("未保存", str(exc), parent=win)
            return
        win.destroy()
        app.refresh_meter()
        app.status.set("每日预算已保存在本机，日常和本地解析不受限制。")

    row = ui.frame(body)
    row.pack(fill="x", pady=(10, 0))
    ui.button(row, "保存预算", save, True).pack(side="right")
    ui.button(row, "取消", win.destroy).pack(side="right", padx=8)


def review(app, folder):
    if app.busy_check():
        return
    cfg = app.config()
    try:
        filename, prompt, n = pilot.review_prompt(folder)
        host = urlsplit(cfg.endpoint()).netloc
        if host == "api.deepseek.com" and cfg.protocol == "chat" and cfg.model in ai.MODELS["DeepSeek"]:
            cfg = replace(cfg, model="deepseek-v4-pro")
        if not messagebox.askyesno("仅分析失败记录", f"{filename}\n本次使用 {host} · {cfg.model}，可能产生费用。\n"
                f"仅发送最近队列中 {n} 局失败的阶段、预警人数、补位数及阵容人数。"
                "\n不包含干员名、截图、作业或日志原文。结果只展示，不改队伍。继续吗？", default="no"):
            return
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as exc:
        messagebox.showinfo("复盘", str(exc))
        return

    def ready(text):
        from tkinter.scrolledtext import ScrolledText
        win = tk.Toplevel(app.root)
        win.transient(app.root)
        win.title("AI 复盘 · " + cfg.model)
        result = ScrolledText(win, width=64, height=16, wrap="char", padx=14, pady=12,
                              font=("Microsoft YaHei UI", 11), spacing2=4)
        result.insert("1.0", text)
        result.config(state="disabled")
        result.pack(fill="both", expand=True)
        result.focus_set()
        app.status.set("复盘完成，原队列未改动。")

    app.submit("正在分析最近一次队列中的失败记录…", lambda: ai.ask(cfg, prompt), ready)

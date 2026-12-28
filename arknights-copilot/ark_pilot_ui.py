"""小白助手对话入口。远程只解析用户输入，本机复核并执行。"""
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from urllib.parse import urlsplit

import ark_advisor as ai
import ark_daily as daily
import ark_discover as discover
import ark_jobs as jobs
import ark_materials as mats
import ark_pilot as pilot
import ark_persona as persona


class Assistant:
    def __init__(self, a, page, u):
        self.app, self.u = a, u
        self.previous = self.connected = self.next_action = None
        self.input = tk.StringVar()
        self.voice_file = u.SETTINGS.with_name("persona.json")
        self.voice_id = persona.load(self.voice_file)
        self.voice_name = tk.StringVar(value=persona.NAMES[self.voice_id])
        self.turns = {}
        pane = u.card(page)
        top = u.frame(pane)
        top.pack(fill="x")
        self.providers = {}
        for name in ai.MODELS:
            b = u.button(top, name, lambda n=name: self.provider(n))
            b.pack(side="left", padx=(0, 6))
            self.providers[name] = b
        u.button(top, "更多模型", lambda: a.show("模型服务")).pack(side="right")
        self.badge = u.label(top, "", 9, u.SUB)
        self.badge.pack(side="right", padx=9)
        row = u.frame(pane)
        row.pack(fill="x", pady=(10, 6))
        u.label(row, "API Key", 10, u.SUB, True).pack(side="left")
        self.setup_button = u.button(row, "开始配置", self.setup, True)
        self.setup_button.pack(side="right")
        self.password = u.entry(row, a.key, mask=True)
        self.password.pack(fill="x", expand=True, padx=10)
        self.password.bind("<Return>", lambda _: self.setup())
        self.privacy = u.label(pane, "", 9, u.SUB, justify="left")
        self.privacy.pack(anchor="w")
        u.label(pane, "", 9, "#127062", True, textvariable=a.usage).pack(anchor="w", pady=(3, 0))
        chat = u.card(page, True)
        tools = u.frame(chat)
        tools.pack(fill="x")
        u.label(tools, "小白", 12, u.INK, True).pack(side="left")
        u.label(tools, "人格", 9, u.SUB).pack(side="left", padx=(12, 5))
        self.selector = u.combo(tools, self.voice_name, persona.NAMES, width=10)
        self.selector.pack(side="left")
        self.selector.bind("<<ComboboxSelected>>", self.choose_voice)
        u.button(tools, "新对话", self.clear).pack(side="right")
        for title, cmd in (("同步账号", self.sync), ("检查设备", self.detect), ("今日战报", self.report)):
            u.button(tools, title, cmd).pack(side="right", padx=(0, 6))
        box = u.frame(chat)
        box.pack(fill="both", expand=True, pady=(8, 6))
        self.log = tk.Text(box, wrap="char", height=3, relief="flat", font=(u.FONT, 10),
                           padx=12, pady=8, spacing2=3, spacing3=6, fg=u.INK, bg="#F3F7FB", state="disabled")
        scroll = ttk.Scrollbar(box, command=self.log.yview)
        scroll.pack(side="right", fill="y")
        self.log.config(yscrollcommand=scroll.set)
        self.log.pack(fill="both", expand=True)
        self.log.tag_config("me", foreground=u.BLUE, font=(u.FONT, 10, "bold"))
        self.log.tag_config("bot", foreground="#127062", font=(u.FONT, 10, "bold"))
        self.log.tag_config("warn", foreground="#A14C16")
        ex = u.frame(chat)
        ex.pack(fill="x", pady=(0, 8))
        for short, example in (
            ("推险地", "帮我推 17-9 到 17-11 险地，求稳，最多用 90 理智"),
            ("试一把", "17-13 走险地，只有二十五点理智，最多试一次"),
            ("收菜", "每天早上九点收菜，优先刷活动，最多 20 局"),
            ("刷材料", "把固源岩刷到 100 个，最多 15 局"),
            ("养成", "帮我规划一下 EW 精二九十级，三技能专三"),
        ):
            u.button(ex, short, lambda t=example: self.fill(t)).pack(side="left", padx=(0, 5))
        self.apply_button = u.button(ex, "查看计划", self.apply, True)
        self.apply_button.pack(side="right")
        row = u.frame(chat)
        row.pack(fill="x")
        u.button(row, "发送", self.send, True).pack(side="right", padx=(9, 0))
        u.button(row, "闲聊", lambda: self.send(chat=True)).pack(side="right", padx=(9, 0))
        self.editor = u.entry(row, self.input)
        self.editor.pack(fill="x", expand=True)
        self.editor.bind("<Return>", lambda _: self.send())
        for var in (a.provider, a.key, a.base, a.model, a.direct):
            var.trace_add("write", self.changed)
        for var in a.device.values():
            var.trace_add("write", self.device_changed)
        self.clear()
        self.changed()

    @property
    def voice(self):
        return persona.VOICES[self.voice_id]

    def choose_voice(self, _event=None):
        index = self.selector.current()
        if self.app.busy or index < 0 or index == self.voice_id:
            self.voice_name.set(self.voice.name)
            return
        self.voice_id = index
        self.editor.focus_set()
        self.write(self.voice.welcome if not self.next_action else f"已切换为「{self.voice.name}」，上方计划保持不变。")
        try:
            persona.save(self.voice_file, index)
        except OSError:
            self.write("人格偏好未能保存，本次选择仍有效。", warning=True)

    def device_changed(self, *_):
        self.action()

    def write(self, msg, me=False, warning=False):
        self.log.config(state="normal")
        start = self.log.index("end-1c")
        self.log.insert("end", "博士  " if me else "小白  ", "me" if me else "bot")
        self.log.insert("end", str(msg).strip() + "\n", "warn" if warning else "")
        self.log.config(state="disabled")
        # 长回复优先展示计划开头的关卡、预算与重试次数。
        if me:
            self.log.see("end-2c")
        else:
            self.log.yview(start)

    def action(self, label="", callback=None):
        self.next_action = callback
        self.apply_button.config(text=label or "等待计划", state="normal" if callback else "disabled",
                                 bg=self.u.BLUE if callback else self.u.PANEL, disabledforeground=self.u.SUB)

    def clear(self):
        if self.app.busy:
            return
        self.previous = None
        self.action()
        self.input.set("")
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")
        self.turns.clear()
        self.write(self.voice.welcome + "\n示例可直接发送。点「闲聊」只聊天，不操作游戏。"
                   + ("联网需先配置模型。" if self.connected is None else ""))

    def changed(self, *_):
        self.connected = self.previous = None
        self.action()
        a, u = self.app, self.u
        for name, b in self.providers.items():
            on = a.provider.get() == name
            b.config(bg=u.BLUE if on else u.PANEL, fg=u.WHITE if on else u.INK)
        try:
            host = urlsplit(a.base.get()).hostname or "未配置地址"
        except ValueError:
            host = "无效地址"
        self.badge.config(text="待连接", fg=u.SUB)
        self.privacy.config(text=f"{host[:45]}   ·   密钥仅本次有效。联网任务带上个目标，闲聊只发本句和人格，可能计费。")

    def provider(self, name):
        if not self.app.busy_check() and name != self.app.provider.get():
            self.app.switch(name)

    def fill(self, sentence):
        self.input.set(sentence)
        self.editor.focus_set()
        self.editor.icursor("end")

    def setup(self):
        a = self.app
        if a.busy_check():
            return
        cfg, provider = a.config(), a.provider.get()
        try:
            cfg.endpoint()
        except ValueError as exc:
            self.write(exc, warning=True)
            return
        if cfg.base != ai.PRESETS[provider][1] and not messagebox.askyesno(
                "核对自定义地址", "将密钥发送到 " + urlsplit(cfg.base).netloc + " 并测试连接，继续吗？", default="no"):
            return
        self.changed()
        def ready(result):
            if a.config() != cfg or a.provider.get() != provider:
                self.write("模型设置已变，请重新连接。", warning=True)
                return
            a.model.set(result.model)
            self.connected = result
            self.badge.config(text="已连接", fg="#127062")
            self.write(f"{provider} 已连接，正在用 {result.model}。对话只发送输入和上一条目标或澄清。")
            self.detect()
            self.editor.focus_set()
        a.submit("正在测试模型连接…", lambda: pilot.connect(provider, cfg), ready)

    def detect(self):
        a = self.app
        if a.busy_check():
            return
        try:
            a.detect_device(initial=True)
            a.first_device = False
            d = a.device_config()
            current = d["address"]
            ok = bool(discover.valid_maa(discover.local_path(d["maa"])) and
                      discover.valid_adb(discover.local_path(d["adb"])) and discover.endpoint(current))
            if not ok:
                self.write(a.status.get() + "  可以去「本机设备」补充。", warning=True)
                self.action("选择设备", lambda: a.show("本机设备"))
                return
            online = current in discover.attached()
            roster = self.roster()
            msg = (f"已找到 MAA 和 ADB。{current} " + ("在线" if online else "尚未连接") +
                   (f"，本地干员库 {len(roster)} 人。" if roster else "，尚无干员库。"))
            if not roster:
                msg += " 打开游戏首页后，点「同步账号」。"
            self.write(msg)
            a.status.set("已识别本机配置 · 点击发送生成计划")
            if not roster and not self.next_action:
                self.action("同步账号", self.sync)
        except Exception as exc:
            self.write("本机检查未完成 · " + str(exc)[:180], warning=True)

    def report(self):
        if self.app.busy_check():
            return
        try:
            self.write(daily.report(self.app.device_config()["maa"]))
        except Exception as exc:
            self.write(exc, warning=True)

    def roster(self):
        path = Path(self.app.device_config()["box"] or jobs.BOX)
        return mats.read(path).get("opers", {}) if path.is_file() else {}

    def sync(self, resume=None):
        a = self.app
        if a.busy_check():
            return
        device = a.device_config()
        if not all(device[k] for k in ("maa", "adb", "address")):
            self.detect()
            return
        if not messagebox.askyesno("同步本机账号",
                f"MAA  {device['maa']}\nADB  {device['adb']}\n设备  {device['address']}\n\n"
                "退出 MAA，游戏停在首页。将操作模拟器扫描干员和仓库，更新本机缓存，不开战。确认？", default="no"):
            return
        self.action()
        def work():
            status = lambda t: a.events.put((a.sequence, "progress", t))
            if daily.maa_running():
                raise ValueError("请先退出 MAA，避免抢占模拟器。")
            box = self.u.launch_worker(dict(device, task="scan"), status, a.stop)
            if a.stop.is_set():
                return box, "已停止"
            try:
                with daily.lease():
                    data = self.u.launch_worker(dict(device, task="daily", kind="Depot", params={"enable": True}),
                                                status, a.stop)
                    if data.get("ok"):
                        daily.ark.save(daily.BASE / "inventory.json", dict(at=daily.stamp(), done=True, data=data["stock"]))
                        return box, f"仓库已识别 {len(data['stock'])} 项。"
                    return box, "仓库没有完整结果，保留旧库存。"
            except Exception as exc:
                return box, "仓库暂未更新 · " + str(exc)[:120]
        def done(pair):
            box, note = pair
            if device != a.device_config():
                self.write("设备已变更，请重新核对干员库。", warning=True)
                return
            a.device["box"].set(box["box"])
            a.save_device()
            self.write(box["info"] + " " + note)
            if resume and not a.stop.is_set():
                self.present(resume)
        a.submit("正在同步干员和仓库…", work, done, local=True)

    def chat_turn(self, text, cfg, line):
        a = self.app
        if line is None and self.connected != cfg:
            self.write("自由闲聊需要先配置模型。也可以直接发「你好」或「来一碗炒饭」试试本机回复。")
            return
        # 旧计划不再有可点击的执行按钮。保留结构化目标，以便继续修改预算等参数。
        self.write(text, me=True)
        self.input.set("")
        if line is not None:
            a.meter.local = True
            a.refresh_meter()
            self.write(line)
            a.status.set("本机闲聊 · 0 Token · 未执行任务")
            return
        index = self.voice_id

        def ready(reply):
            if cfg != a.config() or self.connected != cfg or index != self.voice_id:
                self.write("模型或人格已切换，已丢弃旧回复。", warning=True)
                return
            self.write("〔闲聊〕" + reply)
            a.status.set("闲聊结束 · 未执行任务")

        a.submit("小白正在回复闲聊…", lambda: persona.chat(cfg, index, text), ready)

    def send(self, chat=False):
        a = self.app
        if a.busy_check():
            return
        text = self.input.get().strip()
        cfg = a.config()
        if not text:
            if chat:
                self.fill("来一碗炒饭")
            return
        if pilot.SECRET.search(text) or (len(cfg.key) >= 6 and cfg.key in text):
            self.input.set("")
            self.write("这条消息疑似含有密钥，我没有发送。", warning=True)
            return
        if len(text) > 500:
            self.write("请将本条消息缩短至 500 字以内。", warning=True)
            return
        previous = self.previous
        self.action()
        line = persona.smalltalk(self.voice_id, text, self.turns)
        if line is not None or chat:
            return self.chat_turn(text, cfg, line)
        try:
            local = pilot.local_plan(text, previous)
        except ValueError as exc:
            self.write(exc, warning=True)
            return
        if not local and self.connected != cfg:
            self.write("这句话需要模型，请点「开始配置」。目标会保留。")
            return
        self.write(text, me=True)
        self.input.set("")
        def done(plan):
            if not local and (cfg != a.config() or self.connected != cfg):
                self.write("模型设置已变化，旧计划已丢弃。")
                return
            if plan["kind"] == "ask":
                self.previous = dict(clarify=text, question=plan["question"])
            elif plan["kind"] not in ("report", "device", "sync"):
                self.previous = plan
            self.present(plan)
        if local:
            a.meter.local = True
            a.refresh_meter()
            self.write("本机解析 · 0 Token")
            if local["kind"] not in ("device", "report", "sync") and not a.device_config()["maa"]:
                self.detect()
            done(local)
            return
        a.submit("小白正在整理计划…", lambda: pilot.request_plan(cfg, text, previous), done)

    def apply(self):
        if self.app.busy_check() or not self.next_action:
            return
        callback = self.next_action
        try:
            callback()
        except Exception as exc:
            self.write(str(exc)[:240], warning=True)

    def present(self, plan):
        a = self.app
        self.action()
        a.status.set("本机已核对计划格式 · 未开战")
        try:
            kind = plan["kind"]
            if kind == "ask":
                self.write(plan["question"])
                return
            if kind in ("device", "report", "sync"):
                return {"device": self.detect, "report": self.report, "sync": self.sync}[kind]()
            device = a.device_config()
            if not device.get("maa"):
                self.write("还没找到 MAA，请先检查本机设备。")
                self.action("本机设备", lambda: a.show("本机设备"))
                return
            if kind in ("daily", "farm"):
                p = pilot.daily_plan(plan, dict(device=device, catalog=a.daily.catalog))
                tasks, opts, goals = daily.build(p)
                label = "每天 09:00" if p["enabled"] else "本次日常"
                msg = label + " · " + " → ".join(daily.LABEL[t] for t in tasks)
                if "Fight" in tasks:
                    stage = p["stage"] or p["targets"] or "上次作战"
                    if p["event"]:
                        stage = "优先活动 · " + (pilot.event_stage(device["maa"]) or "没有有效活动，跳过刷关")
                    msg += f"\n{stage}，最多 {p['limit']} 局，不用药、不碎石。"
                if goals:
                    stock = daily.read(daily.BASE / "inventory.json")
                    if stock and stock.get("done"):
                        msg += "\n库存缓存估算 · " + mats.plan_text(goals, mats.inventory(stock))
                if p["enabled"]:
                    msg += "\n保存将替换原日常计划，按本机时间执行。"
                self.write(self.voice.plan + msg)
                def apply_daily():
                    if a.device_config() != device:
                        raise ValueError("设备已更改，请重新生成计划。")
                    draft = dict(p, tasks=tasks)
                    if not draft["event"]:
                        draft.pop("event")
                    if draft["enabled"]:
                        a.daily.manage(draft)
                    else:
                        a.daily.start(draft)
                self.action("核对托管" if p["enabled"] else "核对日常", apply_daily)
                return
            roster = self.roster()
            if not roster and not (kind == "train" and plan["current"]):
                self.write("本机还没有干员库。将游戏停在首页，同步后会接着处理这个目标。")
                self.action("同步并继续", lambda: self.sync(plan))
                return
            if kind == "train":
                return self.training(plan, roster)
            goal = plan["goal"]
            if kind == "single":
                self.write(self.voice.plan + f"{plan['stage']} · {jobs.MODES[plan['mode']]}，按「{goal}」筛选作业。需自行核对关卡和配队。")
                def single():
                    if a.device_config() != device:
                        raise ValueError("设备已更改，请重新核对。")
                    a.stage.set(plan["stage"])
                    a.mode.set(jobs.MODES[plan["mode"]])
                    a.show("单关作战")
                    a.prepare("find", goal)
                self.action("查询并预检", single)
                return
            remaining = 0
            if "chapter" in plan:
                first, last, remaining = pilot.chapter_window(device["maa"], jobs.HOME / "firstclear", plan["chapter"])
            else:
                first, last = plan["start"], plan["end"] or plan["start"]
            costs = pilot.reserve_costs(roster, a.daily.catalog, jobs.COSTS)
            for name, field in a.costs.items():
                value = field.get().strip()
                if value:
                    costs[name] = value
            stages = first if first == last else f"{first} 至 {last}"
            retry = f"每关最多重试 {plan['retries']} 次" if plan["retries"] else "失败即停，不重试"
            note = f"{stages} 险地 · {goal} · 预算 {plan['budget']} 理智 · {retry}。"
            note += "\n" + ("后备首次费用待核对 · " + "、".join(n + v for n, v in costs.items())
                            if costs else "没有可核对的后备费用，先按主作业预检。")
            note += "\n使用适配技能就绪即开。请核对首关未通关，预检后再确认开战。"
            if remaining:
                note += f"\n按本地记录分段，这一段之后还有 {remaining} 关。可直接告诉我从哪一关开始。"
            self.write(self.voice.plan + note)
            def queue():
                if a.device_config() != device:
                    raise ValueError("设备已更改，请重新核对。")
                a.route_first.set(first)
                a.route_end.set(last)
                a.retries.set(str(plan["retries"]))
                a.budget.set(str(plan["budget"]))
                a.show("连续推关")
                a.prepare_route(False, goal, dict(pool=bool(costs), smart=True,
                    rescue=[[n, v] for n, v in costs.items()], observe=bool(costs) and a.observe.get()))
            self.action("预检险地", queue)
        except Exception as exc:
            self.write(str(exc)[:260], warning=True)
            a.status.set("请核对资料或补充目标，未执行操作。")

    def training(self, plan, roster):
        panel = self.app.daily
        name = plan["name"]
        have = roster.get(name) or {}
        current = plan.get("current")
        skill, wanted = plan["skill"], plan["mastery"]
        owned = plan["owned"]
        if not current:
            current = [have.get(k) for k in ("elite", "level", "mainSkillLevel")]
        if wanted and owned is None:
            levels = have.get("skillLevels") or []
            skills = have.get("skills") or []
            record = skills[skill - 1] if len(skills) >= skill else None
            mastery = record.get("level") if isinstance(record, dict) else None
            if type(mastery) is int and 0 <= mastery <= 3:
                owned = mastery
            elif len(levels) >= skill and type(levels[skill - 1]) is int:
                owned = max(0, levels[skill - 1] - 7)
            elif current[0] in (0, 1) or (current[2] and current[2] < 7):
                owned = 0
        target = [plan["elite"], plan["level"], plan["rank"]]
        title = f"{name} · 精{target[0]} {target[1]}级 · 技能{target[2]}级"
        if wanted:
            title += f" · S{skill} 专{wanted}"
        title = self.voice.plan + title
        if None in current or (wanted and owned is None) or not panel.catalog or not (Path(panel.catalog) / "character.json").is_file():
            self.write(title + "\n目标已填好。缺少的当前练度或本地资料需要补齐。只计算材料，不会直接养成。")
            def fields(nums):
                return " ".join("?" if x is None else str(x) for x in nums)
            self.action("补齐练度", lambda: panel.growth([name, fields(current), fields(target),
                        fields([skill, owned if wanted else 0, wanted])]))
            return
        costs, xp = mats.training(panel.catalog, name, current, target, skill, owned or 0, wanted)
        lines = "\n".join(f"{n} {v}" for n, v in costs.items())
        self.write(title + f"\n约需经验 {xp}（未抵扣经验条），材料需求如下。\n" +
                   ("、".join(n + " ×" + str(q) for n, q in costs.items()) or "无额外材料") +
                   "\n只计算直接需求，不会升级或消耗材料。")
        def load():
            if panel.text.get("1.0", "end").strip() and not messagebox.askyesno(
                "核对目标", "用这份养成需求替换编辑区的材料目标？未保存前不影响定时。", default="no"):
                return
            panel.text.delete("1.0", "end")
            panel.text.insert("1.0", lines)
            panel.event.set(False)
            panel.stage.set("")
            self.app.show("智能日常")
            panel.preview()
        if lines:
            self.action("查看库存缺口", load)

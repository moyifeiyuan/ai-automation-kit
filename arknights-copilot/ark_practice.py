"""Bounded OS-EX practice. Only the three reviewed local layouts are executable."""

import time

import cv2
import numpy as np

import ark_adverse as adverse
import ark_assist as assist
import ark_daily
import ark_exercise as lab
import ark_firstclear as ark
import ark_hud as hud
import ark_prepared as prep
import ark_scout as scout
import ark_stage

# Name, map dimensions, observed enemy total, selected snow-system slot.
STAGES = {
    "OS-EX-2": ("敬友邻", 11, 7, 39, 3),
    "OS-EX-3": ("御外敌", 11, 8, 55, 2),
    "OS-EX-5": ("皮毛加身", 11, 8, 44, 2),
}
DEVICE = "积雪固定装置"
NAMES = ("德克萨斯", "圣聆初雪", "夜莺", lab.FAST, "逻各斯", "Mon3tr", "塔露拉", DEVICE)
# Operator slot, x, y, direction, optional minimum eliminations.
MOVES = {
    "OS-EX-2": [
        (1, 1, 4, "R"),
        (5, 3, 5, "U"),
        (2, 2, 5, "U"),
        (7, 4, 4, "R"),
        (3, 4, 5, "L"),
        (6, 5, 5, "L"),
    ],
    "OS-EX-3": [
        (1, 6, 1, "D"),
        (4, 6, 2, "D"),
        (5, 3, 2, "R"),
        (8, 5, 6, "N"),
        (7, 3, 4, "R"),
        (2, 4, 3, "R"),
        (3, 3, 6, "U"),
        (6, 4, 5, "U"),
        (8, 6, 6, "N"),
    ],
    "OS-EX-5": [
        (1, 9, 2, "L"),
        (5, 7, 3, "U"),
        (7, 9, 1, "L"),
        (8, 5, 3, "N"),
        (2, 8, 3, "U"),
        (3, 9, 5, "U"),
        (6, 6, 4, "U"),
        (8, 6, 3, "N", 23),
        (4, 7, 2, "L", 30),
    ],
}


def sid(code):
    if code not in STAGES:
        raise ValueError("目前仅支持 OS-EX-2、3、5 普通演习。")
    return "act46side_ex0" + code[-1]


def plan_for(code, report, previous=None):
    """Change only reviewed positions or timing. Never replay a previous external plan."""
    stage = sid(code)
    board = report["map"]
    title, width, height, _total, _ = STAGES[code]
    if (board["stageId"], board["code"], board["name"], board["width"], board["height"]) != (
        stage,
        code,
        title,
        width,
        height,
    ):
        raise ValueError("地图版本与演习策略不匹配。")
    moves = list(MOVES[code])
    why = "采用本机关卡策略"
    if previous is not None:
        if not eligible(previous, code):
            raise ValueError("上次记录不足以自动改动作业。")
        k = previous["first_leak"]
        if code == "OS-EX-2":
            when = min(32, max(0, k - 4))
            moves.insert(2 if k < 12 else 6, (4, 6, 4, "L", when))
            why = f"在约 {when} 击杀时加入缄默德克萨斯，提前拦截右路"
        elif code == "OS-EX-3":
            if k < 18:
                moves.insert(2, moves.pop(3))
                why = "首波漏怪，提前到逻各斯之前部署首个积雪固定装置"
            else:
                moves.insert(6, moves.pop(8) + (max(12, k - 7),))
                why = f"把第二个积雪固定装置调到 {max(12, k - 7)} 击杀后，优先于后排治疗"
        else:
            first = min(20, max(0, k - 9))
            reserve = min(27, max(0, k - 5))
            moves = moves[:7]
            moves.insert(3 if k < 15 else 7, (4, 7, 2, "L", reserve))
            moves.insert(7, (8, 6, 3, "N", first))
            why = f"缄默德克萨斯提前到 {reserve} 击杀，第二个固定装置改到 {first} 击杀后"
    used, actions = set(), []
    for slot, x, y, direction, *gate in moves:
        name = NAMES[slot - 1]
        tile = board["tiles"][y][x]["buildableType"]
        kinds = (1, 2, 3) if slot == 8 else (3, 1 if slot in (1, 4, 7) else 2)
        if tile not in kinds or (x, y) in used or (x, y) in report["occupied"]:
            raise ValueError(f"{name} 的目标格不可用，停止演习。")
        used.add((x, y))
        action = dict(
            type="Deploy",
            name=name,
            location=[x, y],
            direction=dict(L="Left", R="Right", U="Up", D="Down", N="None")[direction],
            timeout=6500 if slot == 8 else 48000,
        )
        if gate:
            action.update(kills=gate[0], timeout=85000 if slot == 8 else 65000)
        actions.append(action)
    actions.insert(1, dict(type="SpeedUp"))
    actions.append(dict(type="SkillDaemon"))
    ops = [
        dict(name=n, skill=lab.TEAM.get(n, 0), skill_usage=int(n != DEVICE))
        for n in NAMES
        if any(a.get("name") == n for a in actions)
    ]
    plan = dict(stage_name=stage, minimum_required="v4.0", actions=actions, opers=ops)
    ark.validate(plan, stage)
    return plan, why


def eligible(row, code):
    return (
        row.get("code") == code
        and row.get("mode") == "Exercise"
        and row.get("attempt") == 1
        and row.get("state") == "lost"
        and row.get("complete") is True
        and type(row.get("first_leak")) is int
        and 0 <= row["first_leak"] < STAGES[code][3]
    )


def record(row, stats):
    if not stats or not stats.get("kills"):
        return
    k, total = stats["kills"]
    if total != STAGES[row["code"]][3] or not row["kills"] <= k <= total:
        return
    row["kills"] = k
    hp = stats.get("hp")
    if hp in (1, 2) and row["first_leak"] is None:
        row["first_leak"] = k
    row["samples"] += 1


def detail(im, eyes, code):
    labels = eyes.words(im[68:166, 840:1020])
    if not (code in labels and STAGES[code][0] in labels):
        return False
    buttons = eyes.words(im[600:703, 822:1256])
    gray = im[633:684, 937:969].mean((0, 1))
    blue = im[633:684, 1050:1080].mean((0, 1))
    return (
        "演习" in buttons
        and "开始行动" in buttons
        and gray.min() > 170
        and np.ptp(gray) < 18
        and blue[0] > blue[2] + 90
    )


def roster(im, eyes, code):
    if prep.mode(im) != "Exercise":
        return False
    # Slot 2 is the stabilizer, slot 3 the snow shield. Only one red selection is legal.
    active = []
    for i, y in enumerate((280, 365, 448), 1):
        b, g, r = cv2.split(im[y - 30 : y + 30, 20:80].astype(np.int16))
        if np.count_nonzero((r > 145) & (r > g + 65) & (r > b + 70)) > 600:
            active.append(i)
    labels = eyes.words(im[60:655, :960])
    return active == [STAGES[code][-1]] and lab.roster_ok(labels)


def settlement(im, eyes, code):
    labels = eyes.words(im[12:165, 20:405])
    if code not in labels or STAGES[code][0] not in labels:
        return None
    if "行动结束" not in eyes.words(im[150:399, 25:545]):
        return None
    two, three = [
        prep.score(im, f"Battle/StageDrops/StageDrops-Stars-{i}.png", (20, 160, 550, 280)) for i in (2, 3)
    ]
    if three >= 0.88 and three > two + 0.012:
        return "won"
    return "lost" if max(two, three) < 0.77 else "uncertain"


def require(value, message):
    if not value:
        raise ValueError(message)


def completed(events):
    return (
        any(m == 20002 and ark.node(d) == "BattleStartExercise" for m, d in events)
        and any(m == 10002 for m, _ in events)
        and not any(m in (0, 1, 10000, 10004) for m, _ in events)
    )


class Practice:
    def __init__(self, code, eyes, folder, progress):
        self.code, self.eyes, self.folder, self.progress = code, eyes, folder, progress
        self.dev = assist.Device(adverse.front)
        self.core = None

    def wait(self, check, seconds, message):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            im = self.dev.frame()
            if check(im):
                return im
            time.sleep(0.4)
        raise ValueError(message)

    def enter(self):
        code = self.code
        require(not ark_daily.maa_running(), "请先退出其他 MAA。")
        check = lambda im: detail(im, self.eyes, code)
        self.wait(check, 7, "请打开 " + code + " 普通关卡详情，保留演习按钮。")
        require(check(self.dev.frame()), "详情页已变化。")
        self.dev.tap(952, 657)
        self.wait(lambda im: prep.mode(im) == "Exercise", 10, "没有进入蓝色 PLAN，已停止。")
        require(roster(self.dev.frame(), self.eyes, code), "请核对七人编队及左侧的积雪清理装置。未开战。")

    def back_to_stage(self):
        # Never tap on ambiguous results or auto-dismiss a game dialog.
        check = lambda im: settlement(im, self.eyes, self.code) == "lost"
        require(check(self.dev.frame()), "战败结算页已变化。")
        self.dev.tap(631, 521)
        time.sleep(2.5)
        until = time.monotonic() + 18
        previous = None
        while time.monotonic() < until:
            im = self.dev.frame()
            if detail(im, self.eyes, self.code):
                return
            node = ark_stage.node(im, self.eyes.ocr, self.code)
            # The EX map shows several operation labels. Never tap bottom buttons.
            if (
                node
                and node[1] < 560
                and previous
                and max(abs(x - y) for x, y in zip(node, previous)) < 4
            ):
                if sum("OS-EX-" in s for s in self.eyes.words(im[80:560, :])) >= 3:
                    self.dev.tap(*node)
                    return
            previous = node
            time.sleep(0.5)
        raise ValueError("未找到稳定的同关入口，未重开。")

    def observe(self, row):
        im = self.dev.frame()
        if not hud.ingame(im):
            return
        stats = self.eyes.stats(im)
        if not row["samples"] and "演习中" not in self.eyes.words(im[45:89, 533:744]):
            return
        before = row["first_leak"]
        record(row, stats)
        if before is None and row["first_leak"] is not None:
            self.progress(f"{self.code} · 约 {row['first_leak']} 击杀时首次观测到防御点下降")

    def fight(self, row, path):
        core = self.core
        params = dict(
            filename=str(path),
            formation=False,
            is_raid=False,
            use_sanity_potion=False,
            loop_times=1,
            support_unit_usage=0,
        )
        core.events.clear()
        require(not core.a.running() and core.a.append_task("Copilot", params), "无法载入演习作业。")
        before = self.dev.frame()
        require(roster(before, self.eyes, self.code), "编队、模式或装置未核实。")
        now = self.dev.frame()
        require(
            prep.mode(now) == "Exercise"
            and cv2.absdiff(before[70:625, :982], now[70:625, :982]).mean() < 6,
            "编队页已变化。",
        )
        require(core.a.start(), "演习启动失败。")
        try:
            end = time.monotonic() + 480
            while core.a.running():
                require(time.monotonic() < end, "演习超时，请检查模拟器。")
                time.sleep(1.7)
                self.observe(row)
        finally:
            core.a.stop()
        time.sleep(0.35)
        events = list(core.events)
        row["complete"] = completed(events)
        row["issued"] = [
            d.get("details", {}).get("target")
            for _, d in events
            if d.get("what") == "CopilotAction" and d.get("details", {}).get("action") == "Deploy"
        ]
        require(row["complete"] and row["samples"], "未核实完整演习，停止复试。")
        lost_banner = False
        end = time.monotonic() + 28
        while time.monotonic() < end:
            im = self.dev.frame()
            if not lost_banner and adverse.failure(im, self.eyes.words):
                if "点击画面以继续" in self.eyes.words(im[600:697, 425:848]) and adverse.failure(
                    self.dev.frame(), self.eyes.words
                ):
                    lost_banner = True
                    self.dev.tap(640, 646)
                    time.sleep(2)
                    continue
            result = settlement(im, self.eyes, self.code)
            if result:
                if result == "lost" and lost_banner:
                    # A very fast wipe may jump straight from three lives to zero.
                    if row["first_leak"] is None:
                        row["first_leak"] = min(row["kills"], STAGES[self.code][3] - 1)
                        row["estimated"] = True
                    return "lost"
                if result == "won" and not lost_banner:
                    prep.shot(path.parent / "stars.png", im)
                    return "won"
                return "uncertain"
            time.sleep(0.5)
        return "uncertain"

    def play(self, report, retry, prior=None):
        records = []
        notes = []
        for number in range(1, 3 if retry and prior is None else 2):
            plan, why = plan_for(self.code, report, records[-1] if records else prior)
            folder = self.folder / str(number)
            folder.mkdir()
            path = folder / "plan.json"
            ark.save(path, plan)
            row = dict(
                code=self.code,
                mode="Exercise",
                attempt=number if prior is None else 2,
                change=why,
                samples=0,
                kills=0,
                first_leak=None,
                state="uncertain",
                complete=False,
            )
            records.append(row)
            self.progress(f"{self.code} · 第 {number} 局 · {why}")
            try:
                if number > 1:
                    self.back_to_stage()
                self.enter()
                if self.core is None:
                    self.core = ark.Maa(work=self.folder)
                row["state"] = self.fight(row, path)
            except (ValueError, RuntimeError) as exc:
                row["stop"] = str(exc)
                notes.append(str(exc))
                break
            finally:
                ark.save(self.folder / "review.json", records)
            label = dict(won="已核实三星", lost="战败", uncertain="结算未确认")[row["state"]]
            notes.append(f"第 {number} 局 · {label} · {why}")
            if row["first_leak"] is not None:
                prefix = "战败前最后采样" if row.get("estimated") else "首次观测到防御点下降"
                notes.append(f"{prefix}约在 {row['first_leak']} 击杀。")
            if prior is not None or not eligible(row, self.code):
                break
            if not retry:
                suggestion = plan_for(self.code, report, row)
                ark.save(folder / "suggested.json", suggestion[0])
                row["suggestion"] = suggestion[1]
                ark.save(self.folder / "review.json", records)
                notes.append("建议调整（未重试） · " + suggestion[1])
        return dict(info="\n".join(notes) + "\n复盘记录 · " + str(self.folder), records=records)


def run(job, progress):
    code = job.get("code")
    sid(code)
    require(
        job.get("mode") == "Exercise" and type(job.get("retry", False)) is bool,
        "仅支持普通演习，重试开关无效。",
    )
    from rapidocr_onnxruntime import RapidOCR

    report = scout.load(ark.MAA_DIR, ark.WORK.parent / "scout", code)
    prior = None
    if job.get("resume") is True:
        import json

        latest = max(
            ark.WORK.glob(code + "_*_practice/review.json"), key=lambda p: p.stat().st_mtime, default=None
        )
        require(latest and not job.get("retry"), "没有可用建议，或复试次数已经达到上限。")
        prior = json.loads(latest.read_text("utf8"))[-1]
        require(eligible(prior, code) and prior.get("suggestion"), "上一次演习没有可用的调整建议。")
    folder = ark.WORK / f"{code}_{time.time_ns()}_practice"
    folder.mkdir()
    eyes = hud.Eyes(RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1))
    return Practice(code, eyes, folder, progress).play(report, job.get("retry", False), prior)

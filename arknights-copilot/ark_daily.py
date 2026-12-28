"""本地日常值班。调度、落盘和游戏执行分进程，断点按自然日保存。"""
from collections import Counter
from datetime import datetime
from pathlib import Path
import json
import re
import time
import threading
import subprocess
import os
import contextlib
import ark_materials as materials
import ark_firstclear as ark
import ark_jobs as jobs

BASE = jobs.HOME / "daily"
PROFILE = BASE / "profile.json"
LABEL = dict(StartUp="唤醒", Recruit="公招", Infrast="基建", Depot="仓库", Fight="理智作战",
             Mall="信用商店", Award="领奖")
NO_REPORT = dict(report_to_penguin=False, report_to_yituliu=False)
SAFE = ("StartUp", "Infrast", "Depot", "Award")
TIMES = dict(StartUp=280, Recruit=720, Infrast=1500, Depot=480, Fight=7200, Mall=600, Award=480)


def stamp():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def read(path, default=None):
    if not path.exists():
        return default
    return materials.read(path)


def flags(maa):
    data = read(Path(maa) / "config/gui.new.json", {})
    cn = data.get("Configurations", {}).get(data.get("Current", "Default"), {})
    return {t["TaskType"]: t for t in cn.get("TaskQueue", []) if t.get("IsEnable")}


def params(maa, p):
    config = flags(maa)
    rc = config.get("Recruit", {})
    inf = config.get("Infrast", {})
    shop = config.get("Mall", {})
    def items(key, default):
        return [v.strip() for v in re.split("[;；]", shop.get(key) or default) if v.strip()]
    rooms = [x["Room"] for x in inf.get("RoomList", []) if x.get("IsEnabled", True)]
    confirm = [n for n in (3, 4) if rc.get(f"Level{n}Choose", True)]
    result = dict(
        StartUp=dict(start_game_enabled=True, client_type="Official"),
        Recruit=dict(times=min(4, max(0, int(rc.get("MaxTimes", 4)))), select=[4],
                     confirm=confirm, refresh=rc.get("RefreshLevel3", True), force_refresh=False,
                     preserve_tags=list(dict.fromkeys(["支援机械", *(rc.get("PreserveTagList") or [])])),
                     set_time=True, expedite=False, expedite_times=0, extra_tags_mode=0,
                     recruitment_time={"3": rc.get("Level3Time", 540), "4": rc.get("Level4Time", 540)},
                     level3_recruitment_permit_reserve=rc.get("Level3RecruitmentPermitReserve", 0)
                     if rc.get("Level3RecruitmentPermitReserveEnabled") else 0, **NO_REPORT),
        Infrast=dict(facility=rooms or ["Mfg", "Trade", "Control", "Power", "Reception", "Office", "Dorm"],
                     mode=0, drones=inf.get("UsesOfDrones", "_NotUse"),
                     threshold=inf.get("DormThreshold", 30) / 100,
                     dorm_notstationed_enabled=inf.get("DormFilterNotStationed", True),
                     dorm_trust_enabled=inf.get("DormTrustEnabled", False),
                     replenish=inf.get("OriginiumShardAutoReplenishment", False),
                     reception_message_board=inf.get("ReceptionMessageBoard", True),
                     reception_clue_exchange=inf.get("ReceptionClueExchange", True),
                     reception_send_clue=inf.get("SendClue", True), continue_training=False),
        Depot=dict(enable=True),
        Mall=dict(credit_fight=False, visit_friends=shop.get("VisitFriends", True),
                  shopping=shop.get("Shopping", False),
                  buy_first=items("FirstList", "招聘许可"),
                  blacklist=items("BlackList", "碳;家具;加急许可")+["讯使", "嘉维尔", "坚雷"],
                  force_shopping_if_credit_full=False, only_buy_discount=shop.get("OnlyBuyDiscount", False),
                  reserve_max_credit=shop.get("ReserveMaxCredit", False)),
        Award=dict(award=True, mail=False, recruit=False, orundum=False, mining=False,
                   specialaccess=False, signinevent=False),
    )
    limit = p["limit"]
    if type(limit) is not int or not 1 <= limit <= 99:
        raise ValueError("每日刷取上限为 1 到 99 局。")
    stage = p.get("stage", "").strip().upper()
    if stage and not re.fullmatch(r"[A-Z0-9]{1,10}(?:-[A-Z0-9]{1,8}){1,3}", stage):
        raise ValueError("请核对日常关卡编号。")
    result["Fight"] = fight(stage, limit)
    return result


def fight(stage, times, goal=None):
    return dict(stage=stage, times=times, medicine=0, expiring_medicine=0, medicine_expire_days=0,
                stone=0, series=1, server="CN", client_type="Official",
                drops={goal["id"]: goal["missing"]} if goal else {}, **NO_REPORT)


def build(profile):
    tasks = profile["tasks"]
    if not tasks or any(t not in LABEL for t in tasks):
        raise ValueError("请至少选择一个日常任务。")
    device = profile["device"]
    if not all(device.get(k) for k in ("maa", "adb", "address")):
        raise ValueError("请在本机设备页确认 MAA、ADB 和地址。")
    goals = materials.parse(profile.get("targets", ""), device["maa"])
    if profile.get("event") and ("Fight" not in tasks or profile.get("stage") or goals):
        raise ValueError("优先活动需要勾选作战，并留空固定关卡和材料目标。")
    settings = params(device["maa"], profile)
    enabled = {"StartUp", *tasks}
    if goals:
        enabled.add("Depot")
    return [k for k in LABEL if k in enabled], settings, goals


def summarize(events, task):
    counts, loot, tags, levels = 0, Counter(), [], []
    inventory = None
    errors, finished = [], False
    before = []
    for msg, d in events:
        what = d.get("what")
        details = d.get("details") or {}
        if msg in (0, 1, 10000, 10004) or what in (
            "TaskTimeout", "StartFailed", "AppendFailed", "ConnectFailed", "ScreencapFailed",
            "BattleFailed", "MissionFailed", "StageNavigationError"):
            errors.append(what or f"任务异常 {msg}")
        if msg == 10002 and d.get("taskchain") == task:
            finished = True
        if what == "StageDrops":
            counts += int(details.get("cur_times") or 1)
            for drop in details.get("drops", []):
                loot[drop.get("itemName") or str(drop.get("itemId"))] += int(drop.get("quantity", 0))
        if what == "RecruitTagsSelected":
            tags.append("＋".join(details.get("tags") or []))
        if what == "RecruitResult" and details.get("level", 0) >= 4:
            levels.append(str(details["level"]) + "★")
        if what == "SanityBeforeStage":
            before.append(details.get("current_sanity"))
        if what == "DepotInfo" and details.get("done"):
            inventory = materials.inventory(details)
    if task == "Fight" and not counts:
        errors.append("未见掉落回调，可能理智不足或关卡不可用")
    if task == "Depot" and not inventory:
        errors.append("仓库未完整识别")
    return dict(ok=finished and not errors, error="、".join(map(str, errors[:3])) or
                ("" if finished else "缺少完成回调"), runs=counts, drops=dict(loot),
                tags=tags, levels=levels, sanity=before, stock=inventory)


def single(job, progress):
    name = job["kind"]
    if name not in LABEL:
        raise ValueError("日常任务类型未知")
    if job.get("offline"):
        core = ark.Maa(offline=True)
        ev = core.run(name, job["params"])
        return {"ok": any(d.get("what") == "Validated" for _, d in ev)}
    progress(LABEL[name] + " · 正在连接模拟器")
    core = ark.Maa(touch=job.get("touch", "maatouch"))
    if name != "StartUp":
        import ark_adverse
        ark_adverse.front()
    progress(LABEL[name] + " · 正在执行")
    return summarize(core.run(name, job["params"], timeout=TIMES[name]), name)


def detail(result):
    parts = []
    if result.get("runs"):
        parts.append(f"识别到 {result['runs']} 局")
    if result.get("drops"):
        parts.append("、".join(f"{n} ×{v}" for n, v in result["drops"].items()))
    if result.get("levels"):
        parts.append("公招可选 " + " / ".join(result["levels"]))
    if any(result.get("tags", [])):
        parts.append("选择标签 " + "、".join(result["tags"]))
    if result.get("stock"):
        parts.append(f"库存 {len(result['stock'])} 项")
    sanity = result.get("sanity", [])
    if sanity:
        parts.append(f"开战前理智采样 {sanity[0]} → {sanity[-1]}")
    return " · ".join(parts)

def legacy(maa, date):
    """读原 GUI 队列的结构化回调。保留汇总，不写回原始日志。"""
    path = Path(maa) / "debug/asst.log"
    rows, active, crash, events, recent = {}, None, "", [], ""
    if not path.exists():
        return {}
    with path.open("r", encoding="utf8", errors="ignore") as lines:
        for line in lines:
            if not line.startswith("[" + date):
                continue
            when = line[12:20]
            if "unable to start minitouch" in line:
                recent = "MiniTouch 启动失败"
            if "=== UNHANDLED EXCEPTION" in line and active:
                crash = f"{when} 核心崩溃" + (" · " + recent if recent else "")
                rows[active] = dict(status="中断", note=crash, time=when)
                active = None
            if "append_callback | " not in line:
                continue
            try:
                ev, payload = line.split("append_callback | ", 1)[1].split(" ", 1)
                data = json.loads(payload)
            except ValueError:
                continue
            task = data.get("taskchain")
            if task not in LABEL:
                continue
            if ev == "TaskChainStart":
                active, events = task, []
                rows[task] = dict(status="进行中", note="", time=when)
            elif active == task and ev == "SubTaskExtraInfo":
                events.append((20003, data))
            elif active == task and ev in ("TaskChainCompleted", "TaskChainStopped", "TaskChainError"):
                done = ev == "TaskChainCompleted"
                summary = summarize(events + [(10002, data)], task)
                rows[task] = dict(status="完成" if done else "中断", note=detail(summary), time=when)
                active = None
    if not rows:
        return {}
    return dict(day=date, rows=rows, status=crash or "原 MAA 记录", source="MAA", messages=[])


def render(state):
    if not state:
        return "当天没有日常记录。"
    lines = [f"{state['day']}   /   {state['status']}"]
    for key, row in state["rows"].items():
        label = LABEL.get(key.split(":")[0], key)
        lines.append(f"{row['time']}   {label}   {row['status']}    {row['note']}".rstrip())
    lines += state.get("messages", [])
    if any("MiniTouch" in item for item in lines):
        lines.append("MiniTouch 异常提示来自旧日志。请退出其他 MAA，运行本机设备 → 连接诊断。")
    if state.get("materials"):
        caption = "材料缺口估计（仓库扫描＋已识别掉落）" if state.get("estimated") else "材料缺口（本轮扫描时）"
        lines += ["", caption, state["materials"]]
    return "\n".join(lines)


def persist(folder, state):
    folder.mkdir(parents=True, exist_ok=True)
    ark.save(folder / (state["day"] + ".json"), state)
    dest = folder / (state["day"] + ".txt")
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(render(state) + "\n", encoding="utf-8-sig")
    tmp.replace(dest)


def report(maa, folder=BASE, day=None):
    date = day or stamp()[:10]
    return render(read(folder / (date + ".json")) or legacy(maa, date))


def run(profile, caller, emit, stop, folder=BASE, today=None):
    day = today or stamp()[:10]
    seq, settings, goals = build(profile)
    state = read(folder / (day + ".json"))
    if not state:
        state = dict(day=day, rows={}, status="准备", source="小白", messages=[],
                     address=profile["device"]["address"], profile=profile)
    elif state.get("source") != "小白":
        raise ValueError("当天已有原 MAA 记录，避免重复执行。")
    elif state.get("profile") != profile:
        raise ValueError("今日计划已锁定，改动明天生效。")
    rows = state["rows"]
    if state["status"] in ("日常完成", "已结束，部分待复核"):
        return render(state)

    def update(text):
        state["status"] = text
        persist(folder, state)
        emit(text)

    def save(key, status, note, **values):
        rows[key] = dict(status=status, note=note, time=stamp()[11:], **values)
        update(LABEL[key.split(":")[0]] + " · " + status)

    def check():
        if stop.is_set() or (folder / "stop").exists() or (not today and stamp()[:10] != day):
            raise InterruptedError("已停止，未执行后续步骤。")

    def call(name, options, fallback=False):
        check()
        params = dict(options)
        if fallback and name == "Infrast":
            params.update(drones="_NotUse", replenish=False, reception_send_clue=False)
        try:
            data = caller(dict(**profile["device"], task="daily", kind=name, params=params,
                               touch="adb" if fallback else "maatouch"), emit, stop)
            check()
            return data
        except InterruptedError:
            raise
        except Exception as exc:
            check()
            return dict(ok=False, error=str(exc).splitlines()[0][:140] if str(exc) else type(exc).__name__)

    def step(key, kind, options, title=""):
        old = rows.get(key, {})
        if old.get("status") in ("完成", "待复核", "跳过"):
            if kind == "StartUp" and old["status"] != "完成":
                raise InterruptedError("唤醒已失败，请核对模拟器。")
            return old.get("result", {})
        start = old.get("tries", 0)
        if start and kind not in SAFE:
            save(key, "待复核", title + " 上次执行中断，可能已消耗资源，不重复运行。")
            return {}
        for turn in range(start, 2 if kind in SAFE else 1):
            check()
            save(key, "执行中", title, tries=turn + 1)
            if turn and kind != "StartUp":
                state["messages"].append(LABEL[kind] + "异常，重新连接后恢复一次。")
                wake = call("StartUp", settings["StartUp"], True)
                if not wake["ok"]:
                    save(key, "待复核", "恢复连接失败，停止后续控制。")
                    raise InterruptedError("未能重新唤醒，请检查设备")
            result = call(kind, options, bool(turn))
            if result.get("ok"):
                note = " · ".join(x for x in (title, "重连后完成" if turn else "", detail(result)) if x)
                save(key, "完成", note, tries=turn + 1, result=result)
                return result
            state["messages"].append(f"{LABEL[kind]} 第 {turn+1} 次 · {result.get('error') or '无完成证据'}")
        save(key, "待复核", title + " 未核实完成，已停止该项。")
        if kind == "StartUp":
            raise InterruptedError("未能确认游戏启动")
        # 不再尝试有消耗的同一任务，先恢复到可交接状态。
        if kind != "Award" and not call("StartUp", settings["StartUp"], True).get("ok"):
            raise InterruptedError("连接异常，已暂停队列")
        return {}

    def run_fights(stock):
        if profile.get("event"):
            if rows.get("Fight", {}).get("status") in ("完成", "待复核", "跳过"):
                return
            from ark_pilot import event_stage
            stage = event_stage(profile["device"]["maa"])
            if not stage:
                save("Fight", "跳过", "无有效活动关，未刷取。")
                return
            step("Fight", "Fight", fight(stage, profile["limit"]), stage + " · 活动")
            return
        if not goals:
            cfg = settings["Fight"]
            step("Fight", "Fight", cfg, cfg["stage"] or "上次作战")
            return
        if not stock:
            save("Fight", "待复核", "无完整仓库数据，未刷取。")
            return
        remaining = profile["limit"]
        for g in materials.deficits(goals, stock):
            extras = sum(row.get("result", {}).get("drops", {}).get(g["name"], 0)
                         for key, row in rows.items() if key.startswith("Fight:") and key != "Fight:" + g["id"])
            g["missing"] = max(0, g["missing"] - extras)
            if not g["missing"] or not g["stage"] or remaining <= 0:
                continue
            key = "Fight:" + g["id"]
            result = step(key, "Fight", fight(g["stage"], remaining, g),
                          g["stage"] + " · " + g["name"] + " 缺 " + str(g["missing"]))
            if not result.get("runs"):
                state["messages"].append("缺少掉落次数证据，不再发起其他作战。")
                break
            remaining -= result["runs"]
            if result.get("drops", {}).get(g["name"], 0) < g["missing"]:
                state["messages"].append("当前材料未达到目标，暂停后续刷取。")
                break
        else:
            if not any(k.startswith("Fight:") for k in rows):
                save("Fight", "跳过", "目标已满足或未指定可刷关卡。")

    try:
        for task in seq:
            check()
            if task == "Fight":
                run_fights(rows.get("Depot", {}).get("result", {}).get("stock"))
            else:
                result = step(task, task, settings[task])
                if task == "Depot" and result.get("stock"):
                    state["materials"] = materials.plan_text(goals, result["stock"])
                    ark.save(folder / "inventory.json", dict(at=stamp(), done=True, data=result["stock"]))
        stock = rows.get("Depot", {}).get("result", {}).get("stock")
        if stock and goals:
            after = Counter(stock)
            for key, row in rows.items():
                if key.startswith("Fight:"):
                    drops = row.get("result", {}).get("drops", {})
                    for g in goals:
                        after[g["id"]] += drops.get(g["name"], 0)
            state["materials"] = materials.plan_text(goals, after)
            state["estimated"] = True
        update("已结束，部分待复核" if any(r["status"] == "待复核" for r in rows.values()) else "日常完成")
    except InterruptedError as exc:
        update(str(exc))
    return render(state)

@contextlib.contextmanager
def lease():
    import msvcrt
    BASE.mkdir(parents=True, exist_ok=True)
    with (BASE / "control.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("小白已有任务在操作模拟器。") from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def maa_running():
    result = subprocess.run(["tasklist.exe", "/FI", "IMAGENAME eq MAA.exe", "/FO", "CSV", "/NH"],
                            capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW, check=True)
    return b'"maa.exe"' in result.stdout.lower()


class Cancel:
    def __init__(self, stop):
        self.stop = stop

    def is_set(self):
        return self.stop.is_set() or (BASE / "stop").exists()

    def wait(self, seconds):
        return self.stop.wait(seconds) or self.is_set()


def supervise(profile, caller, emit, stop):
    with lease():
        if maa_running():
            raise ValueError("检测到 MAA 窗口进程，避免抢占设备。请退出 MAA 后重试。")
        (BASE / "stop").unlink(missing_ok=True)
        def guarded(job, progress, cancel):
            if maa_running():
                raise InterruptedError("MAA 已运行，已停止后续控制。")
            return caller(job, progress, cancel)
        return run(profile, guarded, emit, Cancel(stop))


def scheduled(caller):
    BASE.mkdir(parents=True, exist_ok=True)
    path = BASE / "scheduler.json"
    def status(text):
        ark.save(path, dict(at=stamp(), info=text))
    try:
        profile = read(PROFILE)
        if not profile or not profile.get("enabled"):
            status("未开启日常托管")
            return 0
        if datetime.now().hour < 9:
            status("尚未到 09:00，不补跑昨日队列")
            return 0
        import ark_schedule
        schedule = read(ark_schedule.MARKER)
        if not schedule or Path(schedule["config"]).parent.parent != Path(profile["device"]["maa"]):
            raise ValueError("定时安装信息或 MAA 路径有变化，请重新安装定时")
        cfg = read(Path(schedule["config"]))
        if any(t.get("IsEnabled") for t in ark_schedule.switches(cfg, (9, 0))):
            raise ValueError("MAA 的 09:00 定时已重新开启，停止以避免冲突")
        status("准备接管日常")
        if ark_schedule.PREP in schedule["tasks"] or schedule.get("external"):
            for _ in range(80):
                prep = read(BASE / "prepare.json", {})
                if prep.get("at", "").startswith(stamp()[:10]):
                    if prep.get("status") == "就绪":
                        break
                    if prep.get("status") != "启动中":
                        raise ValueError("提前准备失败 · " + str(prep.get("status")))
                time.sleep(2)
            else:
                raise ValueError("未收到当天模拟器就绪记录")
        info = supervise(profile, caller, status, threading.Event())
        status(info.splitlines()[0])
        return 0 if "日常完成" in info.splitlines()[0] else 2
    except Exception as exc:
        status("日常暂停 · " + str(exc)[:200])
        return 1

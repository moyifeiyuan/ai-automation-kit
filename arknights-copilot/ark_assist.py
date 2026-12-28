"""连接预防补位与单关入口。配置和地图校验不需要模拟器。"""

import copy
import json
import re
import subprocess
import threading
import time

import cv2
import numpy as np

import ark_firstclear as ark
import ark_hud as hud
import ark_prepared as prep
import ark_response as response


def require(test, reason):
    if not test:
        raise ValueError(reason)


def prepare(code, source, roster, requests, bench=()):
    """只改作业副本。备选组必须已经缩到一个人，所有落点都应能在开始前确定。"""
    require(code in response.FRONT, "没有适配这关的预防补位路线")
    plan = copy.deepcopy(source)
    mp = response.board(code)
    require(mp["stageId"] == plan["stage_name"] and mp["code"] == code, "地图版本与关卡不符")
    ark.validate(plan, mp["stageId"])
    ops = plan["opers"] = plan.get("opers") or []
    groups = plan["groups"] = plan.get("groups") or []
    require(all(len(group["opers"]) == 1 for group in groups), "请将每个备选组收窄到一名干员")
    members = ops + [group["opers"][0] for group in groups]
    names = {o["name"] for o in members}
    aliases = {g["name"]: g["opers"][0]["name"] for g in groups}
    require(
        len(members) == len(names) and len(aliases) == len(groups) and not names.intersection(aliases),
        "编队项、干员或组名重复",
    )
    require(requests and len(members) + len(requests) <= 12, "需要后备且一队最多 12 人")
    actions = plan["actions"]
    placed = set()
    occupied = set()
    require(actions[-1].get("type") == "SkillDaemon", "补位要求最后一步是 SkillDaemon")
    for action in actions[:-1]:
        kind = action.setdefault("type", "Deploy")
        require(
            kind in {"Deploy", "SpeedUp", "SkillUsage", "Skill"},
            "补位仅支持固定镜头、无撤退、无装置的简单作业",
        )
        if kind == "SpeedUp":
            continue
        raw = action.get("name")
        require(raw in aliases or raw in {o["name"] for o in ops}, "动作必须指向编队内的固定干员或组名")
        if kind != "Deploy":
            continue
        name = aliases.get(raw, raw)
        x, y = action["location"]
        require(
            type(x) is int and type(y) is int and 0 <= x < mp["width"] and 0 <= y < mp["height"],
            "主力落点越界",
        )
        require(name not in placed and (x, y) not in occupied, "请移除重复部署或重叠落点")
        require(action.get("direction") in response.VECTORS, "请明确部署方向")
        require(mp["tiles"][y][x]["buildableType"] in (1, 2, 3), "主力落点不可部署")
        placed.add(name)
        occupied.add((x, y))
    passive = {n for n, _ in bench}
    require(
        placed and not placed.intersection(passive) and placed | passive == names,
        "主力须各部署一次。后备请通过 --bench 或 --rescue 指定",
    )
    reserve = []
    for name, raw_cost in requests:
        require(
            name in response.ROLES and name not in names and name not in aliases, "后备重名或尚未适配"
        )
        cost = int(raw_cost)
        require(1 <= cost <= 40, "请填写后备在本关首次部署的实际费用")
        skill = response.ROLES[name][1]
        require(roster.get(name, {}).get("elite") == 2, "预防补位要求后备已精二 " + name)
        names.add(name)
        reserve.append({"name": name, "skill": skill, "cost": cost})
        ops.append({"name": name, "skill": skill, "skill_usage": 0})
    box = {}
    data = response.battle_data()["chars"]
    for name in names:
        have = roster.get(name, {})
        key = have.get("id", "")
        require(
            isinstance(key, str)
            and re.fullmatch(r"char_[A-Za-z0-9_]+", key)
            and data.get(key, {}).get("name") == name,
            "请重新扫干员并检查本机地图资料 " + name,
        )
        require(have.get("elite") in (0, 1, 2), "缺少精英阶段 " + name)
        box[name] = dict(have, name=name)
    for op in reserve:
        box[op["name"]]["cost"] = op["cost"]
    locations, moves = response.options(code, plan, reserve, box)
    response.covered_by(plan, locations, box)
    require(
        all(
            52 < response.point(mp, t)[0] < 1228 and 80 < response.point(mp, t)[1] < 535
            for t in locations.values()
        ),
        "主力落点在可监测区域之外",
    )
    choices = {op.name for group in moves.values() for op in group}
    require(
        choices == {o["name"] for o in reserve},
        "部分后备没有适用的接敌格或治疗格，请核对主力位置和后备选择",
    )
    return plan, reserve, box, moves


class Device:
    def __init__(self, front):
        self.front = front
        self.width = None

    def frame(self):
        # Only retry read-only operations. Recheck the foreground on each attempt.
        # A lost response to an input must never cause a duplicate swipe/tap.
        self.width = None
        for attempt in range(3):
            try:
                self.front()
                im = prep.raw_frame()
                frame = hud.norm(im)
                self.width = im.shape[1]
                return frame
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
                if attempt == 2:
                    raise RuntimeError("ADB 连续三次读取失败，已停止。请检查游戏并运行连接诊断。") from exc
                time.sleep(.15 * (attempt+1))

    def input(self, kind, points, extra=()):
        require(
            self.width and all(0 <= x < 1280 and 0 <= y < 720 for x, y in points), "屏幕尺寸或坐标不符"
        )
        coords = [str(round(v * self.width / 1280)) for pair in points for v in pair]
        self.front()
        subprocess.check_call(
            [ark.ADB, "-s", ark.ADDRESS, "shell", "input", kind, *coords, *extra],
            timeout=4, creationflags=prep.ADB_FLAGS
        )

    def swipe(self, start, end, ms):
        require(ms in (175, 470), "不支持的拖动时长")
        self.input("swipe", [start, end], [str(ms)])

    def tap(self, x, y):
        self.input("tap", [(x, y)])


class Watcher(threading.Thread):
    """只在结尾的 SkillDaemon 期间监看，失败时保留原 MaaCore 作业。"""

    def __init__(self, core, folder, code, ocr, front, config, observe):
        super().__init__(daemon=True)
        plan, self.reserve, box, _ = config
        self.core, self.folder, self.code = core, folder, code
        self.eyes = hud.Eyes(ocr)
        self.device = Device(front)
        self.observe = observe
        self.stop_event = threading.Event()
        self.index = 0
        self.idle_action = False
        self.guard = response.Response(self, plan, box)
        self.started_at = time.monotonic()

    def log(self, **record):
        with (self.folder / "response.jsonl").open("a", encoding="utf8") as stream:
            stream.write(
                json.dumps(
                    dict(t=round(time.monotonic() - self.started_at, 2), **record), ensure_ascii=False
                )
                + "\n"
            )

    def run(self):
        previous = None
        try:
            while not self.stop_event.wait(0.16):
                if self.guard.disabled or (self.folder / "stop_assist").exists():
                    break
                events = list(self.core.events)
                self.index = len(events)
                if any(msg in (3, 10004) for msg, _ in events):
                    break
                actions = [d["details"] for _, d in events if d.get("what") == "CopilotAction"]
                if not actions or actions[-1].get("action") != "SkillDaemon":
                    continue
                self.idle_action = True
                if not self.guard.control():
                    continue
                raw = self.core.a.get_image(6000000)
                if not raw or raw == previous:
                    continue
                previous = bytes(raw)
                im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
                if im is None:
                    continue
                im = hud.norm(im)
                row = self.eyes.stats(im)
                if row:
                    self.guard.tick(im, row, time.monotonic())
        except Exception as exc:  # noqa: BLE001  识别线程出错时只停补位，主作业继续。
            self.guard.abort(str(exc))

    def finish(self):
        self.stop_event.set()
        self.join()
        ark.save(
            self.folder / "response.json",
            {
                "observe": self.observe,
                "verified": self.guard.done,
                "disabled": self.guard.disabled,
                "entered_daemon": self.idle_action,
            },
        )

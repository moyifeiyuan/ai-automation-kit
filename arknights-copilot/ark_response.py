"""固定镜头主线的预防补位。由 ark_adverse 显式启用，决策只使用本局证据。"""

import json
import math
import time
from dataclasses import asdict, dataclass
from functools import lru_cache

import cv2
import numpy as np

import ark_firstclear as ark
import ark_hud as hud


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


@lru_cache(None)
def battle_data():
    return load(ark.MAA_DIR / "resource/battle_data.json")


def healing_tiles(oper, origin, direction):
    data = battle_data()
    c = data["chars"][oper["id"]]
    if c["profession"] != "MEDIC" or c["name"] != oper["name"]:
        raise ValueError("医疗干员不匹配")
    points = data["ranges"][c["rangeId"][oper["elite"]]]

    def rotate(dx, dy):
        for _ in range(("Right", "Down", "Left", "Up").index(direction)):
            dx, dy = -dy, dx
        return origin[0] + dx, origin[1] + dy

    return {rotate(*v) for v in points}


# 本机 16:9 视角参数与 MaaAssistantArknights 的 Arknights-Tile-Pos/TileCalc2.hpp 一致。
# https://github.com/MaaAssistantArknights/MaaAssistantArknights/blob/HEAD/3rdparty/include/Arknights-Tile-Pos/TileCalc2.hpp
def point(mp, t, side=False):
    i, j = t
    cx, cy, cz = mp["view"][int(side)]
    x = i - (mp["width"] - 1) / 2 - cx
    y = (mp["height"] - 1) / 2 - j - cy
    z = -0.4 * mp["tiles"][j][i]["heightType"] - cz
    if side:
        s, c = math.sin(math.pi / 18), math.cos(math.pi / 18)
        x, z = c * x + s * z, c * z - s * x
    f = (360 / math.tan(math.pi / 9)) / (0.5 * y + math.sqrt(0.75) * z)
    return round(640 + f * x), round(360 - f * (math.sqrt(0.75) * y - 0.5 * z))


# 以受威胁干员所在格为键，预留对应路线的接敌格和朝向。不在指定路线就只评估治疗。
FRONT = {
    "17-7": {(5, 4): (4, 5, "Up"), (6, 5): (4, 5, "Left")},
    "17-9": {(9, 2): (8, 2, "Left"), (9, 3): (9, 4, "Left")},
    "17-10": {(7, 4): (7, 5, "Down"), (7, 3): (7, 5, "Down")},
    "17-11": {
        (4, 1): (5, 2, "Right"),
        (4, 3): (5, 4, "Right"),
        (3, 2): (5, 2, "Right"),
        (2, 3): (1, 3, "Down"),
    },
    "17-12": {(4, 3): (5, 3, "Right")},
    "17-13": {(9, 2): (10, 2, "Right"), (9, 3): (10, 3, "Right"), (9, 4): (10, 4, "Right")},
    "17-15": {(5, 3): (6, 3, "Right")},
    "17-17": {(6, 2): (7, 2, "Right"), (5, 2): (6, 1, "Right")},
}
ROLES = {
    "夜莺": ("medic", 2),
    "星熊": ("block", 2),
    "塞雷娅": ("block", 1),
    "缄默德克萨斯": ("fast", 3),
    "麒麟R夜刀": ("fast", 2),
}
SKILLS = {
    "夜莺": "法术护盾",
    "星熊": "荆棘",
    "塞雷娅": "急救",
    "缄默德克萨斯": "剑雨滂沱",
    "麒麟R夜刀": "乱舞",
}
VECTORS = {"Up": (0, -1), "Down": (0, 1), "Left": (-1, 0), "Right": (1, 0)}


@lru_cache(None)
def board(code):
    sid = ark.stage_id(code)[0]
    return load(ark.MAA_DIR / "resource/Arknights-Tile-Pos" / (sid + "-obt-main-level_" + sid + ".json"))


def health(im, center):
    """血条在干员底座下约 33 像素。只量与左端对齐的连续蓝条，缺失不作零血处理。"""
    x, y = center
    if not (52 < x < 1228 and 80 < y < 535):
        return
    roi = im[y + 29 : y + 40, x - 45 : x + 43].astype("int16")
    mask = np.max(abs(roi - [227, 190, 110]), axis=2) < 20
    options = []
    for u, v, w, h, n in cv2.connectedComponentsWithStats(mask.astype("uint8"))[2][1:]:
        if 1 <= u <= 8 and 3 <= h <= 6 and 3 <= w <= 85 and n >= w * h * 0.78:
            options.append(min(100, round(100 * int(w) / 82)))
    return options[0] if len(options) == 1 else None


class Trend:
    def __init__(self):
        self.last = {}
        self.peak = {}
        self.low = {}
        self.fall = {}

    def push(self, n, h, t):
        old, at = self.last.get(n, (None, -100))
        self.last[n] = h, t
        self.fall[n] = (min(25, max(0, old - h)) if h is not None and old is not None
                        and 0 < t - at <= 1.5 else 0)
        if h is None or t - at > 8:
            self.peak[n] = 0
        if h is None:
            self.low[n] = 0
            return False
        peak = self.peak[n] = max(h, self.peak.get(n, 0))
        unsafe = h <= 79 and peak - h >= 10
        if not unsafe or (old is not None and h > old + 2):
            self.low[n] = 0
            return False
        self.low[n] = 1 if t - at > 3 else self.low.get(n, 0) + 1
        return self.low[n] >= 2 and old is not None and h <= old


@dataclass(frozen=True)
class Move:
    name: str
    target: str
    role: str
    tile: tuple
    direction: str
    cost: int


def compatible(mp, pos, role):
    x, y = pos
    if not (0 <= y < mp["height"] and 0 <= x < mp["width"]):
        return False
    cell = mp["tiles"][y][x]
    wanted = (2, "tile_wall") if role == "medic" else (1, "tile_road")
    if (cell["buildableType"], cell["tileKey"]) != wanted:
        return False
    u, v = point(mp, pos, True)
    return 190 <= u <= 1130 and 175 <= v <= 529


def options(code, plan, reserves, box):
    mp = board(code)
    groups = {g["name"]: g["opers"][0]["name"] for g in plan.get("groups", []) if len(g["opers"]) == 1}
    placed = {
        groups.get(a["name"], a["name"]): tuple(a["location"])
        for a in plan["actions"]
        if a.get("type") == "Deploy"
    }
    taken = set(placed.values())
    available = {o["name"]: o for o in reserves if o["name"] in ROLES and o["name"] not in placed}
    squad = {o["name"]: o.get("skill", 1) for o in plan["opers"]}
    out = {n: [] for n in placed}
    for name, (role, skill) in ROLES.items():
        op = available.get(name)
        h = box.get(name, {})
        if (
            not op
            or op.get("skill") != skill
            or squad.get(name) != skill
            or h.get("elite") != 2
            or type(op.get("cost")) != int
            or not 1 <= op["cost"] == h.get("cost", 0) <= 40
        ):
            continue
        if role == "medic":
            relative = {d: healing_tiles(h, (0, 0), d) for d in VECTORS}
        for n, t in placed.items():
            if role == "medic":
                possible = []
                for d, offsets in relative.items():
                    for dx, dy in sorted(offsets):
                        q = t[0] - dx, t[1] - dy
                        if q in taken or not compatible(mp, q, role):
                            continue
                        reach = {m for m, z in placed.items() if (z[0] - q[0], z[1] - q[1]) in offsets}
                        if n not in reach:
                            continue
                        # 优先覆盖多人、避免在红门边和受击干员相邻格部署。
                        preferred = code == "17-9" and n == "逻各斯" and q == (7, 5) and d == "Up"
                        danger = sum(
                            abs(i - q[0]) + abs(j - q[1]) <= 2
                            for j, row in enumerate(mp["tiles"])
                            for i, cell in enumerate(row)
                            if cell["tileKey"] in ("tile_start", "tile_flystart")
                        )
                        possible.append((int(preferred), len(reach) - danger, abs(dx) + abs(dy), q, d))
                if not possible:
                    continue
                *_, q, d = max(possible)
            else:
                front = FRONT.get(code, {}).get(t)
                if not front:
                    continue
                q, d = front[:2], front[2]
                if q in taken or not compatible(mp, q, role):
                    continue
            out[n].append(Move(name, n, role, q, d, op["cost"]))
    return placed, out


def choice(moves, level, s, used, occupied):
    if (
        not s.get("slots")
        or s.get("dp") is None
        or s.get("ready")
        or s.get("cooldown")
        or level is None
        or level > 79
    ):
        return
    moves = sorted((op for op in moves if op.name not in used and op.tile not in occupied
                    and op.name in s.get("cards", {}) and s["dp"] >= op.cost
                    and op.name in s.get("selected", ())), key=lambda op: op.cost)
    route_only = bool(moves) and all(o.role == "fast" for o in moves)
    for role in (
        ("fast",)
        if route_only and level <= 70
        else ("fast", "block", "medic")
        if level <= 35
        else ("block", "medic", "fast")
        if level <= 55
        else ("medic",)
    ):
        for op in moves:
            if op.role == role:
                return op


# 方向面板的取消标记随透视缩放。识别红底上的完整白叉，排除攻击特效和邻格。
@lru_cache(None)
def crosses():
    t = np.zeros((33, 37), np.uint8)
    for l, r in [(3, 33), (33, 3)]:
        cv2.line(t, (l, 4), (r, 28), 255, 4)
    return [cv2.resize(t, None, fx=k, fy=k) for k in (0.7, 0.8, 0.9, 1.0)]


def cancel_mark(im, pos):
    x, y = pos
    left, top = x - 169, y - 141
    area = im[top : y - 46, left : x - 64]
    if area.shape[:2] != (95, 105):
        return
    white = area.min(axis=2)
    best = 0
    pt = None
    for t in crosses():
        _, score, _, (i, j) = cv2.minMaxLoc(cv2.matchTemplate(white, t, 5))
        if score > best:
            best = score
            pt = left + i + t.shape[1] // 2, top + j + t.shape[0] // 2
    if best < 0.68:
        return
    u, v = pt
    b, h, r = cv2.split(im[v - 19 : v + 19, u - 23 : u + 23].astype("int16"))
    if (
        np.count_nonzero((r > 115) & (r > h * 1.7) & (r > b * 1.7)) > 480
        and 70 <= y - v <= 130
        and 86 <= x - u <= 154
    ):
        return pt


def same_mark(old, new):
    return bool(old and new and max(abs(old[0] - new[0]), abs(old[1] - new[1])) <= 3)


def identity(e, im, op):
    title = SKILLS[op.name]
    # 名字和技能均精确匹配，禁止把异格和本体混用。
    text, score = e.ocr.text_recognizer([im[412:438, 88 : 93 + 18 * len(title)]])[0][0]
    if (text.strip() != title or score < 0.65) and title not in e.words(im[393:474, :314]):
        return False
    return op.name.upper() in e.words(im[114:248, :352])


def verified(op, before, after):
    if not after or not before:
        return False
    if before.get("kills") and (
        not after.get("kills")
        or before["kills"][1] != after["kills"][1]
        or after["kills"][0] < before["kills"][0]
    ):
        return False
    return (
        op.name in before["cards"]
        and op.name not in after["cards"]
        and before["slots"] is not None
        and before["slots"] > 0
        and after["slots"] == before["slots"] - 1
        and before["dp"] is not None
        and after["dp"] is not None
        and before["dp"] >= op.cost
        and max(2, op.cost - 7) <= before["dp"] - after["dp"] <= op.cost + 1
        and not after.get("cooldown")
        and before["hp"] == after["hp"]
        and after.get("landed") is not None
    )


def card_cost(e, im, x, cost):
    if not 5 <= x <= 1249:
        return False
    patches = [
        cv2.resize(im[601:626, x - left : x + r], None, fx=3, fy=3) for left, r in [(2, 31), (5, 30)]
    ]
    reads = e.ocr.text_recognizer(patches)[0]
    return len(reads) == 2 and all(s.strip() == str(cost) and conf > 0.36 for s, conf in reads)


def covered_by(plan, placed, box):
    groups = {group["name"]: group["opers"][0]["name"] for group in plan.get("groups", [])}
    party = plan["opers"] + [g["opers"][0] for g in plan.get("groups", [])]
    skills = {op["name"]: op.get("skill", 1) for op in party}
    covered = {n: set() for n in placed}
    for a in plan["actions"]:
        if a["type"] != "Deploy":
            continue
        n = groups.get(a["name"], a["name"])
        x, y = placed[n]
        # 只用黍的一技能估算常驻治疗范围。
        if n == "黍" and skills[n] == 1:
            reach = {(x + i, y + j) for i in (-1, 0, 1) for j in (-1, 0, 1)}
        elif n in ("Mon3tr", "白面鸮", "夜莺"):
            reach = healing_tiles(box[n], (x, y), a["direction"])
        else:
            continue
        for who, t in placed.items():
            if t in reach:
                covered[who].add(n)
    return covered


def stable(row):
    return bool(
        row
        and row.get("hp")
        and row.get("kills")
        and 0 <= row["kills"][0] < row["kills"][1]
        and row.get("dp") is not None
        and not row.get("ready")
        and not row.get("cooldown")
    )


def read_selected(events):
    return {
        d["details"]["selected"]
        for _, d in events
        if d.get("what") == "BattleFormationSelected" and d.get("details", {}).get("selected")
    }


class Response:
    def __init__(self, m, plan, box):
        self.m = m
        self.mp = board(m.code)
        # MaaCore 回调把 JSON 中的 SpeedUp 称为 SwitchSpeed。
        self.expected = ["SwitchSpeed" if a["type"] == "SpeedUp" else a["type"] for a in plan["actions"]]
        self.placed, self.moves = options(m.code, plan, m.reserve, box)
        self.covered = covered_by(plan, self.placed, box)
        self.centers = {n: point(self.mp, t) for n, t in self.placed.items()}
        self.trend = Trend()
        self.names = set(box)
        self.hand = hud.Hand(m.folder, box, self.names)
        self.used = set()
        self.occupied = set(self.placed.values())
        self.helped = set()
        self.done = []
        self.disabled = False
        self.next = 0
        self.last_warn = {}

    def log(self, stage, **kwargs):
        self.m.log(response=stage, **kwargs)

    def control(self):
        m = self.m
        if (
            self.disabled
            or m.stop_event.is_set()
            or not m.idle_action
            or (m.folder / "stop_assist").exists()
        ):
            return False
        # 只认最后一条动作进入 SkillDaemon，忽略仅由回调顺序推断的空闲间隙。
        events = list(m.core.events)
        actions = [
            d.get("details", {}).get("action") for _, d in events if d.get("what") == "CopilotAction"
        ]
        return bool(
            actions
            and ["SwitchSpeed" if a == "SpeedUp" else a for a in actions] == self.expected
            and actions[-1] == "SkillDaemon"
            and not any(msg in (3, 10004) for msg, _ in events)
            and not any(d.get("what") == "CopilotAction" for _, d in events[m.index :])
            and self.names == read_selected(events)
        )

    def state(self, im, row):
        cards = self.hand.read(im)
        if len(self.hand.images) != len(self.names):
            return
        if any(n in cards for n in self.placed):
            return
        # 除去已经确认落地的卡，整排手牌都要能解释，防止选中卡面、错画面或卡牌滑动。
        if set(cards) != self.names - set(self.placed) - self.used:
            return
        return dict(
            row,
            cards=cards,
            selected=read_selected(self.m.core.events),
            slots=hud.slots(self.m.eyes, im),
        )

    def recommend(self, im, s, n, h):
        # 连续两次低血且近期骤降时提前分配接防，换帧复核仍使用实测血量。
        level = h - self.trend.fall.get(n, 0) if h <= 65 else h
        moves = [m for m in self.moves[n] if health(im, point(self.mp, m.tile)) is None]
        op = choice(moves, level, s, self.used, self.occupied)
        if not op or health(im, point(self.mp, op.tile)) is not None:
            return
        if (
            op.role == "medic"
            and h > 55
            and any(health(im, self.centers[who]) for who in self.covered[n])
        ):
            return
        if not card_cost(self.m.eyes, im, s["cards"][op.name], op.cost):
            return
        return op

    def fresh(self, op, s, h):
        if not self.control():
            return
        start = time.monotonic()
        im = self.m.device.frame()
        row = self.m.eyes.stats(im)
        if (
            not stable(row)
            or row["hp"] != s["hp"]
            or row["kills"][1] != s["kills"][1]
            or not 0 <= row["kills"][0] - s["kills"][0] <= 2
        ):
            return
        h2 = health(im, self.centers[op.target])
        if h2 is None or h2 > h + 2:
            return
        fresh = self.state(im, row)
        if (
            not fresh
            or fresh["dp"] < s["dp"]
            or not fresh["slots"]
            or fresh["slots"] != s["slots"]
            or abs(fresh["cards"].get(op.name, -100) - s["cards"][op.name]) > 8
            or self.recommend(im, fresh, op.target, h2) != op
            or not self.control()
            or time.monotonic() - start > 1.8
        ):
            return
        return im, fresh, h2

    def abort(self, why, im=None):
        self.disabled = True
        self.log("停止补位", reason=why)
        if im is not None:
            hud.save_img(self.m.folder / "response_review.png", im)
        return True

    def send(self, op, before, s, h):
        m = self.m
        d = m.device
        pt = point(self.mp, op.tile, True)
        dx, dy = VECTORS[op.direction]
        end = pt[0] + dx * 175, pt[1] + dy * 175
        if not (5 <= end[0] < 1275 and 5 <= end[1] < 715):
            return False
        if m.observe or not self.control() or op.name in self.used or op.tile in self.occupied:
            return False
        self.used.add(op.name)
        self.log("拖卡", move=asdict(op), health=h, dp=s["dp"], slots=s["slots"], at_kills=s["kills"])
        d.swipe((s["cards"][op.name], 658), pt, 470)
        prefix = "response_" + op.name
        panel = None
        mark = None
        for delay in (0.1, 0.16):
            time.sleep(delay)
            panel = d.frame()
            mark = cancel_mark(panel, pt)
            if mark:
                break
        if not mark or not self.control():
            return self.abort("没有核实方向面板或主作业状态已变，不补第二次拖动", panel)
        if not identity(m.eyes, panel, op):
            # 只在原取消按钮仍清晰可见时退出，绝不向未知干员发方向。
            again = d.frame()
            if same_mark(mark, cancel_mark(again, pt)) and self.control():
                d.tap(*mark)
            return self.abort("姓名或技能不符", panel)
        last = d.frame()
        if not self.control() or not same_mark(mark, cancel_mark(last, pt)):
            return self.abort("方向确认前主作业或面板变化", last)
        d.swipe(pt, end, 175)
        for delay in (0.19, 0.16, 0.17):
            time.sleep(delay)
            after = d.frame()
            v = m.eyes.stats(after)
            if not v:
                continue
            v.update(
                cards=self.hand.read(after),
                slots=hud.slots(m.eyes, after),
                landed=health(after, point(self.mp, op.tile)),
            )
            if verified(op, s, v):
                self.occupied.add(op.tile)
                self.done.append(op.name)
                self.next = time.monotonic() + 5
                if op.role == "medic":
                    # 医疗到位后继续监视前线，仍在掉血时允许接防，不重复下同一名干员。
                    self.trend.low.clear()
                else:
                    self.helped.add(op.target)
                self.log("落地核实", move=asdict(op), dp=v["dp"], slots=v["slots"], health=v["landed"])
                for suffix, im in [("before", before), ("direction", panel), ("after", after)]:
                    hud.save_img(m.folder / (prefix + "_" + suffix + ".png"), im)
                return True
        return self.abort("手牌、费用、部署位与落点血条未同时核实，不重发", after)

    def tick(self, im, row, now):
        if (
            self.disabled
            or len(self.done) >= 2
            or now < self.next
            or not self.m.idle_action
            or not row
            or not row.get("hp")
            or not row.get("kills")
            or row.get("cooldown")
            or not self.control()
        ):
            return False
        risks = []
        for n, center in self.centers.items():
            if n in self.helped or not self.moves[n]:
                continue
            h = health(im, center)
            if self.trend.push(n, h, now):
                risks.append((h, n))
        if not risks or not stable(row):
            return False
        s = self.state(im, row)
        self.next = now + 0.45
        if not s or not s.get("slots"):
            return False
        for h, n in sorted(risks, key=lambda pair: (pair[0] - self.trend.fall.get(pair[1], 0), pair[0])):
            op = self.recommend(im, s, n, h)
            if now - self.last_warn.get(n, -100) > 3:
                self.log("持续掉血", target=n, percent=h, drop=self.trend.fall.get(n, 0), choice=op.name if op else None)
                self.last_warn[n] = now
            if not op:
                continue
            check = self.fresh(op, s, h)
            if check:
                if self.m.observe:
                    self.log("只观察", move=asdict(op), health=h, dp=s["dp"], slots=s["slots"])
                    self.helped.add(op.target)
                    return True
                return self.send(op, *check)
        return False

"""Read-only scouting. No game controls, model calls or copilot lookup."""
import json
import re
import tempfile
from collections import Counter, deque
from pathlib import Path
from urllib.request import HTTPRedirectHandler, build_opener

BASE = "https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/"
STEPS = ((1, 0), (0, 1), (-1, 0), (0, -1))
ARROWS = "→↓←↑"


class Direct(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError("数据源重定向")


def fetch(path):
    with build_opener(Direct).open(BASE + path, timeout=10) as response:
        data = response.read(8388609)
    if len(data) > 8388608:
        raise ValueError("文件过大")
    return json.loads(data)


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf8", delete=False) as f:
        json.dump(obj, f, ensure_ascii=False)
    Path(f.name).replace(path)


def load(maa, cache, code, online=False):
    maps = Path(maa) / "resource/Arknights-Tile-Pos"
    if not (maps / "overview.json").is_file():
        raise ValueError("请先在本机设备配置带地图资源的 MAA 目录。")
    code = code.strip().upper()
    entries = [v for v in read(maps / "overview.json").values() if "#" not in v["stageId"]]
    rows = [v for v in entries if code and v["code"].upper() == code]
    if not rows:
        rows = [v for v in entries if code and v["stageId"].upper() == code]
    if not rows:
        raise ValueError("本机地图缺失，请核对关卡号并更新 MAA 资源。")
    if len(rows) > 1:
        choices = "    ".join(f'{v["name"]}  {v["stageId"]}' for v in rows[:4])
        raise ValueError("关卡号重名，请在上方改填对应编号    " + choices)
    row = rows[0]
    key = row["levelId"]
    if not re.fullmatch(r"[\w-]+(?:/[\w-]+)*", key) or not re.fullmatch(r"[\w.-]+\.json", row["filename"]):
        raise ValueError("地图索引路径无效")
    m = read(maps / row["filename"])
    if any(m[k] != row[k] for k in ("stageId", "levelId", "code", "width", "height")):
        raise ValueError("本地地图与索引不一致")
    notes = []

    def get(path, check, label):
        target = Path(cache) / path
        if online:
            try:
                obj = fetch(path)
                if check(obj):
                    save(target, obj)
                    return obj
                notes.append(label + "与本机版本不符。")
            except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
                notes.append(label + "更新失败。")
        try:
            obj = read(target)
            if check(obj):
                notes.append(label + "使用本地缓存，可能滞后。")
                return obj
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
        return None

    level = get("levels/" + key + ".json", lambda v: matches(m, v), "关卡数据")
    book = get("excel/enemy_handbook_table.json",
               lambda v: isinstance(v.get("enemyData"), dict) and bool(v["enemyData"]), "敌人图鉴") if level else None
    try:
        chars = read(maps.parent / "battle_data.json")["chars"] if level else {}
    except (OSError, ValueError, TypeError, KeyError):
        chars = {}
    report = analyze(m, level, (book or {}).get("enemyData", {}), chars)
    report["notes"][:0] = notes
    return report


def matches(m, level):
    data = level["mapData"]
    grid = data["map"]
    return (len(grid) == m["height"] and all(len(row) == m["width"] for row in grid)
            and all(isinstance(i, int) and 0 <= i < len(data["tiles"])
                    and data["tiles"][i]["tileKey"] == m["tiles"][y][x]["tileKey"]
                    and {"NONE": 0, "MELEE": 1, "RANGED": 2, "ALL": 3}.get(
                        data["tiles"][i]["buildableType"]) == m["tiles"][y][x]["buildableType"]
                    for y, row in enumerate(grid) for x, i in enumerate(row)))


def segment(start, end, walkable):
    """One possible path between checkpoints. Never bridge unreachable gaps."""
    todo, prev = deque([start]), {start: None}
    while todo:
        p = todo.popleft()
        if p == end:
            rev = []
            while p != start:
                rev.append(p)
                p = prev[p]
            return rev[::-1]
        for dx, dy in STEPS:
            q = p[0] + dx, p[1] + dy
            if q in walkable and q not in prev:
                prev[q] = p
                todo.append(q)
    return []


def trace(r, pos, tiles, walkable):
    fly = r["motionMode"] == "FLY"
    a, b = pos(r["startPosition"]), pos(r["endPosition"])
    if (r["motionMode"] not in ("WALK", "FLY") or a not in tiles or b not in tiles
            or tiles[a]["tileKey"] not in ("tile_start", "tile_flystart")
            or tiles[b]["tileKey"] != "tile_end"):
        return None
    nodes = [a]
    for step in r.get("checkpoints") or []:
        if step["type"] == "MOVE":
            nodes.append(pos(step["position"]))
        elif step["type"] != "WAIT_FOR_SECONDS":
            return None
    nodes.append(b)
    if not all(p in (tiles if fly else walkable) for p in nodes):
        return None
    path = [a]
    for src, dst in zip(nodes, nodes[1:]):
        if src == dst:
            continue
        if fly:
            length = max(abs(dst[i] - src[i]) for i in range(2))
            path.extend(tuple(round(s + (e - s) * j / length) for s, e in zip(src, dst))
                        for j in range(1, length + 1))
        else:
            part = segment(src, dst, walkable)
            if not part:
                return None
            path.extend(part)
    return fly, tuple(path)


def advise(tiles, routes, occupied):
    # Rank by distinct units covered, never by time spent or checkpoint count.
    ground, air = Counter(), Counter()
    for r in routes:
        heat = air if r["fly"] else ground
        for p in set(r["path"]):
            heat[p] += r["count"]
    holds, ranged = [], []
    for p, t in tiles.items():
        if p in occupied:
            continue
        if t["buildableType"] in (1, 3) and ground[p]:
            holds.append((p, ground[p]))
        if t["buildableType"] not in (2, 3):
            continue
        for i, (dx, dy) in enumerate(STEPS):
            area = {(p[0] + u*dx - v*dy, p[1] + u*dy + v*dx)
                    for u in (1, 2, 3) for v in (-1, 0, 1)}
            score = sum(air[q] for q in area)
            if score:
                ranged.append((p, ARROWS[i], score))
    # Prefer different approach lanes, close to the goal, on ties.
    lanes = [r["path"] for r in routes if not r["fly"]]
    best = {}
    for p, count in holds:
        signature = tuple(i for i, lane in enumerate(lanes) if p in lane)
        left = min(lanes[i][::-1].index(p) for i in signature)
        if signature not in best or left < best[signature][0]:
            best[signature] = left, p, count
    picks = [(p, count) for _, p, count in sorted(best.values(), key=lambda v: (-v[2], v[0]))]
    target = max(ranged, key=lambda v: v[2], default=None)
    return picks[:3], target[:2] if target else None


def analyze(m, level=None, book=None, chars=None):
    tiles = {(x, y): t for y, row in enumerate(m["tiles"]) for x, t in enumerate(row)}
    out = dict(map=m, notes=[], units={}, routes=[], waves=[], holds=[], ranged=None, occupied=set())
    notes, units = out["notes"], out["units"]
    if not level or not matches(m, level):
        notes.append("仅显示 MAA 地形。没有与本图匹配的波次数据，暂不推测路线和站位。")
        return out

    def pos(v):
        return v["col"], m["height"] - 1 - v["row"]

    data = level["mapData"]
    walkable = {(x, y) for y, row in enumerate(data["map"]) for x, i in enumerate(row)
                if data["tiles"][i]["passableMask"] == "ALL"}
    pre = level.get("predefines") or {}
    devices = []
    for card in pre.get("tokenCards") or []:
        key = card["inst"]["characterKey"]
        name = (chars or {}).get(key, {}).get("name") or key
        devices.append(name + ("（条件出现）" if card.get("hidden") else ""))
    occupied = {pos(v["position"]) for k in ("characterInsts", "tokenInsts") for v in pre.get(k) or []}
    occupied.update(pos(v.get("position", v)) for v in level.get("tilesDisallowToLocate") or [])
    out["occupied"] = occupied
    rules = level.get("runes") or []
    if any(b["key"] == "camera_plugin_name" for r in rules for b in r.get("blackboard") or []):
        notes.append("动态镜头 · 地图坐标固定，屏幕落点会移动。每次转场后重新确认蓝门位置。")
    if any("avalanche" in b["key"] for r in rules for b in r.get("blackboard") or []):
        notes.append("雪崩预警 · 先看圣女像范围和预警条，部署前确认落点风险，避免多名干员一起失衡。")
    elif any(r["key"] == "env_system_new" for r in rules):
        notes.append("检测到关卡环境机制，需实机核对触发条件。")
    if level.get("branches") or level.get("extraRoutes"):
        notes.append("有额外分支，仅统计主波次。")
    groups, traces = {}, {}
    skipped = Counter()
    for n, w in enumerate(level["waves"], 1):
        wave = Counter()
        out["waves"].append(wave)
        for frag in w["fragments"]:
            for a in frag["actions"]:
                if a["actionType"] != "SPAWN":
                    continue
                k, cnt, i = a["key"], a["count"], a["routeIndex"]
                if cnt <= 0:
                    continue
                info = (book or {}).get(k) or {}
                boss = info.get("enemyLevel") == "BOSS"
                special = bool(a.get("isUnharmfulAndAlwaysCountAsKilled"))
                random = any(a.get(f) for f in ("hiddenGroup", "randomSpawnGroupKey", "randomSpawnGroupPackKey"))
                unit = units.setdefault(k, dict(name=info.get("name") or k, boss=boss, special=special,
                    skills=[re.sub(r"<(?:\$[^>]*|/|@[^>]*)>", "", x["text"])
                            for x in info.get("abilityList") or [] if x.get("text")]))
                unit["special"] |= special
                wave[k] += cnt
                if random or special or boss:
                    skipped["条件生成" if random else "机制单位" if special else "首领"] += cnt
                    continue
                if not 0 <= i < len(level["routes"]):
                    skipped["缺少路径"] += cnt
                    continue
                if i not in traces:
                    traces[i] = trace(level["routes"][i], pos, tiles, walkable)
                if not traces[i]:
                    skipped["非标准起终点、传送或未知移动"] += cnt
                    continue
                fly, path = traces[i]
                group = groups.setdefault((n, fly, path), dict(wave=n, fly=fly, path=path, count=0))
                group["count"] += cnt
    if devices:
        notes.append("关卡装置 · " + "、".join(devices) + "。请核对实机可用数量。")
        if any(c["inst"]["characterKey"] == "trap_269_xdmac3" for c in pre["tokenCards"]):
            notes.append("落雪防护装置 · 保护装置自身与身后单位，遭遇雪崩后退场。先确认方向，让关键干员在装置身后。")
    skills = "\n".join(line for u in units.values() for line in u["skills"])
    if "祈祷" in skills and "破障之心" in skills and "圣女雪衣" in skills:
        notes.append("阶段应对 · 先击破飞向圣女的寒意，保护祈祷。第二阶段优先打破圣女雪衣，等圣女破除守护再集中输出。")
    if "整行" in skills and "分摊" in skills:
        notes.append("整行伤害与分摊并存 · 地面候选是备选点，避免扎堆同一行。留人分摊伤害，预留再部署位。")
    if not units:
        notes.append("主波次未找到生成指令，无法判断实际敌人和路线。")
    if skipped:
        notes.append("未计入站位评分 · " + "、".join(f"{k} × {v}" for k, v in skipped.items()))
    if any(not unit["skills"] for unit in units.values()):
        notes.append("部分单位缺少图鉴说明，请在游戏中确认技能。")
    out["routes"] = list(groups.values())
    out["holds"], out["ranged"] = advise(tiles, out["routes"], occupied)
    return out

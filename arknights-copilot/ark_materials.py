"""按本机资料规划目标。只计算需求，不自动消耗养成材料。"""
import json
import re
from collections import Counter
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text("utf-8-sig"))


def indexes(maa):
    root = Path(maa) / "resource"
    names = {k: v["name"] for k, v in read(root / "item_index.json").items()}
    # 同名材料只能通过明确的 ID 定位。
    by_name = {}
    for k, name in names.items():
        by_name[name] = k if name not in by_name else None
    stages = {}
    for stage in read(root / "stages.json"):
        if not stage["stageId"].startswith(("main_", "sub_", "wk_")):
            continue
        for drop in stage["dropInfos"]:
            if drop["dropType"] == "NORMAL_DROP" and stage["apCost"] > 0:
                stages.setdefault(drop["itemId"], {})[stage["code"]] = stage["apCost"]
    return names, by_name, stages


def parse(text, maa):
    names, ids, stages = indexes(maa)
    goals = []
    seen = set()
    for line in text.strip().splitlines():
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) not in (2, 3) or not re.fullmatch(r"[1-9]\d{0,6}", parts[1]):
            raise ValueError("每行填材料名、目标库存和可选的关卡，例如 固源岩 100 1-7")
        item = ids.get(parts[0]) or (parts[0] if parts[0] in names else None)
        if not item or item in seen:
            raise ValueError("材料未知、重名或重复：" + parts[0])
        seen.add(item)
        stage = parts[2].upper() if len(parts) == 3 else ""
        sources = stages.get(item, {})
        if stage and stage not in sources:
            raise ValueError(f"本机常驻关卡资料未列出 {stage} 常规掉落 {names[item]}")
        choices = sorted(sources, key=lambda x: (sources[x], x))
        goals.append(dict(id=item, name=names[item], count=int(parts[1]), stage=stage,
                          sources=choices[:5], cost=sources.get(stage)))
    if len(goals) > 30:
        raise ValueError("单次最多 30 项材料。")
    return goals


def deficits(goals, stock):
    return [{**g, "have": stock.get(g["id"], 0),
             "missing": max(0, g["count"] - stock.get(g["id"], 0))} for g in goals]


def plan_text(goals, stock):
    lines = []
    for row in deficits(goals, stock or {}):
        stage = row["stage"]
        source = (f"{stage} · 每局 {row['cost']} 理智" if stage else
                  "只规划 · " + (" / ".join(row["sources"]) or "未找到常规掉落，核对合成或商店"))
        number = f"{row['have']} / {row['count']}  缺 {row['missing']}" if stock is not None else f"库存待核对 / {row['count']}"
        lines.append(f"{row['name']}    {number}    {source}")
    return "\n".join(lines)


def inventory(value):
    stock = value.get("data")
    # 某些 MaaCore 版本在 DepotInfo 中返回 JSON 字符串；缓存中则是对象。
    if isinstance(stock, str):
        def unique(items):
            if len(dict(items)) != len(items):
                raise ValueError("仓库返回了重复物品，暂停刷取。")
            return dict(items)
        try:
            stock = json.loads(stock, object_pairs_hook=unique)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise ValueError("无法解析仓库识别结果，暂停刷取。") from exc
    if value.get("done") is not True or not isinstance(stock, dict) or not stock or any(
        not isinstance(i, str) or type(q) is not int or q < 0 for i, q in stock.items()
    ):
        raise ValueError("未取得完整仓库识别结果。")
    return stock


def training(catalog, name, current, target, skill=0, mastery=0, wanted=0):
    directory = Path(catalog)
    chars = read(directory / "character.json")
    level = read(directory / "level_table.json")
    names = read(directory / "items_cn.json")
    matches = [op for op in chars.values() if op.get("name") == name]
    if len(matches) != 1:
        raise ValueError("请核对干员全名和训练资料。")
    op = matches[0]
    e, lv, rank = current
    elite, top, goal_rank = target
    for a, b, r in (current, target):
        if not (0 <= a < len(op["phases"]) and 1 <= b <= op["phases"][a]["maxLevel"]
                and 1 <= r <= len(op["allSkillLvlup"]) + 1):
            raise ValueError("精英、等级或技能等级超出范围。")
    if (e, lv) > (elite, top) or rank > goal_rank:
        raise ValueError("目标低于当前练度。")
    if not 0 <= mastery <= wanted <= 3:
        raise ValueError("专精范围为 0 到 3。")
    costs = Counter()
    xp = 0

    def add(items):
        for material in items or []:
            costs[names[material["id"]]] += material["count"]

    while (e, lv) < (elite, top):
        stop = top if e == elite else op["phases"][e]["maxLevel"]
        xp += sum(level["characterExpMap"][e][lv - 1:stop - 1])
        costs["龙门币"] += sum(level["characterUpgradeCostMap"][e][lv - 1:stop - 1])
        if e == elite:
            break
        add(op["phases"][e + 1].get("evolveCost"))
        rarity = int(op["rarity"].split("_")[-1])
        costs["龙门币"] += level["evolveGoldCost"][rarity - 1][e]
        e, lv = e + 1, 1
    for i in range(rank - 1, goal_rank - 1):
        step = op["allSkillLvlup"][i]
        cond = step["unlockCond"]
        if (elite, top) < (int(cond["phase"].split("_")[-1]), cond["level"]):
            raise ValueError("技能升级所需精英阶段或等级不足。")
        add(step["lvlUpCost"])
    if wanted:
        if elite != 2 or goal_rank != 7 or not 1 <= skill <= len(op["skills"]):
            raise ValueError("专精需要精二、技能七级和有效技能编号。")
        levels = op["skills"][skill - 1]["levelUpCostCond"]
        if len(levels) < wanted:
            raise ValueError("专精材料表不完整。")
        for item in levels[mastery:wanted]:
            add(item["levelUpCost"])
    return {k: v for k, v in costs.items() if v}, xp

"""离线改写副本，保留作业作者安排的手动技能与时序。"""

from itertools import combinations


def ready_skills(plan):
    # 仅使用指定的技能编号，不修改技能选择，不把被动或落地技改成主动技。
    allowed = {("塔露拉", 3), ("逻各斯", 3), ("维什戴尔", 3), ("玛恩纳", 3),
               ("银灰", 3), ("艾雅法拉", 3), ("能天使", 2), ("桃金娘", 1)}
    actions = plan["actions"]
    kinds = [a.get("type", "Deploy").lower() for a in actions]
    if kinds[-1] not in ("skilldaemon", "摆完挂机", "开摆"):
        return []
    if any(k not in {"deploy", "部署", "speedup", "二倍速", "skill", "技能", "skillusage", "技能用法"}
           for k in kinds[:-1]):
        return []
    groups = {g["name"]: g["opers"][0]["name"] for g in plan.get("groups") or []}
    fixed = list(plan.get("opers") or [])
    names = [op["name"] for op in fixed]
    if set(names) & set(groups):
        return []
    fixed.extend(g["opers"][0] for g in plan.get("groups") or [])
    protected, placed = set(), []
    for action, kind in zip(actions, kinds):
        raw = action.get("name")
        who = groups.get(raw, raw)
        if kind in ("skill", "技能", "skillusage", "技能用法"):
            if not raw or "location" in action:
                return []
            protected.update([raw, who])
        elif kind in ("deploy", "部署"):
            placed.append(who)
    changed = []
    for op in fixed:
        name, skill = op["name"], op.get("skill")
        if (name, skill) not in allowed or name in protected or placed.count(name) != 1:
            continue
        if op.get("skill_usage", 0) != 0 or op.get("skill_times") or op.get("skill_usage_times"):
            continue
        op["skill_usage"] = 1
        changed.append(f"{name} S{skill}")
    return changed


def choose_reserves(code, plan, box, requests):
    import ark_assist
    import ark_response as response

    if len(requests) > 5 or len({name for name, cost in requests}) != len(requests):
        raise ValueError("后备名单重复或数量超限。")
    for name, cost in requests:
        if name not in response.ROLES or not str(cost).isdecimal() or not 1 <= int(cost) <= 40:
            raise ValueError("请核对后备和首次费用（1 到 40）。")
    if code not in response.FRONT:
        return None
    slots = 12 - len(plan.get("opers") or []) - len(plan.get("groups") or [])
    best = best_key = None
    for size in range(min(slots, 2, len(requests)), 0, -1):
        for candidates in combinations(requests, size):
            try:
                prepared = ark_assist.prepare(code, plan, box, candidates)
            except ValueError:
                continue
            moves = prepared[3]
            # 先扩大保护范围，再考虑互补的救援方式、落点冲突和费用。
            ops = [m for choices in moves.values() for m in choices]
            key = (len({m.target for m in ops}), len({m.role for m in ops}),
                   int(any(m.role == "medic" for m in ops)), len({m.tile for m in ops}),
                   -sum(int(c) for _, c in candidates))
            if best_key is None or key > best_key:
                best, best_key = prepared, key
    return best

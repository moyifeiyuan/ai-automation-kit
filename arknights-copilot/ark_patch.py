"""Explicit, offline edits to a resolved MAA plan. Does not touch the device."""
from copy import deepcopy

END = {"skilldaemon", "摆完挂机", "开摆"}
DEPLOY = {"deploy", "部署"}


def reinforce(source, name, skill, x, y, direction, tiles, *,
              ready=False, reserves=(), after=None):
    """Add one ground operator and optional bench before the idle step.

    'after' denotes a unique deployment. No anchor means immediately before
    SkillDaemon. Keep later actions (including the two roadblocks) in order.
    """
    plan = deepcopy(source)
    actions = plan["actions"]
    ops = plan.get("opers") or []
    groups = plan.get("groups") or []
    plan["opers"] = ops
    names = {o["name"] for o in ops}
    for group in groups:
        names.add(group["name"])
        names.update(o["name"] for o in group["opers"])
    extra = [(name, skill), *reserves]
    if len(ops) + len(groups) + len(extra) > 12:
        raise ValueError("加入后超过 12 人")
    for op, num in extra:
        if not isinstance(op, str) or not op.strip() or op != op.strip() or op in names:
            raise ValueError("干员或备选组重名，或名称为空")
        if type(num) is not int or num not in (1, 2, 3):
            raise ValueError("技能编号应为 1、2 或 3")
        names.add(op)
    if direction not in ("Left", "Right", "Up", "Down"):
        raise ValueError("朝向无效")
    if (type(x) is not int or type(y) is not int or not 0 <= y < len(tiles)
            or not 0 <= x < len(tiles[y]) or tiles[y][x]["buildableType"] != 1):
        raise ValueError("指定位置并非可部署地面")
    kinds = [a.get("type", "Deploy").lower() for a in actions]
    if not actions or kinds[-1] not in END or any(k in END for k in kinds[:-1]):
        raise ValueError("作业须以唯一的 SkillDaemon 收尾")
    if any(k in {"movecamera", "移动镜头", "checkifstartover", "检查重开",
                 "setunitlocation", "设置单位坐标"} for k in kinds):
        raise ValueError("不自动改写换场、重开或自定义坐标作业")
    if any(a.get("location") == [x, y] or a.get("name") in {op for op, _ in extra}
           for a in actions):
        raise ValueError("与原作业位置或动作冲突")
    index = len(actions) - 1
    if after is not None:
        hits = [i for i, a in enumerate(actions)
                if kinds[i] in DEPLOY and a.get("name") == after]
        if len(hits) != 1:
            raise ValueError("指定的前置部署必须恰好出现一次")
        index = hits[0] + 1
    for op, num in extra:
        ops.append(dict(name=op, skill=num, skill_usage=int(bool(ready and op == name))))
    actions.insert(index, dict(type="Deploy", name=name, location=[x, y], direction=direction))
    return plan

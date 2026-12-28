"""主线险地队列。每次开战都由独立的预检/执行进程负责。"""

import copy
import json
import re
import time
from pathlib import Path

import ark_firstclear as ark


def stages(start, end):
    def split(text):
        if not re.fullmatch(r"[1-9]\d?-(?:0|[1-9]\d?)", text):
            raise ValueError("请输入主线编号，例如 17-9。")
        return list(map(int, text.split("-")))

    chapter, a = split(start)
    other, b = split(end or start)
    if chapter != other or not a <= b < a + 10:
        raise ValueError("起止须为同章正序连续关，单次最多 10 关。")
    return [f"{chapter}-{i}" for i in range(a, b + 1)]


def limits(retries, budget):
    if type(retries) is not int or retries not in (0, 1, 2):
        raise ValueError("每关额外重试次数须为 0、1 或 2。")
    if type(budget) is not int or not 1 <= budget <= 999:
        raise ValueError("请输入 1 到 999 的整数理智上限。")


def substitutions(rows):
    # 只在作业作者明确给出的同组候选中替换，技能与练度要求一起保留。
    for row in list(rows):
        source = row["source"]
        for i, group in enumerate(source.get("groups") or []):
            for op in group["opers"]:
                if op["name"] in row["members"]:
                    continue
                changed = copy.deepcopy(source)
                changed["groups"][i]["opers"] = [copy.deepcopy(op)]
                yield row["title"] + " · 换 " + op["name"], changed


def unique(rows):
    seen = set()
    result = []
    for row in rows:
        team = frozenset(row["members"])
        if team and team not in seen:
            result.append(row)
            seen.add(team)
    return result


def prepare(settings, paths, call, emit):
    limits(settings["retries"], settings["budget"])
    codes = stages(settings["code"], settings["end"])
    if settings["mode"] != "Adverse":
        raise ValueError("队列仅支持主线险地。")
    groups = {}
    if paths:
        for path in paths:
            data = json.loads(Path(path).read_text("utf-8-sig"))
            sid = data.get("stage_name") if isinstance(data, dict) else None
            if not isinstance(sid, str):
                raise ValueError("本地文件缺少 stage_name。")
            groups.setdefault(sid, []).append(path)
    if any(len(group) > 12 for group in groups.values()):
        raise ValueError("每关最多导入 12 份作业，请减少文件数量。")
    queue = []
    for code in codes:
        emit(f"{code} 预检中")
        job = dict(settings, code=code, task="files" if paths else "find", files_by_id=groups)
        try:
            data = call(job, lambda msg: emit(code + "  " + msg))
        except Exception as e:
            raise ValueError(f"{code} 预检停止 · {e}") from e
        rows = unique(data["rows"])
        if not rows:
            raise ValueError(code + " 没有可用阵容")
        queue.append((code, rows))
    return queue


def review(folder, events, state):
    actions = [(d.get("details") or {}) for _, d in events if d.get("what") == "CopilotAction"]
    last = actions[-1] if actions else {}
    activity = str(last.get("action") or "无动作回调")
    target = str(last.get("target") or "")
    risks, landed = [], []
    log = folder / "response.jsonl"
    if log.is_file():
        for line in log.read_text("utf8").splitlines():
            record = json.loads(line)
            if record.get("response") == "持续掉血" and record.get("target"):
                risks.append(record["target"])
            if record.get("response") == "落地核实":
                landed.append(record["move"]["name"])
    phase = "pressure" if risks else "late" if activity == "SkillDaemon" else "early"
    text = f"动作回调 {len(actions)} 次，最后 {activity} {target}".strip()
    if risks:
        text += "，掉血预警 " + "、".join(dict.fromkeys(risks))
    if landed:
        text += "，已补位 " + "、".join(landed)
    return dict(state=state, phase=phase, risks=list(dict.fromkeys(risks)), landed=landed, text=text)


def alternate(rows, previous, used, report):
    options = [row for row in rows if frozenset(row["members"]) not in used]
    if not options:
        return None, "没有未尝试的不同阵容"
    phase = report["phase"]
    def score(row):
        st = row["stats"]
        cost = 3 * st["checks"] + 4 * st["weak"]
        if phase == "early":
            return (cost + 2 * st["manual"] + st["actions"], -st["defenders"])
        if phase == "pressure":
            protected = set(row.get("protected", ())).intersection(report["risks"])
            return (cost - 4 * len(protected) - 3 * st["medics"] - 2 * st["defenders"], st["manual"])
        return (cost - 2 * st["defenders"] - st["medics"] - st["reserves"], st["manual"])
    row = min(options, key=score)
    reason = {"early": "优先简化操作", "pressure": "优先保护掉血目标、增加医防", "late": "优先增强挂机期防守"}[phase]
    added = sorted(set(row["members"]) - set(previous["members"]))
    removed = sorted(set(previous["members"]) - set(row["members"]))
    return row, f"{reason}，换入 {'、'.join(added) or '无'}，换出 {'、'.join(removed) or '无'}"


def execute(settings, queue, call, emit, stop, logdir):
    limits(settings["retries"], settings["budget"])
    if settings["mode"] != "Adverse" or [c for c, _ in queue] != stages(settings["code"], settings["end"]):
        raise ValueError("队列与预检不一致。")
    logdir.mkdir(parents=True, exist_ok=True)
    log = logdir / f"route_{time.time_ns()}.json"
    left, won, attempts = settings["budget"], [], []
    previous = None

    def update(message):
        ark.save(log, dict(won=won, attempts=attempts, remaining=left, status=message))
        emit(message)

    def finish(message):
        info = f"{message} · 通过 {len(won)}/{len(queue)} 关，已记录 {len(attempts)} 局，预算余 {left}"
        update(info)
        return info + "\n\n" + "\n".join(a["summary"] for a in attempts) + "\n\n记录 " + log.name

    for code, rows in queue:
        row = rows[0]
        used = set()
        reason = "首选"
        for index in range(settings["retries"] + 1):
            if stop.is_set():
                return finish("已停止")
            if left <= 0:
                return finish("已达理智上限")
            if not row or frozenset(row["members"]) in used:
                return finish(code + " 没有新阵容")
            used.add(frozenset(row["members"]))
            title = f"{code} 第 {index + 1} 局 {row['title']}"
            update(title + " · " + reason)
            job = dict(settings, code=code, task="run", row=row, route=True, previous=previous, remaining=left)
            try:
                result = call(job, lambda msg: emit(title + " · " + msg))
            except Exception as exc:
                return finish(f"{code} 中止，当前局请核对现场 · {str(exc)[:240]}")
            state, cost = result["state"], result["cost"]
            if type(cost) is not int or not 0 < cost <= left or result["code"] != code:
                return finish("返回的关卡或消耗不符，已停止")
            left -= cost
            report = result["report"]
            label = {"won": "通过", "lost": "失败"}.get(state, "未核实")
            summary = f"{title} · {label} · {reason}\n{report['text']}"
            attempts.append(dict(summary=summary, report=report, cost=cost, team=row["members"]))
            previous = dict(code=code, state=state)
            if state == "won":
                won.append(code)
                update(code + " 结算已核实")
                break
            if state != "lost":
                detail = "，请核对剧情与结算，勿重复开战" if report.get("story") else ""
                return finish(code + " 未确认胜负，已停止" + detail)
            if index == settings["retries"]:
                return finish(code + " 失败，已达重试上限")
            row, reason = alternate(rows, row, used, report)
            if row is None:
                return finish(code + " · " + reason)
    return finish("队列完成")

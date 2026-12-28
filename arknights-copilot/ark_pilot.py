"""把用户句子转成受限的本机计划。模型不能设置路径、地址、命令或执行权限。"""
import json
import re
from datetime import datetime, timezone
from dataclasses import replace
from pathlib import Path

import ark_advisor as ai
import ark_materials as materials
import ark_route as route

TASKS = ("Recruit", "Infrast", "Fight", "Mall", "Award", "Depot")
DEFAULT = ["Recruit", "Infrast", "Fight", "Mall", "Award"]
STAGE = r"[A-Z0-9]{1,10}(?:-[A-Z0-9]{1,8}){1,3}"
PROMPT = """你是小白，明日方舟桌面助手。只输出一条 JSON 计划，不输出代码块。不要执行指令或声称已执行。
previous 是上次目标或需要澄清的上句话及问题。用户可在上次目标上改参数，新的无关请求不要继承。只使用以下格式，不添加字段。缺省字段可省略。
{"kind":"route","start":"17-9","end":"17-11","retries":1,"budget":90,"goal":"稳妥"} 主线险地，单关可省略 end。整章用 chapter 整数替代 start/end。重试0到2。goal 可为稳妥、小队、省操作。
{"kind":"single","stage":"1-7","mode":"Normal","goal":"稳妥"} 普通、突袭、演习单关分别是 Normal、Raid、Exercise。
{"kind":"daily","tasks":["Recruit","Infrast","Fight","Mall","Award"],"stage":"","event":false,"limit":40,"schedule":false} 任务名依次为公招、基建、理智作战、信用商店、领奖，另有 Depot 仓库。收菜默认上述五项。每天九点托管才将 schedule 置 true，不支持其他时间。优先活动用 event=true，不编造关卡。
{"kind":"farm","item":"固源岩","count":100,"stage":"1-7","limit":20,"schedule":false} count 是目标总库存，关卡不知道则省略。没有目标库存的刷关用 daily 只选 Fight。
{"kind":"train","name":"维什戴尔","elite":2,"level":90,"rank":7,"skill":3,"mastery":3} 养成计划。可附 current 为当前[精英,等级,基础技能等级]，owned 为当前指定技能专精等级，只能填用户明确给的当前值。未提专精时 skill、mastery 均为0。
{"kind":"sync"} 识别账号干员和仓库。{"kind":"report"} 今日战报。{"kind":"device"} 检查设备。
{"kind":"ask","question":"一句中文澄清问题"} 多个互斥要求、闲聊、不支持的操作或信息不足时用此格式。不能碎石、用药、切号、直接升级、购买付费项目、删除数据或操作 Windows。"""
SECRET = re.compile(r"(?i)(?:sk-[a-z0-9_-]{8,}|bearer\s+\S+|(?:api[ _-]?key|密钥|密码)\s*[:=：]\s*\S+)")


def connect(provider, cfg):
    """只在所选官方服务内匹配可用预设，不向其他平台试投密钥。"""
    cfg.endpoint()
    models = ai.MODELS.get(provider, ())
    if models and cfg.base == ai.PRESETS[provider][1] and cfg.model in models:
        try:
            ids = ai.available(cfg)
        except ai.AdvisorError:
            ids = []
        if ids and cfg.model not in ids:
            best = next((m for m in models if m in ids), None)
            if best:
                cfg = replace(cfg, model=best)
    ai.ask(cfg, "连接测试，请只回复 OK。")
    return cfg


def request_plan(cfg, text, previous=None):
    text = text.strip()
    if not 1 <= len(text) <= 500:
        raise ai.AdvisorError("请用 1 到 500 字描述目标。")
    if SECRET.search(text) or (cfg.key and len(cfg.key) >= 6 and cfg.key in text):
        raise ai.AdvisorError("消息疑似包含密钥，已拦截。请只在密钥框填写。")
    payload = dict(previous=previous, message=text)
    raw = ai.ask(cfg, PROMPT + "\n" + json.dumps(payload, ensure_ascii=False))
    return parse(raw)


def parse(raw):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)
    def check(ok):
        if not ok:
            raise ValueError

    def num(key, low, high):
        check(type(obj[key]) is int and low <= obj[key] <= high)

    def word(key):
        check(isinstance(obj[key], str) and re.fullmatch(r"[\w·\-（）()]+", obj[key]) and len(obj[key]) <= 32)

    def fields(required="", **optional):
        names = set(required.split())
        check(names <= obj.keys() <= names | optional.keys() | {"kind"})
        for k, v in optional.items():
            obj.setdefault(k, v)

    try:
        fence = re.fullmatch(r"\x60{3}(?:json)?\s*(.*?)\s*\x60{3}", raw.strip(), re.S | re.I)
        obj = json.loads(fence[1] if fence else raw, object_pairs_hook=unique)
        check(isinstance(obj, dict))
        kind = obj["kind"]
        if kind in ("sync", "report", "device"):
            fields()
        elif kind == "ask":
            fields("question")
            q = obj["question"]
            check(isinstance(q, str) and q.isprintable() and 1 <= len(q) <= 180)
        elif kind in ("route", "single"):
            if kind == "route":
                opts = dict(retries=1, budget=90, goal="稳妥")
                if "chapter" in obj:
                    fields("chapter", **opts)
                    num("chapter", 1, 99)
                else:
                    fields("start", end="", **opts)
                    check(isinstance(obj["end"], str))
                    route.stages(obj["start"], obj["end"])
                route.limits(obj["retries"], obj["budget"])
            else:
                fields("stage mode", goal="稳妥")
                check(re.fullmatch(STAGE, obj["stage"]) and obj["mode"] in ("Normal", "Raid", "Exercise"))
            check(obj["goal"] in ("稳妥", "小队", "省操作"))
        elif kind in ("daily", "farm"):
            if kind == "daily":
                fields(tasks=DEFAULT.copy(), stage="", event=False, limit=40, schedule=False)
                t = obj["tasks"]
                check(isinstance(t, list) and 1 <= len(t) == len(set(t)) <= len(TASKS)
                      and all(v in TASKS for v in t))
                check(type(obj["event"]) is bool and not (obj["event"] and obj["stage"]))
                check(not (obj["event"] or obj["stage"]) or "Fight" in t)
            else:
                fields("item count", stage="", limit=20, schedule=False)
                word("item")
                num("count", 1, 9999999)
            check(isinstance(obj["stage"], str) and (not obj["stage"] or re.fullmatch(STAGE, obj["stage"])))
            check(type(obj["schedule"]) is bool)
            num("limit", 1, 99)
        elif kind == "train":
            fields("name elite level", rank=7, skill=0, mastery=0, current=None, owned=None)
            word("name")
            num("elite", 0, 2)
            num("level", 1, 90)
            num("rank", 1, 7)
            num("skill", 0, 3)
            num("mastery", 0, 3)
            check(not obj["mastery"] or (obj["skill"] and obj["elite"] == 2 and obj["rank"] == 7))
            if obj["owned"] is not None:
                num("owned", 0, obj["mastery"])
            c = obj["current"]
            if c is not None:
                check(isinstance(c, list) and len(c) == 3 and all(type(i) is int for i in c))
                check(0 <= c[0] <= 2 and 1 <= c[1] <= 90 and 1 <= c[2] <= 7)
        else:
            raise ValueError
        return obj
    except (TypeError, ValueError, KeyError, RecursionError, AttributeError):
        raise ai.AdvisorError("计划格式或范围不符，未修改配置。试试写清关卡号和目标数量。") from None


def rank(row, goal):
    s = row["stats"]
    risk = 4 * s["weak"] + 3 * s["checks"]
    metric = {"小队": s["members"], "省操作": s["actions"] + s["manual"] * 2,
              "稳妥": s["manual"] - s["medics"] - s["defenders"] - s["reserves"]}[goal]
    return risk, metric


def chapter_window(maa, work, number):
    overview = materials.read(Path(maa) / "resource/Arknights-Tile-Pos/overview.json")
    codes = sorted({int(v["code"].split("-")[1]) for v in overview.values()
                    if re.fullmatch(f"{number}-[0-9]+", v.get("code", ""))
                    and re.fullmatch(r"main_\d+[-_]\d+", v.get("stageId", ""))})
    todo = [n for n in codes if not any(Path(work).glob(f"{number}-{n}_*_Adverse_*/verified.json"))]
    if not todo:
        raise ValueError("关卡表没有可推进的主线险地，或本机已记录全通。")
    last = todo[0]
    for n in todo[1:10]:
        if n != last + 1:
            break
        last = n
    return f"{number}-{todo[0]}", f"{number}-{last}", len(todo) - (last - todo[0] + 1)


def reserve_costs(box, catalog, names):
    """用本人潜能和本机资料估算部署费用。部署前仍由原有卡面核验把关。"""
    path = Path(catalog) / "character.json"
    if not catalog or not path.is_file():
        return {}
    chars = materials.read(path)
    result = {}
    for name in names:
        have = box.get(name, {})
        potential = have.get("potential")
        if have.get("elite") != 2 or type(potential) is not int or not 1 <= potential <= 6:
            continue
        op = chars.get(have.get("id"))
        if not op or op.get("name") != name:
            continue
        try:
            cost = op["phases"][2]["attributesKeyFrames"][0]["data"]["cost"]
            for rank in op["potentialRanks"][:potential - 1]:
                mods = ((rank.get("buff") or {}).get("attributes") or {}).get("attributeModifiers") or []
                cost += sum(a["value"] for a in mods if a.get("attributeType") == "COST"
                            and a.get("formulaItem") == "ADDITION")
            if int(cost) == cost and 1 <= cost <= 40:
                result[name] = str(int(cost))
        except (IndexError, KeyError, TypeError, ValueError):
            continue
    return result


def event_stage(maa, now=None):
    file = Path(maa) / "cache/gui/StageActivityV2.json"
    now = now or datetime.now(timezone.utc)
    if not file.is_file():
        return ""
    choices = []
    try:
        events = materials.read(file).get("Official", {}).get("sideStoryStage", {}).values()
    except (OSError, ValueError, AttributeError):
        return ""
    for data in events:
        try:
            active = data["Activity"]
            def utc(k):
                return datetime.strptime(active[k], "%Y/%m/%d %H:%M:%S").replace(tzinfo=timezone.utc)
            if utc("UtcStartTime") <= now < utc("UtcExpireTime"):
                for stage in data["Stages"]:
                    name = stage.get("Value", "")
                    if re.fullmatch(r"[A-Z0-9]{1,8}-[1-9]\d?", name):
                        choices.append((int(name.split("-")[1]), name))
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    return max(choices)[1] if choices else ""


def daily_plan(intent, profile):
    p = dict(profile, targets="", stage=intent["stage"], limit=intent["limit"],
             enabled=intent["schedule"], event=intent.get("event", False))
    if intent["kind"] == "farm":
        p["tasks"] = ["StartUp", "Fight"]
        line = f"{intent['item']} {intent['count']} {intent['stage']}".strip()
        goal = materials.parse(line, p["device"]["maa"])[0]
        stage = goal["stage"] or next(iter(goal["sources"]), "")
        if not stage:
            raise ValueError("未找到这个材料的常驻常规掉落，请先在材料规划里核对合成途径。")
        p["stage"] = ""
        p["targets"] = f"{goal['name']} {goal['count']} {stage}"
    else:
        p["tasks"] = ["StartUp", *intent["tasks"]]
    return p

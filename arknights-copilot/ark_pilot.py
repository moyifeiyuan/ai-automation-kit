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
PROMPT = """明日方舟仅输出紧凑JSON，省略未知项。追问改previous，新任务独立。拒绝用药碎石、直接执行。不明/不支持→{"kind":"ask","question":"中文追问"}
所有关卡编号必须原样保留连字符，按字符串输出，禁止计算减法。险地{"kind":"route","start":"17-9","end":"17-11","retries":1,"budget":90,"goal":"稳妥"} 整章用chapter整数替换起止。goal可小队/省操作
single stage,mode普通Normal/突袭Raid/演习Exercise,goal
daily tasks数组Recruit公招/Infrast基建/Fight作战/Mall信用/Award领奖/Depot仓库;event优先活动
farm item,count目标总库存
日常与刷取可选stage,limit局数,schedule布尔仅每天9点。限时活动不猜关卡
train name,elite,level,rank技能等级,skill技能号,mastery专精;仅明示才填current[精,级,技能等级],owned当前专精
sync同步/report战报/device设备"""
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
            best = next((m for m in models if m in ids and m not in ("deepseek-v4-pro", "qwen-max")), None)
            if best:
                cfg = replace(cfg, model=best)
    ai.ask(cfg, "连接测试，请只回复 OK。")
    return cfg


def local_plan(text, previous=None):
    """只接受完整、无歧义的本地句式，所有结果再走公共校验。"""
    import unicodedata
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).rstrip("。.!！")
    s = re.sub(r"^(?:请)?(?:帮我|给我)?", "", s)
    s = s.replace("，", ",").replace("、", ",")
    if re.fullmatch(r"(?:查看|查|看下|看一下)?(?:今日|今天的?|本日)?战报", s):
        return {"kind": "report"}
    if s in ("检测设备", "检查设备", "检查模拟器", "同步账号", "同步干员和仓库"):
        return {"kind": "sync" if s.startswith("同步") else "device"}

    def checked(obj):
        return parse(json.dumps(obj, ensure_ascii=False))

    def quantity(value):
        return int(value.translate(str.maketrans("零一二两三", "01223")))

    def route_options(parts):
        opts = {}
        for v in parts:
            m = re.fullmatch(r"(?:理智预算|理智|预算|最多用|最多消耗|上限)(?:改成|改为|改到|改|为|设为)?(\d+)(?:理智)?", v)
            r = re.fullmatch(r"(?:每关)?(?:只|最多)?重试(?:改成|改为)?([零一二两\d]+)次?", v)
            if m:
                key, value = "budget", int(m[1])
            elif r or v == "不重试":
                key, value = "retries", quantity(r[1]) if r else 0
            elif v in ("求稳", "稳妥", "优先求稳", "小队", "省操作"):
                key, value = "goal", v if v in ("小队", "省操作") else "稳妥"
            else:
                return None
            if key in opts:
                return None
            opts[key] = value
        return opts

    main, *parts = s.split(",")
    before = previous or {}
    if before.get("kind") == "route":
        if re.fullmatch(r"(?:改成|改为)\d+理智", main) and not parts:
            main = "预算" + main
        opts = route_options([main] + parts)
        if opts:
            return checked(dict(before, **opts))
    if before.get("kind") in ("daily", "farm"):
        m = re.fullmatch(r"(?:最多|上限|局数)(?:改为|改成|改)?(\d+)局", s)
        if m:
            return checked(dict(before, limit=int(m[1])))

    stage = r"(\d{1,2}-\d{1,2})"
    m = re.fullmatch(r"(?:推|打|推关|打通)?(险地)?" + stage + r"(?:(?:到|至|~)" + stage + r")?(险地)?", main)
    if m and (m[1] or m[4]):
        opts = route_options(parts)
        if opts is not None:
            return checked(dict(kind="route", start=m[2], end=m[3] or "", **opts))
    m = re.fullmatch(r"(?:推|打|打通)?第?(\d{1,2}|十七)章险地", main)
    if m:
        opts = route_options(parts)
        if opts is not None:
            return checked(dict(kind="route", chapter=17 if m[1] == "十七" else int(m[1]), **opts))
    m = re.fullmatch(r"(?:打)?(普通|突袭|演习)?(" + STAGE + r")(普通|突袭|演习)?", s.upper())
    if m and bool(m[1]) != bool(m[3]):
        return checked(dict(kind="single", stage=m[2], mode={"普通":"Normal", "突袭":"Raid",
                            "演习":"Exercise"}[m[1] or m[3]]))

    m = re.fullmatch(r"(每天(?:早上|上午)?(?:九点|9点|0?9:00))?收菜(?:,优先刷?活动)?(?:,最多(\d+)局)?", s)
    if m:
        return checked(dict(kind="daily", schedule=bool(m[1]), event="活动" in s, limit=int(m[2] or 40)))
    m = re.fullmatch(r"(?:把)?([\u4e00-\u9fffA-Za-z0-9·-]{1,20})刷到(\d+)个?(?:,最多(\d+)局)?", s)
    if m and not re.search("不|别|取消|除非|如果|停止|不要", m[1]):
        return checked(dict(kind="farm", item=m[1], count=int(m[2]), limit=int(m[3] or 20)))
    m = re.fullmatch(r"(?:规划|计算)([\u4e00-\u9fffA-Za-z0-9·]{1,16})精[二2](\d+)级(?:,([一二三123])技能专([一二三123]))?", s)
    if m:
        return checked(dict(kind="train", name=m[1], elite=2, level=int(m[2]),
                            skill=quantity(m[3] or "0"), mastery=quantity(m[4] or "0")))
    return None


def plan_prompt(text, previous=None):
    fields = dict(message=text)
    if previous:
        fields["previous"] = previous
    return PROMPT + "\n" + json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


def request_plan(cfg, text, previous=None):
    text = text.strip()
    if not 1 <= len(text) <= 500:
        raise ai.AdvisorError("请用 1 到 500 字描述目标。")
    if SECRET.search(text) or (cfg.key and len(cfg.key) >= 6 and cfg.key in text):
        raise ai.AdvisorError("消息疑似包含密钥，已拦截。请只在密钥框填写。")
    raw = ai.ask(cfg, plan_prompt(text, previous))
    result = parse(raw)
    if result["kind"] in ("route", "single"):
        seen = re.findall(r"(?<![A-Z0-9-])\d{1,2}-\d{1,2}(?![A-Z0-9-])", text.upper())
        stages = {result.get(k) for k in ("stage", "start", "end")}
        if seen and not set(seen) <= stages:
            raise ai.AdvisorError("回复中的关卡与指令不符，请核对编号。未执行操作。")
    return result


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


def review_prompt(folder):
    latest = max(Path(folder).glob("route_[0-9]*.json"), default=None, key=lambda f: f.stat().st_mtime_ns)
    if not latest or not re.fullmatch(r"route_[0-9]+\.json", latest.name):
        raise ValueError("没有连续推关记录。")
    rows = []
    for turn in materials.read(latest).get("attempts", [])[-30:]:
        r = turn.get("report", {})
        if r.get("state") != "lost":
            continue
        phase = r.get("phase")
        if phase not in ("pressure", "late", "early"):
            continue
        rows.append([phase, len(r.get("risks", [])), len(r.get("landed", [])), len(turn.get("team", []))])
    if not rows:
        raise ValueError("最近队列没有已核实的失败，未调用模型。")
    prompt = ("仅根据方舟险地失败统计，给出两条能在游戏里核实的改进建议，中文150字以内。"
              "每行依次是阶段(pressure持续掉血，late技能挂机，early其他)、掉血预警人数、补位次数、阵容人数。"
              "无法判断具体漏怪原因，不猜站位或干员。"+json.dumps(rows))
    return latest.name, prompt, len(rows)

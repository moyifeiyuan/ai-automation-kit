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
PROMPT = """你是明日方舟计划解析器。只返回一个紧凑JSON对象。message是请求，previous只供追问使用。保留关卡编号和连字符，不做减法。禁止扩大范围、增加日程、用药、碎石和直接执行。信息不足或不支持用{"kind":"ask","question":"中文追问"}。
险地{"kind":"route","start":"17-9","end":"17-11","retries":1,"budget":90,"goal":"稳妥"} 单关省略end，整章用整数chapter代替起止。goal还可选小队或省操作。
单关{"kind":"single","stage":"AB-EX-3","mode":"Raid"} 普通Normal、突袭Raid、演习Exercise。
日常{"kind":"daily","tasks":["Fight"],"event":true,"limit":20} 仅指定任务。Recruit公招 Infrast基建 Mall信用 Award领奖 Depot仓库 Fight刷关。活动不猜关卡。
材料{"kind":"farm","item":"固源岩","count":100} count目标总库存。日常与刷取可选stage和limit局数，明确每天九点才填schedule为true。
养成{"kind":"train","name":"维什戴尔","elite":2,"level":90,"rank":7,"skill":3,"mastery":3} 仅明确提供时填current[精,级,技能等级]和owned当前专精。
内存或卡顿诊断{"kind":"memory"}，查看上次演习{"kind":"recap"}，新手引导{"kind":"help"}。
雪山降临 OS-EX-2、OS-EX-3、OS-EX-5 普通演习{"kind":"practice","stage":"OS-EX-3"}。禁止填重试次数、PID 或系统命令。
{"kind":"sync"}同步 {"kind":"report"}战报 {"kind":"device"}设备。"""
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


CHINESE = "零一二三四五六七八九"
CHAPTER = r"(?:[0-9]{1,2}|[一二三四五六七八九]?十[一二三四五六七八九]?|[一二三四五六七八九])"
CODE = r"(?<![A-Z0-9-])(" + STAGE + r")(?![A-Z0-9-])"
MODES = {"险地": "route", "演习": "Exercise", "突袭": "Raid", "普通": "Normal", "常规": "Normal"}


def chapter(text):
    if text.isdecimal():
        return int(text)
    tens, sep, ones = text.partition("十")
    if not sep:
        return CHINESE.index(text)
    return 10 * CHINESE.index(tens or "一") + CHINESE.index(ones or "零")


def replace_stage(s, previous):
    match = re.fullmatch(r"(?:请)?(?:把|将)?(" + STAGE + r")(?:改成|换到|改为|换成|改到)(" + STAGE + r")", s.upper())
    if not match:
        return None
    old, new = match.groups()
    before = previous or {}
    if before.get("kind") not in ("single", "route", "daily", "farm") or old not in (
            before.get("start"), before.get("end"), before.get("stage")):
        raise ai.AdvisorError("原关卡与上一个目标不符，请写明完整目标。")
    updated = dict(before)
    for field in ("start", "end", "stage"):
        if updated.get(field) == old:
            updated[field] = new
    return parse(json.dumps(updated))


# 数词只在明确的数量、限额位置转换。保留干员名、关卡号和技能编号。
HAN_DIGITS = "零〇一二两三四五六七八九十百千万"
HAN = f"[{HAN_DIGITS}]+"
ONE_TRY = r"(?:只|仅|就|最多)?(?:试|打|来)1(?:把|局|次)"
STOP_AFTER_LOSS = (
    r"(?:翻车|失败|输了|漏怪)(?:就|后)?(?:停下?|收手|不再来|不再尝试)"
    r"|(?:不|别|不要|不准|不用)(?:再)?(?:重开|重打|重试|再来)"
)
NEG_MODE = re.compile(r"(?:不要打|别打|不打|不是|不要|别选|不选|不用打)\s*(普通|常规|突袭|演习|险地)")
FUTURE = r"明天|明早|明晚|明日(?!方舟)|后天|下周|今晚|下午|晚上|晚间|晚点|稍后|过一会|今天不打"
CLOCK = r"早上|上午|中午|凌晨|(?<!\d)\d{1,2}[:点]|[零一二三四五六七八九十两]点(?!理智)"
DAILY_TIME = r"每天(?:早上|上午)?(?:九点|9点|0?9:00)"


def numeric(text):
    def convert(m):
        raw = m[0].replace("两", "二").replace("〇", "零")
        digit = "[一二三四五六七八九]"
        if not re.fullmatch(rf"(?:{digit}百(?:零{digit}|{digit}十{digit}?)?|{digit}?十{digit}?|[零一二三四五六七八九])", raw):
            raise ai.AdvisorError("请用阿拉伯数字写明预算、局数或目标，未执行操作。")
        if "百" in raw:
            return str(CHINESE.index(raw[0]) * 100 + (chapter(raw[2:].lstrip("零")) if raw[2:] else 0))
        return str(chapter(raw))

    # “精二九十级”中，第一个二指精英阶段。数字形式“精2九十级”同理。
    text = re.sub(r"(?<=精[零一二012])" + HAN + r"(?=级)", convert, text)
    unit = r"(?:点?理智|局|次|把|个|章|级)"
    text = re.sub(rf"(?<![0-9{HAN_DIGITS}]){HAN}(?=\s*{unit})", convert, text)
    return re.sub(r"(?:理智(?:预算)?|预算|上限)(?:卡在|为|改成|改为|设为|最多|别超)?\s*(" + HAN + r")(?=$|[,。！!])",
                  lambda m: m[0][:-len(m[1])] + re.sub(HAN, convert, m[1]), text)


def no_retry(text):
    # “重试一次”和“再来一次”都允许额外一局，含义与“只试一次”不同。
    return bool(re.search(STOP_AFTER_LOSS, text) or re.search(r"(?<![重再])" + ONE_TRY, text))


def check_time(s, before, inherited, scheduled):
    """日常只支持本次执行或每天 09:00，不能代替未来的一次性预约。"""
    recurring = bool(re.search(r"每天|每日|定时", s))
    times = re.findall(r"(?<!\d)(?:\d{1,2}:\d{2}|\d{1,2}点|[零一二两三四五六七八九十]+点)(?:半|一刻|三刻|[零一二两三四五六七八九十\d]+分?)?", s)
    if re.search(FUTURE, s) or re.search(r"只(?:跑|做|执行)?1次.*(?:早上|上午|九点|9点)", s):
        return False
    if not scheduled:
        return not (recurring or re.search(CLOCK, s) or (inherited and before.get("schedule")))
    if re.search(r"(?:只|仅|就)(?:跑|来|做|执行)?(?:1次|这次|今天|本次)|仅这次|只这次|"
                 r"(?:别|不|无需|不能).{0,5}(?:每天|每日|定时|托管|重复)|凌晨|中午|晚|不要", s):
        return False
    if not times:
        return bool(inherited and before.get("schedule") and not re.search(CLOCK, s))
    return recurring and len(times) == 1 and times[0] in ("9点", "09点", "九点", "09:00", "9:00")


PRACTICE = {"OS-EX-2": "敬友邻", "OS-EX-3": "御外敌", "OS-EX-5": "皮毛加身"}
MEMORY = r"内存|RAM\b|电脑.{0,5}(?:卡|慢)|模拟器.{0,5}卡"
EXERCISE = r"演习|练习|试练|模拟作战|练一练|练一下|练(?=(?:OS-)?EX)"


def helper_intent(text, previous=None):
    import unicodedata

    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).upper().rstrip("。.!！?")
    s = s.replace("—", "-").replace("–", "-")
    before = previous or {}
    if re.search(r"不要|取消|先别|别打|别清|不练|不演习|别练|不执行|不用了|禁止|暂时不|停止", s):
        return None
    if re.search(MEMORY, s):
        if re.search(r"关卡|演习|突袭|险地|收菜|刷到", s):
            return dict(kind="ask", question="请先发一个目标。可以先发「检查内存」，再发作战要求。")
        return dict(kind="memory")
    if re.fullmatch(
        r"(?:帮我)?(?:看一下|看看|查看|上次的?)?(?:演习复盘|复盘|上次演习|演习记录|为什么失败了?|上次怎么输的)",
        s,
    ):
        return dict(kind="recap")
    if s in ("不会用", "怎么用", "你能做什么", "你会什么", "能干嘛", "帮助", "新手教程", "我该做什么"):
        return dict(kind="help")
    if (
        before.get("kind") == "practice"
        and before.get("stage") in PRACTICE
        and s in ("换个关", "换一关", "再练一次", "再试一次", "继续演习")
    ):
        if s.startswith("换"):
            return dict(kind="ask", question="想练哪关？可以发「练 EX-2」「练 EX-3」或「练 EX-5」。")
        return dict(kind="practice", stage=before["stage"])
    if re.search(EXERCISE, before.get("clarify", "").upper()) and re.fullmatch(r"(?:OS-?)?EX-?[235]", s):
        s = "演习" + s
    if not re.search(EXERCISE, s):
        return None
    flat = re.sub(r"(?<![A-Z0-9-])(?:OS-?)?EX-?([235])(?![A-Z0-9-])", r"OS-EX-\1", s)
    codes = re.findall(CODE, flat)
    if not codes and not re.search(r"[0-9]", s):
        named = [k for k, v in PRACTICE.items() if v in s]
        if not named:
            return dict(
                kind="ask",
                question="想试哪关？发「练 EX-2」「练 EX-3」或「练 EX-5」。我会用《雪山降临》的普通演习。",
            )
        codes = named
    if not any(c in PRACTICE for c in codes):
        return None
    if len(codes) != 1 or re.search("突袭|实战|险地|正式|定时|每天|代打|刷到|碎石|用药|连打|批量", s):
        return dict(
            kind="ask", question="一次只能安排一关普通演习。请单独发关卡号和模式，例如「演习 OS-EX-3」。"
        )
    return dict(kind="practice", stage=codes[0])


def verify_scope(text, previous, plan):
    """核对模型提案。关卡精确比对，禁止把既有目标当成扩大范围的权限。"""
    import unicodedata
    if plan["kind"] == "ask":
        return plan
    before = previous or {}
    s = unicodedata.normalize("NFKC", text).upper().strip()
    if before.get("clarify"):
        s = before["clarify"].upper() + " " + s
    change = replace_stage(re.sub(r"\s+", "", s).rstrip("。.!"), before)
    def require(ok):
        if not ok:
            raise ai.AdvisorError("回复与指令的关卡、模式或任务范围不符，请写明完整目标。未执行操作。")
    if plan["kind"] in ("memory","practice","recap","help"):
        require(helper_intent(text,previous)==plan)
        return plan
    if change:
        require(plan == change)
        return change
    kind = plan["kind"]
    if kind in ("device", "report"):
        require(bool(re.search("设备|模拟器|连接|检测" if kind == "device" else "战报|报告|结果|记录|情况", s)))
        return plan
    s = numeric(s)
    require(not re.search(r"先别|暂时不|取消|暂停|停止|不要执行|禁止", s))
    seen = re.findall(CODE, s)
    chapters = re.findall(r"第?(" + CHAPTER + r")章", s)
    # 只有明确指定了另一个模式时，才能把“别打普通”等局部否定与取消作战区分开。
    negated = {MODES[k] for k in NEG_MODE.findall(s)}
    modes = NEG_MODE.sub("", s)
    mode = {v for k, v in MODES.items() if k in modes}
    if negated:
        require(kind in ("single", "route") and len(mode) == 1 and not mode.intersection(negated))
    require(not re.search(r"不用打|不要打|别打|别刷|暂不|不要开", modes))
    follow = bool(re.search(r"改|调整|换|还是|上次|只重试|预算|求稳|上限|再来|原来|继续|重试", s))
    inherited = follow and before.get("kind") == kind and not seen and not chapters
    if kind in ("single", "route"):
        require(not re.search(FUTURE, s))
        require(not re.search(r"不打|不要打|别开|只看|不执行|不用打|先别|暂时不|别推|不推", modes))
        require(not re.search("收菜|日常|托管|每天|每日|刷到|定时|仓库|养成|战报|同步", s))
        target = "route" if kind == "route" else plan["mode"]
        require(target not in negated)
        if mode:
            require(mode == {target})
        else:
            require(inherited and target == ("route" if kind == "route" else before["mode"]))
        if "chapter" in plan:
            require(not seen)
            require((not chapters and inherited and plan["chapter"] == before.get("chapter"))
                    or (len(chapters) == 1 and chapter(chapters[0]) == plan["chapter"]))
        else:
            def stages(obj):
                if "stage" in obj:
                    return [obj["stage"]]
                start, end = obj.get("start"), obj.get("end")
                return [start, end] if end and end != start else [start]
            require((seen and stages(plan) == seen) or (inherited and stages(plan) == stages(before)))
            if len(seen) > 1:
                between = s.split(seen[0], 1)[1].split(seen[1], 1)[0]
                require(bool(re.fullmatch(r"\s*(?:一直)?(?:到|至|~|—|→)\s*", between)))
        if kind == "route":
            if re.search(r"(?<![重再])" + ONE_TRY, s) and "每关" not in s:
                require("chapter" not in plan and plan["end"] in ("", plan["start"]))
            for key, default, pattern in (("budget", 90, r"(\d+)\s*(?:点)?理智|(?:预算|理智)[^\d,。]{0,8}(\d+)"),
                                          ("retries", 1, r"(?:重试|再来|重打)[^\d,。]{0,5}(\d+)")):
                values = [int(a or b) for a, b in re.findall(pattern, s)] if key == "budget" else [
                    int(n) for n in re.findall(pattern, s)]
                if key == "retries" and no_retry(s):
                    values = [0]
                if values:
                    require(plan[key] == min(values))
                elif plan[key] > (before.get(key, default) if inherited else default):
                    require(bool(re.search(r"改\D{0,3}" + str(plan[key]) + r"(?!\d)", s)))
    elif kind in ("farm", "daily"):
        require(not mode and not negated and not chapters and len(seen) <= 1)
        require(check_time(s, before, inherited, plan["schedule"]))
        require(bool(re.search("刷|收菜|托管|日常|作战|公招|招聘|基建|信用|购物|领奖|仓库|扫荡", s)) or inherited)
        if seen:
            require(seen == [plan["stage"]])
        if kind == "daily":
            allowed = set(DEFAULT) if re.search("收菜|日常", s) else set()
            if inherited:
                allowed.update(before["tasks"])
            for task, hint in (("Recruit","公招|招聘"), ("Infrast","基建|换班"), ("Mall","信用|购物"),
                               ("Award","领奖|奖励"), ("Depot","仓库|库存"), ("Fight","作战|刷|扫荡|消耗理智|优先活动")):
                if re.search(hint, s):
                    allowed.add(task)
                if re.search("(?:不|别|不要|跳过)(?:" + hint + ")", s):
                    allowed.discard(task)
            require(set(plan["tasks"]) <= allowed)
            if "Fight" in plan["tasks"]:
                wants_event = bool(re.search("优先刷?活动|刷活动", s))
                if inherited and "活动" not in s:
                    wants_event = before.get("event", False)
                require(plan["event"] == wants_event)
            require(not plan["stage"] or bool(seen) or (inherited and plan["stage"] == before["stage"]))
        else:
            require(plan["item"].upper() in s or (inherited and before["item"] == plan["item"]))
            require(bool(re.search(r"(?<!\d)" + str(plan["count"]) + r"(?!\d)", s)) or (inherited and plan["count"] == before["count"]))
        limits = re.findall(r"(\d+)\s*(?:局|次|把)", s)
        if limits:
            require(plan["limit"] <= min(map(int, limits)))
        else:
            default = 20 if kind == "farm" else 40
            require(plan["limit"] <= (before.get("limit", default) if inherited else default))
    elif kind == "sync":
        require(not seen and not mode and bool(re.search("同步|扫描|识别", s)))
    elif kind == "train":
        require(re.search(r"不(?:要)?(?:练|算|养|升)|别(?:练|算|养|升)|不是", s) is None)
        require(plan["name"].upper() in s or (inherited and plan["name"] == before["name"]))
        if plan.get("current") and not inherited:
            require(bool(re.search("目前|当前|现在|已经|从|现有", s)))
        if not plan.get("current"):
            stages = re.findall(r"精(?:英)?([零一二012])", s)
            if stages:
                require({chapter(n) for n in stages} == {plan["elite"]})
            levels = re.findall(r"(\d+)级(?!技能)", re.sub(r"精(?:英)?[012]", "精", s))
            if levels:
                require({int(v) for v in levels} == {plan["level"]})
        skill = re.findall(r"([一二三123])技能|S([123])", s)
        mastery = re.findall(r"专(?:精)?([一二三123])", s)
        if skill:
            require({chapter(a or b) for a, b in skill} == {plan["skill"]})
        if mastery and plan.get("owned") is None:
            require({chapter(n) for n in mastery} == {plan["mastery"]})
        require(not seen and not mode and (bool(re.search("养成|培养|升级|精|技能|专|规划", s)) or inherited))
    return plan


def local_plan(text, previous=None):
    """只接受完整、无歧义的本地句式，所有结果再走公共校验。"""
    import unicodedata
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).rstrip("。.!！")
    intent = helper_intent(text, previous)
    if intent:
        return intent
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
            if re.fullmatch(ONE_TRY + "|" + STOP_AFTER_LOSS, v):
                v = "不重试"
            v = re.sub(r"^(?:别超过|不超过|最多花|最多给|最多用|只有|只剩|就剩|只给)(\d+)点?理智$", r"预算\1", v)
            m = re.fullmatch(r"(?:理智预算|理智|预算|最多用|最多消耗|上限)(?:改成|改为|改到|改|为|设为|卡在)?(\d+)(?:理智)?", v)
            r = re.fullmatch(r"(?:每关)?(?:只|最多)?重试(?:改成|改为)?([零一二两\d]+)次?", v)
            if m:
                key, value = "budget", int(m[1])
            elif r or v == "不重试":
                key, value = "retries", quantity(r[1]) if r else 0
            elif v in ("求稳", "稳妥", "优先求稳", "想走得稳点", "稳一点", "小队", "省操作"):
                key, value = "goal", v if v in ("小队", "省操作") else "稳妥"
            else:
                return None
            if key in opts and opts[key] != value:
                return None
            opts[key] = value
        return opts

    s = numeric(s)
    if re.search(r"明早|明晚|明天|明日(?!方舟)|后天|下周|今晚", s) and re.search("收菜|公招|基建|日常|领奖|刷图|托管|刷关", s):
        return {"kind": "ask", "question": "暂不支持预约未来单次任务。可以现在执行，或设置每天早上九点。请重新写明时间和任务。"}
    main, *parts = s.split(",")
    before = previous or {}
    change = replace_stage(s, before)
    if change:
        return change
    if before.get("kind") == "route":
        if re.fullmatch(r"(?:改成|改为)\d+理智", main) and not parts:
            main = "预算" + main
        opts = route_options([main] + parts)
        if opts:
            if any(re.fullmatch(ONE_TRY, part) for part in [main] + parts) and (
                    "chapter" in before or before.get("end") not in ("", before.get("start"))):
                return None
            return checked(dict(before, **opts))
    if before.get("kind") in ("daily", "farm"):
        m = re.fullmatch(r"(?:最多|上限|局数)(?:改为|改成|改)?(\d+)局", s)
        if m:
            return checked(dict(before, limit=int(m[1])))

    # 单关试打必须完整匹配，避免把「试一把」扩展到连续多关。
    attempt = re.fullmatch(r"(?:只|就)?(?:打|试)1(?:把|次|局)(\d+-\d+险地)", main)
    if not attempt:
        attempt = re.fullmatch(r"(\d+-\d+险地)" + ONE_TRY, main)
    if attempt:
        main = attempt[1]
        parts.append("不重试")
    style = re.fullmatch(r"(.+险地)(想走得稳点|稳一点|求稳)", main)
    if style:
        main = style[1]
        parts.append("求稳")
    stage = r"(\d{1,2}-\d{1,2})"
    m = re.fullmatch(r"(?:推|打|推关|打通)?(险地)?" + stage + r"(?:(?:到|至|~)" + stage + r")?((?:走)?险地)?", main)
    if m and (m[1] or m[4]):
        if m[3] and any(re.fullmatch(ONE_TRY, v) for v in parts):
            return None
        opts = route_options(parts)
        if opts is not None:
            return checked(dict(kind="route", start=m[2], end=m[3] or "", **opts))
    m = re.fullmatch(r"(?:推|打|打通)?第?(" + CHAPTER + r")章险地", main)
    if m:
        if any(re.fullmatch(ONE_TRY, v) for v in parts):
            return None
        opts = route_options(parts)
        if opts is not None:
            return checked(dict(kind="route", chapter=chapter(m[1]), **opts))
    # 仅在明确指定演习和关卡时接受“别打普通”，不得将其转成实战。
    exercise = re.fullmatch(
        r"(?:这把|这次)?(?:只|要|只要)?演习,?(?:关卡是|关卡|打)?(" + STAGE +
        r")(?:,(?:千万)?(?:别打普通|不要打普通|不要普通|别真打|不要实战))?", s.upper())
    if exercise:
        return checked(dict(kind="single", stage=exercise[1], mode="Exercise"))
    m = re.fullmatch(r"(?:找|查)(?:一份|个)?(" + STAGE + r")的?(普通|突袭|演习)作业(?:吧|呗)?", s.upper())
    if m:
        return checked(dict(kind="single", stage=m[1], mode={"普通":"Normal","突袭":"Raid","演习":"Exercise"}[m[2]]))
    m = re.fullmatch(r"(?:打)?(普通|突袭|演习)?(" + STAGE + r")(普通|突袭|演习)?", s.upper())
    if m and bool(m[1]) != bool(m[3]):
        return checked(dict(kind="single", stage=m[2], mode={"普通":"Normal", "突袭":"Raid",
                            "演习":"Exercise"}[m[1] or m[3]]))

    m = re.fullmatch(r"(" + DAILY_TIME + r")?收菜,(?:别|不要|不)刷(?:图|关)", s)
    if m:
        return checked(dict(kind="daily", tasks=[t for t in DEFAULT if t != "Fight"], schedule=bool(m[1])))
    m = re.fullmatch(r"(?:只)?刷(活动|" + STAGE + r"),(?:打|最多(?:来|打|刷)?)(\d+)(?:把|局|次)(?:就收工|,不用药)?", s.upper())
    if m:
        event = m[1] == "活动"
        return checked(dict(kind="daily", tasks=["Fight"], event=event, stage="" if event else m[1], limit=int(m[2])))
    m = re.fullmatch(r"(" + DAILY_TIME + r")?收菜(?:,优先刷?活动)?(?:,最多(\d+)局)?", s)
    if m:
        return checked(dict(kind="daily", schedule=bool(m[1]), event="活动" in s, limit=int(m[2] or 40)))
    m = re.fullmatch(r"(?:把)?([\u4e00-\u9fffA-Za-z0-9·-]{1,20})(?:刷到|攒到)(\d+)个?(?:就行)?(?:,最多刷?(\d+)(?:把|局|次))?", s)
    if m and not re.search(FUTURE + "|" + CLOCK + "|每天|每日|定时|不|别|取消|除非|如果|停止", m[1]):
        return checked(dict(kind="farm", item=m[1], count=int(m[2]), limit=int(m[3] or 20)))
    m = re.fullmatch(
        r"(?:规划(?:一下)?|计算(?:一下)?|算(?:一下|下)?|我想把)([\u4e00-\u9fffA-Za-z0-9·]{1,16}?)"
        r"(?:拉到|升到|升至|练到)?精[二2](\d+)级(?:,([一二三123])技能专([一二三123]))?"
        r"(?:要啥|,算算材料|(?:所需|需要的|需要哪些|要什么)材料)?", s)
    if m and not re.search("不要|别练|取消|停止|如果", m[1]):
        return checked(dict(kind="train", name="维什戴尔" if m[1].upper() == "EW" else m[1], elite=2, level=int(m[2]),
                            skill=quantity(m[3] or "0"), mastery=quantity(m[4] or "0")))
    return None


def plan_prompt(text, previous=None):
    fields = dict(message=text)
    if previous:
        fields["previous"] = previous
    return ai.Instruction(PROMPT, json.dumps(fields, ensure_ascii=False, separators=(",", ":")))


def request_plan(cfg, text, previous=None):
    text = text.strip()
    if not 1 <= len(text) <= 500:
        raise ai.AdvisorError("请用 1 到 500 字描述目标。")
    if SECRET.search(text) or (cfg.key and len(cfg.key) >= 6 and cfg.key in text):
        raise ai.AdvisorError("消息疑似包含密钥，已拦截。请只在密钥框填写。")
    raw = ai.ask(cfg, plan_prompt(text, previous))
    return verify_scope(text, previous, parse(raw))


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
        if kind in ("sync", "report", "device","help","recap","memory"):
            fields()
        elif kind == "practice":
            fields("stage")
            check(obj["stage"] in PRACTICE)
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

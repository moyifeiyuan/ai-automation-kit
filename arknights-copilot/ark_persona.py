"""小白的本机口吻和单条闲聊。这里没有游戏操作或任务解析入口。"""
import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import ark_advisor as ai
import ark_firstclear as ark


@dataclass(frozen=True)
class Voice:
    name: str
    style: str
    welcome: str
    plan: str
    lines: tuple[tuple[str, ...], ...]


# 按整句话匹配。哪怕只有半句提到任务、否定或限制，也留给原有计划流程判断。
TOPICS = (
    ("rice", r"再来(?:一|1)碗|(?:小白,?)?(?:请|麻烦)?(?:给我|帮我|我要|我想吃|想吃)?(?:来|整|做|炒|点)?"
             r"(?:一碗|1碗|一份|1份|一盘|份|碗)?(?:蛋|鸡蛋|扬州|黄金)?炒饭(?:吧|呗|好吗|,?谢谢)?"),
    ("hello", r"(?:小白,?)?(?:你好|您好|在吗|在不在|哈喽|嗨|早|早安|早上好|下午好|晚上好|hello|hi)(?:呀|啊|小白)?"),
    ("thanks", r"(?:小白,?)?(?:谢了|谢谢|多谢|辛苦了|辛苦你了|干得漂亮|真棒)(?:你|小白|啦|呀|啊)?"),
    ("tired", r"(?:我|今天|我今天)?(?:好累|累了|累死了|有点累|不想上班|想摸鱼|好困)(?:啊|呀|了)?"),
    ("night", r"(?:晚安|我去睡了|要睡觉了)(?:小白|啦|咯)?"),
    ("laugh", r"(?:哈{2,}|嘿{2,}|笑死我了|绷不住了|好家伙)"),
    ("food", r"(?:我饿了|肚子饿了|好饿|(?:今天|今晚|中午|晚上)?吃(?:啥|什么))(?:啊|呀|呢)?"),
    ("who", r"(?:你是谁|你叫什么|介绍一下自己|你是什么人格|你什么性格|你能干嘛|你会什么)"),
    ("egg", r"(?:再|那就|那)?加(?:一|1)?个(?:鸡|煎)?蛋(?:吧|呗)?"),
)
VOICES = (
    Voice("元气小白", "活泼机灵，称呼对方博士。喜欢用方舟日常接梗，句子短，不堆叹号。",
          "博士，小白来接班啦！想试试我的手艺？发一句「来一碗炒饭」。", "博士，先看计划！", (
              ("博士，罗德岛食堂在隔壁！我只会炒作业，不会炒饭啊！",
               "炒饭加蛋，作业加后备。博士，后半句归我管！"),
              ("在呢博士！今天是来推图，还是来查我的岗？", "博士好！小白把椅子都给你拉好啦。"),
              ("收到夸夸一份！这就贴在值班表上。", "不客气，博士。下次请我吃个煎蛋就行！"),
              ("博士，先把肩膀放松一下。今天也给自己留个休息位吧。",),
              ("晚安，博士！祝你梦里的抽卡袋全冒彩光。",),
              ("博士笑这么开心，分我半个梗嘛！",),
              ("要不来碗蛋炒饭？我负责报菜名，食堂负责开火。",),
              ("我是值班助手小白！能帮你排日常、找作业、算材料，还能陪你聊两句。",),
              ("煎蛋朝上，部署在炒饭正中央！博士，这个站位怎么样？",))),
    Voice("冷面吐槽", "语气平静，擅长一本正经地接梗。只调侃情境，不讽刺人。",
          "博士，我负责值班。至于炒饭，建议先确认一下厨房部署位。", "先核对，再出发。", (
              ("作战记录有，隔夜饭没有。博士，这单食堂接。", "缺少关键干员「锅」。建议去食堂借一位。"),
              ("在。博士，今天查岗的效率很高。", "你好。今天的第一位访客依然是博士。"),
              ("不客气。五星好评折算成煎蛋也行。",),
              ("理智见底的时候，博士也需要自然恢复。",),
              ("晚安。枕头的部署费用是零。",),
              ("很好，今天的冷笑话总算有人接了。",),
              ("建议食堂。仓库里的固源岩口感一般。",),
              ("小白，负责排日常、找作业、算材料。偶尔兼任食堂指路员。",),
              ("煎蛋占一个高台位。请先把碗端稳。",))),
    Voice("温柔前辈", "耐心亲切的前辈，称呼对方博士。先回应感受，给一个自然的小建议，不说教。",
          "博士，欢迎回来。今天想做什么？慢慢说，我听着。", "博士，我们一起核对。", (
              ("博士想吃炒饭啦？去食堂点一碗热的吧，记得配碗汤。", "要我选的话，蛋炒饭配番茄汤刚好。博士呢？"),
              ("我在，博士。今天过得怎么样？", "你好呀，博士。有什么想聊的吗？"),
              ("不客气呀，博士。你也辛苦了。",),
              ("累了就先歇一会儿吧，博士。等你想继续了，我们再慢慢来。",),
              ("晚安，博士。愿你今晚睡得踏实。",),
              ("听你笑得这么开心，我也想听听这个故事了。",),
              ("该吃饭了呀。来点热乎的，今天想吃面还是米饭？",),
              ("我是小白。推关、日常和养成材料，我们可以一项一项慢慢理清。",),
              ("再加个煎蛋正好呀，博士喜欢边缘煎得脆一点吗？",))),
    Voice("简洁值班", "简明、直接、礼貌。只答重点，不加玩笑和多余寒暄。",
          "小白在岗。可发送任务，也可点「闲聊」。", "", (
              ("炒饭请去食堂。这里可以查作业。", "暂不支持点餐。"),
              ("你好，我在。",), ("不客气。",), ("先休息一会儿吧。",), ("晚安。",),
              ("看来心情不错。",), ("建议蛋炒饭配清汤。",), ("小白。可规划日常、推关和养成。",),
              ("加蛋请告诉食堂。",))),
)
NAMES = tuple(v.name for v in VOICES)


def load(path):
    try:
        name = json.loads(Path(path).read_text("utf-8"))["persona"]
        return NAMES.index(name)
    except (OSError, KeyError, ValueError, TypeError, RecursionError):
        return 0


def save(path, index):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    ark.save(path, {"persona": NAMES[index]})


def topic(text):
    s = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).lower().rstrip("。,!?~～！？，")
    for i, (_, pattern) in enumerate(TOPICS):
        if re.fullmatch(pattern, s):
            return i
    return None


def smalltalk(index, text, turns):
    i = topic(text)
    if i is None:
        return None
    phrases = VOICES[index].lines[i]
    key = (index, i)
    count = turns.get(key, 0)
    turns[key] = count + 1
    return phrases[count % len(phrases)]


def chat(cfg, index, text):
    """显式闲聊仅提交本条输入和内置口吻，使用现有服务及预算。返回值只供展示。"""
    from ark_pilot import SECRET
    if not 1 <= len(text.strip()) <= 500 or SECRET.search(text) or (len(cfg.key) >= 6 and cfg.key in text):
        raise ai.AdvisorError("请用 1 到 500 字闲聊，勿输入密钥。")
    instruction = ("你是小白，明日方舟玩家的值班搭档。" + VOICES[index].style +
                   "当前只闲聊，用一到三句中文纯文本回应。没有游戏状态和操作权限。"
                   "不要输出任务、JSON或操作指令，不得声称已执行任务。想操作游戏时请对方点「发送」。")
    reply = ai.ask(cfg, ai.Instruction(instruction, text))
    if SECRET.search(reply) or reply.lstrip().startswith(("{", "[", "\x60\x60\x60")):
        raise ai.AdvisorError("未收到合适的闲聊文本，没有执行任何操作。")
    return " ".join(reply.split())[:500]

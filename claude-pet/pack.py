"""Claude 娘动画包（hunmer/aboutme-pets 的 pets/claude）：按需解码精灵图、裁切、缩放、缓存。
精灵图：每个动作一张 WebP，8 列，单帧 640x360，12fps，角色朝左，脚落在 y≈320。
素材不随本项目分发，用 fetch_pack.py 从原作者仓库下载（CC BY-NC-SA 4.0，见 README）。"""
import json
import os
import threading
from collections import OrderedDict

from PIL import Image

from petcfg import PACK_ROOT
CROP = (120, 0, 490, 326)          # 所有动作的公共裁切框（脚在底部，左右留够动作空间）
CROP_W, CROP_H = CROP[2] - CROP[0], CROP[3] - CROP[1]

# 逻辑动作 -> 素材里的动作 id
MAP = {
    'idle': '待机呼吸休闲',
    'walk': '螃蟹走路',
    'drag': '被鼠标拖拽悬空反馈',
    'think': '工作状态-思考冒泡',
    'think2': '深度思考碎碎念v4',
    'work_code': '写代码',
    'work_busy': '工作状态-忙碌点按',
    'work_files': '工作状态-清点归档',
    'work_note': '轻快记录',
    'wait': '点击回应-元气挥手',
    'done': '工作状态-雀跃庆祝',
    'error': '工作状态-垂头叹气冒汗',
    'yawn': '哈欠连天',
    'sleep': '原地小憩沉眠',
    'scared': '被吓一跳',
    'bow': '淑女屈膝礼',
    'talk': '碎碎念-对屏碎碎念',
}
CLICK = ['点击回应-挠痒咯咯笑', '点击回应-傲娇生气', '点击回应-害羞惊讶', '点击回应-开心跃动', '点击回应-元气挥手',
         '弹脑门', '揪耳朵', '憋气鼓腮']
FIDGET = ['东张西望', '转笔', '抖腿', '超大伸懒腰', '吃Token', '偷吃零食被抓住', '原地专心玩魔方', '吹泡泡特效',
          '悠闲哼歌', '书页拍打节奏', '撸猫']
# 才艺（右键「来个才艺」也从这里挑；闲着时也会偶尔表演）
TALENT = ['三球抛接', '凭空生花', '变鸽子', '吹笛子', '弹空气吉他', '手摇八音盒', '扑克魔术', '摇沙锤', '敲木鱼',
          '优雅裙摆舞', '可爱宅舞', '小提琴演奏', '轻快摇摆舞', '书灵现世', '动物环绕']
# 不用（特效飞出裁切框太多，边缘会被切断）：玩水枪、蝴蝶蜜蜂环绕头顶开花
# 闲着时的小动作 v2
FIDGET2 = [
    '下五子棋', '抽陀螺', '踢毽子', '骑木马',                                         # 娱乐
    '冲可可', '吸布丁', '咬脆饼', '摇汽水瓶', '闻咖啡豆',                               # 吃喝
    '抓痒', '揉眼睛', '掰手指', '摸肚子', '转手腕', '伸脚趾', '原地敲击桌面互动', '摇小风铃',  # 小动作
    '叠叠乐', '戳泡泡纸', '抛帽接帽', '抛接小苹果', '翻花绳', '转伞', '转盘子', '原地蹲下玩玩具汽车',
    '玩游戏气急败坏', '打水漂', '抖空竹',                                     # 玩耍
    '折小纸船', '削铅笔', '缝布偶', '捏陶土', '萌化小幽灵', '拨算盘珠',                    # 手工
]
# 按时间出现的动作：(月份集合 或 None, 小时区间 或 None, 动作)
TIMED = [
    (None, (6, 10), '晨间刷牙'), (None, (11, 13), '吃午餐'), (None, (17, 20), '吃晚餐'),
    (None, (23, 24), '打瞌睡被惊醒'), (None, (0, 3), '打瞌睡被惊醒'), (None, (14, 16), '吃白饭'),
    ({12, 1, 2}, None, '搓手哈气取暖'), ({11, 12, 1, 2}, None, '抱暖手炉'), ({12, 1, 2}, None, '掌心接雪花'),
    ({12, 1, 2}, None, '堆雪人'), ({12, 1, 2}, None, '原地踏雪'), ({10, 11, 12, 1}, None, '烤红薯'),
    ({9, 10, 11}, None, '被落叶淹没'), ({9, 10, 11}, None, '被风吹乱发型'), ({11}, None, '搓手哈气取暖'),
    ({3, 4, 5}, None, '放风筝'), ({3, 4, 5}, None, '吹蒲公英'), ({4, 5, 6}, None, '接雨滴'), ({4, 5, 6}, None, '撑透明小伞'),
    ({6, 7, 8}, None, '摇扇纳凉'), ({6, 7, 8}, None, '听蝉'), ({6, 7, 8}, None, '举手遮阳偷看'),
    ({6, 7, 8}, None, '吃西瓜'), ({6, 7, 8}, None, '刨冰屑'),
    ({10}, None, '讨糖南瓜灯'), ({12}, None, '装点圣诞树'),
]


# 点不同部位：(名字, x0, y0, x1, y1, 动作候选)。坐标是相对裁切后画面的比例（朝左时；朝右会镜像），
# 按顺序匹配，先匹配的优先（发饰写在头前面）。量自「待机呼吸休闲」第 0 帧。
ZONES = [
    ('flower', 0.60, 0.15, 0.78, 0.34, ['凭空生花', '点击回应-开心跃动']),
    ('head',   0.28, 0.10, 0.74, 0.36, ['点击回应-开心跃动', '点击回应-害羞惊讶', '弹脑门']),
    ('face',   0.36, 0.36, 0.64, 0.55, ['憋气鼓腮', '点击回应-害羞惊讶']),
    ('hands',  0.36, 0.55, 0.64, 0.71, ['书页拍打节奏', '轻快记录', '点击回应-元气挥手']),
    ('hair',   0.15, 0.30, 0.36, 0.85, ['揪耳朵', '点击回应-傲娇生气']),
    ('hair',   0.64, 0.30, 0.88, 0.85, ['揪耳朵', '点击回应-傲娇生气']),
    ('skirt',  0.30, 0.71, 0.72, 0.89, ['点击回应-傲娇生气', '被吓一跳']),
    ('feet',   0.35, 0.89, 0.65, 1.00, ['挠脚心', '点击回应-挠痒咯咯笑', '伸脚趾']),
]


# ---------- 多形象：Claude 娘 / Gemini 娘（都是 hunmer/aboutme-pets 里的角色包，同一种精灵图格式；只是换皮） ----------
CHARS = {'claude': 'Claude 娘', 'gemini': 'Gemini 娘（猫耳）'}
CHAR = 'claude'

# Gemini 包里没有的逻辑动作换成它自己的
MAP_BY = {'gemini': {'think2': '深度思考碎碎念', 'error': '工作状态-原地踱步张望', 'bow': '猫耳娘屈膝礼仪'}}
# Gemini 独有的动作（Claude 的列表里没有的不会被用到，所以这里补上）
EXTRA_FIDGET = {'gemini': ['嘟嘴吹泡泡特效', '照镜子', '吃冰淇淋融化', '大口吃零食', '荡秋千', '吹气球',
                           '原地跳跃抓碎头顶物品', '用蓬松紫色猫尾拍打地面', '碎碎念-发呆碎碎念', '碎碎念-擦桌碎碎念',
                           '吃糖葫芦', '整体换装试色', '小幅度原地360度旋转展示', '是啊，吃什么']}
EXTRA_TALENT = {'gemini': ['优雅猫耳娘舞', '星星精灵现世']}
EXTRA_TIMED = {'gemini': [(None, (6, 9), '吃早餐'), ({1, 2}, None, '吃饺子'), ({1, 2}, None, '收红包'),
                          ({1, 2}, None, '写福字'), ({1, 2}, None, '放烟花'), ({1, 2}, None, '吃汤圆'),
                          ({5, 6}, None, '吃粽子'), ({9, 10}, None, '放孔明灯'), ({12}, None, '拆礼物'),
                          ({12, 1}, None, '涮火锅')]}
# 戳的部位（量自 Gemini「待机呼吸休闲」第 0 帧裁切后）；名字沿用 Claude 的，台词表通用
ZONES_BY = {'gemini': [
    ('star',  0.60, 0.16, 0.74, 0.34, ['星星精灵现世', '点击回应-开心跃动']),
    ('ears',  0.28, 0.10, 0.42, 0.28, ['点击回应-害羞惊讶', '点击回应-傲娇生气']),
    ('ears',  0.60, 0.09, 0.71, 0.16, ['点击回应-害羞惊讶', '点击回应-傲娇生气']),
    ('head',  0.30, 0.05, 0.72, 0.36, ['点击回应-开心跃动', '点击回应-害羞惊讶']),
    ('face',  0.38, 0.36, 0.64, 0.52, ['点击回应-害羞惊讶', '嘟嘴吹泡泡特效']),
    ('paws',  0.42, 0.56, 0.62, 0.70, ['点击回应-元气挥手', '轻快记录']),
    ('tail',  0.66, 0.66, 0.86, 0.90, ['用蓬松紫色猫尾拍打地面', '点击回应-傲娇生气']),
    ('hair',  0.18, 0.30, 0.40, 0.85, ['点击回应-傲娇生气']),
    ('hair',  0.62, 0.30, 0.82, 0.66, ['点击回应-傲娇生气']),
    ('skirt', 0.38, 0.70, 0.66, 0.84, ['点击回应-傲娇生气', '被吓一跳']),
    ('feet',  0.38, 0.84, 0.64, 1.00, ['点击回应-开心跃动', '原地重力下蹲压缩']),
]}


def set_char(c):
    global CHAR
    CHAR = c if c in CHARS else 'claude'


def pack_dir(c=None):
    return os.path.join(PACK_ROOT, c or CHAR)


def map_of(c=None):
    return dict(MAP, **MAP_BY.get(c or CHAR, {}))


def zones_of(c=None):
    return ZONES_BY.get(c or CHAR, ZONES)


def zone_at(rx, ry):
    for z in zones_of():
        if z[1] <= rx < z[3] and z[2] <= ry < z[4]:
            return z[0], z[5]
    return None, []


def all_wanted(c=None):
    """fetch_pack.py 用：桌宠可能用到的全部动作"""
    c = c or CHAR
    names = list(map_of(c).values()) + CLICK + FIDGET + TALENT + FIDGET2 + [t[2] for t in TIMED]
    names += EXTRA_FIDGET.get(c, []) + EXTRA_TALENT.get(c, []) + [t[2] for t in EXTRA_TIMED.get(c, [])]
    names += [a for z in zones_of(c) for a in z[5]]
    return list(dict.fromkeys(names))


def timed_now(t=None):
    import time as _t
    lt = _t.localtime(t)
    out = []
    for months, hours, name in TIMED + EXTRA_TIMED.get(CHAR, []):
        if months and lt.tm_mon not in months:
            continue
        if hours and not (hours[0] <= lt.tm_hour < hours[1]):
            continue
        out.append(name)
    return list(dict.fromkeys(out))


class Flipped:
    """按需镜像的帧序列：不额外存一份朝右的帧，省一半内存。"""
    def __init__(self, frames):
        self.frames = frames
        self.last = (None, None)

    def __len__(self):
        return len(self.frames)

    def __getitem__(self, i):
        if self.last[0] != i:
            self.last = (i, self.frames[i].transpose(Image.FLIP_LEFT_RIGHT))
        return self.last[1]


def available(c=None):
    return os.path.exists(os.path.join(pack_dir(c), 'used_actions.json'))


class Pack:
    def __init__(self, scale, keep=5):
        self.char = CHAR
        self.dir = pack_dir()
        self.map = map_of()
        acts = json.load(open(os.path.join(self.dir, 'used_actions.json'), encoding='utf-8'))['animations']
        self.meta = {a['id']: a for a in acts}
        self.scale = scale
        self.size = (round(CROP_W * scale), round(CROP_H * scale))
        self.cache = OrderedDict()          # id -> (frames_left, frames_right)
        self.loading = set()
        self.lock = threading.Lock()
        self.keep = keep
        self.pinned = {self.map['idle'], self.map['walk']}
        self.click = [c for c in CLICK if c in self.meta]
        self.talent = [f for f in TALENT + EXTRA_TALENT.get(self.char, []) if f in self.meta]
        self._fidget = [f for f in FIDGET + FIDGET2 + EXTRA_FIDGET.get(self.char, []) if f in self.meta]

    @property
    def fidget(self):
        """闲着时的候选动作：按当前时间/季节，应景的动作出场概率高一些"""
        import random
        timed = [f for f in timed_now() if f in self.meta]
        r = random.random()
        if timed and r < 0.35:
            return timed
        if self.talent and r < 0.5:
            return self.talent
        return self._fidget or timed or self.talent

    def resolve(self, name):
        return self.map.get(name, name)

    def fps(self, name):
        return self.meta.get(self.resolve(name), {}).get('spritesheet', {}).get('fps', 12)

    def moving(self, name):
        """螃蟹走路只在部分帧里真的在挪步：返回 [(起帧, 止帧, 速度系数)]"""
        return self.meta.get(self.resolve(name), {}).get('moving') or []

    def get(self, name, block=False):
        """返回 (朝左帧列表, 朝右帧列表)；还没解码好就返回 None 并在后台开始加载。"""
        aid = self.resolve(name)
        with self.lock:
            if aid in self.cache:
                self.cache.move_to_end(aid)
                return self.cache[aid]
            if aid not in self.meta:
                return None
            if aid in self.loading and not block:
                return None
            self.loading.add(aid)
        if block:
            self._load(aid)
            return self.cache.get(aid)
        threading.Thread(target=self._load, args=(aid,), daemon=True).start()
        return None

    def _load(self, aid):
        try:
            a = self.meta[aid]
            sp = a['spritesheet']
            sheet = Image.open(os.path.join(self.dir, a['sources']['webp'].replace('/', os.sep)))
            sheet.load()
            if sheet.mode != 'RGBA':
                sheet = sheet.convert('RGBA')
            fw, fh, cols = sp['frameWidth'], sp['frameHeight'], sp['columns']
            left = []
            for i in range(sp['frameCount']):
                c, r = i % cols, i // cols
                x0, y0 = c * fw + CROP[0], r * fh + CROP[1]
                f = sheet.crop((x0, y0, x0 + CROP_W, y0 + CROP_H)).resize(self.size, Image.LANCZOS)
                left.append(f)
            if a.get('facing', 'left') != 'left':
                left = [f.transpose(Image.FLIP_LEFT_RIGHT) for f in left]
            pair = (left, Flipped(left))
            del sheet
            with self.lock:
                self.cache[aid] = pair
                while len(self.cache) > self.keep:
                    old = next((k for k in self.cache if k not in self.pinned), None)
                    if old is None:
                        break
                    self.cache.pop(old)
        finally:
            with self.lock:
                self.loading.discard(aid)

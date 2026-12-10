"""Claude 桌宠：Q 版 Claude 娘在任务栏上走来走去，跟着 Claude Code 的状态做动作。

- 形象：Q 版动画（hunmer/aboutme-pets 的 Claude 娘动画包，用 fetch_pack.py 下载）；
  动画包缺失时用 chibi.py 手绘的 Q 版小人兜底；可选半身立绘（自备 assets/<角色>_bust.png）
- 透明逐像素窗口（UpdateLayeredWindow），可拖动；仅支持 Windows
- 状态来自 pet_hook.py 写的 <数据目录>\\status.json（默认 %LOCALAPPDATA%\\ClaudePet）
- 左键单击：互动；拖动：拎起来挪位置；右键：菜单；Ctrl+Alt+Q：叫她出来
"""
import ctypes
import json
import math
import os
import random
import sys
import time
import tkinter as tk
from ctypes import wintypes

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)          # python -I 不会自动把脚本目录加进 sys.path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont   # noqa: E402

from petcfg import ASSETS, DATA   # noqa: E402

STATUS = os.path.join(DATA, 'status.json')
CONFIG = os.path.join(DATA, 'config.json')
SUMMON = os.path.join(DATA, 'summon')                    # 有这个文件 = 叫她出来（第二次启动时留的条子）


def art_of(char):
    """可选的半身立绘：自己放一张透明背景 PNG 到 assets/<角色>_bust.png（本项目不附带）"""
    return os.path.join(ASSETS, '%s_bust.png' % char)


FONT_CANDIDATES = [os.path.join(os.environ.get('WINDIR', r'C:\Windows'), 'Fonts', n)
                   for n in ('msyh.ttc', 'msyh.ttf', 'simhei.ttf', 'simsun.ttc')]
STARTUP = os.path.join(os.environ.get('APPDATA', ''), r'Microsoft\Windows\Start Menu\Programs\Startup',
                       'ClaudePet.vbs')

CLAUDE = (217, 119, 87)
INK = (74, 44, 30)
PAPER = (255, 249, 242)
SIZES = {'小': 170, '中': 230, '大': 300}           # 半身立绘宽度
SPRITE_SCALE = {'小': 0.46, '中': 0.6, '大': 0.8}   # 动画包缩放（原始裁切 370x326）
DRAWN_SCALE = {'小': 0.9, '中': 1.2, '大': 1.6}     # 手绘 Q 版缩放
FPS = 30

TOOL_TEXT = {
    'Bash': '在跑命令', 'PowerShell': '在跑命令', 'Edit': '在改代码', 'Write': '在写文件',
    'MultiEdit': '在改代码', 'NotebookEdit': '在改笔记本', 'Read': '在看文件', 'Grep': '在翻找',
    'Glob': '在找文件', 'WebSearch': '在上网查', 'WebFetch': '在读网页', 'Agent': '派了个分身去干活',
    'Task': '派了个分身去干活', 'TodoWrite': '在列计划', 'Skill': '在翻技能书', 'Workflow': '在指挥一群分身',
    'ToolSearch': '在找工具', 'Artifact': '在做页面', 'AskUserQuestion': '有问题想问你',
}
TOOL_ANIM = {
    'Edit': 'work_code', 'Write': 'work_code', 'MultiEdit': 'work_code', 'NotebookEdit': 'work_code',
    'Read': 'work_files', 'Grep': 'work_files', 'Glob': 'work_files', 'TodoWrite': 'work_note',
    'WebSearch': 'work_note', 'WebFetch': 'work_note', 'Agent': 'think2', 'Task': 'think2', 'Workflow': 'think2',
    'Bash': 'work_busy', 'PowerShell': 'work_busy',
}
ZONE_LINES = {
    'flower': ['这朵花是本小姐的宝贝，碰坏了要赔哦', '喜欢花吗？送你一朵～', '发饰歪了没有？'],
    'head':   ['摸、摸头可以，但要轻一点', '嘿嘿……再摸一下也不是不行', '头发会乱的啦！', '哼，算你会哄人'],
    'face':   ['戳脸干什么啦！', '唔……脸都被你戳扁了', '不、不许捏！'],
    'hands':  ['想看我的书？才不给你看', '别抢，书里有重要的东西', '要牵手吗……就一下下'],
    'hair':   ['不许揪头发！', '本小姐的头发很贵的！', '痛痛痛，轻点啦'],
    'skirt':  ['往哪儿碰呢！变态！', '裙、裙子不许碰！', '再这样我要生气了哦'],
    'feet':   ['哈哈哈好痒！别挠了！', '脚、脚不行啦哈哈', '踩到你了吗？才没有！'],
    # Gemini 娘（猫耳）独有的部位
    'star':   ['这颗星星会发光哦，别弄掉了', '想许愿吗？对着星星说吧～', '星星是本喵的宝贝！'],
    'ears':   ['耳朵不许摸！……喵', '呜，耳朵好敏感的啦', '再摸耳朵就挠你哦'],
    'paws':   ['要握爪吗？就一下下喵', '手手给你，别乱捏', '嘿嘿，击个掌！'],
    'tail':   ['尾巴不可以！', '喵！别踩我尾巴！', '哼，尾巴是不给摸的'],
}
POKE_ANGRY_LINES = ['戳够了没有！', '再戳我就咬你了！', '哼！不理你了', '你是不是很闲啊！']
PAT_LINES = ['嗯？', '别闹，在看书呢', '摸头可以，但要轻一点', '有事就说吧', '今天也要好好写代码哦',
             '找我干嘛呀', '再戳就把书合上了', '哼']
DONE_LINES = ['做完啦～', '搞定了，来看看吧', '完成了哦', '好啦，轮到你了']
HELLO_LINES = ['来啦', '开工开工', '今天要做什么呢']
WALK_LINES = ['散步中～', '巡逻一下', '去那边看看', '哼哼～']
DRAG_LINES = ['放我下来！', '哇——', '要去哪儿？']


u32 = ctypes.WinDLL('user32', use_last_error=True)
gdi = ctypes.WinDLL('gdi32', use_last_error=True)
# 64 位下句柄是指针大小：必须声明类型，否则会被截断成 32 位，贴图会悄悄失败
HND = ctypes.c_void_p
gdi.CreateCompatibleDC.restype = HND
gdi.CreateCompatibleDC.argtypes = [HND]
gdi.CreateDIBSection.restype = HND
gdi.CreateDIBSection.argtypes = [HND, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), HND, wintypes.DWORD]
gdi.SelectObject.restype = HND
gdi.SelectObject.argtypes = [HND, HND]
gdi.DeleteObject.argtypes = [HND]
u32.UpdateLayeredWindow.argtypes = [HND, HND, ctypes.c_void_p, ctypes.c_void_p, HND, ctypes.c_void_p,
                                    wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
u32.UpdateLayeredWindow.restype = wintypes.BOOL
u32.SetWindowPos.argtypes = [HND, HND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
u32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
u32.GetWindowLongPtrW.argtypes = [HND, ctypes.c_int]
u32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
u32.SetWindowLongPtrW.argtypes = [HND, ctypes.c_int, ctypes.c_ssize_t]
u32.GetForegroundWindow.restype = HND
u32.MonitorFromWindow.restype = HND
u32.MonitorFromWindow.argtypes = [HND, wintypes.DWORD]
u32.GetMonitorInfoW.argtypes = [HND, ctypes.c_void_p]
u32.GetWindowRect.argtypes = [HND, ctypes.c_void_p]
u32.GetClassNameW.argtypes = [HND, ctypes.c_wchar_p, ctypes.c_int]
u32.ShowWindow.argtypes = [HND, ctypes.c_int]
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [('BlendOp', ctypes.c_byte), ('BlendFlags', ctypes.c_byte),
                ('SourceConstantAlpha', ctypes.c_byte), ('AlphaFormat', ctypes.c_byte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wintypes.DWORD), ('biWidth', wintypes.LONG), ('biHeight', wintypes.LONG),
                ('biPlanes', wintypes.WORD), ('biBitCount', wintypes.WORD), ('biCompression', wintypes.DWORD),
                ('biSizeImage', wintypes.DWORD), ('biXPelsPerMeter', wintypes.LONG),
                ('biYPelsPerMeter', wintypes.LONG), ('biClrUsed', wintypes.DWORD), ('biClrImportant', wintypes.DWORD)]


def load_json(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def log_error(text):
    try:
        with open(os.path.join(DATA, 'pet_error.log'), 'a', encoding='utf-8') as f:
            f.write(f'{time.ctime()} {text}\n')
    except OSError:
        pass


class MONITORINFO(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD)]


def fullscreen_over(me):
    """前台窗口是不是盖满了桌宠所在那块屏幕（游戏、全屏视频、PPT 放映）"""
    try:
        fg = u32.GetForegroundWindow()
        if not fg or fg == me:
            return False
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(HND(fg), cls, 64)
        if cls.value in ('Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'):   # 桌面/任务栏
            return False
        mon = u32.MonitorFromWindow(HND(fg), 2)
        if mon != u32.MonitorFromWindow(HND(me), 2):
            return False
        mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
        r = wintypes.RECT()
        if not (u32.GetMonitorInfoW(HND(mon), ctypes.byref(mi)) and u32.GetWindowRect(HND(fg), ctypes.byref(r))):
            return False
        m = mi.rcMonitor
        return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    except Exception:
        return False


def tray_image(pet):
    """托盘图标：Q 版第一帧裁掉透明边，缩成 64x64；拿不到就画个橘色圆"""
    try:
        if pet.cfg['form'] == 'chibi':
            img = pet.sprites.get('idle', block=True)[0][0]
        else:
            img = pet.art
        img = img.crop(img.getbbox())
        w, h = img.size
        img = img.crop((0, 0, w, min(h, w)))            # 只要上半身（头）
        img.thumbnail((64, 64), Image.LANCZOS)
        out = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        out.alpha_composite(img, ((64 - img.width) // 2, (64 - img.height) // 2))
        return out
    except Exception:
        out = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
        ImageDraw.Draw(out).ellipse((4, 4, 60, 60), fill=CLAUDE + (255,))
        return out


def work_area():
    r = wintypes.RECT()
    u32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)   # SPI_GETWORKAREA
    return r.left, r.top, r.right, r.bottom




_fonts = {}


def font(size):
    if size not in _fonts:
        for path in FONT_CANDIDATES:
            try:
                _fonts[size] = ImageFont.truetype(path, size)
                break
            except OSError:
                continue
        else:
            try:
                _fonts[size] = ImageFont.load_default(size)      # Pillow >= 10.1
            except TypeError:
                _fonts[size] = ImageFont.load_default()
    return _fonts[size]


class DrawnPack:
    """素材包缺失时的兜底：用 chibi.py 手绘的 Q 版小人，接口和 pack.Pack 一样。"""
    ALIAS = {'drag': 'wait', 'think2': 'think', 'work_code': 'work', 'work_busy': 'work', 'work_files': 'work',
             'work_note': 'work', 'error': 'think', 'yawn': 'sleep', 'scared': 'wait', 'bow': 'done', 'talk': 'idle'}
    FPS = {'walk': 9, 'idle': 6, 'work': 6, 'think': 5, 'wait': 10, 'done': 16, 'sleep': 3}

    def __init__(self, scale):
        import chibi
        fr = chibi.frames(scale)
        self.data = {k: (v, [f.transpose(Image.FLIP_LEFT_RIGHT) for f in v]) for k, v in fr.items()}
        self.size = fr['idle'][0].size
        self.click, self.fidget = ['done'], []

    def resolve(self, name):
        return self.ALIAS.get(name, name)

    def get(self, name, block=False):
        return self.data.get(self.resolve(name))

    def fps(self, name):
        return self.FPS.get(self.resolve(name), 8)

    def moving(self, name):
        return [(0, 999, 1.0)] if self.resolve(name) == 'walk' else []



class Pet:
    def __init__(self):
        os.makedirs(DATA, exist_ok=True)
        self.cfg = load_json(CONFIG, {})
        self.cfg.setdefault('size', '中')
        self.cfg.setdefault('topmost', True)
        self.cfg.setdefault('bubbles', True)
        self.cfg.setdefault('form', 'chibi')         # chibi = Q 版动画（会走路）；bust = 半身立绘（需自备图片）
        self.cfg.setdefault('wander', True)
        self.cfg.setdefault('pop_alert', True)       # 有事时自己跳到最前面
        self.cfg.setdefault('hide_fullscreen', True)  # 前台全屏（游戏/视频/PPT）时躲起来
        self.cfg.setdefault('beep', True)             # 做完 / 要确认时「叮」一声
        self.cfg.setdefault('char', 'claude')         # 角色皮肤：claude / gemini（都来自 aboutme-pets）
        if self.cfg['form'] not in ('chibi', 'bust'):
            self.cfg['form'] = 'chibi'
        import pack
        if self.cfg['char'] != 'claude' and not pack.available(self.cfg['char']):
            self.cfg['char'] = 'claude'
        pack.set_char(self.cfg['char'])
        self.fix_form()
        self.sprites = None                          # Q 版动画包；立绘形态下没有（菜单等处要能容忍 None）
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.overrideredirect(True)
        self.root.title('Claude 桌宠')
        self.art_src = None
        self.state, self.tool, self.detail = 'idle', '', ''
        self.state_since = self.last_activity = self.t0 = self.last_tick = time.time()
        self.bubble, self.bubble_until = '', 0
        self.hop_t = -10.0
        self.status_mtime = 0
        self.drag = None
        self.facing = -1                             # -1 朝左（素材原始朝向），1 朝右
        self.walk_target, self.next_walk = None, time.time() + 4
        self.next_fidget = time.time() + random.uniform(25, 60)
        self.once, self.once_start = None, 0.0       # 播一遍就回去的动作
        self.fall_v = None                           # 松手后下落的速度（None = 站在地上）
        self.shown = None                            # 当前实际显示的 (动作, 帧序列)
        self.W = self.H = 0
        self.set_size(self.cfg['size'], first=True)
        self.root.deiconify()
        self.root.update_idletasks()
        self.hwnd = int(self.root.wm_frame(), 16)
        ex = u32.GetWindowLongPtrW(self.hwnd, -20)
        u32.SetWindowLongPtrW(self.hwnd, -20, ex | 0x80000 | 0x80)   # WS_EX_LAYERED | WS_EX_TOOLWINDOW
        self.hdc_mem = gdi.CreateCompatibleDC(None)
        self.ulw_fail = 0
        self.place_initial()
        self.apply_topmost()
        self.summon_flag, self.summon_until, self.next_fs_check = False, 0.0, 0.0
        self.hidden, self.ui_calls, self.tray = set(), [], None   # hidden：藏起来的原因（user / fullscreen）
        self.start_hotkey()
        self.start_tray()
        self.root.bind('<ButtonPress-1>', self.on_press)
        self.root.bind('<B1-Motion>', self.on_drag)
        self.root.bind('<ButtonRelease-1>', self.on_release)
        self.root.bind('<Button-3>', self.on_menu)
        self.say(random.choice(HELLO_LINES), 4)
        self.play_once('bow')
        self.tick()

    # ---------- 尺寸与位置 ----------
    def set_size(self, name, first=False):
        self.cfg['size'] = name
        old_w, old_h = self.W, self.H
        if self.cfg['form'] == 'chibi':
            import pack
            self.sprites = None
            if pack.available():
                try:
                    sp = pack.Pack(SPRITE_SCALE[name])
                    if sp.get('idle', block=True) and sp.get('walk', block=True):
                        self.sprites = sp
                except Exception as e:
                    log_error('动画包加载失败，改用手绘小人：%r' % e)
            if self.sprites is None:
                self.sprites = DrawnPack(DRAWN_SCALE[name])
            self.fw, self.fh = self.sprites.size
            self.bubble_h = 92                        # 气泡最多三行
            self.W, self.H = max(self.fw + 60, 290), self.fh + self.bubble_h
        else:
            if self.art_src is None:
                self.art_src = Image.open(art_of(self.cfg['char'])).convert('RGBA')
            cw = SIZES[name]
            ch = round(self.art_src.height * cw / self.art_src.width)
            self.art = self.art_src.resize((cw, ch), Image.LANCZOS)
            self.art_dim = Image.blend(self.art, self.art.convert('LA').convert('RGBA'), 0.35)
            self.art_dim.putalpha(self.art.getchannel('A'))
            self.glow_a = self.art.getchannel('A').filter(ImageFilter.GaussianBlur(6))
            self.bubble_h = max(70, cw * 38 // 100)
            self.W, self.H = cw + 40, ch + self.bubble_h + 16
        self.shown = None
        if not first and old_w:                      # 换大小时保持脚踩在原地
            self.x += (old_w - self.W) // 2
            self.y += old_h - self.H
            self.save_cfg()

    def place_initial(self):
        l, t, r, b = work_area()
        if self.cfg['form'] == 'chibi':
            ground = self.cfg.get('ground', b)
            x = self.cfg.get('chibi_x', r - self.W - 10)
            self.x = int(min(max(x, l - (self.W - self.fw) // 2), r - self.W + (self.W - self.fw) // 2))
            self.y = int(min(max(ground, t + self.H), b) - self.H)
            return
        x, y = self.cfg.get('pos', (r - self.W - 12, b - self.H))
        self.x = int(min(max(x, l - self.W // 2), r - self.W // 2))
        self.y = int(min(max(y, t - self.bubble_h), b - self.H // 3))

    def save_cfg(self):
        if self.cfg['form'] == 'chibi':
            self.cfg['chibi_x'], self.cfg['ground'] = self.x, self.y + self.H
        else:
            self.cfg['pos'] = [self.x, self.y]
        try:
            with open(CONFIG, 'w', encoding='utf-8') as f:
                json.dump(self.cfg, f, ensure_ascii=False)
        except OSError:
            pass

    # ---------- 叫她出来（Ctrl+Alt+Q / 再启动一次 pet.py）----------
    def start_hotkey(self):
        import threading

        def loop():
            if not u32.RegisterHotKey(None, 1, 0x0002 | 0x0001 | 0x4000, ord('Q')):   # Ctrl+Alt+Q，不连发
                log_error('Ctrl+Alt+Q 注册失败（被别的程序占用了？）')
                return
            msg = wintypes.MSG()
            while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312 and msg.wParam == 1:      # WM_HOTKEY
                    self.summon_flag = True
        threading.Thread(target=loop, daemon=True).start()

    def check_summon(self, now):
        if os.path.exists(SUMMON):                     # 第二个 pet.py 进程留的条子
            try:
                os.remove(SUMMON)
            except OSError:
                pass
            self.summon_flag = True
        while self.ui_calls:                           # 托盘线程交过来的操作，在 tk 线程里执行
            self.ui_calls.pop(0)()
        if self.summon_flag:
            self.summon_flag = False
            self.summon()
        elif self.summon_until and now > self.summon_until:
            self.summon_until = 0.0
            self.apply_topmost()                       # 时间到恢复原来的层级（没开「总在最前」就不霸占前台）
        if now >= self.next_fs_check:
            self.next_fs_check = now + 1.0
            fs = self.cfg['hide_fullscreen'] and fullscreen_over(self.hwnd)
            self.set_hidden('fullscreen', fs)

    def summon(self):
        """手动叫出来（快捷键/快捷方式/托盘）：连全屏、手动隐藏都不管，直接出来"""
        self.hidden.clear()
        self.apply_visibility()
        l, t, r, b = work_area()
        if not (l - self.W // 2 < self.x < r - self.W // 2 and t - self.H // 2 < self.y < b):
            self.reset_pos()                           # 跑到屏幕外了就拉回右下角
        self.raise_up(15)
        self.say(random.choice(['我在这儿～', '叫我？', '来啦来啦']), 3)
        self.play_once('bow')

    def raise_up(self, seconds):
        self.summon_until = max(self.summon_until, time.time() + seconds)
        u32.SetWindowPos(self.hwnd, HND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def alert(self, seconds=8):
        """有事（要你确认 / 做完了）：自己跳到最前面几秒；全屏或被你藏起来时不打扰"""
        if not self.cfg['pop_alert'] or self.hidden:
            return
        self.raise_up(seconds)

    def set_hidden(self, reason, on):
        if on == (reason in self.hidden):
            return
        (self.hidden.add if on else self.hidden.discard)(reason)
        self.apply_visibility()

    def apply_visibility(self):
        u32.ShowWindow(self.hwnd, 0 if self.hidden else 4)    # SW_HIDE / SW_SHOWNOACTIVATE
        if not self.hidden:
            self.shown = None                          # 重新出现时强制重画
            self.apply_topmost()

    def toggle_cfg(self, key):
        self.cfg[key] = not self.cfg[key]
        self.save_cfg()
        if key == 'hide_fullscreen' and not self.cfg[key]:
            self.set_hidden('fullscreen', False)

    # ---------- 托盘图标 ----------
    def start_tray(self):
        try:
            import pystray
        except ImportError:
            log_error('没装 pystray，没有托盘图标（pip install pystray）')
            return
        ui = lambda f: (lambda *a: self.ui_calls.append(f))     # 托盘回调在别的线程，转回 tk 线程做

        toggle = lambda key: (lambda: self.toggle_cfg(key))
        menu = pystray.Menu(
            pystray.MenuItem('叫她出来（Ctrl+Alt+Q）', ui(self.summon), default=True),
            pystray.MenuItem('来个才艺', ui(self.show_talent)),
            pystray.MenuItem('换角色', pystray.Menu(*[
                pystray.MenuItem(label, ui(lambda c=c: self.set_char(c)), radio=True,
                                 checked=lambda i, c=c: self.cfg['char'] == c)
                for c, label in __import__('pack').CHARS.items()])),
            pystray.MenuItem('暂时藏起来', ui(lambda: self.set_hidden('user', 'user' not in self.hidden)),
                             checked=lambda i: 'user' in self.hidden),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('有事时跳出来提醒', ui(toggle('pop_alert')), checked=lambda i: self.cfg['pop_alert']),
            pystray.MenuItem('全屏时自动躲开', ui(toggle('hide_fullscreen')),
                             checked=lambda i: self.cfg['hide_fullscreen']),
            pystray.MenuItem('总在最前', ui(self.toggle_topmost), checked=lambda i: self.cfg['topmost']),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem('退出', ui(self.quit)),
        )
        try:
            self.tray = pystray.Icon('claude_pet', tray_image(self), 'Claude 桌宠', menu)
            self.tray.run_detached()
        except Exception as e:
            self.tray = None
            log_error('托盘图标启动失败：%r' % e)

    def apply_topmost(self):
        u32.SetWindowPos(self.hwnd, HND(-1 if self.cfg['topmost'] else -2), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    # ---------- 状态 ----------
    def read_status(self):
        try:
            m = os.path.getmtime(STATUS)
        except OSError:
            return
        if m == self.status_mtime:
            return
        self.status_mtime = m
        st = load_json(STATUS, {})
        now = time.time()
        live = [s for s in st.get('sessions', {}).values() if now - s.get('ts', 0) < 900]
        if not live:
            return
        prio = {'waiting': 5, 'error': 4, 'working': 3, 'thinking': 2, 'hello': 1, 'done': 1}
        top = max(live, key=lambda s: (prio.get(s.get('state'), 0), s.get('ts', 0)))
        self.set_state(top.get('state', 'idle'), top.get('tool', ''), top.get('detail', ''))

    def set_state(self, state, tool='', detail=''):
        changed = (state, tool) != (self.state, self.tool)
        self.state, self.tool, self.detail = state, tool, detail
        self.last_activity = time.time()
        if not changed:
            return
        self.state_since = time.time()
        self.walk_target = None
        if state == 'done':
            self.alert(8)
            self.hop()
            self.play_once('done')
            self.say(random.choice(DONE_LINES), 8)
            self.beep(0x40)
        elif state == 'error':
            self.play_once('error')
            self.say('呜……出错了', 8)
        elif state == 'waiting':
            self.alert(20)
            self.beep(0x30)
            self.hop()
            self.say('要你确认一下！', 600)
        elif state == 'hello':
            self.play_once('bow')
            self.say(random.choice(HELLO_LINES), 4)
        elif state == 'thinking':
            self.once = None
            self.say('思考中', 600)
        elif state == 'working':
            self.once = None
            self.say(TOOL_TEXT.get(tool) or ('在用 ' + tool.split('__')[-1] if tool.startswith('mcp__') else '在干活'), 600)

    def beep(self, kind):
        if self.cfg.get('beep', True):
            try:
                u32.MessageBeep(kind)
            except Exception:
                pass

    def effective_state(self):
        now = time.time()
        if self.state in ('done', 'hello', 'error') and now - self.state_since > 10:
            self.state = 'idle'
        if self.state in ('thinking', 'working', 'waiting') and now - self.last_activity > 900:
            self.state = 'idle'            # 15 分钟没动静：多半会话关了
        if self.state == 'idle' and now - self.last_activity > 600:
            return 'sleep'
        return self.state

    def say(self, text, seconds):
        self.bubble, self.bubble_until = text, time.time() + seconds

    def hop(self):
        self.hop_t = time.time()

    def show_talent(self):
        t = getattr(self.sprites, 'talent', None) if self.cfg['form'] == 'chibi' else None
        if not t:
            self.say('才艺要换成 Q 版形象才能表演哦', 3)
        else:
            self.play_once(random.choice(t))
            self.say(random.choice(['哼，就让你见识一下本小姐的才艺', '看好了哦～', '只表演这一次！']), 3)

    def play_once(self, name):
        if self.cfg['form'] == 'chibi' and name:
            self.sprites.get(name)          # 先触发后台加载
            self.once, self.once_start = name, time.time()

    # ---------- Q 版：选动作 + 走路 ----------
    def base_anim(self, st):
        if self.drag and self.drag[4]:
            return 'drag'
        if st == 'sleep':
            return 'sleep'
        if st == 'thinking':
            return 'think'
        if st == 'working':
            return TOOL_ANIM.get(self.tool, 'work_busy')
        if st == 'waiting':
            return 'wait'
        return 'walk' if self.walk_target is not None else 'idle'

    def update_walk(self, dt, anim, idx):
        if self.cfg['form'] != 'chibi' or self.drag:
            return
        st = self.effective_state()
        now = time.time()
        if st not in ('idle', 'hello', 'done') or self.once or not self.cfg['wander']:
            self.walk_target = None
            self.next_walk = max(self.next_walk, now + 3)
            return
        l, t, r, b = work_area()
        lo = l - (self.W - self.fw) // 2
        hi = r - self.W + (self.W - self.fw) // 2
        if self.walk_target is None:
            if now >= self.next_fidget:                # 闲着时偶尔做个小动作
                self.next_fidget = now + random.uniform(40, 120)
                if getattr(self.sprites, 'fidget', None):
                    self.play_once(random.choice(self.sprites.fidget))
                    return
            if now >= self.next_walk:
                span = random.randint(150, 500)
                target = self.x + random.choice((-1, 1)) * span
                if target < lo or target > hi:
                    target = self.x - (target - self.x)
                self.walk_target = int(min(max(target, lo), hi))
                self.facing = 1 if self.walk_target > self.x else -1
                if random.random() < 0.2 and now > self.bubble_until:
                    self.say(random.choice(WALK_LINES), 2.5)
            return
        # 螃蟹走路只在“迈步”的那几帧里真的移动
        factor = 0.0
        if anim == 'walk':
            for a, b2, k in self.sprites.moving('walk'):
                if a <= idx <= b2:
                    factor = k
        if factor <= 0:
            return
        speed = 48 * DRAWN_SCALE[self.cfg['size']] * factor
        self.move_acc = getattr(self, 'move_acc', 0.0) + speed * dt
        step = int(self.move_acc)
        self.move_acc -= step
        if abs(self.walk_target - self.x) <= step:
            self.x = self.walk_target
            self.walk_target = None
            self.next_walk = now + random.uniform(6, 18)
            self.save_cfg()
        else:
            self.x += step * self.facing

    def current_frame(self):
        """返回 (动作名, 帧序号, 帧图)。要的动作还没解码好就先接着播之前的。"""
        now = time.time()
        st = self.effective_state()
        if st == 'sleep' and self.shown and self.shown[0] not in ('sleep', 'yawn') and not self.once:
            self.play_once('yawn')                      # 先打个哈欠再睡
        if self.once:
            pair = self.sprites.get(self.once)
            if pair is not None:
                if getattr(self, 'once_ready', None) != (self.once, self.once_start):
                    self.once_start = now                # 从真正出现那一刻开始播，不跳过开头
                    self.once_ready = (self.once, self.once_start)
                n = len(pair[0])
                idx = int((now - self.once_start) * self.sprites.fps(self.once))
                if idx < n:
                    return self.once, idx, pair[0 if self.facing < 0 else 1][idx]
                self.once = None
            elif now - self.once_start > 8:            # 加载太久就算了
                self.once = None
        anim = self.base_anim(st)
        pair = self.sprites.get(anim)
        if pair is None:                               # 还在后台解码：先用待机顶上
            anim = 'idle'
            pair = self.sprites.get('idle')
        seq = pair[0 if self.facing < 0 else 1]
        idx = int((now - self.t0) * self.sprites.fps(anim)) % len(seq)
        return anim, idx, seq[idx]

    def render_chibi(self, anim, idx, img):
        now = time.time()
        st = self.effective_state()
        frame = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        ax, ay = (self.W - self.fw) // 2, self.H - self.fh
        if st in ('working', 'waiting', 'thinking'):   # 脚下一圈淡淡的光
            d = ImageDraw.Draw(frame)
            k = 0.5 + 0.5 * math.sin((now - self.t0) * 4)
            col = (255, 150, 80) if st == 'waiting' else (255, 190, 110)
            d.ellipse((ax + self.fw * 0.25, self.H - 10, ax + self.fw * 0.75, self.H - 1), fill=col + (int(50 + 50 * k),))
        frame.alpha_composite(img, (ax, ay))
        d = ImageDraw.Draw(frame)
        top = ay + self.fh * 8 // 100
        if st == 'sleep' and anim == 'sleep':
            self.draw_zzz(d, now - self.t0, ax + self.fw * 62 // 100, top)
        self.draw_bubble_if_any(frame, st, ax + self.fw // 2, top)
        return frame

    # ---------- 半身立绘（可选） ----------
    def render_bust(self):
        now = time.time()
        t = now - self.t0
        st = self.effective_state()
        frame = Image.new('RGBA', (self.W, self.H), (0, 0, 0, 0))
        cw, ch = self.art.size
        speed = {'working': 2.6, 'thinking': 1.6, 'waiting': 3.2, 'sleep': 0.5}.get(st, 1.0)
        sy = 1 + 0.008 * math.sin(t * speed * 1.6)
        bob = 2.2 * math.sin(t * speed * 1.6 + 0.6)
        dt = now - self.hop_t
        if 0 <= dt < 0.55:
            bob -= 16 * math.sin(math.pi * dt / 0.55)
        dx = 2.5 * math.sin(t * 22) if st == 'waiting' and int(t * 1.2) % 2 == 0 else 0
        art = self.art_dim if st == 'sleep' else self.art
        nh = round(ch * sy)
        img = art.resize((cw, nh), Image.BILINEAR) if nh != ch else art
        ax, ay = 20 + int(dx), max(self.H - nh - 4 + int(bob), 0)
        if st in ('working', 'waiting', 'thinking'):
            a = self.glow_a if img.size == self.art.size else self.glow_a.resize(img.size, Image.BILINEAR)
            col = (255, 170, 90) if st != 'waiting' else (255, 120, 80)
            k = 0.35 + 0.25 * (0.5 + 0.5 * math.sin(t * 4))
            layer = Image.new('RGBA', img.size, col + (0,))
            layer.putalpha(a.point(lambda v: int(v * k)))
            frame.alpha_composite(layer, (ax, ay))
        frame.alpha_composite(img, (ax, ay))
        d = ImageDraw.Draw(frame)
        if st == 'sleep':
            self.draw_zzz(d, t, ax + cw * 72 // 100, ay + ch * 8 // 100)
        self.draw_bubble_if_any(frame, st, ax + cw // 2, ay + ch * 6 // 100)
        return frame

    # ---------- 气泡 / zzz ----------
    def draw_bubble_if_any(self, frame, st, cx, head_y):
        now = time.time()
        text = self.bubble if now < self.bubble_until else ''
        if st in ('thinking', 'working', 'waiting') and not text:
            text = self.bubble
        if not text or not self.cfg['bubbles'] or st == 'sleep':
            return
        if st in ('thinking', 'working'):
            text = text.rstrip('.。…') + '.' * (1 + int((now - self.t0) * 2.5) % 3)
        self.draw_bubble(frame, text, cx, head_y)

    def draw_zzz(self, d, t, x, y):
        for i in range(3):
            p = (t * 0.4 + i / 3) % 1
            s = int(14 + 10 * p)
            d.text((x + 18 * p + i * 4, y - 40 * p), 'z', font=font(s), fill=CLAUDE + (int(255 * (1 - p)),))

    def draw_bubble(self, frame, text, cx, head_y):
        fs = 15 if self.cfg['size'] == '小' else 16 if self.cfg['size'] == '中' else 18
        f = font(fs)
        maxw = self.W - 24
        lines, cur = [], ''
        for chr_ in text:
            if f.getlength(cur + chr_) > maxw - 24:
                lines.append(cur)
                cur = ''
            cur += chr_
        lines.append(cur)
        if len(lines) > 3:
            lines = lines[:3]
            lines[2] = lines[2][:-1] + '…'
        tw = max(f.getlength(s) for s in lines)
        lh = fs + 6
        bw, bh = int(tw + 26), lh * len(lines) + 14
        sl, st_, sr, sb = work_area()                 # 气泡不要伸出屏幕
        lo, hi = max(4, sl - self.x + 4), min(self.W, sr - self.x) - bw - 4
        bx = int(min(max(cx - bw // 2, lo), max(lo, hi)))
        by = int(max(2, min(head_y - bh - 12, self.bubble_h - bh - 2)))
        d = ImageDraw.Draw(frame)
        d.rounded_rectangle((bx + 2, by + 3, bx + bw + 2, by + bh + 3), 12, fill=(60, 30, 10, 50))
        d.rounded_rectangle((bx, by, bx + bw, by + bh), 12, fill=PAPER + (245,), outline=CLAUDE + (255,), width=2)
        tx = int(min(max(cx, bx + 18), bx + bw - 18))
        d.polygon([(tx - 7, by + bh - 1), (tx + 7, by + bh - 1), (tx + 2, by + bh + 10)], fill=PAPER + (245,))
        d.line([(tx - 7, by + bh), (tx + 2, by + bh + 10), (tx + 7, by + bh)], fill=CLAUDE + (255,), width=2)
        for i, s in enumerate(lines):
            d.text((bx + 13, by + 6 + i * lh), s, font=f, fill=INK + (255,))

    # ---------- 贴到屏幕 ----------
    def blit(self, img):
        w, h = img.size
        r, g, b, a = img.split()
        bgra = Image.merge('RGBA', (ImageChops.multiply(b, a), ImageChops.multiply(g, a),
                                    ImageChops.multiply(r, a), a)).tobytes()   # 预乘 alpha 的 BGRA
        hdc = self.hdc_mem
        bmi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        bits = ctypes.c_void_p()
        hbmp = gdi.CreateDIBSection(hdc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
        if not hbmp or not bits.value:
            raise OSError('CreateDIBSection 失败 %d' % ctypes.get_last_error())
        ctypes.memmove(bits, bgra, len(bgra))
        old = gdi.SelectObject(hdc, hbmp)
        pt_dst, size, pt_src = wintypes.POINT(self.x, self.y), wintypes.SIZE(w, h), wintypes.POINT(0, 0)
        blend = BLENDFUNCTION(0, 0, 255, 1)
        ok = u32.UpdateLayeredWindow(self.hwnd, None, ctypes.byref(pt_dst), ctypes.byref(size), hdc,
                                     ctypes.byref(pt_src), 0, ctypes.byref(blend), 2)
        err = ctypes.get_last_error()
        gdi.SelectObject(hdc, old)
        gdi.DeleteObject(hbmp)
        if not ok:
            self.ulw_fail += 1
            if self.ulw_fail in (1, 10, 100) or self.ulw_fail % 1000 == 0:
                raise OSError('UpdateLayeredWindow 失败 %d（第 %d 次）' % (err, self.ulw_fail))


    def tick(self):
        try:
            now = time.time()
            dt, self.last_tick = min(now - self.last_tick, 0.2), now
            self.check_summon(now)
            self.read_status()
            if self.cfg['form'] == 'chibi' and self.fall_v is not None and not self.drag:
                l, t, r, b = work_area()                # 重力下落
                self.fall_v += 2600 * dt
                self.y += int(self.fall_v * dt) + 1
                if self.y >= b - self.H:
                    self.y, self.fall_v = b - self.H, None
                    self.play_once('scared')
                    self.say('哎哟！', 2)
                    self.save_cfg()
            if self.cfg['form'] == 'chibi':
                anim, idx, img = self.current_frame()
                if self.fall_v is not None:
                    anim, idx = 'drag', 0
                    pair = self.sprites.get('drag')
                    if pair is not None:
                        idx = int((now - self.t0) * 12) % len(pair[0])
                        img = pair[0 if self.facing < 0 else 1][idx]
                self.update_walk(dt, anim, idx)
                key = (anim, idx, self.x, self.y, self.bubble, now < self.bubble_until,
                       int((now - self.t0) * 2.5) if self.state in ('thinking', 'working') else 0,
                       int((now - self.t0) * 8) if self.effective_state() in ('sleep', 'working', 'waiting', 'thinking') else 0)
                if key != self.shown:                  # 画面没变就不重画，省 CPU
                    self.shown = key
                    self.blit(self.render_chibi(anim, idx, img))
            else:
                self.blit(self.render_bust())
        except Exception as e:      # 绘制出错也别让桌宠消失
            import traceback
            log_error('%r\n%s' % (e, traceback.format_exc()))
        self.root.after(1000 // FPS, self.tick)

    # ---------- 交互 ----------
    def on_press(self, e):
        self.drag = (e.x_root, e.y_root, self.x, self.y, False)

    def on_drag(self, e):
        if not self.drag:
            return
        x0, y0, px, py, moved = self.drag
        dx, dy = e.x_root - x0, e.y_root - y0
        if moved or abs(dx) + abs(dy) > 4:
            if not moved:
                self.walk_target = None
                self.once = None
                if self.cfg['form'] == 'chibi':
                    self.sprites.get('drag')
                self.say(random.choice(DRAG_LINES), 2)
            self.x, self.y = px + dx, py + dy
            self.drag = (x0, y0, px, py, True)

    def on_release(self, e):
        if self.drag and not self.drag[4]:              # 单击
            self.hop()
            if self.effective_state() == 'sleep':
                self.last_activity = time.time()
                self.play_once('scared')
                self.say('唔……醒了醒了', 3)
            elif self.state in ('idle', 'done', 'hello'):
                self.walk_target = None
                if self.cfg['form'] == 'chibi':
                    self.react_click(e)
                else:
                    self.say(random.choice(PAT_LINES), 3)
        elif self.drag:
            if self.cfg['form'] == 'chibi':             # 松手：掉回任务栏上
                l, t, r, b = work_area()
                self.y = min(self.y, b - self.H)
                if self.y < b - self.H - 4:
                    self.fall_v = 0.0
            self.next_walk = time.time() + 8
            self.save_cfg()
        self.drag = None

    def react_click(self, e):
        """点不同部位有不同反应；短时间连戳会生气"""
        now = time.time()
        self.pokes = [t for t in getattr(self, 'pokes', []) if now - t < 4] + [now]
        if len(self.pokes) >= 4:
            self.pokes = []
            self.play_once('点击回应-傲娇生气')
            self.say(random.choice(POKE_ANGRY_LINES), 3)
            return
        zone, acts = None, []
        try:
            import pack
            ax, ay = (self.W - self.fw) // 2, self.H - self.fh
            rx = (e.x_root - self.root.winfo_rootx() - ax) / self.fw
            ry = (e.y_root - self.root.winfo_rooty() - ay) / self.fh
            if self.facing > 0:                        # 朝右的帧是镜像的
                rx = 1 - rx
            zone, acts = pack.zone_at(rx, ry)
        except Exception:
            pass
        acts = [a for a in acts if a in getattr(self.sprites, 'meta', {})]
        self.play_once(random.choice(acts or self.sprites.click))
        if ZONE_LINES.get(zone):
            self.say(random.choice(ZONE_LINES[zone]), 3)
        else:
            self.say(random.choice(PAT_LINES), 3)

    def on_menu(self, e):
        try:
            self._on_menu(e)
        except Exception as ex:                     # pythonw 下 Tk 回调报错会被悄悄吞掉，记下来
            import traceback
            log_error('右键菜单出错 %r\n%s' % (ex, traceback.format_exc()))

    def _on_menu(self, e):
        import pack
        mk = lambda parent: tk.Menu(parent, tearoff=0, font=('Microsoft YaHei', 10))
        ck = lambda on: '✓ ' if on else '   '
        m = mk(self.root)
        if getattr(self.sprites, 'talent', None) and self.cfg['form'] == 'chibi':
            m.add_command(label='来个才艺 🎵', command=self.show_talent)
            m.add_separator()
        sm = mk(m)
        for name in SIZES:
            sm.add_command(label=ck(self.cfg['size'] == name) + name, command=lambda n=name: self.set_size(n))
        m.add_cascade(label='大小', menu=sm)
        fm = mk(m)
        chars = [(c, label) for c, label in pack.CHARS.items() if pack.available(c)]
        if len(chars) > 1:
            for c, label in chars:
                fm.add_command(label=('● ' if self.cfg['char'] == c else '   ') + label,
                               command=lambda c=c: self.set_char(c))
            fm.add_separator()
        for key, label in (('chibi', 'Q 版动画（会走路）'), ('bust', '半身立绘')):
            if self.form_ok(key):                     # 没有这种素材就不提供这个选项
                fm.add_command(label=ck(self.cfg['form'] == key) + label, command=lambda k=key: self.set_form(k))
        m.add_cascade(label='形象', menu=fm)
        if self.cfg['form'] == 'chibi':
            m.add_command(label=ck(self.cfg['wander']) + '闲着时到处走', command=self.toggle_wander)
        m.add_command(label=ck(self.cfg['topmost']) + '总在最前', command=self.toggle_topmost)
        m.add_command(label=ck(self.cfg['pop_alert']) + '有事时跳出来提醒', command=lambda: self.toggle_cfg('pop_alert'))
        m.add_command(label=ck(self.cfg['hide_fullscreen']) + '全屏时自动躲开',
                      command=lambda: self.toggle_cfg('hide_fullscreen'))
        m.add_command(label=ck(self.cfg['bubbles']) + '显示气泡', command=self.toggle_bubbles)
        m.add_command(label=ck(self.cfg.get('beep', True)) + '提示音', command=lambda: self.toggle_cfg('beep'))
        m.add_command(label=ck(os.path.exists(STARTUP)) + '开机自启', command=self.toggle_startup)
        m.add_separator()
        m.add_command(label='现在的状态', command=self.tell_status)
        m.add_command(label='回到右下角', command=self.reset_pos)
        m.add_command(label='暂时藏起来（托盘图标/Ctrl+Alt+Q 叫回）', command=lambda: self.set_hidden('user', True))
        m.add_separator()
        m.add_command(label='退出', command=self.quit)
        m.tk_popup(e.x_root, e.y_root)

    def toggle_wander(self):
        self.cfg['wander'] = not self.cfg['wander']
        self.walk_target = None
        self.save_cfg()

    def toggle_topmost(self):
        self.cfg['topmost'] = not self.cfg['topmost']
        self.apply_topmost()
        self.save_cfg()

    def toggle_bubbles(self):
        self.cfg['bubbles'] = not self.cfg['bubbles']
        self.save_cfg()

    def toggle_startup(self):
        if os.path.exists(STARTUP):
            os.remove(STARTUP)
            self.say('不开机自启了', 3)
            return
        d, exe = os.path.split(sys.executable)
        pyw = os.path.join(d, exe.lower().replace('python.exe', 'pythonw.exe'))
        if not os.path.exists(pyw):
            pyw = sys.executable
        with open(STARTUP, 'w', encoding='utf-16') as f:
            f.write('CreateObject("WScript.Shell").Run """%s"" -I ""%s""", 0, False\r\n'
                    % (pyw, os.path.abspath(__file__)))
        self.say('以后开机我就来啦', 3)

    def tell_status(self):
        st = self.effective_state()
        text = {'idle': '在发呆', 'sleep': '在打盹', 'done': '刚做完一件事', 'hello': '刚开工',
                'thinking': '在思考', 'waiting': '在等你确认', 'error': '刚刚出错了'}.get(st, '')
        if st == 'working':
            text = TOOL_TEXT.get(self.tool, '在用 ' + self.tool)
        if self.detail and st in ('working', 'waiting'):
            text += '：' + self.detail
        self.say(text or st, 5)

    def reset_pos(self):
        l, t, r, b = work_area()
        self.x, self.y = r - self.W - 12, b - self.H
        self.walk_target = None
        self.save_cfg()

    def form_ok(self, form, char=None):
        char = char or self.cfg['char']
        if form == 'bust':
            return os.path.exists(art_of(char))
        return True

    def fix_form(self):
        if not self.form_ok(self.cfg['form']):
            self.cfg['form'] = 'chibi'

    def set_char(self, char):
        """切换角色皮肤：动画包、立绘一起换，保持当前形态（新角色没有这种形态就退回 Q 版）"""
        import pack
        if char == self.cfg['char'] or not pack.available(char):
            return
        self.save_cfg()
        self.cfg['char'] = char
        pack.set_char(char)
        self.fix_form()
        self.art_src = None
        self.W = self.H = 0
        self.walk_target, self.once = None, None
        self.set_size(self.cfg['size'], first=True)
        self.place_initial()
        self.save_cfg()
        self.refresh_tray_icon()
        self.say('换个样子陪你～', 3)
        self.play_once('bow')

    def refresh_tray_icon(self):
        try:
            if self.tray is not None:
                self.tray.icon = tray_image(self)
        except Exception:
            pass

    def set_form(self, form):
        if form == self.cfg['form']:
            return
        self.save_cfg()
        self.cfg['form'] = form
        self.W = self.H = 0
        self.walk_target, self.once = None, None
        self.set_size(self.cfg['size'], first=True)
        self.place_initial()
        self.save_cfg()

    def quit(self):
        if self.tray is not None:
            try:
                self.tray.stop()
            except Exception:
                pass
        self.save_cfg()
        self.root.destroy()


def single_instance():
    h = ctypes.windll.kernel32.CreateMutexW(None, False, 'Local\\claude_desktop_pet')
    return None if ctypes.windll.kernel32.GetLastError() == 183 else h


if __name__ == '__main__':
    if sys.platform != 'win32':
        sys.exit('Claude 桌宠只支持 Windows')
    lock = single_instance()
    if lock:
        Pet().root.mainloop()
    else:                                              # 已经在跑了：留个条子让她自己跳出来
        os.makedirs(DATA, exist_ok=True)
        open(SUMMON, 'w').close()

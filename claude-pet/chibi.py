"""Q 版 Claude 娘：用 PIL 矢量绘制（4 倍超采样再缩小，边缘平滑），生成各动作的帧。
配色和元素取自 claude-moe-theme 的立绘：橙色长发 + 呆毛、头上橙花和黑丝带、白色荷叶边衣服、
黑领结 + 橙花胸针、黑腰封、橙红裙子、白靴子，抱一本棕色的书。"""
import math
from PIL import Image, ImageDraw

SS = 4                       # 超采样倍数
BW, BH = 120, 150            # 输出单帧尺寸（缩放前的基准）
W, H = BW * SS, BH * SS

LINE = (104, 52, 34, 255)
HAIR = (234, 124, 72, 255)
HAIR_D = (204, 94, 54, 255)
HAIR_L = (250, 168, 112, 255)
SKIN = (255, 241, 233, 255)
SKIN_D = (246, 214, 200, 255)
BLUSH = (255, 160, 150, 150)
WHITE = (252, 247, 240, 255)
WHITE_D = (228, 215, 204, 255)
BLACK = (52, 40, 40, 255)
SKIRT = (216, 96, 56, 255)
SKIRT_D = (180, 70, 42, 255)
GOLD = (222, 168, 76, 255)
EYE = (200, 108, 46, 255)
EYE_D = (120, 52, 24, 255)
BOOK = (110, 58, 40, 255)
BOOK_L = (150, 86, 56, 255)
PAGE = (250, 244, 228, 255)
LW = 6                       # 描边粗细（超采样坐标）
OUT_SCALE = 1.0              # 输出放大倍数（桌宠的 小/中/大）


def _rot(p, c, a):
    x, y = p[0] - c[0], p[1] - c[1]
    ca, sa = math.cos(a), math.sin(a)
    return (c[0] + x * ca - y * sa, c[1] + x * sa + y * ca)


def capsule(d, p1, p2, r, fill, outline=LINE, lw=LW):
    """两端圆头的粗线段（手臂、腿）。"""
    (x1, y1), (x2, y2) = p1, p2
    ang = math.atan2(y2 - y1, x2 - x1)
    nx, ny = -math.sin(ang) * r, math.cos(ang) * r
    poly = [(x1 + nx, y1 + ny), (x2 + nx, y2 + ny), (x2 - nx, y2 - ny), (x1 - nx, y1 - ny)]
    if outline:
        rr = r + lw / 2
        d.ellipse((x1 - rr, y1 - rr, x1 + rr, y1 + rr), fill=outline)
        d.ellipse((x2 - rr, y2 - rr, x2 + rr, y2 + rr), fill=outline)
        onx, ony = -math.sin(ang) * rr, math.cos(ang) * rr
        d.polygon([(x1 + onx, y1 + ony), (x2 + onx, y2 + ony), (x2 - onx, y2 - ony), (x1 - onx, y1 - ony)],
                  fill=outline)
    d.ellipse((x1 - r, y1 - r, x1 + r, y1 + r), fill=fill)
    d.ellipse((x2 - r, y2 - r, x2 + r, y2 + r), fill=fill)
    d.polygon(poly, fill=fill)


def blob(d, pts, fill, outline=LINE, lw=LW, smooth=True):
    """平滑闭合曲线（Catmull-Rom 插值），用来画头发、裙子等。"""
    if smooth:
        out = []
        n = len(pts)
        for i in range(n):
            p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
            for k in range(8):
                t = k / 8
                t2, t3 = t * t, t * t * t
                x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
                y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
                out.append((x, y))
        pts = out
    d.polygon(pts, fill=fill)
    if outline:
        d.line(pts + [pts[0]], fill=outline, width=lw, joint='curve')


def flower(d, cx, cy, r, petals=10, color=HAIR, center=GOLD, rot=0.0):
    for i in range(petals):
        a = rot + 2 * math.pi * i / petals
        px, py = cx + math.cos(a) * r * 0.62, cy + math.sin(a) * r * 0.62
        pts = []
        for k in range(12):
            b = 2 * math.pi * k / 12
            ex, ey = math.cos(b) * r * 0.42, math.sin(b) * r * 0.17
            pts.append(_rot((px + ex, py + ey), (px, py), a))
        d.polygon(pts, fill=color, outline=LINE)
    d.ellipse((cx - r * 0.3, cy - r * 0.3, cx + r * 0.3, cy + r * 0.3), fill=center, outline=LINE, width=3)
    d.ellipse((cx - r * 0.12, cy - r * 0.18, cx + r * 0.02, cy - r * 0.04), fill=(255, 236, 190, 255))


def draw(pose):
    """pose: dict
    bob: 身体上下偏移   legs: (左腿角, 右腿角, 左脚抬高, 右脚抬高)   arms: (左臂角, 右臂角) 0=下垂，正=往外抬
    eyes: open / closed / happy / wide    mouth: smile / open / flat / o
    sway: 头发摆动   book: none / hold / read    jump: 腾空高度   fx: 特效
    """
    img = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = SS
    jump = pose.get('jump', 0)
    bob = pose.get('bob', 0) * s - jump * s
    sway = pose.get('sway', 0)
    cx = W / 2
    ground = H - 6 * s

    # ---- 比例：头约占 55% ----
    head_cy = 46 * s + bob
    head_r = 34 * s
    neck_y = 78 * s + bob
    waist_y = 98 * s + bob
    hem_y = 118 * s + bob
    hip_y = 104 * s + bob
    foot_y = ground - jump * s

    # ---- 后发：从头顶往下披到腰，下端分成几缕 ----
    back = []
    for k in range(13):                         # 头顶外圈
        a = math.pi * (1.0 + k / 12)
        back.append((cx + math.cos(a) * (head_r + 5 * s), head_cy + math.sin(a) * (head_r + 4 * s)))
    back += [(cx + 40 * s + sway * 0.5 * s, head_cy + 14 * s), (cx + 36 * s + sway * 1.2 * s, waist_y - 4 * s),
             (cx + 31 * s + sway * 2 * s, hem_y - 8 * s), (cx + 27 * s + sway * 2.6 * s, hem_y + 2 * s),
             (cx + 22 * s + sway * 2.2 * s, hem_y - 7 * s), (cx + 16 * s + sway * 2.4 * s, hem_y - 1 * s),
             (cx + 13 * s + sway * 2 * s, waist_y), (cx - 13 * s + sway * 2 * s, waist_y),
             (cx - 16 * s + sway * 2.4 * s, hem_y - 1 * s), (cx - 22 * s + sway * 2.2 * s, hem_y - 7 * s),
             (cx - 27 * s + sway * 2.6 * s, hem_y + 2 * s), (cx - 31 * s + sway * 2 * s, hem_y - 8 * s),
             (cx - 36 * s + sway * 1.2 * s, waist_y - 4 * s), (cx - 40 * s + sway * 0.5 * s, head_cy + 14 * s)]
    d.polygon(back, fill=HAIR_D)
    d.line(back + [back[0]], fill=LINE, width=LW, joint='curve')
    for k in (-1, 1):                           # 发丝线
        d.line([(cx + k * 33 * s + sway * s, head_cy + 22 * s), (cx + k * 27 * s + sway * 2 * s, hem_y - 8 * s)],
               fill=(184, 80, 46, 255), width=4)

    # ---- 腿 + 白靴 ----
    la, ra, ll, rl = pose.get('legs', (0, 0, 0, 0))
    for side, ang, lift in ((-1, la, ll), (1, ra, rl)):
        hip = (cx + side * 7 * s, hip_y)
        length = foot_y - hip_y - 3 * s - lift * s
        foot = (hip[0] + math.sin(ang) * length, hip[1] + math.cos(ang) * length)
        capsule(d, hip, foot, 4.5 * s, SKIN)
        knee = (hip[0] + math.sin(ang) * length * 0.62, hip[1] + math.cos(ang) * length * 0.62)
        capsule(d, knee, foot, 5.2 * s, WHITE)
        d.ellipse((foot[0] - 6.5 * s, foot[1] - 2 * s, foot[0] + 7.5 * s, foot[1] + 4.5 * s), fill=WHITE, outline=LINE, width=LW)
        for j in range(2):                      # 鞋带
            yy = knee[1] + (j + 1) * 3.5 * s
            d.line([(knee[0] - 2.5 * s, yy), (knee[0] + 2.5 * s, yy + 1.5 * s)], fill=WHITE_D, width=4)

    # ---- 裙子：白衬裙 + 黑荷叶边 + 橙红外裙 ----
    def skirt(width, y_off, color):
        pts = [(cx - 16 * s, waist_y)]
        n = 6
        for k in range(n + 1):                  # 波浪下摆
            x = cx - width * s + 2 * width * s * k / n
            y = hem_y + y_off * s + (2.5 * s if k % 2 else 0)
            pts.append((x, y))
        pts.append((cx + 16 * s, waist_y))
        d.polygon(pts, fill=color)
        d.line(pts + [pts[0]], fill=LINE, width=LW, joint='curve')
    skirt(29, 3, BLACK)
    skirt(27.5, 1, WHITE)
    skirt(26, -2, SKIRT)
    for k in (-1, 1):
        d.line([(cx + k * 6 * s, waist_y + 4 * s), (cx + k * 12 * s, hem_y - 3 * s)], fill=SKIRT_D, width=5)
        d.line([(cx + k * 18 * s, hem_y - 6 * s), (cx + k * 20 * s, hem_y - 2 * s)], fill=(255, 220, 180, 255), width=4)

    # ---- 上身 ----
    d.polygon([(cx - 13 * s, neck_y), (cx - 16 * s, waist_y + 2 * s), (cx + 16 * s, waist_y + 2 * s), (cx + 13 * s, neck_y)],
              fill=WHITE, outline=LINE)
    d.rounded_rectangle((cx - 16 * s, waist_y - 8 * s, cx + 16 * s, waist_y + 3 * s), 3 * s, fill=BLACK, outline=LINE, width=LW)
    for k in (-1, 1):
        d.ellipse((cx + k * 5 * s - 1.8 * s, waist_y - 4.5 * s, cx + k * 5 * s + 1.8 * s, waist_y - 1 * s), fill=GOLD)
    d.line([(cx - 3 * s, waist_y + 2 * s), (cx - 2 * s, waist_y + 9 * s)], fill=GOLD, width=5)   # 流苏

    # ---- 手臂 ----
    al, ar = pose.get('arms', (0.15, 0.15))
    book = pose.get('book', 'hold')
    arm_len = 17 * s
    hands = {}
    for side, ang in ((-1, al), (1, ar)):
        sh = (cx + side * 13 * s, neck_y + 5 * s)
        hands[side] = (sh[0] + side * math.sin(ang) * arm_len, sh[1] + math.cos(ang) * arm_len)
        capsule(d, sh, hands[side], 5 * s, WHITE)
        hx, hy = hands[side]
        d.ellipse((hx - 5 * s, hy - 3.5 * s, hx + 5 * s, hy + 3.5 * s), fill=WHITE, outline=LINE, width=4)   # 荷叶袖口
    for side in (-1, 1):
        hx, hy = hands[side]
        hx2, hy2 = hx + side * math.sin(pose.get('arms', (0.15, 0.15))[0 if side < 0 else 1]) * 3 * s, hy + 4 * s
        d.ellipse((hx2 - 4 * s, hy2 - 3.5 * s, hx2 + 4 * s, hy2 + 4 * s), fill=SKIN, outline=LINE, width=LW)
        hands[side] = (hx2, hy2)
    if book == 'hold':                           # 左手夹着书
        hx, hy = hands[-1]
        d.rounded_rectangle((hx - 4 * s, hy - 15 * s, hx + 9 * s, hy + 3 * s), 2 * s, fill=BOOK, outline=LINE, width=LW)
        d.line([(hx + 7.5 * s, hy - 14 * s), (hx + 7.5 * s, hy + 2 * s)], fill=PAGE, width=6)
        flower(d, hx + 2 * s, hy - 6 * s, 4 * s, 8, HAIR, GOLD)
        d.ellipse((hx - 4 * s, hy - 3.5 * s, hx + 4 * s, hy + 4 * s), fill=SKIN, outline=LINE, width=LW)
    if book == 'read':                           # 双手捧着翻开的书
        bx, by = cx, neck_y + 13 * s
        d.polygon([(bx - 21 * s, by - 5 * s), (bx, by - 1 * s), (bx + 21 * s, by - 5 * s),
                   (bx + 21 * s, by + 11 * s), (bx, by + 15 * s), (bx - 21 * s, by + 11 * s)], fill=BOOK, outline=LINE)
        for k in (-1, 1):
            d.polygon([(bx + k * 19 * s, by - 7 * s), (bx, by - 3 * s), (bx, by + 12 * s), (bx + k * 19 * s, by + 8 * s)],
                      fill=PAGE, outline=LINE)
            for i in range(3):
                yy = by - 1 * s + i * 4 * s
                d.line([(bx + k * 15 * s, yy - 1 * s), (bx + k * 4 * s, yy + 1 * s)], fill=WHITE_D, width=3)
        page = pose.get('page', 0)
        if page:
            d.polygon([(bx, by - 3 * s), (bx + 12 * s * page, by - 9 * s), (bx + 12 * s * page, by + 6 * s), (bx, by + 12 * s)],
                      fill=PAGE, outline=LINE)
        for k in (-1, 1):
            hx = bx + k * 20 * s
            d.ellipse((hx - 4 * s, by + 1 * s, hx + 4 * s, by + 8 * s), fill=SKIN, outline=LINE, width=LW)

    # ---- 披肩 + 荷叶领 + 领结 + 胸针 ----
    cape = [(cx - 13 * s, neck_y - 1 * s), (cx - 22 * s, neck_y + 11 * s), (cx - 10 * s, neck_y + 14 * s),
            (cx, neck_y + 11 * s), (cx + 10 * s, neck_y + 14 * s), (cx + 22 * s, neck_y + 11 * s), (cx + 13 * s, neck_y - 1 * s)]
    blob(d, cape, WHITE)
    for k in (-1, 1):
        d.line([(cx + k * 20 * s, neck_y + 10 * s), (cx + k * 10 * s, neck_y + 12.5 * s)], fill=HAIR, width=4)
        d.polygon([(cx, neck_y + 4 * s), (cx + k * 8 * s, neck_y + 12 * s), (cx + k * 2.5 * s, neck_y + 14 * s)],
                  fill=BLACK, outline=LINE)
    for i in range(5):
        a = math.pi * (0.1 + 0.8 * i / 4)
        fx_, fy_ = cx + math.cos(a) * 8 * s, neck_y - 1 * s + math.sin(a) * 2.5 * s
        d.ellipse((fx_ - 3.5 * s, fy_ - 2.5 * s, fx_ + 3.5 * s, fy_ + 2.5 * s), fill=WHITE, outline=LINE, width=3)
    flower(d, cx, neck_y + 3 * s, 5.5 * s, 10, HAIR, GOLD, rot=0.3)

    # ---- 脸 ----
    d.ellipse((cx - head_r, head_cy - head_r * 0.95, cx + head_r, head_cy + head_r * 0.98), fill=SKIN, outline=LINE, width=LW)
    eye_y = head_cy + 9 * s
    eyes = pose.get('eyes', 'open')
    for side in (-1, 1):
        ex = cx + side * 13.5 * s
        if eyes in ('open', 'wide'):
            ry = 9 * s if eyes == 'open' else 10.5 * s
            d.ellipse((ex - 7 * s, eye_y - ry, ex + 7 * s, eye_y + ry * 0.85), fill=EYE_D)
            d.ellipse((ex - 5.5 * s, eye_y - ry + 3 * s, ex + 5.5 * s, eye_y + ry * 0.85 - 1 * s), fill=EYE)
            d.ellipse((ex - 5.5 * s, eye_y + 1 * s, ex + 5.5 * s, eye_y + ry * 0.85 - 1 * s), fill=(232, 150, 70, 255))
            d.ellipse((ex - 3 * s, eye_y - 3 * s, ex + 3 * s, eye_y + 4 * s), fill=EYE_D)
            d.ellipse((ex - 4.5 * s, eye_y - ry + 2.5 * s, ex - 0.5 * s, eye_y - ry + 7 * s), fill=(255, 255, 255, 255))
            d.ellipse((ex + 1.5 * s, eye_y + 2.5 * s, ex + 3.5 * s, eye_y + 4.5 * s), fill=(255, 245, 230, 255))
            d.arc((ex - 8 * s, eye_y - ry - 1 * s, ex + 8 * s, eye_y + ry), 195, 345, fill=LINE, width=9)   # 上睫毛
        elif eyes == 'happy':
            d.arc((ex - 6 * s, eye_y - 3 * s, ex + 6 * s, eye_y + 7 * s), 200, 340, fill=LINE, width=8)
        else:
            d.arc((ex - 6 * s, eye_y - 7 * s, ex + 6 * s, eye_y + 3 * s), 20, 160, fill=LINE, width=8)
    if pose.get('blush', True):
        for side in (-1, 1):
            bx = cx + side * 21 * s
            d.ellipse((bx - 5.5 * s, eye_y + 8 * s, bx + 5.5 * s, eye_y + 12 * s), fill=BLUSH)
    my = eye_y + 14 * s
    mouth = pose.get('mouth', 'smile')
    if mouth == 'smile':
        d.arc((cx - 3.5 * s, my - 4 * s, cx + 3.5 * s, my + 1.5 * s), 20, 160, fill=LINE, width=6)
    elif mouth == 'open':
        d.chord((cx - 4 * s, my - 3 * s, cx + 4 * s, my + 4 * s), 0, 180, fill=(210, 90, 80, 255), outline=LINE, width=4)
    elif mouth == 'o':
        d.ellipse((cx - 2 * s, my - 1.5 * s, cx + 2 * s, my + 2.5 * s), fill=(210, 90, 80, 255), outline=LINE, width=4)
    else:
        d.line([(cx - 2.5 * s, my), (cx + 2.5 * s, my)], fill=LINE, width=5)

    # ---- 前发：圆头顶 + 锯齿刘海 ----
    cap = []
    for k in range(17):                          # 从左鬓角绕过头顶到右鬓角
        a = math.pi * (0.92 + 1.16 * k / 16)
        cap.append((cx + math.cos(a) * (head_r + 2.5 * s), head_cy + math.sin(a) * (head_r + 1.5 * s)))
    fringe_y = head_cy - 6 * s
    tips = [(30, 6), (24, -4), (19, 4), (12, -6), (6, 2), (0, -8), (-6, 1), (-12, -6), (-17, 3),
            (-23, -5), (-28, 4), (-32, -2)]      # (x 偏移, y 偏移)：从右到左的刘海尖
    for i, (dx, dy) in enumerate(tips):
        cap.append((cx + dx * s, fringe_y + dy * s + (5 * s if i % 2 == 0 else 0)))
    d.polygon(cap, fill=HAIR)
    d.line(cap + [cap[0]], fill=LINE, width=LW, joint='curve')
    d.arc((cx - 24 * s, head_cy - 34 * s, cx + 4 * s, head_cy - 18 * s), 200, 300, fill=HAIR_L, width=10)
    d.arc((cx + 2 * s, head_cy - 34 * s, cx + 26 * s, head_cy - 20 * s), 240, 330, fill=HAIR_L, width=10)
    for side in (-1, 1):                         # 脸侧长发束
        x0 = cx + side * (head_r - 1 * s)
        lock = [(x0 - side * 7 * s, head_cy - 14 * s), (x0 + side * 4 * s, head_cy - 6 * s),
                (x0 + side * 5 * s + sway * s, neck_y + 6 * s), (x0 + side * 1 * s + sway * 1.5 * s, neck_y + 20 * s),
                (x0 - side * 4 * s + sway * s, neck_y + 6 * s), (x0 - side * 5 * s, head_cy + 16 * s)]
        blob(d, lock, HAIR)
    # 呆毛
    ah = pose.get('ahoge', 0)
    top = (cx - 4 * s, head_cy - head_r - 1 * s)
    pts = [top, (cx - 9 * s + ah * s, head_cy - head_r - 11 * s), (cx + 2 * s + ah * 1.6 * s, head_cy - head_r - 16 * s)]
    d.line(pts, fill=LINE, width=14, joint='curve')
    d.line(pts, fill=HAIR, width=8, joint='curve')
    # 头上的橙花 + 黑丝带 + 流苏（右侧）
    fx, fy = cx + 24 * s, head_cy - 24 * s
    for dx in (-3, 4):
        d.polygon([(fx, fy + 4 * s), (fx + dx * s + sway * s, fy + 24 * s), (fx + dx * s + 4 * s + sway * s, fy + 22 * s)],
                  fill=BLACK, outline=LINE)
    d.polygon([(fx, fy + 2 * s), (fx - 11 * s, fy + 8 * s), (fx - 9 * s, fy - 2 * s)], fill=BLACK, outline=LINE)
    d.polygon([(fx, fy + 2 * s), (fx + 11 * s, fy + 9 * s), (fx + 11 * s, fy - 1 * s)], fill=BLACK, outline=LINE)
    flower(d, fx, fy, 10 * s, 12, HAIR, GOLD, rot=pose.get('spin', 0))
    d.line([(fx + 7 * s + sway * s, fy + 22 * s), (fx + 8 * s + sway * s, fy + 28 * s)], fill=GOLD, width=5)
    d.ellipse((fx + 5.5 * s + sway * s, fy + 27 * s, fx + 10 * s + sway * s, fy + 31 * s), fill=PAGE, outline=LINE, width=3)

    # ---- 抬起的手臂（挥手、举手）要画在头发前面，不然被侧发挡住 ----
    for side, ang in ((-1, al), (1, ar)):
        if ang > 1.2:
            sh = (cx + side * 13 * s, neck_y + 5 * s)
            hx, hy = sh[0] + side * math.sin(ang) * arm_len, sh[1] + math.cos(ang) * arm_len
            capsule(d, sh, (hx, hy), 5 * s, WHITE)
            d.ellipse((hx - 5 * s, hy - 3.5 * s, hx + 5 * s, hy + 3.5 * s), fill=WHITE, outline=LINE, width=4)
            px, py = hx + side * math.sin(ang) * 4 * s, hy + math.cos(ang) * 4 * s
            d.ellipse((px - 4.5 * s, py - 4.5 * s, px + 4.5 * s, py + 4.5 * s), fill=SKIN, outline=LINE, width=LW)

    # ---- 特效 ----
    for mark in pose.get('fx', ()):
        if mark == 'excl':
            x, y = cx + head_r + 6 * s, head_cy - head_r + 4 * s
            d.rounded_rectangle((x - 3 * s, y - 14 * s, x + 3 * s, y + 2 * s), 3 * s, fill=(240, 80, 60, 255))
            d.ellipse((x - 3 * s, y + 5 * s, x + 3 * s, y + 11 * s), fill=(240, 80, 60, 255))
        if mark == 'sparkle':
            for (x, y, r) in ((cx - head_r - 6 * s, head_cy - 18 * s, 5), (cx + head_r + 8 * s, head_cy + 8 * s, 4)):
                r *= s
                d.polygon([(x, y - r * 2), (x + r * 0.5, y - r * 0.5), (x + r * 2, y), (x + r * 0.5, y + r * 0.5),
                           (x, y + r * 2), (x - r * 0.5, y + r * 0.5), (x - r * 2, y), (x - r * 0.5, y - r * 0.5)],
                          fill=(255, 210, 90, 255))
    return img.resize((round(BW * OUT_SCALE), round(BH * OUT_SCALE)), Image.LANCZOS)


# ---------------- 动作帧 ----------------
def frames(scale=1.0):
    """返回 {动作名: [帧,...]}，帧都是正面的；往左走时由调用方镜像。"""
    global OUT_SCALE, SS, W, H
    OUT_SCALE = scale
    SS = max(4, round(4 * scale))          # 放大时超采样也跟着加，保持边缘平滑
    W, H = BW * SS, BH * SS
    out = {}
    walk = []
    for i in range(8):
        ph = 2 * math.pi * i / 8
        sw = math.sin(ph)
        walk.append(draw({'bob': -2.2 * abs(math.cos(ph)) + 1, 'legs': (0.42 * sw, -0.42 * sw, max(0, -sw) * 5, max(0, sw) * 5),
                          'arms': (0.25 - 0.35 * sw, 0.25 + 0.35 * sw), 'sway': -2 - 1.2 * math.cos(ph),
                          'book': 'none', 'ahoge': 2 * math.sin(ph * 2), 'eyes': 'open', 'mouth': 'smile'}))
    out['walk'] = walk
    idle = []
    for i in range(16):
        ph = 2 * math.pi * i / 16
        idle.append(draw({'bob': 0.8 * math.sin(ph), 'legs': (0.05, -0.05, 0, 0), 'arms': (0.1, 0.12),
                          'sway': 0.8 * math.sin(ph), 'book': 'hold', 'ahoge': 1.5 * math.sin(ph),
                          'eyes': 'closed' if i in (11, 12) else 'open', 'mouth': 'smile'}))
    out['idle'] = idle
    read = []
    for i in range(12):
        ph = 2 * math.pi * i / 12
        read.append(draw({'bob': 0.6 * math.sin(ph), 'legs': (0.05, -0.05, 0, 0), 'arms': (-0.6, -0.6),
                          'book': 'read', 'page': [0, 0, 0, 0, 0, 0, 0, 0, 1, 0.6, 0.2, 0][i], 'eyes': 'open',
                          'mouth': 'flat', 'sway': 0.5 * math.sin(ph), 'ahoge': math.sin(ph * 2)}))
    out['work'] = read
    think = []
    for i in range(8):
        ph = 2 * math.pi * i / 8
        think.append(draw({'bob': 0.6 * math.sin(ph), 'legs': (0.05, -0.05, 0, 0), 'arms': (0.1, 2.6 + 0.1 * math.sin(ph)),
                           'book': 'hold', 'eyes': 'open', 'mouth': 'o', 'sway': 0, 'ahoge': 3 * math.sin(ph)}))
    out['think'] = think
    wave = []
    for i in range(8):
        ph = 2 * math.pi * i / 8
        wave.append(draw({'bob': 0.8 * math.sin(ph * 2), 'legs': (0.05, -0.05, 0, 0),
                          'arms': (0.1, 2.5 + 0.45 * math.sin(ph)), 'book': 'hold', 'eyes': 'wide', 'mouth': 'open',
                          'fx': ('excl',), 'ahoge': 3 * math.sin(ph * 2)}))
    out['wait'] = wave
    jump = []
    for i in range(10):
        p = i / 9
        h = 16 * math.sin(math.pi * min(p * 1.25, 1))
        jump.append(draw({'jump': h, 'legs': (-0.25, 0.25, 4, 4) if h > 2 else (0.1, -0.1, 0, 0),
                          'arms': (2.4, 2.4) if h > 2 else (0.6, 0.6), 'book': 'none', 'eyes': 'happy',
                          'mouth': 'open', 'fx': ('sparkle',), 'sway': -h / 5, 'ahoge': -h / 4}))
    out['done'] = jump
    sleep = []
    for i in range(8):
        ph = 2 * math.pi * i / 8
        sleep.append(draw({'bob': 3 + 1.2 * math.sin(ph), 'legs': (0.1, -0.1, 0, 0), 'arms': (0.05, 0.05),
                           'book': 'hold', 'eyes': 'closed', 'mouth': 'flat', 'sway': 1, 'ahoge': -4}))
    out['sleep'] = sleep
    return out


if __name__ == '__main__':
    import sys
    fr = frames()
    rows = list(fr.items())
    cols = max(len(v) for _, v in rows)
    sheet = Image.new('RGBA', (cols * BW, len(rows) * BH), (70, 74, 84, 255))
    for r, (name, seq) in enumerate(rows):
        for c, f in enumerate(seq):
            sheet.alpha_composite(f, (c * BW, r * BH))
    sheet.save(sys.argv[1])
    big = Image.new('RGBA', (BW * 3, BH * 3), (70, 74, 84, 255))
    big.alpha_composite(fr['idle'][0].resize((BW * 3, BH * 3), Image.LANCZOS))
    big.save(sys.argv[2])

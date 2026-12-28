"""战场读数及手牌匹配。所有坐标使用 1280×720，本模块不发触控。"""

import functools
import re

import cv2
import numpy as np

import ark_firstclear as a


def norm(im):
    h, w = im.shape[:2]
    if w * 9 != h * 16:
        raise ValueError("只支持横屏 16:9")
    return cv2.resize(im, (1280, 720), interpolation=cv2.INTER_AREA) if w != 1280 else im


def save_img(path, im):
    cv2.imencode(".png", im)[1].tofile(path)


@functools.lru_cache(None)
def template(name):
    p = a.MAA_DIR / "resource/template/Battle" / (name + ".png")
    return cv2.imdecode(np.fromfile(p, np.uint8), 1)


def match(im, name):
    return cv2.minMaxLoc(cv2.matchTemplate(im, template(name), cv2.TM_CCOEFF_NORMED))[1]


def bars(im):
    roi = im[13:84, 1160:1250]
    segments = cv2.connectedComponentsWithStats((roi.min(axis=2) > 195).astype(np.uint8))[2][1:]
    return sum(1 for x, y, w, h, _ in segments if 4 <= w <= 24 and 17 <= h <= 43 and h > w * 1.4) >= 2


def ingame(im):
    return (
        match(im[:70, 380:960], "BattleFlag/BattleHpFlag") > 0.76
        and match(im[470:555, 1130:1230], "BattleFlag/BattleCostFlag") > 0.73
        and bars(im)
    )


def cooldown(im):
    # 卡牌下方的红色再部署计时底纹。只能说明冷却，主动撤退也会触发。
    strip = im[619:709, 100:]
    b, g, r = cv2.split(strip.astype(np.int16))
    mask = ((r > 65) & (r > g * 2) & (r > b * 1.6) & (g < 65) & (b < 85)).astype("uint8")
    return [
        int(x + w // 2 + 100)
        for x, y, w, h, num in cv2.connectedComponentsWithStats(mask)[2][1:]
        if num > 2600 and w >= 53 and h >= 52
    ]


def ready(im):
    scores = cv2.matchTemplate(im[76:535], template("BattleFlag/BattleSkillReady"), 5)
    y, x = np.where((scores > 0.76) & (scores == cv2.dilate(scores, np.ones((29, 29), "uint8"))))
    return [[int(u + 16), int(v + 92)] for v, u in zip(y, x)][:12]


def dp_box(im):
    """用费用数字的白色连通块定位宽度，避免费用图标产生多余的十位。"""
    mask = (im[493:536, 1202:1278].min(2) > 180).astype("uint8")
    rects = [
        (int(x), int(w))
        for x, y, w, h, num in cv2.connectedComponentsWithStats(mask)[2][1:]
        if 24 <= h <= 39 and 6 <= w <= 28 and 65 < num < 680
    ]
    if len(rects) == 1 and 29 <= rects[0][0] + rects[0][1] / 2 <= 38:
        return (495, 543, 1226, 1277), 1
    return (494, 546, 1201, 1275), 2 if len(rects) == 2 else 0


def kill_pair(text, score):
    k = re.fullmatch(r"([0-9]{1,3})/([0-9]{1,3})", text.strip())
    if not k or score < 0.45:
        return None
    a, b = int(k[1]), int(k[2])
    return [a, b] if b > 0 and a <= b else None


class Eyes:
    def __init__(self, ocr):
        self.ocr = ocr

    def words(self, im):
        return [
            str(r[1]).strip().upper().replace(" ", "").replace("－", "-") for r in self.ocr(im)[0] or []
        ]

    def stats(self, im):
        if not ingame(im):
            return None
        dp_roi, dp_len = dp_box(im)
        boxes = [(12, 49, 739, 778), dp_roi, (9, 55, 539, 637)]
        # 限时关卡中央有倒计时，耐久右移、击杀左移。双图标同时命中才使用该布局。
        if (
            match(im[:70, 751:830], "BattleFlag/BattleHpFlag") > 0.80
            and match(im[:70, 376:466], "BattleFlag/BattleKillsFlag") > 0.72
        ):
            boxes[0] = (12, 49, 830, 869)
            boxes[2] = (9, 55, 443, 536)
        rec = self.ocr.text_recognizer(
            [cv2.resize(im[y:z, x:w], None, fx=2, fy=2) for y, z, x, w in boxes]
        )[0]
        (hp, hc), (dp, dc), (ks, kc) = rec
        dp = dp.strip()
        k = kill_pair(ks, kc)
        if k is None and boxes[2][2] == 539:
            k = kill_pair(
                *self.ocr.text_recognizer([cv2.resize(im[9:55, 526:630], None, fx=2, fy=2)])[0][0]
            )
        return {
            "hp": int(hp) if hc > 0.22 and re.fullmatch("[1-9]", hp) else None,
            "dp": int(dp)
            if dc > 0.39 and re.fullmatch(r"[0-9]{1,2}", dp) and (not dp_len or len(dp) == dp_len)
            else None,
            "kills": k,
            "cooldown": cooldown(im),
            "ready": ready(im),
        }


def slots(eyes, im):
    crop = cv2.resize(im[544:580, 1070:1271], None, fx=3, fy=3)
    text, score = eyes.ocr.text_recognizer([crop])[0][0]
    match = re.fullmatch(r"剩余可放置角色[：:](\d)", text.strip())
    return int(match[1]) if match and score > 0.72 else None


class Hand:
    def __init__(self, folder, box, names):
        self.path = folder / "live_core/cache/avatars"
        self.files = {n: self.path / (box[n]["id"] + ".png") for n in names if n in box}
        self.images = {}

    def read(self, im):
        # 只用本局缓存，换皮或换号时不沿用其他队伍头像。
        for name, f in self.files.items():
            if name not in self.images and f.is_file():
                tpl = cv2.imdecode(np.fromfile(f, np.uint8), 1)
                if tpl is not None and tpl.shape == (60, 60, 3):
                    self.images[name] = tpl
        strip = im[625:696]
        hits = {}
        for name, t in self.images.items():
            _, s, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(strip, t, cv2.TM_CCOEFF_NORMED))
            if s > 0.90 and 1 <= y <= 9:
                hits[name] = x + 30
        return {n: x for n, x in hits.items() if all(abs(x - y) > 55 for k, y in hits.items() if k != n)}

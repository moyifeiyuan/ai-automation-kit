"""仅在已开战的主线险地结算阶段处理国服战后剧情。画面按 1280×720 判读。"""
import re
import time
from functools import lru_cache

import cv2
import numpy as np

import ark_firstclear as ark
from ark_stage import normalize


def completed(events):
    """必须按顺序看到本次编队开战、执行动作、作业链正常结束。"""
    started = acted = False
    for msg, data in events:
        if data.get("taskchain") != "Copilot":
            continue
        if msg == 20002 and ark.node(data) == "BattleStartNormal":
            started, acted = True, False
        elif started and msg == 20003 and data.get("what") == "CopilotAction":
            acted = True
        elif msg == 10002:
            return acted
    return False


@lru_cache(maxsize=4)
def template(path):
    try:
        return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    except (OSError, cv2.error):
        return None


def button(im, confirm):
    """仅匹配本机 MAA 剧情按钮，拒绝缺失、重复和位置不符的目标。"""
    name = "SkipThePreBattlePlot" + ("Confirm" if confirm else "") + ".png"
    mark = template(ark.MAA_DIR / "resource/template/Battle/Plot" / name)
    x, y, right, bottom = (726, 411, 872, 518) if confirm else (1114, 12, 1265, 100)
    if mark is None or not 10 <= mark.shape[0] <= bottom-y or not 10 <= mark.shape[1] <= right-x:
        return None
    roi = cv2.cvtColor(im[y:bottom, x:right], cv2.COLOR_BGR2GRAY)
    scores = cv2.matchTemplate(roi, mark, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    if not score >= .82:
        return None
    h, w = mark.shape
    scores[max(0, v-h//2):v+h//2+1, max(0, u-w//2):u+w//2+1] = 0
    if scores.max() >= .78:
        return None
    return x+u+w//2, y+v+h//2


def read(im, words):
    return "".join(normalize(s) for s in words(im))


def opening(im, words):
    point = button(im, False)
    if point is None:
        return None
    bar = read(im[15:93, 985:1255], words)
    if "自动" in bar and "跳过" in bar:
        return point
    return None


def confirmation(im, words, code):
    point = button(im, True)
    if point is None:
        return None
    question = read(im[427:497, 535:751], words).rstrip("?？")
    if question != "是否跳过剧情":
        return None
    title = read(im[218:294, 170:1110], words)
    if (re.findall(r"\d+-\d+", title) != [code] or not title.endswith("行动后")
            or not re.search(r"(?<![A-Z0-9-])" + re.escape(code) + r"(?![A-Z0-9-])", title)
            or "行动前" in title):
        return None
    return point


class Story:
    def __init__(self, code, enabled, progress):
        self.code = code
        self.enabled = enabled
        self.progress = progress
        self.deadline = None
        self.opened = False
        self.confirmed = False
        self.manual = False

    def wait_for_user(self):
        self.manual = True
        self.progress("剧情待处理，请核对后手动操作并停在结算页，最多等 3 分钟。")

    def step(self, im, words, device, stopped):
        if self.manual or self.confirmed:
            return
        if self.opened and time.monotonic() >= self.confirm_by:
            self.wait_for_user()
            return

        def locate(frame):
            return confirmation(frame, words, self.code) if self.opened else opening(frame, words)

        point = locate(im)
        if point is None:
            if self.opened and button(im, True) is not None:
                self.wait_for_user()
            return
        if self.deadline is None:
            self.deadline = time.monotonic() + 180
        if not self.enabled:
            self.wait_for_user()
            return
        time.sleep(.35)
        if stopped():
            return
        again = locate(device.frame())
        if not again or max(abs(a-b) for a, b in zip(point, again)) > 3:
            self.wait_for_user()
            return
        if stopped() or time.monotonic() >= self.deadline:
            return
        if self.opened and time.monotonic() >= self.confirm_by:
            self.wait_for_user()
            return
        device.tap(*again)
        if self.opened:
            self.confirmed = True
            self.progress(f"已点击 {self.code} 行动后剧情确认，等待核实结算。")
        else:
            self.opened = True
            self.confirm_by = time.monotonic() + 8
            self.progress("正在核对关卡号与「行动后」，请勿操作模拟器。")

    def note(self):
        if self.confirmed:
            return "已核对本关行动后剧情并点击确认"
        if self.manual:
            return "剧情需手动处理，未自动确认跳过"
        return ""

"""国服 16:9 主线界面判读。只读像素，不点击。坐标基于 1280×720。"""
import re
from dataclasses import dataclass

import cv2
import numpy as np


def normalize(word):
    return str(word).upper().replace(" ", "").replace("－", "-").strip(".。")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def node(im, ocr, code):
    """整图识别唯一关卡号。临界分数要通过局部放大复读，重复候选则放弃。"""
    matches = []
    for box, word, confidence in ocr(im)[0] or []:
        if normalize(word) != code:
            continue
        x, y = map(round, np.mean(box, axis=0))
        if 62 < x < 1230 and 90 < y < 600:
            matches.append((x, y, float(confidence)))
    if len(matches) != 1:
        return None
    x, y, score = matches[0]
    if not 0.55 <= score <= 1:
        return None
    if score < 0.82:
        roi = im[y-17:y+17, x-41:x+41]
        enlarged = cv2.resize(roi, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        lines = ocr.text_recognizer([enlarged])[0]
        if not lines or normalize(lines[0][0]) != code or not 0.65 <= float(lines[0][1]) <= 1:
            return None
    return x, y


def adverse(im, words, code):
    check(im.shape == (720, 1280, 3), "需要 1280×720 横屏")
    title = [normalize(x) for x in words(im[62:165, 795:1110])]
    bottom = words(im[613:715, 1008:1260])
    switch = words(im[609:707, 600:843])
    check(code in title and "开始作战" in bottom, "关卡号或开始作战按钮未核实")
    b, _, r = im[645:683, 1060:1090].mean((0, 1))
    if r > 90 and r > b + 50 and "常规作战" in switch:
        return True
    if b > 85 and b > r + 50 and "险地作战" in switch:
        return False
    raise ValueError("无法确认当前模式")


def uncleared(im, words):
    # 险地首枚白标已代表通过。后两枚沙盘标记不参与判断。
    badge = im[96:140, 1072:1122].min(2)
    return (np.count_nonzero(badge > 195) < 30 and
            "三星获得" in "".join(words(im[476:593, 930:1150])))


@dataclass(frozen=True)
class Entry:
    code: str
    have: int
    cost: int


def inspect(im, words, code):
    check(adverse(im, words, code), "请先切到险地作战")
    check(uncleared(im, words), "已有白标或未确认首通奖励，停止")
    amounts = re.findall(r"(?<!\d)(\d{1,4})/(\d{1,3})(?!\d)", "".join(words(im[:77, 1030:])))
    costs = re.findall(r"[-−](\d{1,2})(?!\d)", "".join(words(im[613:715, 1008:1260])))
    check(len(amounts) == len(costs) == 1, "理智或消耗未读清")
    have, cap = map(int, amounts[0])
    cost = int(costs[0])
    check(cap > 0 and 0 < cost <= 60 and have >= cost, "请核对理智余量和消耗")
    return Entry(code, have, cost)


def verified_pair(first, second, words, code):
    a = inspect(first, words, code)
    check(a == inspect(second, words, code), "两帧关卡信息不同")
    return a

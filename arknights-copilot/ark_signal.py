"""17-8 的路障与干员共用红色冷却底纹。保留原始证据，只分开告警。"""
import re

import cv2


def stack(im, recognizer):
    if im.shape != (720, 1280, 3):
        return None
    crops = [cv2.resize(im[y:, x:], None, fx=4, fy=4)
             for x, y in ((1246, 696), (1243, 697))]
    rows = recognizer(crops)[0]
    if len(rows) != 2:
        return None
    counts = []
    for word, confidence in rows:
        match = re.fullmatch(r"[xX×]([1-9])", word.strip())
        if not match or not .55 <= float(confidence) <= 1:
            return None
        counts.append(int(match[1]))
    return counts[0] if counts[0] == counts[1] else None


def split(centers, before, after, age):
    """只在路障部署后的短窗口内排除最右边且刚消耗一件的道具。"""
    right = [x for x in centers if 1209 <= x <= 1233]
    if (not 0 <= age <= 7 or len(right) != 1 or before is None or after is None
            or before != after + 1):
        return list(centers), []
    return [x for x in centers if x != right[0]], right


class Barricade:
    def __init__(self):
        self.saved = None
        self.observed = self.deployed = self.last_read = -100.
        self.before = None

    def action(self, kind, target, now):
        if kind == "Deploy" and target == "障碍物":
            self.before = self.saved if 0 <= now - self.observed < 4 else None
            self.deployed = now

    def classify(self, im, row, recognizer, now):
        centers = row["cooldown"]
        if not any(1209 <= x <= 1233 for x in centers):
            if now - self.last_read >= 1.2:
                self.last_read = now
                count = stack(im, recognizer)
                if count is not None:
                    self.saved, self.observed = count, now
            return row
        if self.before is None or not 0 <= now - self.deployed <= 7:
            return row
        count = stack(im, recognizer)
        people, items = split(centers, self.before, count, now - self.deployed)
        if not items:
            return row
        return dict(row, cooldown=people, device_cooldown=items, remaining=count)


def replay(before_path, after_path, seconds):
    """人工指定同一次放路障前后的两帧。只输出复核建议，不自动部署。"""
    import numpy as np
    from rapidocr_onnxruntime import RapidOCR

    recognizer = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1).text_recognizer

    def read(path):
        im = cv2.imdecode(np.fromfile(path, dtype=np.uint8), 1)
        if im is None or im.shape[1] * 9 != im.shape[0] * 16:
            raise ValueError("需要两张 16:9 游戏截图")
        return cv2.resize(im, (1280, 720), interpolation=cv2.INTER_AREA)

    first, second = read(before_path), read(after_path)
    b, g, r = cv2.split(second[619:709, 1160:].astype("int16"))
    mask = ((r > 65) & (r > g * 2) & (r > b * 1.6) & (g < 65) & (b < 85))
    centers = [int(x + w // 2 + 1160)
               for x, _, w, h, area in cv2.connectedComponentsWithStats(mask.astype("uint8"))[2][1:]
               if area > 2600 and w >= 53 and h >= 52]
    a, b = stack(first, recognizer), stack(second, recognizer)
    _, devices = split(centers, a, b, seconds)
    print("右下数量", a, "→", b, "路障冷却" if devices else "证据不足，保留告警")
    return bool(devices)


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description="17-8 路障冷却离线复核。输入放置前、后截图及间隔秒数。")
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("seconds", type=float)
    args = cli.parse_args()
    replay(args.before, args.after, args.seconds)

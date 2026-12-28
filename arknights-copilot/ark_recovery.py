"""Experimental recovery for calibrated exercise replays. No game controls here."""
from dataclasses import dataclass

import cv2
import numpy as np

import ark_response as response


def direction_mark(panel, target):
    """Bottom tiles have a taller direction diamond than the middle rows."""
    normal = response.cancel_mark(panel, target)
    x, y = target
    if normal or y < 495:
        return normal
    return response.cancel_mark(panel, (x-9, y-24))


def panel_matches(panel, verified_panel):
    """Compare complete name AND skill against an explicitly verified local reference.

    Used after current-run portrait matching, never as an independent selector.
    Padding covers only small in-game text offsets, not alternate name prefixes.
    """
    if panel.shape != (720, 1280, 3) or verified_panel.shape != panel.shape:
        return False
    for x, y, w, h in ((13, 182, 160, 29), (88, 410, 112, 28)):
        tpl = verified_panel[y:y+h, x:x+w].min(axis=2)
        area = panel[y-2:y+h+2, x-2:x+w+2].min(axis=2)
        if tpl.std() < 10:
            return False
        if cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))[1] < .92:
            return False
    return True


@dataclass(frozen=True)
class View:
    offset: float
    anchors: tuple   # (left, top, BGR crop) for two separated fixed landmarks


class Camera:
    """Classify known camera poses. Unknown poses must not inherit the last offset."""
    def __init__(self, board, views):
        self.board = board
        self.views = tuple(views)

    def locate(self, im):
        candidates = []
        for view in self.views:
            scores = []
            for x, y, patch in view.anchors:
                h, w = patch.shape[:2]
                roi = im[y-4:y+h+4, x-4:x+w+4]
                if roi.shape[:2] != (h+8, w+8) or patch.std() < 8:
                    break
                scores.append(cv2.minMaxLoc(cv2.matchTemplate(roi, patch, cv2.TM_CCOEFF_NORMED))[1])
            if len(scores) >= 2 and min(scores) >= .72:
                candidates.append(view.offset)
        return candidates[0] if len(candidates) == 1 else None

    def project(self, offset, tile, side=False):
        if offset is None or offset not in {v.offset for v in self.views}:
            raise ValueError("没有校准这个视角")
        view = [[x + offset, y, z] for x, y, z in self.board["view"]]
        return response.point(dict(self.board, view=view), tile, side)


def blue_bar(im, xy):
    """Positive evidence only. Effects and compression may hide the bar."""
    x, y = xy
    if not (52 < x < 1228 and 70 < y < 555):
        return False
    b, g, r = cv2.split(im[y+27:y+42, x-50:x+48].astype(np.int16))
    keep = (b > 174) & (b-r > 55) & (g-r > 27) & (g-r < 104) & (b-g > 11) & (b-g < 71)
    return any(3 <= i <= 14 and 1 <= j <= 9 and 2 <= h <= 8 and 10 <= w <= 90 and a >= w*h*.52
               for i, j, w, h, a in cv2.connectedComponentsWithStats(keep.astype("uint8"))[2][1:])


@dataclass(frozen=True)
class Reading:
    time: float
    offset: float | None
    slots: int | None
    cooling: int
    occupied: frozenset
    kills: tuple | None


class Monitor:
    """Only feed battle frames after the last scripted deployment."""
    def __init__(self, max_gap=6):
        self.previous = None
        self.baseline = None
        self.last_view = None
        self.row = None
        self.max_gap = max_gap
        self.loss = 0

    def reset(self):
        self.previous = self.baseline = self.last_view = None
        self.row = None
        self.loss = 0

    def push(self, now):
        old = self.previous
        if old and old.kills and now.kills and (
                now.kills[1] != old.kills[1] or now.kills[0] < old.kills[0]):
            self.reset()
            old = None
        self.previous = now
        if (not old or now.offset is None or now.offset != old.offset
                or not 0 < now.time-old.time <= self.max_gap
                or now.slots is None or now.slots != old.slots):
            return ()
        events = []
        if self.last_view is not None and now.offset != self.last_view:
            events.append("镜头切换")
            self.row = None
        self.last_view = now.offset
        # An avalanche can displace the front and kill the back row in
        # the same instant. Confirm each signal independently.
        if now.occupied == old.occupied:
            if self.row and len(now.occupied) == len(self.row) >= 2:
                for dx in (-1, 1):
                    if {(x+dx, y) for x, y in self.row} == now.occupied:
                        events.append("疑似整排位移")
            self.row = now.occupied
        if self.baseline is None:
            if now.cooling == old.cooling == 0:
                self.baseline = now.slots
            return tuple(events)
        # Compare free slots with the established baseline. One cooldown alone
        # cannot distinguish a withdrawal, a summon or a new defeat.
        if now.slots > self.baseline + self.loss and min(old.cooling, now.cooling) >= now.slots-self.baseline:
            self.loss = now.slots-self.baseline
            events.append("确认退场")
        return tuple(events)


def can_recover(before, now, name, cost, total, max_gap=5):
    """Check two exercise observations immediately before a single drag."""
    if not before or not now or not 0 < now["t"] - before["t"] <= max_gap:
        return False
    for row in (before, now):
        if (not row.get("exercise") or not row.get("exclusive") or not row.get("confirmed_loss")
                or row.get("view") is None or name not in row["cards"]
                or not row.get("slots") or (row.get("dp") or 0) < cost
                or not row.get("kills") or row["kills"][1] != total
                or not 0 <= row["kills"][0] < total):
            return False
    return (now["view"] == before["view"] and now["slots"] == before["slots"]
            and now["kills"][0] >= before["kills"][0]
            and abs(now["cards"][name]-before["cards"][name]) <= 5)


def landed(before, after, name, cost):
    if not after or not before or not before.get("kills") or not after.get("kills"):
        return False
    return bool(before.get("exercise") and after.get("exercise")
                and before["view"] is not None and before["view"] == after["view"]
                and before["kills"][1] == after["kills"][1] and before["kills"][0] <= after["kills"][0]
                and before.get("slots") and after["slots"] == before["slots"]-1
                and name in before["cards"] and name not in after["cards"]
                and before["dp"] is not None and after["dp"] is not None
                and max(2, cost-10) <= before["dp"] - after["dp"] <= cost+1
                and after.get("bar"))

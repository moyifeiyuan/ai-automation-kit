"""Local, exercise-only pre-emption and staggered reserve selection.

No network, device access or model prompts. A replay-calibrated profile and
two recent observations from the same exercise are required.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Window:
    total: int
    previous: float
    current: float
    low: int
    high: int
    baseline: int

    def contains(self, row):
        pair = row.get("kills")
        return bool(pair and pair[1] == self.total and self.low <= pair[0] <= self.high
                    and row.get("view") == self.current and row.get("slots") == self.baseline
                    and not row.get("cooldown") and row.get("exercise"))


class Warning:
    """Arm on a known prior view and fire once upon two matching observations."""
    def __init__(self, window):
        self.window = window
        self.armed = self.fired = False
        self.last = None

    def push(self, row):
        old, self.last = self.last, row
        if self.fired:
            return False
        w = self.window
        if not row or not row.get("exercise") or not row.get("kills") or row["kills"][1] != w.total:
            return False
        if row.get("view") == w.previous and row["kills"][0] <= w.high:
            self.armed = True
        if (self.armed and old and w.contains(old) and w.contains(row)
                and 0 < row["t"] - old["t"] <= 5 and row["kills"][0] >= old["kills"][0]):
            self.fired = True
            return True
        return False


@dataclass(frozen=True)
class Move:
    name: str
    cost: int
    tile: tuple
    direction: str


def available(old, row, move, window):
    """Only act on stable cards while the exercise controller owns input."""
    if not old or not row or not 0 < row["t"] - old["t"] <= 4:
        return False
    for s in (old, row):
        if (not s.get("exercise") or not s.get("exclusive") or s.get("view") != window.current
                or not s.get("kills") or s["kills"][1] != window.total
                or not window.low <= s["kills"][0] < window.total
                or not s.get("slots") or (s.get("dp") or 0) < move.cost
                or move.name not in s["cards"] or move.tile in s.get("occupied", ())):
            return False
    return (old["slots"] == row["slots"] and old["kills"][0] <= row["kills"][0]
            and abs(old["cards"][move.name] - row["cards"][move.name]) <= 5)


class Defences:
    """Spend devices before impact, release the two reserves for different threats."""
    def __init__(self, window, shields, first, second, later=()):
        self.window = window
        self.shields = tuple(shields)
        self.first, self.second = first, second
        self.later = tuple(later)
        self.used = set()
        self.closed = False
        self.last_action = None
        self.vacancies = window.baseline
        self.device_cards = set()

    def operator_cooldowns(self, row):
        return sum(not any(abs(x-anchor) < 20 for anchor in self.device_cards)
                   for x in row["cooldown"])

    def choose(self, old, row):
        if not old or not row:
            return
        if self.last_action is not None and old["t"] <= self.last_action:
            return
        w = self.window
        # A device can show a red timer just like a retreating operator.
        # Require both a non-device cooldown and a newly free squad slot.
        loss = min(min(self.operator_cooldowns(s), max(0, (s.get("slots") or 0)-self.vacancies))
                   for s in (old, row))
        if loss or (row.get("kills") and row["kills"][0] > w.high):
            self.closed = True
        if not self.closed and w.contains(old) and w.contains(row):
            for move in self.shields:
                if move not in self.used and available(old, row, move, w):
                    return move
        # A fast ground operator is held until multiple cooldown cards appear
        # or the protected front is empty in two observations.
        if not loss or not row.get("slots"):
            return
        candidates = []
        if loss >= 2 or (old.get("front_empty") and row.get("front_empty")):
            candidates.append(self.second)
        candidates.append(self.first)
        candidates.extend(self.later)
        for move in candidates:
            if move not in self.used and available(old, row, move, w):
                return move

    def attempted(self, move, timestamp, result=None, before=None):
        # Never blindly repeat a drag when verification is inconclusive.
        self.used.add(move)
        self.last_action = timestamp
        if move in self.shields and result == "spent" and before:
            self.device_cards.add(before["cards"][move.name])
        elif move not in self.shields and result == "landed":
            self.vacancies = max(0, self.vacancies-1)


def shield_spent(before, after, move):
    """A stack may remain in hand. Do not assume devices consume a squad slot."""
    return bool(before and after and before.get("exercise") and after.get("exercise")
                and before.get("view") is not None and before["view"] == after.get("view")
                and before.get("kills") and after.get("kills")
                and before["kills"][1] == after["kills"][1] and before["kills"][0] <= after["kills"][0]
                and move.name in before["cards"] and before.get("dp") is not None
                and after.get("dp") is not None
                and max(2, move.cost-6) <= before["dp"]-after["dp"] <= move.cost+1)


def instant_device(before, after, move):
    """Some gadgets are deployed without a direction prompt."""
    if not shield_spent(before, after, move) or not before.get("slots"):
        return False
    anchor = before["cards"][move.name]
    return (after.get("slots") == before["slots"]
            and not any(abs(x-anchor) < 20 for x in before["cooldown"])
            and any(abs(x-anchor) < 20 for x in after["cooldown"]))

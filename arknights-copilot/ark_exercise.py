"""Optional OS-10 exercise. Fixed local plan, one run, no model/network or formation changes."""
import time
import cv2
import numpy as np

import ark_adverse as adverse
import ark_assist as assist
import ark_firstclear as ark
import ark_hud as hud
import ark_prepared as prep
import ark_prevention as pv
import ark_recovery as recovery
import ark_response as response
import ark_scout as scout

SID = "act46side_10"
DEVICE = "落雪防护装置"
FAST = "缄默德克萨斯"
OPENING = (("德克萨斯", 1, 9, 7, "Left"), ("圣聆初雪", 2, 9, 5, "Right"),
           ("夜莺", 2, 11, 6, "Left"), ("逻各斯", 1, 10, 5, "Up"), ("塔露拉", 3, 11, 7, "Left"))
TEAM = {n: skill for n, skill, *_ in OPENING} | {"Mon3tr": 1, FAST: 3}
# Torch pairs and the blue goal move together on the three known camera stops.
POSES = ((0, 519, 1001, 764), (4, 198, 681, 423), (2, 360, 841, 596))


def opening():
    actions = [dict(type="Deploy", name=n, location=[x, y], direction=d, timeout=53000)
               for n, _, x, y, d in OPENING]
    actions.insert(1, dict(type="SpeedUp"))
    actions.append(dict(type="SkillDaemon"))
    return dict(stage_name=SID, minimum_required="v4.0", actions=actions,
                opers=[dict(name=n, skill=s, skill_usage=1) for n, s in TEAM.items() if n != FAST])


def policy():
    return pv.Defences(pv.Window(93, 4, 2, 22, 40, 3),
                       [pv.Move(DEVICE, 10, (8, 7), "Left")],
                       pv.Move("Mon3tr", 18, (9, 5), "Right"),
                       pv.Move(FAST, 9, (10, 7), "Left"),
                       [pv.Move("夜莺", 36, (11, 6), "Left"), pv.Move("逻各斯", 40, (9, 5), "Up"),
                        pv.Move("圣聆初雪", 48, (10, 5), "Up"), pv.Move("塔露拉", 44, (11, 7), "Left")])


def locate(im):
    def flame(x):
        b, g, r = cv2.split(im[265:315, x-17:x+17].astype(np.int16))
        return np.count_nonzero((r > 180) & (r > g+25) & (g > b+25)) >= 130

    hits = []
    for offset, left, right, gate in POSES:
        if flame(left) and flame(right):
            b, _, r = cv2.split(im[390:490, gate-48:gate+48].astype(np.int16))
            if np.count_nonzero((b > 195) & (b-r > 70)) > 500:
                hits.append(offset)
    return hits[0] if len(hits) == 1 else None


def roster_ok(words):
    labels = set(words)
    return (all(n.upper() in labels for n in TEAM if n != FAST)
            and bool({FAST, FAST[1:]} & labels))


def identity(eyes, panel, name):
    # OCR sometimes drops the first character. Require the unique S3 text too.
    titles = eyes.words(panel[114:248, :352])
    if name == FAST:
        return (bool(set(titles) & {FAST, FAST[1:], "绒默德克萨斯"})
                and bool(set(eyes.words(panel[393:474, :314])) & {"剑雨滂沱", "剑雨涝沱"}))
    return name.upper() in titles


def confirmed_result(im, eyes):
    stars = [prep.score(im, f"Battle/StageDrops/StageDrops-Stars-{i}.png", (20, 160, 550, 280))
             for i in (2, 3)]
    return stars[1] >= .88 and stars[1] > stars[0]+.012 and "OS-10" in eyes.words(im[12:165, 20:405])


class Session:
    def __init__(self, folder, board, box, eyes, progress):
        self.folder, self.eyes, self.progress = folder, eyes, progress
        self.camera = recovery.Camera(board, [recovery.View(o, ()) for o, *_ in POSES])
        self.dev = assist.Device(adverse.front)
        self.hand = hud.Hand(folder, box, [*TEAM, DEVICE])
        self.defence = policy()
        self.alert = pv.Warning(self.defence.window)
        self.banner = None
        self.events = []

    def note(self, message):
        self.events.append(message)
        ark.save(self.folder / "events.json", self.events)
        self.progress(message)

    def exercise(self, im):
        if self.banner is None:
            if not any("演习中" in word for word in self.eyes.words(im[44:82, 550:720])):
                return False
            self.banner = im[50:72, 596:668].copy()
        return cv2.minMaxLoc(cv2.matchTemplate(im[45:78, 588:678], self.banner, 5))[1] > .74

    def observe(self, im, exclusive=False):
        v = locate(im)
        if v is None or not hud.ingame(im) or not self.exercise(im):
            return None
        s = self.eyes.stats(im)
        if not s["kills"] or s["kills"][1] != 93:
            return None
        s.update(t=time.monotonic(), view=v, exercise=True, exclusive=exclusive,
                 slots=hud.slots(self.eyes, im))
        if exclusive:
            d = self.defence
            def occupied(tile):
                return recovery.blue_bar(im, self.camera.project(v, tile))
            s["cards"] = self.hand.read(im)
            s["occupied"] = {m.tile for m in (*d.shields, d.first, d.second, *d.later) if occupied(m.tile)}
            s["front_empty"] = not any(occupied((x, 7)) for x in range(8, 13))
        return s

    def send(self, move, before):
        n = move.name
        xy = self.camera.project(before["view"], move.tile, True)
        self.note(f"演习 · {before['kills'][0]}/93 · 尝试 {n} {move.tile}")
        x = before["cards"][n]
        if n == DEVICE:
            # This gadget deploys instantly without a direction panel.
            self.dev.input("swipe", [(x-12, 647), xy], ["780"])
        else:
            self.dev.swipe((x, 658), xy, 470)
        time.sleep(.17)
        for _ in range(2):
            panel = self.dev.frame()
            if n == DEVICE:
                if pv.instant_device(before, self.observe(panel, True), move):
                    return "spent"
            mark = recovery.direction_mark(panel, xy)
            if mark:
                break
            time.sleep(.18)
        if not mark:
            return "skip" if hud.ingame(panel) and self.exercise(panel) else "halt"
        correct = n != DEVICE and identity(self.eyes, panel, n)
        again = self.dev.frame()
        if not response.same_mark(mark, recovery.direction_mark(again, xy)):
            return "halt"
        if not correct or not self.exercise(again):
            self.dev.tap(*mark)
            return "halt"
        dx, dy = response.VECTORS[move.direction]
        self.dev.swipe(xy, (xy[0]+dx*165, xy[1]+dy*165), 175)
        for _ in range(3):
            time.sleep(.25)
            im = self.dev.frame()
            after = self.observe(im, True)
            if after:
                after["bar"] = recovery.blue_bar(im, self.camera.project(before["view"], move.tile))
                if recovery.landed(before, after, n, move.cost):
                    return "landed"
        return "skip"

    def opening_phase(self, core, path):
        if prep.mode(self.dev.frame()) != "Exercise":
            raise ValueError("请在 OS-10 普通演习的蓝色 PLAN 编队页启动。")
        params = dict(is_raid=False, filename=str(path), formation=False, use_sanity_potion=False,
                      loop_times=1, support_unit_usage=0)
        if not core.a.append_task("Copilot", params):
            raise ValueError("MAA 拒绝演习作业。")
        if prep.mode(self.dev.frame()) != "Exercise" or not core.a.start():
            raise ValueError("演习状态已变化或 MAA 无法启动。")
        try:
            self.note("OS-10 普通演习 · 五人开局，保留两名后备")
            until = time.monotonic() + 480
            while time.monotonic() < until:
                time.sleep(.8)
                if not core.a.running():
                    return False
                if not any(r.get("what") == "CopilotAction" and
                           r.get("details", {}).get("action") == "SkillDaemon"
                           for _, r in list(core.events)):
                    continue
                if self.alert.push(self.observe(self.dev.frame())):
                    return True
            raise ValueError("MAA 演习超时，请核对游戏。")
        finally:
            core.a.stop()

    def finish(self, takeover):
        if takeover:
            self.note("OS-10 · 确认转场，MAA 已停止，进入本地防护与补位")
        old = None
        missed = stars = 0
        until = time.monotonic() + (260 if takeover else 24)
        while time.monotonic() < until:
            time.sleep(.22)
            im = self.dev.frame()
            row = self.observe(im, True) if takeover else None
            if row is None:
                old = None
                missed += 1
                stars = stars+1 if confirmed_result(im, self.eyes) else 0
                if stars == 2:
                    ark.save(self.folder / "verified.json", dict(code="OS-10", mode="Exercise"))
                    return "已核实 OS-10 演习三星结算。"
                if missed >= 15 or (missed >= 2 and adverse.failure(im, self.eyes.words)):
                    return "未确认三星结算，已停止。请检查模拟器。"
                continue
            missed = stars = 0
            move = self.defence.choose(old, row)
            old = row
            if move:
                result = self.send(move, row)
                self.defence.attempted(move, time.monotonic(), result, row)
                old = None
                if result == "halt":
                    return f"{move.name} 的方向或身份未确认，已停手，请接管模拟器。"
                label = {"spent":"装置已消耗", "landed":"已确认落地", "skip":"未能完全确认，不重发"}
                self.note(move.name + " · " + label[result])
        return "演习观察超时，请接管模拟器。"


def run(job, progress):
    import ark_daily
    from rapidocr_onnxruntime import RapidOCR
    if (job.get("code"), job.get("mode")) != ("OS-10", "Exercise") or ark_daily.maa_running():
        raise ValueError("只支持 OS-10 普通演习。请先退出其他 MAA。")
    board = scout.load(ark.MAA_DIR, ark.WORK.parent / "scout", "OS-10")["map"]
    if board["stageId"] != SID or (board["width"], board["height"]) != (21, 9):
        raise ValueError("OS-10 地图版本不符。")
    chars = scout.read(ark.MAA_DIR / "resource/battle_data.json")["chars"]
    box = {v["name"]: {"id": k} for k, v in chars.items()
           if k.startswith("char_") and v.get("name") in TEAM}
    if set(box) != set(TEAM) or chars.get("trap_269_xdmac3", {}).get("name") != DEVICE:
        raise ValueError("MAA 缺少本次演习所需的干员或装置资料。")
    box[DEVICE] = {"id": "trap_269_xdmac3"}
    folder = ark.WORK / f"OS-10_{time.time_ns()}_exercise_lab"
    folder.mkdir()
    path = folder / "plan.json"
    plan = opening()
    ark.validate(plan, SID)
    ark.save(path, plan)
    eyes = hud.Eyes(RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1))
    session = Session(folder, board, box, eyes, progress)
    preview = session.dev.frame()
    if prep.mode(preview) != "Exercise" or not roster_ok(eyes.words(preview[60:655, :960])):
        raise ValueError("请把指定七人排到队伍前七位，并停在 OS-10 蓝色 PLAN 编队页。")
    core = ark.Maa(work=folder)
    if cv2.absdiff(preview[70:625, :982], session.dev.frame()[70:625, :982]).mean() >= 6:
        raise ValueError("编队画面发生变化，请重新核对。")
    takeover = session.opening_phase(core, path)
    time.sleep(.45)
    if core.a.running():
        raise ValueError("MAA 尚未停止，不接管。")
    result = session.finish(takeover)
    session.note(result)
    return {"info": result + f"\n仅运行一局。记录保存在 {folder}"}

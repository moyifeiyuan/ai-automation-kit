"""主线险地单关助手。默认离线预览，--start 从已展开的红色险地详情页开始。"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ark_firstclear as ark
import ark_prepared as prep
import ark_stage
from ark_patch import reinforce


def prepare(args):
    if not re.fullmatch(r"\d{1,2}-\d{1,2}", args.code):
        raise ValueError("需要数字主线关卡号")
    sid, _ = ark.stage_id(args.code)
    if not re.fullmatch(r"main_\d+[-_]\d+", sid):
        raise ValueError("仅适用于标准主线地图")
    data = json.loads(args.plan.read_text("utf-8-sig"))
    ark.validate(data, sid)
    if any(a.get("type", "Deploy").lower() in {"checkifstartover", "检查重开"}
           for a in data["actions"]):
        raise ValueError("单局流程不接受自动重开")
    if args.add:
        name, skill, x, y, direction = args.add
        tilefile = ark.MAA_DIR / "resource/Arknights-Tile-Pos" / f"{sid}-obt-main-level_{sid}.json"
        grid = json.loads(tilefile.read_text("utf-8-sig"))["tiles"]
        data = reinforce(data, name, int(skill), int(x), int(y), direction, grid,
                         ready=args.ready, after=args.after,
                         reserves=[(op, int(no)) for op, no in args.bench])
    elif args.ready or args.after or args.bench:
        raise ValueError("--ready、--after 和 --bench 需要配合 --add")
    ark.validate(data, sid)
    if len(data.get("opers") or []) + len(data.get("groups") or []) > 12:
        raise ValueError("编队超过 12 人")
    roster = ark.load_box()
    args.assist = None
    if getattr(args, "rescue", None):
        import ark_assist
        args.assist = ark_assist.prepare(args.code, data, roster, args.rescue, args.bench)
        data, reserves, _, moves = args.assist
        for op in reserves:
            print("后备", op["name"], "技能", op["skill"], "首次费用", op["cost"])
        for name, choices in moves.items():
            if choices:
                print("保护", name, [(m.name, m.tile, m.direction) for m in choices])
    elif getattr(args, "watch_only", False):
        raise ValueError("--watch-only 必须搭配 --rescue")
    missing, weak, assigned = ark.evaluate(data, roster)
    if missing:
        raise ValueError("缺少可用干员 " + str(missing))
    print("阵容初筛", assigned, "低练度", weak, "需核对", ark.pending_checks(data, roster))
    print("动作顺序", " → ".join(a.get("name") or a.get("type", "Deploy") for a in data["actions"]))
    return data


def front():
    win = subprocess.check_output([ark.ADB, "-s", ark.ADDRESS, "shell", "dumpsys", "window"],
                                  timeout=5, creationflags=prep.ADB_FLAGS, stderr=subprocess.PIPE)
    if not any(b"mCurrentFocus=" in s and b"com.hypergryph.arknights/" in s for s in win.splitlines()):
        raise RuntimeError("未确认国服游戏在前台")


def verify(im, code, words):
    path = "Battle/StageDrops/StageDrops-Stars-Adverse.png"
    mark = prep.score(im, path, (0, 130, 560, 327))
    if mark >= .86 and code in [ark_stage.normalize(s) for s in words(im[12:170, 20:405])]:
        return mark
    return None


def failure(im, words):
    labels = {ark_stage.normalize(t) for t in words(im[240:470, 25:545])}
    return {"任务失败", "MISSIONFAILED"} <= labels


def permitted(previous, code):
    if not previous:
        return
    old = previous["code"]
    if previous["state"] == "lost" and old == code:
        return
    if previous["state"] == "won" and old.split("-")[0] == code.split("-")[0]:
        if int(old.split("-")[1]) + 1 == int(code.split("-")[1]):
            return
    raise ValueError("上局结果与目标不符，停止导航")


def outcome(im, code, words):
    won = verify(im, code, words) is not None
    lost = failure(im, words)
    return None if won == lost else "won" if won else "lost"


def navigate(device, ocr, words, previous, code):
    """只从两次确认的结算页离开。仅点击稳定、唯一的目标关卡，不跳剧情。"""
    permitted(previous, code)
    old, state = previous["code"], previous["state"]
    for _ in range(2):
        if outcome(device.frame(), old, words) != state:
            raise ValueError("结算已变更，停止导航")
        time.sleep(.18)
    device.tap(647, 396)
    time.sleep(3)
    deadline = time.monotonic() + 25
    picked = switched = False
    while time.monotonic() < deadline:
        im = device.frame()
        try:
            red = ark_stage.adverse(im, words, code)
        except ValueError:
            if not picked and not switched:
                if "开始作战" in words(im[613:715, 1008:1260]):
                    raise ValueError("已展开详情，但关卡号或模式未核实。")
                pt = ark_stage.node(im, ocr, code)
                if pt:
                    time.sleep(.4)
                    again = ark_stage.node(device.frame(), ocr, code)
                    if again and max(abs(u-v) for u, v in zip(pt, again)) <= 4:
                        device.tap(*again)
                        picked = True
                        time.sleep(1.7)
            time.sleep(.6)
            continue
        if red:
            return
        if not switched:
            time.sleep(.35)
            if not ark_stage.adverse(device.frame(), words, code):
                device.tap(730, 657)
                switched = True
                time.sleep(1.5)
        time.sleep(.4)
    raise ValueError(f"未找到稳定的 {code} 险地详情，遇到剧情、锁关或地图需拖动时请手动处理")


def resolve(code, out, events, words, story=None):
    started = any(msg == 20002 and ark.node(d) == "BattleStartNormal" for msg, d in events)
    state, _ = ark.result(events)
    if not started or state == "error" or (out / "stop_assist").exists():
        return "unknown"
    from ark_assist import Device
    device = Device(front)

    def stopped():
        return (out / "stop_assist").exists()

    deadline = time.monotonic() + 50
    while time.monotonic() < deadline:
        if stopped():
            return "unknown"
        front()
        im = prep.frame()
        status = outcome(im, code, words)
        if status:
            time.sleep(.35)
            front()
            other = prep.frame()
            if stopped() or outcome(other, code, words) != status:
                return "unknown"
            if (state, status) in (("won", "lost"), ("lost", "won")):
                return "unknown"
            if status == "lost" and story and story.deadline:
                # 战后剧情与失败冲突，禁止据此换队重开。
                return "unknown"
            if status == "lost" and (out / "response.json").is_file():
                response = json.loads((out / "response.json").read_text("utf8"))
                if response["disabled"]:
                    return "unknown"
            if status == "won":
                prep.shot(out / "stars.png", other)
                ark.save(out / "verified.json", dict(code=code, mode="Adverse", score=verify(other, code, words)))
            else:
                prep.shot(out / "failure.png", other)
            return status
        if story and state != "lost":
            story.step(im, words, device, stopped)
            deadline = story.deadline or deadline
        time.sleep(1.5 if story and story.manual else .6)
    return "unknown"


def play(code, out, assist=None, watch_only=False, route=None, progress=print):
    from rapidocr_onnxruntime import RapidOCR
    ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    def words(im):
        return [ark_stage.normalize(r[1]) for r in ocr(im)[0] or []]

    front()
    if route and route.get("previous"):
        from ark_assist import Device
        navigate(Device(front), ocr, words, route["previous"], code)
    first = prep.frame()
    time.sleep(.35)
    second = prep.frame()
    entry = ark_stage.verified_pair(first, second, words, code)
    if route and not 0 < entry.cost <= route["remaining"]:
        raise ValueError("本关花费超过剩余理智预算，未开战")
    print("险地已核对", entry, flush=True)
    prep.shot(out / "detail.png", second)
    front()
    im = prep.raw_frame()
    h, w = im.shape[:2]
    import cv2
    if ark_stage.inspect(cv2.resize(im, (1280, 720)), words, code) != entry:
        raise RuntimeError("无法再次核实详情")
    front()
    subprocess.check_call([ark.ADB, "-s", ark.ADDRESS, "shell", "input", "tap",
                           str(round(w * 1140 / 1280)), str(round(h * 653 / 720))],
                          timeout=5, creationflags=prep.ADB_FLAGS)
    time.sleep(1.7)
    front()
    if prep.mode(prep.frame()) != "Normal":
        raise RuntimeError("未能确认橙色编队页")
    m = ark.Maa(work=out) if assist else ark.Maa()
    front()
    if prep.mode(prep.frame()) != "Normal":
        raise RuntimeError("编队画面已变化")
    watcher = None
    if assist:
        import ark_assist
        watcher = ark_assist.Watcher(m, out, code, ocr, front, assist, watch_only)
        watcher.start()
    try:
        events = m.run("Copilot", dict(filename=str(out / "plan.json"), formation=True,
                       formation_index=4, support_unit_usage=0, add_trust=False,
                       ignore_requirements=False, use_sanity_potion=False,
                       loop_times=1, is_raid=False), timeout=1200)
    finally:
        if watcher:
            watcher.finish()
    ark.save(out / "callbacks.json", events)
    import ark_story
    auto = bool(route and route.get("skip_story") is True and ark_story.completed(events))
    story = ark_story.Story(code, auto, progress)
    state = resolve(code, out, events, words, story)
    if route:
        from ark_route import review
        report = review(out, events, state)
        if story.note():
            report["story"] = story.note()
            report["text"] += " · " + story.note()
        ark.save(out / "review.json", report)
        return dict(code=code, state=state, cost=entry.cost, report=report)
    if state == "won":
        print("已核实险地结算", code)
        return True
    print("未确认成功，请检查现场。不会重开。")
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code")
    parser.add_argument("plan", type=Path)
    parser.add_argument("--add", nargs=5, metavar=("NAME", "SKILL", "X", "Y", "DIR"))
    parser.add_argument("--ready", action="store_true", help="新干员就绪即开，限适用的主动技能")
    parser.add_argument("--after", help="紧跟这名干员部署，默认放在摆完挂机前")
    parser.add_argument("--bench", nargs=2, action="append", default=[], metavar=("NAME", "SKILL"))
    parser.add_argument("--rescue", nargs=2, action="append", metavar=("NAME", "COST"),
                        help="按首次部署费用添加一名自动补位后备，可重复")
    parser.add_argument("--watch-only", action="store_true",
                        help="只记录补位建议。搭配 --start 时仍然编队并实战")
    parser.add_argument("--start", action="store_true", help="改动第四队并消耗理智启动一局")
    args = parser.parse_args()
    data = prepare(args)
    out = ark.WORK / f"{args.code}_{time.time_ns()}_Adverse_run"
    out.mkdir(exist_ok=False, parents=True)
    ark.save(out / "plan.json", data)
    print("作业副本", out / "plan.json")
    if not args.start:
        print("离线预览完成。请核对条件、技能、费用、地形和部署上限。")
        return True
    if any(ark.WORK.glob(f"{args.code}_*_Adverse_*/verified.json")):
        raise RuntimeError("已有险地成功记录，停止")
    return play(args.code, out, args.assist, args.watch_only)


if __name__ == "__main__":
    sys.exit(0 if main() else 1)

"""桌面端的单次作业进程，不接收模型配置和凭据。"""

import copy
import io
import json
import os
import re
import subprocess
import time
from contextlib import redirect_stdout
from pathlib import Path

import ark_firstclear as ark
from ark_native import Native, native_binding

MODES = {"Exercise": "普通演习", "Normal": "普通实战", "Raid": "突袭实战", "Adverse": "险地首通"}
COSTS = ("夜莺", "星熊", "塞雷娅", "缄默德克萨斯", "麒麟R夜刀")
HOME = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "XiaobaiArk"
BOX = HOME / "operbox.json"


def setup(job):
    if not Path(job["maa"]).is_absolute():
        raise ValueError("请在本机设备页选择可信的 MAA 安装目录。")
    root = Path(job["maa"]).resolve()
    if (
        not (root / "MaaCore.dll").is_file()
        or not (root / "resource/Arknights-Tile-Pos/overview.json").is_file()
    ):
        raise ValueError("请在设备页选择包含 MaaCore.dll 和 resource 的 MAA 安装目录。")
    ark.MAA_DIR, ark.WORK = root, HOME / "firstclear"
    ark.WORK.mkdir(exist_ok=True, parents=True)
    ark.BOX = Path(job.get("box") or BOX)
    ark.Maa.binding = staticmethod(native_binding)
    if job["task"] in ("scan", "run", "diagnose", "os10", "practice") or (job["task"] == "daily" and not job.get("offline")):
        adb = Path(job["adb"])
        addr = job["address"]
        if not adb.is_absolute() or not adb.is_file() or not adb.name.lower().endswith("adb.exe"):
            raise ValueError("请选择可信的本机 adb.exe。")
        if (
            not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", addr)
            or not 1 <= int(addr.split(":")[1]) <= 65535
        ):
            raise ValueError("请用 127.0.0.1:端口 连接本机模拟器。")
        ark.ADB, ark.ADDRESS = str(adb), addr

        def adb_call(*args):
            return subprocess.run(
                [ark.ADB, *args],
                check=False,
                capture_output=True,
                timeout=12,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )

        adb_call("connect", addr)
        if adb_call("-s", addr, "get-state").stdout.strip() != b"device":
            raise ValueError("无法连接。请打开模拟器并核对 ADB 路径、端口与设备授权。")
        import ark_adverse

        if job.get("kind") != "StartUp" or job["task"] != "daily":
            ark_adverse.front()


def validate_mode(code, mode):
    if mode not in MODES or not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,23}", code):
        raise ValueError("请检查关卡号和模式。")
    if mode == "Adverse" and not re.fullmatch(r"\d{1,2}-\d{1,2}", code):
        raise ValueError("险地首通需要数字主线关卡号。")
    sid = ark.stage_id(code)[0]
    if mode == "Adverse" and not re.fullmatch(r"main_\d+[-_]\d+", sid):
        raise ValueError("仅支持标准主线险地。")
    return sid


def preview(job, source, box, sid, chars):
    mode = job["mode"]
    ark.validate(source, sid)
    if any(a.get("type", "").lower() in ("checkifstartover", "检查重开") for a in source["actions"]):
        raise ValueError("单局模式拒绝自动重开。")
    difficulty = source.get("difficulty")
    if (mode == "Raid" and difficulty not in (2, 3)) or (mode != "Raid" and difficulty == 2):
        raise ValueError("作业难度不匹配。")
    config = None
    plan = copy.deepcopy(source)
    requests = job.get("rescue", [])
    # 将本地匹配的每组人选固定在本次副本中，让预检、模型统计和实际编队一致。
    import ark_smart

    pool = job.get("pool", False)
    reserved = set() if pool else {name for name, _ in requests}
    available = {name: op for name, op in box.items() if name not in reserved}
    missing, _, resolved = ark.resolve_members(plan, available)
    if missing:
        raise ValueError("缺少可用干员、已留作后备或练度不足 · " + "、".join(missing))
    fixed = len(plan.get("opers") or [])
    for group, chosen in zip(plan.get("groups") or [], resolved[fixed:], strict=True):
        group["opers"] = [chosen]
    changed = ark_smart.ready_skills(plan) if job.get("smart") and mode == "Adverse" else []
    if job.get("observe") and not requests:
        raise ValueError("请先填写至少一名后备的费用。")
    if requests:
        if mode != "Adverse":
            raise ValueError("预防补位仅支持指定主线险地。")
        import ark_assist

        if pool:
            config = ark_smart.choose_reserves(job["code"], plan, box, requests)
        else:
            config = ark_assist.prepare(job["code"], plan, box, requests)
        if config:
            plan = config[0]
    missing, weak, assigned = ark.evaluate(plan, box)
    if missing:
        raise ValueError("缺少可用干员或练度不足 · " + "、".join(missing))
    if len(assigned) > 12:
        raise ValueError("编队超过 12 人。")
    checks = ark.pending_checks(plan, box)
    kinds = [a.get("type", "Deploy").lower() for a in plan["actions"]]
    roles = [chars.get(box[n].get("id"), {}).get("profession") for n in assigned]
    stats = {
        "members": len(assigned),
        "actions": len(kinds),
        "deploys": sum(k in ("deploy", "部署") for k in kinds),
        "manual": sum(k in ("skill", "技能") for k in kinds),
        "retreats": sum(k in ("retreat", "撤退") for k in kinds),
        "weak": len(weak),
        "checks": len(checks),
        "medics": roles.count("MEDIC"),
        "defenders": roles.count("TANK"),
        "reserves": len(config[1]) if config else 0,
    }

    def describe(op):
        return op["name"] + " S" + str(op.get("skill") or "?")

    names = [describe(op) for op in plan.get("opers") or []]
    names.extend(describe(group["opers"][0]) for group in plan.get("groups") or [])
    notes = checks + ["核对练度 · " + n for n in weak]
    if changed:
        notes.append("就绪即开 · " + "、".join(changed))
    if pool and requests and not config:
        notes.append("无适配后备，按主力作业执行。")
    if config:
        notes.append("后备 · " + "、".join(op["name"] for op in config[1]))
        notes.extend(
            f"{n} 可由 " + "、".join(f"{m.name} {m.tile} {m.direction}" for m in moves)
            for n, moves in config[3].items()
            if moves
        )
    doc = source.get("doc") or {}
    return (
        {
            "stats": stats,
            "team": "、".join(names),
            "members": list(assigned),
            "protected": [n for n, moves in config[3].items() if moves] if config else [],
            "notes": "\n".join(notes),
            "guide": str(doc.get("details", ""))[:3000],
            "source": source,
        },
        plan,
        config,
    )


def check_map(sid, plan):
    """普通固定地图还需核对坐标上界。换场作业各段地图不同，保留核心判断。"""
    if any(a.get("type", "").lower() in ("movecamera", "移动镜头") for a in plan["actions"]):
        return
    path = ark.MAA_DIR / "resource/Arknights-Tile-Pos" / f"{sid}-obt-main-level_{sid}.json"
    if not path.is_file():
        return
    board = json.loads(path.read_text("utf-8-sig"))
    for act in plan["actions"]:
        if act.get("type", "Deploy").lower() in {"deploy", "部署"}:
            x, y = act["location"]
            if x >= board["width"] or y >= board["height"]:
                raise ValueError("部署坐标超出地图，请复核作业。")


def shortlist(job, progress):
    code = job["code"]
    sid = validate_mode(code, job["mode"])
    box = ark.load_box()
    if not box:
        raise ValueError("干员库为空，请在设备页重新扫描。")
    queued = "files_by_id" in job
    if queued and any(ark.WORK.glob(f"{code}_*_Adverse_*/verified.json")):
        raise ValueError("本模式已有通关记录。请从尚未通过的关卡开始。")
    if job["task"] == "find":
        progress("正在查询作业站 · 仅读取关卡作业")
        _, ranked = ark.pick(code, box, show=False)
        items = [(f"作业 #{cp['id']}", cp["id"]) for cp, miss, _ in ranked if not miss][:12]
    else:
        paths = job.get("files_by_id", {}).get(sid, job.get("paths", []))
        items = [(Path(s).stem, s) for s in paths[:12]]
    if not items:
        raise ValueError("未找到符合当前干员库的候选，可改用本地完整 JSON。")
    chars = json.loads((ark.MAA_DIR / "resource/battle_data.json").read_text("utf-8-sig"))["chars"]
    progress("加载本机 MaaCore 进行离线预检")
    core = ark.Maa(offline=True)
    rows = []
    seen = set()
    skip = []
    folder = ark.WORK / f"shortlist_{time.time_ns()}"
    folder.mkdir()
    teams = set()

    def accept(title, source, name):
        item, plan, _ = preview(job, source, box, sid, chars)
        check_map(sid, plan)
        team = frozenset(item["members"])
        sig = json.dumps([plan.get("opers"), plan.get("groups"), plan["actions"]], sort_keys=True)
        if sig in seen or (queued and team in teams):
            return
        path = folder / f"{name}.json"
        ark.save(path, plan)
        ev = core.run("Copilot", {"filename": str(path), "is_raid": job["mode"] == "Raid"})
        if not any(d.get("what") == "Validated" for _, d in ev):
            raise ValueError("MaaCore 解析失败")
        seen.add(sig)
        teams.add(team)
        rows.append({**item, "title": title[:80], "file": str(path)})

    for i, (title, ref) in enumerate(items, 1):
        progress(f"预检 {i} / {len(items)} · 已通过 {len(rows)} 份")
        try:
            if isinstance(ref, int):
                source = ark.fetch_full(ref)
            else:
                source = json.loads(Path(ref).read_text("utf-8-sig"))
            accept(title, source, i)
            if len(rows) == 5:
                break
        except (KeyError, IndexError, TypeError, ValueError, AttributeError, OSError) as exc:
            skip.append(f"{title} · {str(exc)[:140]}")
    if not rows:
        raise ValueError("没有通过预检的候选。\n" + "\n".join(skip[:4]))
    if queued and job.get("retries") and len(rows) < 5:
        import ark_route
        for i, (title, source) in enumerate(ark_route.substitutions(rows), 1):
            if len(rows) >= 5 or i > 36:
                break
            try:
                accept(title, source, f"group_{i}")
            except (KeyError, IndexError, TypeError, ValueError, AttributeError, OSError):
                continue
    return {"rows": rows, "skipped": skip}


def launch(job, progress):
    import ark_adverse
    import ark_prepared

    code, mode = job["code"], job["mode"]
    sid = validate_mode(code, mode)
    box = ark.load_box()
    chars = json.loads((ark.MAA_DIR / "resource/battle_data.json").read_text("utf-8-sig"))["chars"]
    old = job["row"]
    item, plan, config = preview(job, old["source"], box, sid, chars)
    check_map(sid, plan)
    try:
        saved = json.loads(Path(old["file"]).read_text("utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError("预检副本丢失或损坏，请重新预检。") from exc
    if any(item[k] != old[k] for k in item) or saved != plan:
        raise ValueError("本地作业或阵容发生变化，请重新预检。")
    if mode != "Exercise" and any(ark.WORK.glob(f"{code}_*_{mode}_*/verified.json")):
        raise ValueError("本模式已有通关记录，不会重复启动。")
    progress("已交给本机 MAA · 请保持游戏前台，等待结算")
    if mode == "Adverse":
        out = ark.WORK / f"{code}_{time.time_ns()}_Adverse_run"
        out.mkdir()
        ark.save(out / "plan.json", plan)
        if job.get("route"):
            return ark_adverse.play(code, out, config, job.get("observe", False), job, progress=progress)
        ok = ark_adverse.play(code, out, config, job.get("observe", False), progress=progress)
    else:
        ark_adverse.front()
        path = ark.WORK / f"prepared_{time.time_ns()}.json"
        ark.save(path, plan)
        ok = ark_prepared.run(code, path, mode, True)
    return {
        "info": "已核实目标关卡成功结算。" if ok else "未确认成功，请检查模拟器和运行记录。未自动重开。"
    }


def execute(job, progress):
    setup(job)
    task = job["task"]
    if task == "daily":
        import ark_daily
        return ark_daily.single(job, progress)
    if task == "diagnose":
        import ark_daily
        import cv2
        import numpy as np
        if ark_daily.maa_running():
            raise ValueError("请退出 MAA，避免同时连接。")
        progress("正在检查 ADB、游戏前台和模拟器画面")
        png = subprocess.check_output([ark.ADB, "-s", ark.ADDRESS, "exec-out", "screencap", "-p"],
                                      timeout=12, creationflags=subprocess.CREATE_NO_WINDOW)
        im = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR) if png else None
        if im is None or im.std() < 2:
            raise ValueError("未取得有效画面，请等游戏完成加载并检查模拟器渲染设置。")
        h, w = im.shape[:2]
        if abs(w/h-16/9) > .015:
            raise ValueError(f"当前分辨率 {w}×{h}，请改为 16:9 横屏再测试。")
        progress("正在测试 MaaTouch 连接，不发送点击")
        core = ark.Maa(touch="maatouch")
        if not any(msg == 2 and data.get("what") == "Connected" for msg, data in core.events):
            raise ValueError("未确认 MaaCore 连接回调。请检查端口或重启模拟器。")
        return {"info": f"国服前台 · ADB 截图 {w}×{h} · MaaTouch 连接成功（未点击）"}
    if task == "probe":
        from rapidocr_onnxruntime import RapidOCR

        progress("正在离线加载 OCR 和 MaaCore")
        RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        ark.Maa(offline=True)
        return {"info": "本机 MAA 和文字识别已就绪。自检没有连接模拟器。"}
    if task == "scan":
        ark.BOX = BOX
        progress("正在扫描干员 · 请保持游戏前台")
        box = ark.scan_box()
        return {"info": f"扫描完成，共 {len(box)} 名干员。", "box": str(BOX)}
    if task in ("find", "files"):
        return shortlist(job, progress)
    if task == "run":
        return launch(job, progress)
    if task == "practice":
        import ark_practice
        return ark_practice.run(job, progress)
    if task == "os10":
        import ark_exercise
        return ark_exercise.run(job, progress)
    raise ValueError("未知操作。")


def worker(folder):
    folder = Path(folder)

    def progress(text):
        ark.save(folder / "progress.json", text)

    try:
        # 子进程接收本地作业配置，API 地址、模型、密钥与模型回复不进入任务文件。
        with redirect_stdout(io.StringIO()):
            job = json.loads((folder / "input.json").read_text("utf-8"))
            if job["task"] in ("run", "scan", "diagnose", "os10", "practice"):
                import ark_daily
                with ark_daily.lease():
                    result = execute(job, progress)
            else:
                result = execute(job, progress)
    except Exception as exc:  # noqa: BLE001  将任务失败反馈到窗口
        result = {"error": str(exc)[:700] or type(exc).__name__}
    finally:
        Native.close()
    ark.save(folder / "output.json", result)

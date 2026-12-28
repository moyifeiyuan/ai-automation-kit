"""明日方舟首通助手（普通关）

  python ark_firstclear.py box              在游戏主页扫描干员
  python ark_firstclear.py pick OS-EX-2     只按作业摘要初筛
  python ark_firstclear.py check OS-EX-2    下载完整作业，交给本机 MaaCore 离线验收
  python ark_firstclear.py clear OS-EX-2 --start    先展开目标关卡详情，尝试自动编队开战（实验功能）

默认每次只打一次。--max-tries 2 等仅在明确战败后允许换作业。
不使用理智药。编队使用第 4 队，最多借一位助战。box 无法确认的技能与模组由游戏内检查。
"""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.client import HTTPException
from pathlib import Path

MAA_DIR = Path(os.environ.get('MAA_DIR', str(Path.home() / 'MAA'))).expanduser().resolve()
ADB = os.environ.get('ARK_ADB', 'adb')
ADDRESS = os.environ.get('ARK_ADDRESS', '127.0.0.1:5555')
HERE = Path(__file__).resolve().parent
BOX = HERE / 'operbox.json'
WORK = HERE / 'firstclear'
API = 'https://prts.maa.plus/copilot'
sys.path.insert(0, str(MAA_DIR / 'Python'))


def log(*args):
    print(time.strftime('%H:%M:%S'), *args, flush=True)


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def node(d):
    return (d.get('details') or {}).get('task', '').split('@')[-1]


def result(events):
    """任务链结束不代表三星。ProcessTask 的 task 字段可能已去掉 Copilot@。"""
    ev = [(m, d) for m, d in events if d.get('taskchain') in (None, 'Copilot')]
    flags = {d[k] for _, d in ev for k in ('what', 'why') if isinstance(d.get(k), str)}
    done = {node(d) for m, d in ev if m == 20002}
    for code, reason in {
        'CopilotFileReadError': '作业读取失败，未开战',
        'CopilotStageNotSupported': '本机 MAA 不支持此关',
        'UnsupportedLevel': '关卡地图资源不匹配',
        'OperatorMissing': '自动编队缺少干员',
        'ConnectFailed': '模拟器连接失败',
        'Disconnect': '模拟器连接断开',
        'ScreencapFailed': '模拟器截图失败',
        'NavigationTimeout': '找关超时，请在目标关卡展开详情并确认当前活动仍可进入',
        'TaskTimeout': '任务超时，已请求停止',
        'StartFailed': 'MAA 启动任务失败',
        'AppendFailed': 'MAA 未接受作业',
    }.items():
        if code in flags:
            return 'error', reason
    if any(m in (0, 1, 10004) for m, _ in ev):
        return 'error', 'MAA 异常或任务已停止'
    stars = bool({'StageDrops-Stars-3', 'StageDrops-Stars-Adverse'} & done)
    failed = bool({'FightMissionFailed', 'FightMissionFailed-Bypass'} & done or
                  {'BattleFailed', 'MissionFailed'} & flags)
    if failed and not stars:
        return 'lost', '识别到行动失败'
    if any(m == 10000 for m, _ in ev):
        if 'BattleFormationOperUnavailable' in flags or 'BattleFormationParseFailed' in flags:
            return 'error', '编队失败，请检查干员练度、技能、模组或助战'
        return 'error', 'MAA 任务链报错，请查看本次记录'
    if stars and not failed and any(m == 10002 for m, _ in ev):
        return 'won', '已确认三星结算'
    return 'unknown', '没有确认三星结算，停止重试'


NAV_NODES = {'StageNavigationSlowlySwipeLeft', 'FullStageNavigation',
             'ChapterSwipeToTheRightAndPlot', 'StageNavigationByTemplateMatchBegin'}


def stuck(events, elapsed=0):
    swipes = 0
    for msg, d in events:
        if (d.get('what') in ('BattleFormation', 'BattleFormationSelected', 'CopilotAction') or
                d.get('subtask') in ('BattleFormationTask', 'BattleProcessTask') or
                node(d) in ('BattleStartPre', 'BattleStartAll', 'NotUsePrts', 'BattleQuickFormation')):
            return False
        if msg == 20002 and node(d) in NAV_NODES:
            swipes += 1
            if swipes >= 36:
                return True
    return elapsed >= 90


def python_binding():
    if not (MAA_DIR/'Python/asst/asst.py').is_file():
        raise RuntimeError('请设置 MAA_DIR 并准备版本匹配的 Python/asst')
    from asst.asst import Asst
    from asst.utils import InstanceOptionType
    return Asst, InstanceOptionType.touch_type


class Maa:
    binding = staticmethod(python_binding)

    def __init__(self, offline=False, work=None, touch='maatouch'):
        Asst, touch_type = self.binding()
        self.events = []
        self.changed = threading.Event()
        self.offline = offline
        work = WORK if work is None else Path(work)
        self.file = work / ('check_events.jsonl' if offline else 'maa_events.jsonl')

        @Asst.CallBackType
        def cb(msg, details, arg):
            try:
                d = json.loads(details.decode('utf-8'))
            except (ValueError, AttributeError):
                d = {}
            self.events.append((msg, d))
            self.changed.set()
            try:
                with self.file.open('a', encoding='utf-8') as f:
                    f.write(json.dumps({'t': time.time(), 'msg': msg, 'd': d}, ensure_ascii=False) + '\n')
            except OSError:
                pass

        self._cb = cb
        user_dir = work / ('check_core' if offline else 'live_core')
        user_dir.mkdir(exist_ok=True)
        if not Asst.load(path=str(MAA_DIR), user_dir=str(user_dir)):
            raise RuntimeError('MAA 资源加载失败')
        self.a = Asst(callback=cb)
        if not offline:
            if self.a.set_instance_option(touch_type, touch) is False:
                raise RuntimeError(f"MAA 拒绝触控选项 {touch}，请检查核心和资源版本。")
            if not self.a.connect(ADB, ADDRESS):
                raise RuntimeError(f"MAA {touch} 无法连接 {ADDRESS}，请关闭其他自动化程序并核对端口。")

    def run(self, task, params, timeout=1200):
        self.events.clear()
        self.changed.clear()
        tid = self.a.append_task(task, params)
        if not tid:
            self.changed.wait(0.5)
            return list(self.events) + [(20000, {'what': 'AppendFailed'})]
        if self.offline:
            # 只让本机解析作业。不上线、不启动任务。
            return [(10003, {'what': 'Validated', 'taskid': tid})]
        if not self.a.start():
            self.a.stop()
            return [(20000, {'what': 'StartFailed'})]
        deadline = time.monotonic() + timeout
        idle_since = None
        nav_started = None
        try:
            while True:
                self.changed.wait(0.35)
                self.changed.clear()
                ev = [(m, d) for m, d in self.events if d.get('taskid') in (None, 0, tid)]
                now = time.monotonic()
                if not self.a.running():
                    idle_since = idle_since or now
                    if any(m in (3, 10004) for m, _ in ev) or now - idle_since > 2:
                        return ev
                else:
                    idle_since = None
                if task == 'Copilot' and nav_started is None and any(
                        d.get('what') == 'CopilotListLoadTaskFileSuccess' for _, d in ev):
                    nav_started = now
                if now >= deadline or (nav_started is not None and stuck(ev, now - nav_started)):
                    self.a.stop()
                    return ev + [(20000, {'what': 'TaskTimeout' if now >= deadline else 'NavigationTimeout'})]
        except BaseException:
            self.a.stop()
            raise


def scan_box():
    WORK.mkdir(exist_ok=True)
    m = Maa()
    log('开始干员识别')
    ev = m.run('OperBox', {'enable': True}, timeout=900)
    info = next((d['details'] for _, d in reversed(ev) if d.get('what') == 'OperBoxInfo'
                 and d.get('details', {}).get('done')), {})
    if not any(msg == 10002 for msg, _ in ev) or not info.get('own_opers'):
        raise RuntimeError('干员扫描未完成，已保留原数据')
    own = {o['name']: o for o in info['own_opers'] if o.get('own', True)}
    if not own:
        raise RuntimeError('未识别出持有干员，已保留原数据')
    save(BOX, {'time': time.strftime('%Y-%m-%d %H:%M'), 'opers': own})
    log(f'识别到 {len(own)} 名干员，已存 {BOX}')
    return own


def load_box():
    if not BOX.exists():
        raise RuntimeError('请先运行 python ark_firstclear.py box')
    data = json.loads(BOX.read_text(encoding='utf-8-sig'))
    log('干员记录', data.get('time', '时间未知'), '，养成变化后请重新扫描')
    return data['opers']


def stage_id(code):
    ov = json.loads((MAA_DIR / 'resource/Arknights-Tile-Pos/overview.json').read_text(encoding='utf-8'))
    for v in sorted(ov.values(), key=lambda entry: '#' in entry.get('stageId', '')):
        if v.get('code', '').upper() == code.upper() and '#f#' not in v.get('stageId', ''):
            return v['stageId'], v.get('name', '')
    raise RuntimeError(f'MAA 关卡表里没有 {code}，请检查资源版本')


def request(endpoint):
    req = urllib.request.Request(API + endpoint, headers={'User-Agent': 'Mozilla/5.0 ark-firstclear'})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                data = json.loads(response.read(4_000_000)).get('data')
            if not isinstance(data, dict):
                raise ValueError('作业站返回的数据格式异常')
            return data
        except (OSError, HTTPException) as exc:
            if attempt == 2 or (isinstance(exc, urllib.error.HTTPError) and exc.code < 500 and exc.code != 429):
                raise
            time.sleep(0.6 * (2 ** attempt))


def fetch_copilots(sid):
    out, seen = [], set()
    for page in range(1, 41):
        query = urllib.parse.urlencode(dict(level_keyword=sid, page=page, limit=50, order_by='hot'))
        data = request('/query?' + query)
        before = len(seen)
        for x in data['data']:
            try:
                cid = int(x['id'])
                if cid in seen:
                    continue
                seen.add(cid)
                c = json.loads(x['content'])
                if c.get('stage_name') == sid:
                    out.append(dict(id=cid, content=c, rating=float(x.get('rating_ratio') or 0),
                                    hot=float(x.get('hot_score') or 0)))
            except (KeyError, ValueError, TypeError, AttributeError):
                continue
        if not data.get('has_next') or len(seen) == before:
            break
    else:
        log('作业数量较多，仅初筛前 40 页')
    return out


def fetch_full(cid):
    return json.loads(request(f'/get/{int(cid)}')['content'])


def minimum_elite(op):
    req = op.get('requirements') or {}
    level = req.get('skill_level') or 0
    return max({2: 1, 3: 2}.get(op.get('skill'), 0),
               2 if level > 7 or (req.get('module') or 0) > 0 else int(level > 4))


def skill_requirement(have, op):
    """True/False 表示有确切依据，None 表示需要人工核对。"""
    target = (op.get('requirements') or {}).get('skill_level') or 0
    if not target:
        return True
    base = have.get('mainSkillLevel')
    if type(base) is not int or not 1 <= base <= 7:
        return None
    if target <= 7 or base < 7:
        return base >= target
    index = op.get('skill') or 0
    skills = have.get('skills')
    if not index or not isinstance(skills, list) or not 1 <= index <= len(skills):
        return None
    record = skills[index-1]
    mastery = record.get('level') if isinstance(record, dict) else None
    if type(mastery) is not int or not 0 <= mastery <= 3:
        return None
    return base + mastery >= target


def usable(have, op):
    req = op.get('requirements') or {}
    e = have.get('elite') or 0
    elite = max(minimum_elite(op), req.get('elite') or 0)
    if e < elite:
        return False
    if e == elite and (have.get('level') or 0) < (req.get('level') or 0):
        return False
    if have.get('potential') and have['potential'] < (req.get('potentiality') or 0):
        return False
    return skill_requirement(have, op) is not False


def resolve_members(c, box):
    """按编队原顺序保留匹配的干员和技能。组间有重名时用增广路重新分配。"""
    fixed = c.get('opers') or []
    groups = c.get('groups') or []
    labels = [o['name'] for o in fixed] + ['组「' + g['name'] + '」' for g in groups]
    if not labels or len(set(labels)) != len(labels):
        raise ValueError('缺少编队或编队项重复')
    if len(labels) > 12:
        raise ValueError('编队超过 12 人')
    weak = {n for n, h in box.items() if (h.get('rarity') or 0) >= 4 and not h.get('elite')}
    options = []
    for ops in [[o] for o in fixed] + [g['opers'] for g in groups]:
        matches = [o for o in ops if o['name'] in box and usable(box[o['name']], o)]
        options.append(sorted(matches, key=lambda o: o['name'] in weak))
    assigned = {}
    resolved = [None] * len(labels)

    def match(i, seen):
        for op in options[i]:
            n = op['name']
            if n in seen:
                continue
            seen.add(n)
            if n not in assigned or match(assigned[n], seen):
                assigned[n] = i
                resolved[i] = op
                return True
        return False

    missing = [label for i, label in enumerate(labels) if not match(i, set())]
    return missing, [n for n in assigned if n in weak], resolved


def evaluate(c, box):
    missing, weak, resolved = resolve_members(c, box)
    return missing, weak, [op['name'] for op in resolved if op]


def pending_checks(c, box):
    checks = []
    resolved = resolve_members(c, box)[2] if c.get('groups') else c.get('opers') or []
    for op in resolved:
        if not op:
            continue
        name = op['name']
        have = box.get(name) or {}
        req = op.get('requirements') or {}
        if skill_requirement(have, op) is None:
            checks.append(f"{name}技能{op.get('skill', 0)}需{req['skill_level']}级")
        if (req.get('module') or 0) > 0:
            checks.append(f"{name}需模组{req['module']}")
        if (req.get('potentiality') or 0) > 1 and not have.get('potential'):
            checks.append(f"{name}需潜能{req['potentiality']}")
    return checks


def rank(cp, box):
    missing, weak, _ = evaluate(cp['content'], box)
    if len(missing) > 1:
        return None
    # 优先选择对专精、模组依赖少的作业，避免把未识别的练度当成满配。
    checks = pending_checks(cp['content'], box)
    return (len(missing), len(weak), len(checks), -cp['rating'], -cp['hot']), cp, missing, weak


def pick(code, box=None, show=True):
    if box is None:
        box = load_box()
    sid, name = stage_id(code)
    cps = fetch_copilots(sid)
    rows = []
    for cp in cps:
        try:
            r = rank(cp, box)
            if r:
                rows.append(r)
        except (TypeError, ValueError, KeyError, AttributeError):
            continue
    rows.sort(key=lambda r: r[0])
    if show:
        log(f'{code}「{name}」({sid})：共 {len(cps)} 份，摘要初筛 {len(rows)} 份')
        for _, cp, miss, weak in rows[:10]:
            log(f'  #{cp["id"]} 评分{cp["rating"]:.0%} 需借:{miss or "无"} 练度偏低:{weak or "无"}',
                str((cp['content'].get('doc') or {}).get('title', ''))[:36])
    return sid, [(cp, miss, weak) for _, cp, miss, weak in rows]


ACTIONS = set("""deploy skill retreat speedup bullettime skillusage output skilldaemon donothing
movecamera drawcard checkifstartover resetstopwatch setunitlocation 部署 技能 撤退 二倍速 子弹时间
技能用法 输出 打印 摆完挂机 开摆 移动镜头 抽卡 抽牌 调配 调配干员 检查重开 重置全局计时器 设置单位坐标""".split())


def validate(c, sid):
    if c.get('stage_name') != sid:
        raise ValueError('作业关卡不匹配')
    for ops in [c.get('opers') or []] + [g['opers'] for g in (c.get('groups') or [])]:
        for op in ops:
            skill = op.get('skill', 0)
            if type(skill) is not int or skill not in (0, 1, 2, 3):
                raise ValueError('技能编号应为 0、1、2 或 3')
            req = op.get('requirements') or {}
            if 'elite' in req and req['elite'] < minimum_elite(op):
                raise ValueError(f"{op['name']}的精英化与技能或模组要求冲突")
    actions = c.get('actions')
    if not isinstance(actions, list) or not actions:
        raise ValueError('没有完整动作，可能只有摘要')
    for a in actions:
        kind = a.get('type', 'Deploy').lower()
        if kind not in ACTIONS:
            raise ValueError('跳过未知动作或自由点击、滑动脚本')
        if kind in ('deploy', '部署'):
            loc = a.get('location')
            if (not a.get('name') or not isinstance(loc, list) or len(loc) != 2
                    or any(type(v) is not int or v < 0 for v in loc)):
                raise ValueError('部署指令缺少干员或坐标无效')


def plans(code, sid, cands, box):
    seen = set()
    rows = []
    for cp, _, _ in cands[:12]:
        cid = cp['id']
        try:
            c = fetch_full(cid)
            validate(c, sid)
            row = rank(dict(cp, content=c), box)
            if not row:
                raise ValueError('完整作业的编队要求不满足')
            key = json.dumps([c.get('opers'), c.get('groups'), c['actions']], sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            rows.append(row)
        except (ValueError, TypeError, KeyError, AttributeError, OSError, HTTPException) as exc:
            log(f'跳过 #{cid}，{exc}')
            if isinstance(exc, (OSError, HTTPException)) and not isinstance(exc, urllib.error.HTTPError):
                break
        if len(rows) >= 5:
            break
    for _, cp, miss, weak in sorted(rows, key=lambda row: row[0]):
        path = WORK / f'{sid}_{cp["id"]}.json'
        save(path, cp['content'])
        params = {'enable': True, 'copilot_list': [{'filename': str(path), 'nav_name_override': code,
                                                    'is_raid': False}],
                  'formation': True, 'formation_index': 4, 'support_unit_usage': 1 if miss else 0,
                  'add_trust': False, 'ignore_requirements': False, 'use_sanity_potion': False}
        yield cp, miss, weak, params


def clear(code, max_tries=1, offline=False):
    WORK.mkdir(exist_ok=True)
    code = code.strip().upper()
    box = load_box()
    sid, cands = pick(code, box, show=False)
    log(f'{code} 初筛 {len(cands)} 份，复核完整作业。技能专精和模组可能仍需游戏内确认。')
    m = None
    accepted = 0
    for cp, miss, weak, params in plans(code, sid, cands, box):
        if m is None:
            m = Maa(offline=offline)
        cid = cp['id']
        log(f'#{cid} 共 {len(cp["content"]["actions"])} 条动作，需借 {miss or "无"}，练度偏低 {weak or "无"}')
        checks = pending_checks(cp['content'], box)
        if checks:
            log('待核对', '，'.join(checks))
        ev = m.run('Copilot', params)
        if offline and any(d.get('what') == 'Validated' for _, d in ev):
            accepted += 1
            log(f'#{cid} 本机 MaaCore 解析通过')
            continue
        state, reason = result(ev)
        log(f'#{cid} {reason}')
        if offline:
            continue
        save(WORK / f'result_{sid}_{cid}_{time.time_ns()}.json',
             dict(code=code, id=cid, state=state, reason=reason, events=ev))
        if any(d.get('what') in ('AppendFailed', 'CopilotFileReadError') for _, d in ev):
            continue
        if state == 'won':
            return True
        accepted += 1
        if state != 'lost' or accepted >= max_tries:
            return False
    if offline:
        log(f'离线预检通过 {accepted} 份，未连接模拟器、未开战')
        return accepted > 0
    log('没有更多可用作业')
    return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    sub.add_parser('box')
    for mode in ('pick', 'check', 'clear'):
        p = sub.add_parser(mode)
        p.add_argument('code')
        if mode == 'clear':
            p.add_argument('--start', action='store_true', required=True, help='会修改第四队并使用理智')
            p.add_argument('--max-tries', type=int, choices=range(1, 6), default=1)
    args = parser.parse_args()
    if args.cmd == 'box':
        scan_box()
    elif args.cmd == 'pick':
        pick(args.code)
    else:
        return 0 if clear(args.code, getattr(args, 'max_tries', 1), args.cmd == 'check') else 1
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    try:
        sys.exit(main())
    except (OSError, HTTPException, RuntimeError, ValueError, KeyError) as exc:
        log('操作中止，', exc)
        sys.exit(1)

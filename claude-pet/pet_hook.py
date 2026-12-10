"""Claude Code 钩子：把会话状态写给桌宠。

由 ~/.claude/settings.json 的 hooks 调用，从 stdin 读事件 JSON，写 <数据目录>\\status.json
（默认 %LOCALAPPDATA%\\ClaudePet\\status.json，可用环境变量 CLAUDE_PET_DATA 改）。
任何情况下都静默退出 0，绝不影响 Claude Code。

可选环境变量 CLAUDE_PET_IGNORE_CWD：逗号分隔的关键词，工作目录里含这些词的会话不驱动桌宠
（比如你有个后台跑的机器人也在用 Claude Code，不想让桌宠跟着它动）。
"""
import json
import os
import sys
import time

DATA = os.environ.get('CLAUDE_PET_DATA') or os.path.join(
    os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'ClaudePet')
STATUS = os.path.join(DATA, 'status.json')
IGNORE_CWD = tuple(k.strip().replace('/', '\\').lower()
                   for k in os.environ.get('CLAUDE_PET_IGNORE_CWD', '').split(',') if k.strip())


def main():
    try:
        ev = json.loads(sys.stdin.buffer.read().decode('utf-8', 'replace') or '{}')
    except ValueError:
        return
    cwd = (ev.get('cwd') or '').replace('/', '\\').lower()
    if IGNORE_CWD and any(k in cwd for k in IGNORE_CWD):
        return
    name = ev.get('hook_event_name', '')
    sid = ev.get('session_id') or 'unknown'
    now = time.time()
    os.makedirs(DATA, exist_ok=True)
    try:
        with open(STATUS, encoding='utf-8') as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    sessions = st.setdefault('sessions', {})
    if name == 'SessionEnd':
        sessions.pop(sid, None)
    else:
        row = sessions.setdefault(sid, {})
        if name == 'UserPromptSubmit':
            row.update(state='thinking', tool='', detail='')
        elif name == 'PreToolUse':
            inp = ev.get('tool_input') or {}
            detail = inp.get('description') or inp.get('file_path') or inp.get('pattern') or inp.get('query') or ''
            row.update(state='working', tool=ev.get('tool_name', ''), detail=str(detail)[:60])
        elif name == 'PostToolUse':
            row.update(state='thinking', detail='')
        elif name == 'Notification':
            kind = ev.get('notification_type', '')
            if kind == 'idle_prompt' or 'waiting for your input' in str(ev.get('message', '')):
                return                      # 只是"闲置太久"的提醒，不是真的要你确认
            row.update(state='waiting', detail=str(ev.get('message', ''))[:60], kind=kind)
        elif name == 'StopFailure':
            row.update(state='error', tool='', detail=str(ev.get('error', ''))[:60])
        elif name == 'Stop':
            row.update(state='done', tool='', detail='')
        elif name == 'SessionStart':
            row.update(state='hello', tool='', detail='')
        else:
            return
        row['ts'] = now
    # 只保留最近 20 个会话
    for k in sorted(sessions, key=lambda k: sessions[k].get('ts', 0))[:-20]:
        sessions.pop(k)
    st['updated'] = now
    tmp = STATUS + '.%d.tmp' % os.getpid()
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False)
    for _ in range(5):
        try:
            os.replace(tmp, STATUS)
            return
        except PermissionError:      # 桌宠正好在读：稍等再试
            time.sleep(0.02)
    try:
        os.remove(tmp)
    except OSError:
        pass


if __name__ == '__main__':
    try:
        main()
    except Exception:
        pass
    sys.exit(0)

"""一键安装 Claude 桌宠：
1. 把桌宠钩子合并进 Claude Code 的用户设置 ~/.claude/settings.json
   （先备份成 settings.json.bak_before_pet_<时间>；已有的设置和别的钩子都保留，只增删桌宠自己的那几条）
2. 下载动画素材（fetch_pack.py，从原作者仓库 hunmer/aboutme-pets 下载）

用法：
    python install.py                      安装（钩子 + 下载素材）
    python install.py --dry-run            只打印将要写入的 settings.json，不改任何文件、不下载
    python install.py --skip-download      只装钩子
    python install.py --settings 路径      指定别的 settings.json（默认 $CLAUDE_CONFIG_DIR 或 ~/.claude）
    python install.py --uninstall          只移除桌宠钩子（也会先备份）
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
HOOK_SCRIPT = os.path.join(HERE, 'pet_hook.py')
EVENTS = ('UserPromptSubmit', 'PreToolUse', 'PostToolUse', 'Notification', 'Stop', 'StopFailure',
          'SessionStart', 'SessionEnd')
MATCHER_EVENTS = ('PreToolUse', 'PostToolUse', 'Notification')


def settings_path(arg):
    if arg:
        return os.path.abspath(arg)
    base = os.environ.get('CLAUDE_CONFIG_DIR') or os.path.join(os.path.expanduser('~'), '.claude')
    return os.path.join(base, 'settings.json')


def pythonw():
    """钩子用 pythonw.exe 跑，不会闪黑框；找不到就用当前的 python"""
    d, exe = os.path.split(sys.executable)
    pyw = os.path.join(d, exe.lower().replace('python.exe', 'pythonw.exe'))
    return pyw if os.path.exists(pyw) else sys.executable


def hook_cmd():
    return '"%s" -I "%s"' % (pythonw().replace('\\', '/'), HOOK_SCRIPT.replace('\\', '/'))


def is_pet_group(g):
    return any('pet_hook.py' in str(h.get('command', '')) for h in g.get('hooks', []) if isinstance(h, dict))


def merge(s, uninstall=False):
    """返回改好的设置（不改原对象）"""
    s = json.loads(json.dumps(s))
    hooks = s.setdefault('hooks', {})
    for ev in EVENTS:                      # 先去掉旧的桌宠钩子（路径可能变了），别的钩子原样保留
        groups = [g for g in hooks.get(ev, []) if not is_pet_group(g)]
        if groups:
            hooks[ev] = groups
        else:
            hooks.pop(ev, None)
    if not uninstall:
        for ev in EVENTS:
            g = {'hooks': [{'type': 'command', 'command': hook_cmd(), 'timeout': 5, 'async': True}]}
            if ev in MATCHER_EVENTS:
                g = {'matcher': '*', **g}
            hooks.setdefault(ev, []).append(g)
    if not hooks:
        s.pop('hooks', None)
    return s


def main():
    ap = argparse.ArgumentParser(description='安装 / 卸载 Claude 桌宠的 Claude Code 钩子')
    ap.add_argument('--settings', help='settings.json 路径（默认 ~/.claude/settings.json）')
    ap.add_argument('--uninstall', action='store_true', help='移除桌宠钩子')
    ap.add_argument('--skip-download', action='store_true', help='不下载动画素材')
    ap.add_argument('--dry-run', action='store_true', help='只打印将写入的内容，不改文件')
    a = ap.parse_args()

    path = settings_path(a.settings)
    s = {}
    if os.path.exists(path):
        try:
            with open(path, encoding='utf-8-sig') as f:
                s = json.load(f)
        except ValueError as e:
            print('settings.json 不是合法 JSON，先手动修好再装：%s\n%s' % (path, e))
            return 1
    new = merge(s, a.uninstall)

    if a.dry_run:
        print('# [dry-run] 将写入：%s' % path)
        print(json.dumps(new, ensure_ascii=False, indent=2))
        if not a.uninstall and not a.skip_download:
            print('# [dry-run] 然后会运行：%s -I "%s"' % (sys.executable, os.path.join(HERE, 'fetch_pack.py')))
        return 0

    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        bak = path + '.bak_before_pet_' + time.strftime('%Y%m%d-%H%M%S')
        shutil.copy2(path, bak)
        print('已备份：', bak)
    tmp = path + '.pet_tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(new, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)
    print(('已移除' if a.uninstall else '已添加') + '桌宠钩子：', path)
    if a.uninstall:
        return 0

    if not a.skip_download:
        print('下载动画素材……')
        subprocess.run([sys.executable, '-I', os.path.join(HERE, 'fetch_pack.py')], check=False)

    print('完成。双击 start_pet.bat 启动；之后新开的 Claude Code 会话就会驱动她'
          '（已经开着的会话要重开一次才会读到新钩子）。')
    return 0


if __name__ == '__main__':
    sys.exit(main())

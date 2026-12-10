"""从原作者仓库 hunmer/aboutme-pets 下载桌宠要用的动画素材（逐动作的 WebP 精灵图）。

用法：
    python fetch_pack.py            下载 Claude 娘（109 个动作，约 200 MB）
    python fetch_pack.py gemini     另外下载 Gemini 娘皮肤（可选，右键「形象」里切换）

素材来源：https://github.com/hunmer/aboutme-pets （角色基础立绘来自 https://github.com/lokicorvus/crosspet）
素材许可：CC BY-NC-SA 4.0（署名、非商业性使用、相同方式共享）。素材不在本项目的 MIT 许可范围内，
下载下来只供个人使用；公开二创请署名原仓库并遵守其许可。
下载到 <程序目录>\\pack\\<角色>，可用环境变量 CLAUDE_PET_PACK_DIR 改。已下载的文件会跳过，断了重跑即可。
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)            # python -I 不会自动把脚本目录加进 sys.path
import pack as _pack                # noqa: E402

CHAR = sys.argv[1] if len(sys.argv) > 1 else 'claude'
BASE = f'https://raw.githubusercontent.com/hunmer/aboutme-pets/main/pets/{CHAR}/'
OUT = _pack.pack_dir(CHAR)
WANT = _pack.all_wanted(CHAR)       # 桌宠可能用到的全部动作（见 pack.py）


def get(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return False
    req = urllib.request.Request(url, headers={'User-Agent': 'claude-pet-fetch'})
    with urllib.request.urlopen(req, timeout=120) as r, open(path + '.part', 'wb') as f:
        f.write(r.read())
    os.replace(path + '.part', path)
    return True


def main():
    if CHAR not in _pack.CHARS:
        print('不认识的角色：%s（可选：%s）' % (CHAR, ', '.join(_pack.CHARS)))
        return 2
    print('素材来自 hunmer/aboutme-pets（CC BY-NC-SA 4.0，非商用、署名、相同方式共享）')
    print('下载到', OUT)
    os.makedirs(os.path.join(OUT, 'spritesheet'), exist_ok=True)
    for name in ('manifest.json', 'actions.json'):
        get(BASE + name, os.path.join(OUT, name))
    with open(os.path.join(OUT, 'actions.json'), encoding='utf-8') as f:
        actions = json.load(f)['animations']
    by_id = {a['id']: a for a in actions}
    missing = [w for w in WANT if w not in by_id]
    if missing:
        print('包里没有（跳过）:', missing)

    def one(w):                                     # 8 路并行下载，单个失败不影响其它
        a = by_id[w]
        rel = a['sources']['webp']
        dst = os.path.join(OUT, rel.replace('/', os.sep))
        try:
            new = get(BASE + urllib.parse.quote(rel), dst)
            print(('下载 ' if new else '已有 ') + w, os.path.getsize(dst) // 1024, 'KB', flush=True)
            return a
        except Exception as e:
            print('失败', w, e, flush=True)
            return None
    with ThreadPoolExecutor(8) as ex:
        keep = [a for a in ex.map(one, [w for w in WANT if w in by_id]) if a]
    with open(os.path.join(OUT, 'used_actions.json'), 'w', encoding='utf-8') as f:
        json.dump({'animations': keep}, f, ensure_ascii=False, indent=1)
    failed = len([w for w in WANT if w in by_id]) - len(keep)
    print('完成：%d 个动作可用%s' % (len(keep), '，%d 个失败（重跑一次会补下）' % failed if failed else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())

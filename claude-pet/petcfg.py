"""路径配置：全部可以用环境变量改，默认值适合普通 Windows 用户。

- CLAUDE_PET_DATA        运行数据目录（status.json、config.json、日志），默认 %LOCALAPPDATA%\\ClaudePet
- CLAUDE_PET_PACK_DIR    动画包目录（fetch_pack.py 下载到这里），默认 <程序目录>\\pack
- CLAUDE_PET_ASSETS_DIR  可选的半身立绘目录（<角色>_bust.png），默认 <程序目录>\\assets

注意：pet_hook.py 为了能用 python -I 独立运行，自己重复了 CLAUDE_PET_DATA 的逻辑，改这里时一起改。
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get('CLAUDE_PET_DATA') or os.path.join(
    os.environ.get('LOCALAPPDATA') or os.path.expanduser('~'), 'ClaudePet')
PACK_ROOT = os.environ.get('CLAUDE_PET_PACK_DIR') or os.path.join(HERE, 'pack')
ASSETS = os.environ.get('CLAUDE_PET_ASSETS_DIR') or os.path.join(HERE, 'assets')

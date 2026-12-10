# Claude 桌宠（claude-pet）

一只住在 Windows 任务栏上的 Q 版 Claude 娘。她平时在任务栏上溜达、发呆、转笔、吃 Token；
你在 [Claude Code](https://docs.claude.com/en/docs/claude-code/overview) 里干活时，她通过 Claude Code 的 **hooks（钩子）** 实时知道会话在干什么，
跟着做动作：你发消息她开始思考，Claude 改代码她就埋头写代码，要你确认权限时她跳起来挥手，做完了她雀跃庆祝。

> Claude 是 Anthropic 的商标。本项目是粉丝作品，与 Anthropic 无关，未获其认可或赞助。

![截图占位](docs/screenshot.png)
<!-- 截图占位：自己截一张放到 docs/screenshot.png。注意截图里的角色素材按 CC BY-NC-SA 4.0 授权，公开时要署名。 -->

## 她会做什么

| Claude Code 在做什么 | 桌宠 |
|---|---|
| 闲着 | 待机呼吸，偶尔走几步（螃蟹走路），每隔一两分钟随机做个小动作（转笔、抖腿、吃 Token、撸猫…），按季节/时间还有应景动作 |
| 你刚发了消息 | 思考冒泡，脚下发光，气泡「思考中…」 |
| 改代码 / 看文件 / 跑命令 / 上网 / 派子代理 | 写代码 / 清点归档 / 忙碌点按 / 轻快记录 / 深度思考碎碎念，气泡写着在干什么 |
| 要你确认权限、在等你回复 | 元气挥手，跳一下，「叮」一声，自己弹到最前面：「要你确认一下！」 |
| 做完一轮 | 雀跃庆祝，「叮」一声：「做完啦～」 |
| 出错（API 报错等） | 垂头叹气冒汗 |
| 10 分钟没动静 | 打个哈欠，然后小憩，冒 z z z |

| 你对她做什么 | 她的反应 |
|---|---|
| 单击 | 点头、脸、手、头发、裙子、脚，各有不同的动作和台词；连戳会生气 |
| 拖起来 | 悬空挣扎；松手会掉回任务栏 |
| 右键 | 来个才艺、大小（小/中/大）、形象、闲着时到处走、总在最前、有事时跳出来提醒、全屏时自动躲开、显示气泡、提示音、开机自启、现在的状态、回到右下角、暂时藏起来、退出 |
| Ctrl+Alt+Q | 叫她出来（藏起来了、跑到屏幕外了都能叫回来） |
| 托盘图标 | 同样能叫出来、藏起来、换角色、退出 |

前台是全屏程序（游戏、视频、PPT 放映）时她会自动躲起来，退出全屏再出来。

## 部署教程

### 1. 准备环境

- Windows 10 / 11（用了 Win32 分层窗口，不支持 macOS / Linux）
- Python 3.9 及以上（[python.org](https://www.python.org/downloads/) 安装时勾选 **Add python.exe to PATH**；自带 tkinter 即可）
- 已经装好并能正常使用的 Claude Code

### 2. 下载代码、装依赖

把本仓库下载/解压到一个固定的位置（比如 `C:\Tools\claude-pet`，之后别再挪，钩子里写的是绝对路径），然后在这个目录里：

```bat
pip install -r requirements.txt
```

依赖只有两个：`Pillow`（画图）和 `pystray`（托盘图标，没装也能跑，只是没有托盘图标）。

### 3. 一键安装（推荐）

```bat
python install.py --dry-run     先看看会往 settings.json 里写什么（不改任何文件）
python install.py               正式安装：合并钩子 + 下载动画素材
```

`install.py` 做两件事：

1. 把桌宠钩子**合并**进 `~/.claude/settings.json`（即 `%USERPROFILE%\.claude\settings.json`；设置了 `CLAUDE_CONFIG_DIR` 的话用那里的）。
   写之前先备份成 `settings.json.bak_before_pet_<时间>`；你原有的设置和别的钩子都保留，重复运行也不会重复添加。
2. 运行 `fetch_pack.py`，从原作者仓库下载 Claude 娘动画素材（109 个动作，约 200 MB），放到 `pack\claude`。

其它参数：`--skip-download` 只装钩子；`--settings 路径` 指定别的 settings.json（比如项目级 `.claude/settings.json`）；`--uninstall` 移除钩子。

### 3'. 手动配置钩子（不想用 install.py 的话）

打开 `%USERPROFILE%\.claude\settings.json`，把下面的 `hooks` 合并进去（已有 `hooks` 的话，把每个事件的数组项追加进去，别整个覆盖）。
把 `C:/path/to/claude-pet` 换成你的实际路径，路径里用正斜杠 `/`；`pythonw` 不在 PATH 里的话写成完整路径，例如 `C:/Python312/pythonw.exe`。
仓库里的 `hooks.example.json` 是同样的内容。

```json
{
  "hooks": {
    "UserPromptSubmit": [
      { "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "PreToolUse": [
      { "matcher": "*", "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "PostToolUse": [
      { "matcher": "*", "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "Notification": [
      { "matcher": "*", "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "Stop": [
      { "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "StopFailure": [
      { "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "SessionStart": [
      { "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ],
    "SessionEnd": [
      { "hooks": [{ "type": "command", "command": "pythonw -I \"C:/path/to/claude-pet/pet_hook.py\"", "timeout": 5, "async": true }] }
    ]
  }
}
```

然后单独下载素材：

```bat
python fetch_pack.py            Claude 娘（必需，没有的话会用一个手绘的简陋小人顶替）
python fetch_pack.py gemini     Gemini 娘皮肤（可选，下载后右键「形象」里能切换）
```

下载中断了重跑即可，已下载的文件会跳过。

各事件的用途：

| 事件 | 桌宠拿它做什么 |
|---|---|
| `UserPromptSubmit` | 你发了消息 → 思考中 |
| `PreToolUse` | 要用某个工具 → 显示在干什么（按工具名选动作） |
| `PostToolUse` | 工具用完 → 回到思考中 |
| `Notification` | 要你确认权限 → 挥手提醒（「闲置太久」那种提醒会被忽略） |
| `Stop` | 一轮做完 → 庆祝 |
| `StopFailure` | 因 API 错误中断 → 叹气 |
| `SessionStart` / `SessionEnd` | 会话开始打招呼 / 会话结束从列表里移除 |

钩子脚本 `pet_hook.py` 只做一件事：把状态写进 `%LOCALAPPDATA%\ClaudePet\status.json`，然后退出 0。它不联网、不读你的代码，任何异常都静默吞掉，不会影响 Claude Code。

### 4. 启动

双击 `start_pet.bat`（用 `pythonw` 启动，没有黑框）。或者命令行：`pythonw pet.py`。

已经开着的 Claude Code 会话不会读到新钩子，**重开一次 Claude Code** 后她就会跟着动了。
再启动一次 `pet.py` 不会开出第二只，而是把已有的那只叫出来。

### 5. 开机自启

右键她 →「开机自启」。会在「启动」文件夹放一个 `ClaudePet.vbs`（`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`），再点一次就删掉。

### 6. 多个会话同时开

所有会话都往同一个 `status.json` 里写（按 session_id 分开记），桌宠显示**最需要你的那个**：

等你确认 > 出错 > 干活中 > 思考中 > 刚开工 / 做完

超过 15 分钟没动静的会话不算（多半已经关了）；最多记最近 20 个会话。

如果你有些会话不想让她跟着动（比如后台跑的自动化脚本也在用 Claude Code），设置环境变量
`CLAUDE_PET_IGNORE_CWD`，逗号分隔的关键词，工作目录里含这些词的会话会被忽略：

```bat
setx CLAUDE_PET_IGNORE_CWD "my-bot,nightly-job"
```

### 7. 卸载

1. 右键 → 退出；如果开了开机自启，先把「开机自启」关掉。
2. `python install.py --uninstall`（只删桌宠那几条钩子，其余设置保留；也可以手动删，或用备份的 `settings.json.bak_before_pet_*` 还原）。
3. 删掉程序目录和 `%LOCALAPPDATA%\ClaudePet`（位置、大小等设置和状态文件）。

## 配置项（环境变量）

| 变量 | 默认值 | 作用 |
|---|---|---|
| `CLAUDE_PET_DATA` | `%LOCALAPPDATA%\ClaudePet` | 状态文件、设置、错误日志放哪。**钩子和桌宠要看到同一个值**，改了要用 `setx` 设成用户环境变量 |
| `CLAUDE_PET_PACK_DIR` | `<程序目录>\pack` | 动画素材目录 |
| `CLAUDE_PET_ASSETS_DIR` | `<程序目录>\assets` | 可选半身立绘目录 |
| `CLAUDE_PET_IGNORE_CWD` | 空 | 见上面「多个会话同时开」 |

## 文件说明

| 文件 | 作用 |
|---|---|
| `pet.py` | 桌宠本体（tkinter + Win32 分层窗口逐像素透明） |
| `pet_hook.py` | Claude Code 钩子，写 `status.json` |
| `pack.py` | 动画包加载：按需解码 WebP 精灵图、裁切、缩放、缓存；动作映射、点击部位 |
| `chibi.py` | 没有动画包时的兜底：用 PIL 画的 Q 版小人 |
| `fetch_pack.py` | 从原作者仓库下载动画素材 |
| `install.py` | 合并钩子到 `~/.claude/settings.json`（支持 `--dry-run` / `--uninstall`） |
| `petcfg.py` | 路径配置 |
| `start_pet.bat` | 无黑框启动 |
| `hooks.example.json` | 手动配置用的钩子示例 |

## 常见问题

**她一直不动 / 不跟着 Claude Code 变？**
1. 改完 settings.json 后要重开 Claude Code。
2. 在 Claude Code 里输入 `/hooks` 看看桌宠钩子有没有被加载。
3. 看 `%LOCALAPPDATA%\ClaudePet\status.json` 有没有在更新。没有的话，在命令行手动跑一下钩子里那条命令（把 `pythonw` 换成 `python`）看报错，最常见的是 `pythonw` 不在 PATH 里，改成完整路径即可。
4. 设置了 `CLAUDE_PET_DATA` 的话，确认 Claude Code 和桌宠两边都看得到这个环境变量。

**Claude Code 提示 settings.json 里有不认识的字段 / 事件？**
旧版本可能不认识 `async` 字段或 `StopFailure` 事件，删掉对应的那一行 / 那一段即可，其它不受影响。

**为什么是个简陋的手绘小人？**
动画素材没下载好。运行 `python fetch_pack.py`，看输出里有没有失败的动作（网络问题重跑即可）。国内网络访问 `raw.githubusercontent.com` 不稳定时可能需要代理。

**中文显示成方块？**
默认用系统的微软雅黑（`C:\Windows\Fonts\msyh.ttc`），找不到时依次试黑体、宋体。

**会不会很吃资源？**
画面没变化时不重画；动画帧按需解码，只缓存最近几个动作。内存主要花在解码后的动画帧上，按帧大小估算中号在一两百 MB 量级，选「小」会少一些。

**弹出来挡住我了？**
右键关掉「有事时跳出来提醒」或「总在最前」；或者右键 / 托盘菜单选「暂时藏起来」，要用时按 Ctrl+Alt+Q 叫回。

**错误日志在哪？**
`%LOCALAPPDATA%\ClaudePet\pet_error.log`。

## 素材署名与许可

**本仓库不包含任何美术素材**，代码之外的东西都需要你自己下载或准备：

- **Q 版动画（Claude 娘 / Gemini 娘）**：来自 [hunmer/aboutme-pets](https://github.com/hunmer/aboutme-pets)，
  角色基础立绘来自 [lokicorvus/crosspet](https://github.com/lokicorvus/crosspet)，按
  [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/deed.zh-hans) 授权：**署名、非商业性使用、相同方式共享**。
  `fetch_pack.py` 直接从原作者仓库下载，具体许可以原仓库说明为准。请不要把下载下来的素材打包再分发或商用；公开展示（截图、视频）请注明来源。
- **手绘兜底小人**（`chibi.py`）：本项目代码绘制，配色参考了 Claude 娘的常见形象。
- **半身立绘**：不提供。想用的话自己放透明 PNG 到 `assets/claude_bust.png`（见 `assets/README.md`），请只使用你有权使用的图片。

感谢以上作者的素材，没有它们就没有这只会动的桌宠。

## 许可

代码以 [MIT](LICENSE) 许可发布，版权人 claude-pet contributors。MIT 只覆盖代码，**不覆盖任何美术素材**，素材各按原许可。

Claude 是 Anthropic 的商标。本项目为粉丝作品，与 Anthropic 无关。

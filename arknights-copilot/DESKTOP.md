# 小白方舟助手 · 桌面版 1.0.2

[下载 Windows x64 便携包](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/arknights-desktop-v1.0.2/XiaobaiArk-v1.0.2-windows-x64.zip) · [发布记录和校验文件](https://github.com/moyifeiyuan/ai-automation-kit/releases/tag/arknights-desktop-v1.0.2)

你提供 API Key，助手在电脑上预检作业，模型从合格的候选中推荐一份并提示风险。你可以改选或直接手动挑选。确认开战后，部署、技能、后备判断与结算均由本机处理。战斗期间不会继续向大模型发请求。

## 已装旧版怎么更新

- **1.0.0 用户**只需下载 [1.0.2 小补丁](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/arknights-desktop-v1.0.2/XiaobaiArk-v1.0.2-patch-windows-x64.zip)。先关闭助手，备份旧的 `XiaobaiArk.exe`，将补丁**解压到旧 EXE 所在文件夹**，同名文件选替换，保留原来的 `_internal`。不要单独运行补丁里的 EXE。重新打开后，左下角应显示 v1.0.2。
- **1.0.1 及以后**点左下角 **检查更新**。看到新版本号和大小后再决定是否安装。程序只检查本仓库中方舟助手的稳定版，不在后台轮询。校验通过后替换程序和说明文件，窗口会关闭。请重新双击原位置的 `XiaobaiArk.exe`。
- 程序内更新会在安装目录创建 `rollback-v旧版本号-…`，需要回退时退出助手，将该目录内的文件复制回上一级并替换。同一份运行库可以保留。设备设置、干员库和战斗记录不在安装目录，更新无需重扫。每次启动仍需自行填写密钥。
- 程序通过 [GitHub Releases](https://docs.github.com/en/rest/releases/releases) 查询版本，核对[发布附件](https://docs.github.com/en/rest/releases/assets)提供的 SHA-256、字节数、文件清单和本机运行库。缺少补丁或运行库变化时，按提示下载完整包并解压到新目录，保留原目录方便回退。校验失败时不要强制覆盖。
- 检查时只请求公开发布信息，不需要 GitHub 登录，不向模型发送数据。网络不可用时仍可继续使用已有版本。程序没有代码签名，请从此仓库下载。

## 1.0.2 自动识别设备

- 每次启动后首次进入 **本机设备**，助手会查找常用安装位置及 `MAA_DIR`，读取 MAA 当前配置中的 ADB 路径和本机地址，并向已运行的本机 ADB 服务查询在线设备。识别时不会启动找到的程序、连接模拟器或操作游戏。
- 只有一个候选地址时自动填入。多个候选地址时，请从下拉框选择。已有设备设置会优先保留。更换模拟器后可点 **自动识别** 刷新，核对后点 **保存设备**。
- 未识别到 MAA 或找到多个安装目录时，手动选择可信目录再点 **自动识别**。没有地址时，先打开模拟器并在 MAA 中连接一次，或手填 `127.0.0.1:端口`。只有配置、没有在线设备时，显示的地址尚未验证在线。

## 1.0.1 的其他修复

- 按现有干员和练度给每个备选组选出一人，避免重复占位。预检副本、编队展示和模型统计使用相同人选，原作业保持不变。专精、潜能、模组等无法核实的条件会标出。
- 拦截错误技能编号和无效部署坐标。扫描和作战前检查官服游戏是否在前台。
- 改关卡、模式、设备或后备后清除旧预检。改模型或偏好后清除旧建议。点 **停止等待** 可放弃本次模型回复，已发出的请求可能照常计费。

## 先用示例试一下

1. 从 Releases 下载上面的 ZIP，全部解压。保留同目录的 `_internal` 文件夹，双击 **XiaobaiArk.exe**。Windows x64 便携版已包含 Python 和文字识别运行环境。
2. 进入 **模型服务**，点选 DeepSeek、Kimi 或 Qwen。核对地址后粘贴自己开放平台的 API Key。聊天应用的登录密码不适用。
3. 点 **读取模型** 选择有权限的对话模型，也可以直接输入模型 ID。点 **测试连接**，确认服务能返回文本。
4. 返回 **单关作战**，点 **试用示例**，选偏好，点 **AI 推荐**。两份虚拟作业可以体验整个比较过程，无需 MAA、游戏账号或模拟器。示例模式无法开战。

**API 服务可能计费。** 读取模型会向界面显示的地址提交鉴权信息。测试连接会发一条短消息，推荐会发一条带数字摘要的提示。每次都需确认。请只填你信任的地址，切换服务或修改地址会清空旧密钥。软件没有内置可共享的 API 额度。

## 服务商

| 快捷入口 | 默认 API 地址 | 说明 |
|---|---|---|
| [DeepSeek](https://api-docs.deepseek.com/zh-cn/quick_start/your_first_api_call/) | `https://api.deepseek.com` | 默认使用官方对话端点 |
| [Kimi](https://platform.moonshot.cn/docs/guide/start-using-kimi-api) | `https://api.moonshot.cn/v1` | 月之暗面国内开放平台。海外用户按控制台改地址 |
| [Qwen · 通义千问](https://help.aliyun.com/zh/model-studio/qwen-api-via-openai-chat-completions/) | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 阿里云百炼北京地域。其他地域或专属业务空间请填本人对应的完整兼容地址，参见[接入域名](https://help.aliyun.com/zh/model-studio/beijing-access-information) |

DeepSeek、Kimi 和 Qwen 预设默认勾选「直连模型服务」。该选项只影响助手的模型请求，不改系统设置。如果网络需要 HTTP 代理，取消勾选再测试。预设模型 ID 可能因账号或时间变化。读取列表后请选择可以处理纯文本的对话模型。遇到 401 先核对平台、密钥和地域，404 核对模型及路径，429 核对额度与限流。部分网关未实现模型列表，手填后直接测试即可。

下拉框还支持 [OpenAI Chat Completions](https://platform.openai.com/docs/api-reference/chat/create)、[Claude Messages](https://platform.claude.com/docs/en/api/messages)、[Gemini generateContent](https://ai.google.dev/gemini-api/docs/text-generation) 和自定义兼容接口。自定义接口请填写含版本号的基础地址或完整 API 端点。远程地址需要 HTTPS，本机回环可以用 HTTP 和空密钥。请求不跟随跳转。当前只支持非流式文本响应。

## 用自己的账号

1. 准备 64 位 Windows 版 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights) 及其资源、ADB 和国服简体中文 16∶9 模拟器。先在 MAA 核实连接，再关闭会同时控制模拟器的其他程序。
2. 在 **本机设备** 核对识别出的 MAA 目录包含 `MaaCore.dll` 和 `resource` 且来源可信，点 **离线自检**。桌面版直接调用本机动态库，无需单独下载 Python 绑定。
3. 核对 `adb.exe` 和模拟器地址，多开时选中目标实例。游戏停在首页时点 **扫描干员**，或选择已由命令行版生成的 `operbox.json`，点击 **保存设备**。换号或养成后重新扫描。
4. 在 **单关作战** 输入关卡、模式，点击 **查作业站**，或用 **导入 JSON** 多选完整作业。查作业站会联网查询关卡和作业编号。每轮最多检查 12 份，去重后最多展示 5 份。导入文件只做本地预检。
5. 核对作者说明、候选阵容、技能、模组和难度。**查看作业** 可以读本次作业副本。需要模型帮忙时再点 **AI 推荐**。模型只能给出候选序号、理由和注意事项，无法提交新作业、坐标或命令。候选只有一份时可以跳过推荐。
6. 下表列出开战前需要停留的界面。选定候选再点 **开始一局**，阅读确认框后决定是否执行。软件不会自动重开、升级干员、借助战或主动补理智。

| 模式 | 开始前停在 | 资源和编队 |
|---|---|---|
| 普通演习 | 对应关卡的演习编队页 | 先手动配队，可能消耗演习券 |
| 普通实战、突袭实战 | 对应模式编队页 | 先手动配队，实战消耗理智 |
| 险地首通 | 尚未通关的红色险地详情页 | 操作第四队并消耗理智，核对首通标记 |

普通和突袭编队页只能核对模式，请自行确认关卡号。险地作业仍需核对作者是否适配险地。自动化存在账号、资源消耗和识别失误风险，遵守游戏及服务条款。停止本地任务会结束本次工作进程，请接管模拟器，已发生的操作无法撤销。

## 预防补位

在 **预防补位** 填写需要的后备首次部署费用，留空的干员不参与。修改后重新预检。仅支持第 17 章的 8 个指定险地关卡，具体条件见 [预防补位说明](ASSIST.md)。**只观察补位也会执行主作业实战**，只想离线看效果请用试用示例。17-8 路障作业另见 [第三期说明](EP03.md)。

## 数据和验证范围

- 大模型只收到关卡、模式、偏好、候选编号和各项计数，包括人数、动作数、练度提醒、治疗和重装人数。完整作业、干员名、设备路径、个人截图和日志不发给模型。模型拿不到地图和实际站位，推荐不能保证三星。
- API Key 只供当前窗口调用，不写配置、命令行或任务文件。桌面版的设备设置、干员库和运行记录保存在 `%LOCALAPPDATA%\XiaobaiArk`。请勿公开该目录。
- 1.0.0 用 DeepSeek 官方接口完成了模型列表读取和虚拟作业推荐，Kimi、Qwen 使用本地模拟响应验证。另用本机 MaaCore 预检了作业，1.0.1 复测了模拟接口、离线预检和升级回退，未用桌面版执行实战。API 返回格式不合规时可手动选择。
- 本工具与游戏、MAA 和模型服务商均无隶属关系。便携包不附带游戏、MAA、ADB 或社区作业。文字识别使用 [RapidOCR](https://github.com/RapidAI/RapidOCR) 和 PP-OCR 模型，采用 Apache-2.0，依赖许可见 `licenses`。

## 从源码运行与打包

以下命令从本目录执行。构建会生成完整包和补丁，均带 SHA-256 文件。运行库改变时只发布完整包。推荐使用 64 位 Windows Python 3.13 的独立环境，构建目录请使用新路径。

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements-desktop.txt
& $py -I -X utf8 -m unittest discover -s . -p 'test*.py'
& $py -I -X utf8 ark_desktop.py
& $py -I -X utf8 build_desktop.py .\build-desktop
```

若 Windows Python 3.13 的虚拟环境找不到 Tcl，请把当前终端的 `TCL_LIBRARY` 与 `TK_LIBRARY` 分别指向基础 Python 安装目录下的 `tcl\tcl8.6`、`tcl\tk8.6`。发布的便携包已包含这些文件。

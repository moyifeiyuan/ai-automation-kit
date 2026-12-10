# proteus-auto-mcp：让 AI 在 Proteus 9.1 里自己画图、自己仿真

一句话：给 AI（Claude Code / Trae / Claude Desktop / Cursor 等）用的 MCP 服务器，输入"器件清单 + 网表"，它在 Proteus 里自动画出原理图、校验网表、运行仿真并读回各元件的电压/电流/逻辑电平。

- 用的是 Proteus **真实库器件**（符号、动画、仿真模型都是库里原装的），自动布局、自动连线，存成普通 `.pdsprj`，可以直接用 Proteus 打开继续改。
- 用 Proteus 自己编译出的网表逐网校验，画错了会告诉 AI 哪一网断开、哪两网短路。
- **全程后台运行**：不抢前台窗口、不发按键、不弹对话框，你可以照常用电脑。

Proteus 9 自带的 ProPilot MCP（`Tools/MCP/Proteus MCP Extension.mcpb`）只能**读**原理图、读仿真结果，不能放元件、不能连线，也不能启动仿真。本工具补齐了这些能力，同时把原生的 37 个工具原样透传，所以**只需配置这一个 MCP 服务器**。

> 使用前请先阅读文末的[免责声明](#免责声明)。

## 实测结果

| 电路 | 网表校验 | 仿真 |
|---|---|---|
| 电池 + 分压 + LED | 4/4 | 分压 3.836 V（理论 12×4.7/14.7）；LED 2.227 V / 9.77 mA |
| NE555 无稳态闪烁（+5V 电源轨，无电池） | 7/7 | CV = 3.333 V（2/3 Vcc），电容在 1/3~2/3 Vcc 间振荡 |
| 555 + 2N2222 驱动 LED + 电感 + 续流二极管 | 9/9 | 三极管随 555 输出导通/截止 |
| AT89C52 + DS18B20 + 4 位数码管 + L9110 电机（47 个元件，A3 图纸） | 46/46 | 数码管显示实测温度，风扇与 LED 随温度按设计动作 |

建图耗时：约 5~8 秒（Proteus 已启动时）。

## 工作原理（逆向得到的关键事实）

1. **画图**：Proteus 的 `IMPORTER.dll` 有一个未公开的 "PDIF PROJECT 1.0" 文本格式工程导入器（File → Import ECAD Files）。反汇编它的解析器还原出语法（`library / design / module "ROOT" / circuit / element / net / wire / connector / junction`），本工具生成这种文件再让 Proteus 导入。
2. **真实库器件**：PDIF 里不定义任何器件，`element` 直接写库器件名，导入器会从系统库里按名字放置——符号、动画（LED 亮灭、数码管、电机、按键）和仿真模型都是库里原装的。元件属性（阻值、固件路径等）与库默认值合并。
3. **引脚坐标**：直接解析 `Library\*.LIB` 二进制库（约 3.7 万个器件）得到每个引脚的位置、方向、长度，导线端点才能精确落在引脚上。同名器件存在于多个库时，Proteus 选**时间戳最新**的那个（实验验证），索引按同样规则选取。
4. **后台执行**：用 Frida 在 Proteus 进程内挂一个代理（`agent.py`）：
   - 在界面线程上直接调用内部命令（打开/保存/关闭工程、运行/暂停/停止仿真、导入 PDIF）；
   - 文件对话框（`QFileDialog`）和提示框（`ErrorHandling::alert`）在进程内被应答，不显示窗口；
   - 屏蔽 Proteus 的 `SetForegroundWindow`，保证不抢焦点。
5. **导入器缺陷修复**：导入器把元件属性写到 `{*COMPONENT}` 子节下，仿真会报 "No model specified"；代理在导入时把该调用的节名改为空，属性即按正常格式写入。
6. **图纸尺寸**：图形自动居中，A4 放不下时选 A3/A2/…；尺寸存在工程文件里（设计头部的规格索引字节 + 两组宽高整数，以及每张图纸头部的宽高），存盘后做等长修改并清掉旧的视图缓存。
7. **启用原生 MCP**：写注册表 `PROPILOT\MCP Configuration\enabled=true` 并用内部命令显示 ProPilot 面板，原生服务器即在 8001 端口启动。
8. **校验**：用原生 `schematic_get_netlist` 读回 Proteus 编译出的网表，逐网比对，报告断开/短路。

## 部署教程

### 1. 环境要求

| 项目 | 要求 |
|---|---|
| 操作系统 | Windows 10 / 11（64 位） |
| Python | 3.10 及以上，安装时勾选 "Add python.exe to PATH" |
| Proteus | **正版** Proteus 9.1 SP2（Build 42460），需自行购买授权并安装 |
| 网络 | 首次安装需要联网下载 Python 依赖（pywinauto、requests、pillow、frida） |

本工具按地址调用 Proteus 的内部函数，**只支持 9.1 SP2 Build 42460 这一个版本**。安装脚本和运行时都会比对 `PDS.exe`、`IMPORTER.dll` 等文件大小，版本不符会拒绝运行（不会去碰你的 Proteus）。版本号可在 Proteus 菜单 Help → About 里看到。

### 2. 下载解压

下载 `proteus-auto-mcp_v1.1.zip`，解压到一个**路径不含中文和空格**的位置，例如 `D:\proteus-auto-mcp`。下文用 `<安装目录>` 指代它。

本包只含本项目自己写的 Python 代码和文档，**不含任何 Proteus 文件、DLL 或器件库数据**。

### 3. 运行 install.bat

双击 `<安装目录>\install.bat`，它会：

1. 在安装目录下创建虚拟环境 `.venv` 并安装依赖；
2. 自动寻找 `PDS.exe` 和器件库目录（默认位置是 `C:\Program Files (x86)\Labcenter Electronics\Proteus 9 Professional\BIN\PDS.EXE` 和 `C:\ProgramData\Labcenter Electronics\Proteus 9 Professional\LIBRARY`），找到后回车确认，找不到会让你手动输入；
3. 把路径写进 `config.json`（格式见 `config.example.json`）；
4. 检查 Proteus 版本；
5. **扫描你本机的 Proteus 器件库，生成 `device_index.json`**（约 15 秒，几十 MB。这个索引只在你本机生成和使用，本包不附带）；
6. 打印接入命令，并生成 `mcp_config.json`。

路径也可以用环境变量覆盖（优先级高于 `config.json`）：

| 变量 | 含义 |
|---|---|
| `PROTEUS_PDS` | `PDS.exe` 的完整路径 |
| `PROTEUS_LIBRARY` | 器件库目录，多个用 `;` 分隔 |
| `PROTEUS_NATIVE_URL` | Proteus 原生 MCP 地址，默认 `http://127.0.0.1:8001/mcp` |

### 4. 接入 AI 客户端

下面的 `<安装目录>` 换成你的实际路径。JSON 里的反斜杠要写成 `\\`，或者直接用正斜杠 `/`。

**Claude Code**（命令行执行一次）：

```bat
claude mcp add proteus-auto -- "<安装目录>\.venv\Scripts\python.exe" "<安装目录>\server.py"
```

加 `--scope user` 可在所有项目里使用。执行 `claude mcp list` 能看到 `proteus-auto ... Connected` 即可。

**Claude Desktop**：编辑 `%APPDATA%\Claude\claude_desktop_config.json`（菜单 Settings → Developer → Edit Config）：

```json
{
  "mcpServers": {
    "proteus-auto": {
      "command": "D:/proteus-auto-mcp/.venv/Scripts/python.exe",
      "args": ["D:/proteus-auto-mcp/server.py"]
    }
  }
}
```

保存后完全退出并重启 Claude Desktop。

**Trae**：AI 对话框右上角设置 → MCP → 添加 → 手动添加，粘贴 `mcp_config.json` 的内容（格式同上）。可以把 `TRAE_使用说明.md` 的内容放进 Trae 的规则/智能体提示词里，AI 会按固定流程调用工具。

**Cursor**：Settings → MCP → Add new global MCP server，或直接编辑 `%USERPROFILE%\.cursor\mcp.json`，内容同上。

本服务器已透传 Proteus 原生 MCP 的全部工具，**不要再同时配置官方的 Proteus MCP 扩展**，否则会出现重名工具。

### 5. 验证安装

不接 AI 也可以先跑一个例子（在安装目录下打开命令行）：

```bat
.venv\Scripts\python examples\run_example.py
```

它会启动 Proteus（如未运行），画一个 NE555 闪烁电路，存到 `examples\output\blink555.pdsprj`，仿真 3 秒并打印各元件状态。看到"网表校验"里 `nets_ok` 等于 `nets_checked` 就说明一切正常。

接入 AI 后，可以直接说："用 proteus-auto 画一个 NE555 驱动 LED 闪烁的电路，存到 D:/proteus_work/blink.pdsprj，仿真 2 秒告诉我电容电压。"

### 6. 常见问题

**提示版本不符 / "This tool only supports Proteus 9.1 SP2 (Build 42460)"**
你的 Proteus 不是这个版本（哪怕是 9.1 的其它 SP 也不行）。本工具调用的是内部函数地址，换版本地址就变了，强行运行会让 Proteus 崩溃，所以直接拒绝。只能安装对应版本，或者等待适配。

**路径含中文**
安装目录、工程路径请尽量只用英文、数字和下划线。部分 Windows 环境下 bat 脚本、Frida 注入对中文路径支持不好；电路标题、位号、网络名也必须是 ASCII（Proteus 的导入器不支持其它字符）。

**Frida 被杀毒软件拦截 / 报毒**
本工具用 Frida 往 Proteus 进程里注入代理脚本，这种行为和部分恶意软件相似，360、火绒、Windows Defender 可能拦截或删除 `frida` 包里的文件。请把 `<安装目录>\.venv` 加入信任/排除列表后重新运行 `install.bat`。如果不放心，可以先审阅 `agent.py`（进程内代理的全部代码）。

**端口 8001 被占用 / 原生工具调不通**
Proteus 原生 MCP 默认监听 `127.0.0.1:8001`。用 `netstat -ano | findstr 8001` 查看占用者；如需换端口，修改注册表 `HKEY_CURRENT_USER\Software\Labcenter Electronics\Proteus 9 Professional\PROPILOT\MCP Configuration` 下的 `port`（本工具只在该值不存在时才写入 8001），并设置环境变量 `PROTEUS_NATIVE_URL=http://127.0.0.1:<新端口>/mcp`，重启 Proteus 和 AI 客户端。

**找不到 Proteus / 找不到器件库**
重新运行 `install.bat` 手动输入路径，或设置 `PROTEUS_PDS`、`PROTEUS_LIBRARY` 环境变量。器件库目录是包含 `DEVICE.LIB` 等 `.LIB` 文件的那个 `LIBRARY` 文件夹。安装新库后调用 `rebuild_part_index` 工具重建索引。

**AI 客户端显示连不上 MCP**
先在命令行手动运行 `"<安装目录>\.venv\Scripts\python.exe" "<安装目录>\server.py"`，看有没有报错（缺依赖、路径错误等）；正常情况下它会静默等待输入，按 Ctrl+C 退出。

**仿真卡住或 Proteus 无响应**
关掉 Proteus 重新调用 `proteus_start`。已知会让仿真卡死的情况：电机两端并电容、`MOTOR-DC`、带 SPICE 模型的三极管（改用通用 `NPN` / `PNP`）。

## 工具

| 工具 | 作用 |
|---|---|
| `proteus_start` | 启动 Proteus（如未运行）并开启原生 MCP |
| `proteus_status` | 运行状态、当前工程、仿真状态 |
| `search_parts` | 在 37k 器件中按关键字搜索，标出是否有仿真模型 |
| `part_info` | 器件引脚（名称/编号/类型/朝向）和默认仿真属性 |
| `build_schematic` | **核心**：规格 → 画图 → 存盘 → 网表校验 |
| `run_simulation` | 运行到指定**仿真时刻**（`sim_seconds`）或运行指定墙钟秒数后暂停，返回日志和各元件状态；启动失败时返回错误列表 |
| `read_simulation` | 暂停状态下读取仿真时刻和元件状态 |
| `component_image` | 把动画器件（数码管、LCD、LED、电机…）当前的显示存成 PNG |
| `stop_simulation` / `open_project` | 停止仿真 / 打开工程 |
| `proteus_native_call` + 37 个原生工具 | 原生 schematic_* / graph_* / interactive_* / firmware_* 等，自动处理 `*_instructions` 前置调用 |
| `rebuild_part_index` | 安装新库后重建索引 |

### build_schematic 规格示例

```json
{
  "title": "555 LED blinker",
  "components": [
    {"ref": "U1", "part": "NE555"},
    {"ref": "R1", "part": "RES", "value": "1k"},
    {"ref": "R2", "part": "RES", "value": "10k"},
    {"ref": "C1", "part": "CAP-ELEC", "value": "10uF"},
    {"ref": "C2", "part": "CAP", "value": "10nF"},
    {"ref": "R3", "part": "RES", "value": "330"},
    {"ref": "D1", "part": "LED-RED"}
  ],
  "nets": [
    {"name": "+5V",  "pins": ["U1.VCC", "U1.R", "R1.1"]},
    {"name": "DIS",  "pins": ["R1.2", "U1.DC", "R2.1"]},
    {"name": "THR",  "pins": ["R2.2", "U1.TH", "U1.TR", "C1.+"]},
    {"name": "GND",  "pins": ["U1.GND", "C1.-", "C2.2", "D1.K"]},
    {"name": "CTRL", "pins": ["U1.CV", "C2.1"]},
    {"name": "OUT",  "pins": ["U1.Q", "R3.1"]},
    {"name": "LEDA", "pins": ["R3.2", "D1.A"]}
  ]
}
```

- 引脚写 `位号.引脚名` 或 `位号.引脚号`；不确定时先调 `part_info`。
- `GND` 画接地符号；`+5V`、`+12V`、`-12V`、`VCC`、`VDD` 画电源端子，Proteus 会按名字自动提供电压，仿真不需要电池。
- 单片机固件：`"props": {"PROGRAM": "D:/fw/main.hex", "CLOCK": "12MHz"}`。文件路径会自动改成相对工程目录的相对路径（不在工程目录下的文件会被复制过来），工程文件夹整体拷走后仍可直接运行。
- 可选 `x`、`y`（单位 thou，y 向上；整张图最后会自动居中）、`rot`（0/90/180/270，逆时针）。不给坐标则自动布局；全部给坐标就是手工布局。
- 标题、位号、网络名请用 ASCII（导入器不支持其它字符；标题含中文时会自动换成工程文件名）。

## 布局与连线策略

- 引脚 ≥20 的器件（单片机）作为"枢纽"：它的引脚一律引出网络标号，外围电路按连接关系分成若干块，各块内部用真实导线连接，再排布到枢纽右侧。
- 没有枢纽时：引脚最多的器件放中心，其余器件依次放到它所连接引脚的附近，2~3 脚器件尝试 4 种旋转取连线最短者。
- 信号网络画成导线（树形，T 接处自动加结点），在所有可行走法里选交叉最少、拐弯最少的；布不通就整网回退为"短引线 + 网络标号"。路由器保证导线只在端点处与本网络连接（垂直交叉允许，Proteus 中交叉不相连）。
- 电源/地一律用电源/接地端子，侧向引脚会先引出再拐弯，符号保持正向。

## 已知限制

- **Proteus 需要启动时**，启动闪屏会出现约 0.1 秒的焦点闪烁（随即交还）；Proteus 已在运行时全程零打扰。
- **不会丢你的工作**：若 Proteus 当前打开的是你自己未保存的工程，`build_schematic` 会中止并提示，除非传 `discard_unsaved: true`。本工具自己生成的工程（同目录下有同名 `.pdif`）才会被自动关闭。
- 调用本工具的客户端进程如果在操作中途被强行杀掉，Proteus 可能处于不稳定状态，重启 Proteus 即可。
- Proteus 自带的 `interactive_get_status` 在仿真从未启动时会让 Proteus 崩溃（ProPilot 的空指针缺陷）；本工具对 `interactive_*` 工具加了保护：仿真未运行时直接返回提示而不转发。
- 仿真只能在动画帧边界（50 ms）暂停，所以用暂停快照观察 PWM 这类周期信号会有混叠；需要波形时请在图上放探针和图表，用原生 `graph_*` 工具分析。
- 仿真运行时不能从外部"按下"按键、调节传感器（原生接口没有这类操作）；需要自动测试时可在测试版电路里用 `CLOCK` 等信号源代替按键。
- 多单元器件（如 74LS00 四与非门）目前只画第一个单元。
- 不会自动放置探针和仿真图表。

## 文件

| 文件 | 内容 |
|---|---|
| `server.py` | MCP stdio 服务器 |
| `pipeline.py` | 规格 → 工程 → 校验 → 仿真 的完整流程 |
| `builder.py` | 器件查询、自动布局、路由、图纸选择 |
| `pdif.py` | PDIF PROJECT 1.0 写出器（语法注释在文件头） |
| `libscan.py` | Proteus `.LIB` 二进制库解析（格式注释在文件头） |
| `agent.py` | Proteus 进程内代理（Frida）：后台命令、对话框/提示框应答、导入修复 |
| `proteus.py` | Proteus 驱动（启动、工程操作、仿真控制）+ 原生 MCP 客户端 |
| `sheetsize.py` | 修改已保存工程的图纸尺寸 |
| `preview.py` | 离线 PNG 预览（调布局用，不需要 Proteus） |
| `config.py`、`setup.py`、`install.bat` | 安装配置（Proteus 路径、版本检查、建索引） |
| `examples/` | 555 闪烁电路示例和直接运行脚本 |
| `config.example.json` | 配置文件模板（实际的 `config.json` 由安装脚本生成） |
| `TRAE_使用说明.md` | 给 AI 看的调用流程说明，可放进客户端的规则/提示词 |

## 免责声明

- 本项目是个人编写的非官方工具，**与 Labcenter Electronics Ltd. 没有任何关联**，未获其授权或认可。Proteus、ProPilot 是其各自所有者的商标。
- 本项目**仅供学习研究与教学使用**。
- 使用者须**自备正版 Proteus 授权**。本工具不提供、不绕过、不修改任何授权或许可验证机制。
- 本项目**不包含、不分发任何 Proteus 的文件**（程序、DLL、器件库、仿真模型等）。器件索引 `device_index.json` 由安装脚本在使用者本机、从使用者自己安装的 Proteus 库中生成，本项目不附带。
- 本工具通过 Frida 在使用者本机的 Proteus 进程内进行自动化（调用内部函数、应答对话框、修正导入数据），**这种做法可能违反 Proteus 最终用户许可协议（EULA）**。是否使用由你自行判断，**风险自负**。作者不对因使用本工具造成的任何损失（包括但不限于工程文件损坏、软件崩溃、授权纠纷）承担责任。
- 本项目以 MIT 许可证发布，见 [LICENSE](LICENSE)。

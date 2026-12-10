# stm32-auto-dev

一个 Claude Code 技能：说一句需求，自动完成 STM32 的「CubeMX 生成工程 → 补丁 → Keil 编译 → ST-Link 烧录 → 串口回传验证」，看到输出不对再自己改、再烧，直到对为止。

> 仅支持 Windows（Keil MDK 只有 Windows 版）。所需的 ST / Arm 软件请自行从官网下载安装并取得授权，本仓库不包含其中任何文件。

---

## 流水线

```
 你："PA5 的 LED 1Hz 闪，串口每秒打印 tick"
        │
        ▼
 ① .ioc（芯片/引脚/时钟配置，CubeMX 图形界面做一次）
        │
        ▼
 ② CubeMX 无头生成   java -jar STM32CubeMX.exe -q 脚本
    · 生成前自动快照 Core/，可一键回滚
    · 比对 .ioc，报告被 CubeMX 静默丢掉的配置
        │
        ▼
 ③ 自动补丁          把重新生成时会被冲掉的东西补回来
    · app/ BSP/ 源码分组、Include 路径、HAL 模块开关、额外库
        │
        ▼
 ④ Keil 无头编译      UV4.exe -b xxx.uvprojx
    · 打印错误摘要、hex 大小、SHA-256（判断固件到底变没变）
        │
        ▼
 ⑤ ST-Link 烧录       STM32_Programmer_CLI / ST-LINK_CLI
    · 复位连接、校验、重试、Device ID 防烧错、JSONL 记录
        │
        ▼
 ⑥ 串口验证           serial_check.py --expect "tick=\d+"
        │
        └──── 不对 → Claude 改 USER CODE / app/ → 回到 ②或④
```

## 目录

```
stm32-auto-dev/
├─ SKILL.md                    给 Claude 看的技能说明（工作流程、规矩、排查顺序）
├─ README.md                   本文件
├─ config.example.json         配置模板，复制为 config.json
├─ requirements.txt            Python 依赖（pyserial）
├─ scripts/
│  ├─ doctor.ps1               环境自检 / 自动探测并写配置
│  ├─ mx_build.ps1             生成 + 补丁 + 编译
│  ├─ flash_stm32.ps1          烧录
│  ├─ serial_check.py          串口回传验证
│  ├─ ioc_tool.py              .ioc 查看 / 比较 / 改键值
│  └─ common.ps1               路径解析（被其他脚本引用）
├─ docs/原理与踩坑.md           每一步的原理、命令和坑
└─ examples/stm32f407_example.ioc
```

---

## 部署教程

### 1. 安装软件

| 软件 | 用途 | 说明 |
|---|---|---|
| [STM32CubeMX](https://www.st.com/stm32cubemx) | 生成工程 | 6.x 版本。装好后打开一次，在 Help → Manage embedded software packages 里装上你芯片系列的固件包（如 STM32CubeF4）。无头模式要用它自带的 `jre\` 目录，安装时别删 |
| Keil MDK（µVision 5） | 编译 | 从 Arm/Keil 官网下载，**许可证自备**（社区版 / 评估版 / 正式授权均可，评估版有 32KB 代码限制）。再用 Pack Installer 装芯片的 DFP 包（如 Keil.STM32F4xx_DFP） |
| [STM32CubeProgrammer](https://www.st.com/stm32cubeprog) | 烧录（推荐） | 自带 ST-LINK 驱动。老的 STM32 ST-LINK Utility 也支持，但 ST 已停止维护 |
| ST-LINK USB 驱动 | 连接调试器 | CubeProgrammer 安装时会一起装；单独下载叫 STSW-LINK009 |
| Python 3.8+ | 串口验证、.ioc 工具 | 装时勾 "Add to PATH" |
| pyserial | 串口 | `pip install -r requirements.txt` |
| [Claude Code](https://docs.anthropic.com/en/docs/claude-code) | 驱动整个流程 | — |

硬件：一块 STM32 板 + ST-LINK（Nucleo/Discovery 板自带）；想看串口输出还需要 USB 转串口，Nucleo 板的 ST-LINK 自带虚拟串口（接在 USART2 的 PA2/PA3）。

### 2. 放进 Claude Code

把整个文件夹放到用户目录的技能文件夹里，文件夹名就叫 `stm32-auto-dev`：

```
Windows:  C:\Users\<你的用户名>\.claude\skills\stm32-auto-dev\SKILL.md
```

也可以放在某个工程的 `.claude\skills\stm32-auto-dev\` 里，只对那个工程生效。重开 Claude Code，问它“stm32-auto-dev 技能是做什么的”，能答上来就说明装好了。

### 3. 配置路径

先跑自检，看哪些找到了、哪些没找到：

```powershell
cd $HOME\.claude\skills\stm32-auto-dev
powershell -ExecutionPolicy Bypass -File .\scripts\doctor.ps1
```

装在默认位置的话大多会自动找到。找到了就把结果固定下来：

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\doctor.ps1 -WriteConfig
```

没找到的，复制 `config.example.json` 为 `config.json`，手动填（反斜杠写成 `\\` 或者直接用 `/`）：

```json
{
  "cubemx_exe": "D:/ST/STM32CubeMX/STM32CubeMX.exe",
  "uv4_exe": "D:/Keil_v5/UV4/UV4.exe",
  "programmer_cli": "C:/Program Files/STMicroelectronics/STM32Cube/STM32CubeProgrammer/bin/STM32_Programmer_CLI.exe"
}
```

也可以用环境变量：`STM32_CUBEMX`、`KEIL_UV4`、`STM32_PROGRAMMER_CLI`、`STLINK_CLI`。
单个工程有特殊需求（额外的库、要打开的 HAL 模块、固定 COM 口），在工程根放一个 `stm32auto.json`，只写要覆盖的键。各项含义见 `docs/原理与踩坑.md` 第 3 节。

### 4. 第一次跑

**准备 .ioc（只做一次）**：打开 CubeMX → 选芯片或选板子（比如 NUCLEO-F411RE）→ 把 PA5 设成 `GPIO_Output`，USART2 设成 Asynchronous 115200 → Project Manager 里填工程名（如 `blink`）、位置（如 `D:\work`），Toolchain/IDE 选 **MDK-ARM** → 保存。得到 `D:\work\blink\blink.ioc`。不用点 Generate，交给脚本。

然后在 `D:\work\blink` 里打开 Claude Code，说：

```
用 stm32-auto-dev 技能。工程在 D:\work\blink，板子是 NUCLEO-F411RE。
让 PA5 的 LED 1Hz 闪烁，同时 USART2 每秒打印一行 "tick=N"。
编译烧录后用串口确认能看到 tick 递增。
```

它大致会这样做（每一步你都能看到命令和输出）：

1. `doctor.ps1` 检查环境，`ioc_tool.py show` 确认 PA5 是 GPIO_Output、USART2 已开。
2. `mx_build.ps1 -Generate`：生成工程、编译，输出 `0 Error(s)` 和 hex 的 SHA-256。
3. 在 `main.c` 的 `USER CODE BEGIN WHILE` 区里写翻转 LED、`HAL_UART_Transmit` 打印、`HAL_Delay(500)`。
4. `mx_build.ps1`（不带 -Generate）重新编译，确认 SHA 变了。
5. 征得你同意后 `flash_stm32.ps1` 烧录，输出 PASS 和芯片 UID。
6. `serial_check.py --expect "tick=3"`，看到 tick 一路涨上去，结束。

如果第 6 步失败，它会根据收到的内容（一行没有 / 乱码 / HardFault）去查原因、改代码、重新走 4→6。

手动用也完全可以，不依赖 Claude：

```powershell
$S = "$HOME\.claude\skills\stm32-auto-dev\scripts"
powershell -ExecutionPolicy Bypass -File $S\mx_build.ps1 -ProjectRoot D:\work\blink -Generate
powershell -ExecutionPolicy Bypass -File $S\flash_stm32.ps1 -HexPath D:\work\blink\MDK-ARM\blink\blink.hex
python $S\serial_check.py --port auto --expect "tick=\d+" --timeout 5
```

---

## 常见问题

**CubeMX 版本有要求吗？**
在 6.x 上用过（实测 6.16）。关键是安装目录里要有 `jre\bin\java.exe`。生成失败时看 `<工程>\.stm32auto\mx_gen.log`；最常见的原因是对应系列的固件包没装（无头模式下不一定会自动下载，先在图形界面里装好），或 `.ioc` 是更高版本 CubeMX 存的。工程路径别带空格和中文。

**Keil 编译器 V5 还是 V6？**
CubeMX 生成的工程会指定一个编译器版本。新版 Keil（5.37 起）默认只带 ARM Compiler 6，如果日志提示找不到 ARMCC / Compiler 5，在 `config.json` 里设 `"patch": {"force_compiler": "AC6"}` 再编译。`doctor.ps1` 会告诉你本机装了哪个。老代码从 AC5 换到 AC6 可能有少量语法警告（`__packed`、`__weak` 写法等）。

**提示 License 相关错误 / 代码超过 32KB 限制**
这是 Keil 授权问题，需要你自己去 Arm 官网申请社区版或购买授权。本项目不处理也不绕过授权。

**烧录连不上（No ST-LINK detected / Cannot connect）**
先在设备管理器确认 ST-LINK 被识别；装 CubeProgrammer 或单独的 ST-LINK 驱动。连上了但连不上芯片：检查 SWDIO/SWCLK/GND 接线、板子是否上电；程序把 SWD 引脚改了功能时，脚本默认已用"复位下连接"，还不行就按住复位键再烧。旧版 ST-LINK 固件可以用 CubeProgrammer 升级。

**串口打不开 / 被占用（退出码 3）**
同一时间只有一个程序能打开串口。关掉串口助手、Keil 调试会话、其他终端里的监听脚本再试。`python serial_check.py --list` 看看口号对不对。

**串口一行都收不到**
波特率是否一致；TX/RX 是否交叉接；Nucleo 板的虚拟串口接的是 USART2（PA2/PA3），不是 USART1；`printf` 没重定向时什么都不会发出来；烧完是否复位了。

**改了代码但板上没生效**
按顺序查：
1. 代码是不是写在 `USER CODE BEGIN/END` 外面，被重新生成冲掉了；
2. 编译有没有真的跑：看 `Error(s)`，看 hex 的 SHA-256 有没有变化（脚本发现 hex 时间戳没更新会警告）；Keil 窗口开着时命令行编译可能不执行，先关掉；
3. 新建的 `.c` 是否放在 `app/`、`BSP/`（或你配置的 `user_dirs`）里，否则不会进工程；
4. 烧录后是否复位、BOOT0 是否为 0；
5. 是不是在看另一块板子 / 另一个串口。

**能在 Linux / macOS 上用吗？**
Keil 只有 Windows 版，所以这套不行。思路（CubeMX 无头生成 + 命令行编译 + CLI 烧录 + 串口断言）可以照搬到 CubeMX 的 Makefile/CMake 工具链 + arm-none-eabi-gcc，欢迎贡献。

---

## 免责声明

- 本项目与 STMicroelectronics、Arm、Keil 没有任何关系，也未获得其认可。STM32、STM32CubeMX、STM32CubeProgrammer、Keil、µVision、MDK 等是各自所有者的商标。
- 本仓库只包含作者编写的脚本和文档，不包含上述厂商的任何安装程序、库、源码或许可证文件；HAL/CMSIS 代码由你本机的 CubeMX 生成。请从官方渠道获取软件并遵守其许可协议。
- 烧录会擦写芯片 Flash。脚本按"现状"提供，不保证适用于你的硬件，使用风险自负。

## 许可证

MIT，见 [LICENSE](LICENSE)。

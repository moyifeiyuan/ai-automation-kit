# stm32-auto-dev

一个 Claude Code 技能：说一句需求，自动完成 STM32 的「CubeMX 生成工程 → 补丁 → 编译 → ST-Link 烧录 → 串口回传验证」，看到输出不对再自己改、再烧，直到对为止。

编译有两条路线，二选一：

| | Keil 路线 | GCC 路线（v1.1 新增） |
|---|---|---|
| 编译器 | Keil MDK（ARMCC / ARMCLANG） | arm-none-eabi-gcc + CMake + Ninja |
| 授权 | 要自备，评估版限 32KB | 免费开源，不限大小 |
| 安装 | Keil + 芯片 DFP 包 | 一个 STM32CubeCLT 全装好 |
| CubeMX 版本 | 6.x | 6.11 及以上 |

> 目前只在 Windows 上测过。所需的 ST / Arm 软件请自行从官网下载安装并取得授权，本仓库不包含其中任何文件。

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
 ④ 无头编译           Keil：UV4.exe -b xxx.uvprojx
                      GCC ：cmake --preset Debug && cmake --build --preset Debug
    · 打印错误摘要、Flash/RAM 占用、hex 大小、SHA-256（判断固件到底变没变）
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
│  ├─ mx_build.ps1             生成 + 补丁 + 编译（-Toolchain keil|gcc）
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
| [STM32CubeMX](https://www.st.com/stm32cubemx) | 生成工程 | 6.x 版本（GCC 路线要 6.11+）。装好后打开一次，在 Help → Manage embedded software packages 里装上你芯片系列的固件包（如 STM32CubeF4）。无头模式要用它自带的 `jre\` 目录，安装时别删 |
| **编译器二选一** | | |
| ├ Keil MDK（µVision 5） | Keil 路线 | 从 Arm/Keil 官网下载，**许可证自备**（社区版 / 评估版 / 正式授权均可，评估版有 32KB 代码限制）。再用 Pack Installer 装芯片的 DFP 包（如 Keil.STM32F4xx_DFP） |
| └ [STM32CubeCLT](https://www.st.com/stm32cubeclt) | GCC 路线 | ST 官方命令行工具包，一次装好 arm-none-eabi-gcc、CMake、Ninja 和 CubeProgrammer，免费。也可以分别装 [Arm GNU Toolchain](https://developer.arm.com/downloads/-/arm-gnu-toolchain-downloads)、[CMake 3.22+](https://cmake.org/download/)、[Ninja](https://github.com/ninja-build/ninja/releases) |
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

走 GCC 路线就再加上 `"gcc_exe"`（arm-none-eabi-gcc.exe 的完整路径）、`"cmake_exe"`、`"ninja_exe"`，并把 `"toolchain"` 设成 `"gcc"`。自检最后两行会告诉你 Keil、GCC 哪条路线已经能用；只有一条能用时，`-WriteConfig` 会自动把它设成默认。

也可以用环境变量：`STM32_CUBEMX`、`KEIL_UV4`、`STM32_PROGRAMMER_CLI`、`STLINK_CLI`、`ARM_NONE_EABI_GCC`、`STM32_CMAKE`、`STM32_NINJA`。
单个工程有特殊需求（额外的库、要打开的 HAL 模块、固定 COM 口），在工程根放一个 `stm32auto.json`，只写要覆盖的键。各项含义见 `docs/原理与踩坑.md` 第 3 节。

### 4. 第一次跑

**准备 .ioc（只做一次）**：打开 CubeMX → 选芯片或选板子（比如 NUCLEO-F411RE）→ 把 PA5 设成 `GPIO_Output`，USART2 设成 Asynchronous 115200 → Project Manager 里填工程名（如 `blink`）、位置（如 `D:\work`）→ 保存（Toolchain/IDE 选什么都行，脚本生成时会改成你用的那条路线）。得到 `D:\work\blink\blink.ioc`。不用点 Generate，交给脚本。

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

GCC 路线只有前两行不一样：

```powershell
powershell -ExecutionPolicy Bypass -File $S\mx_build.ps1 -ProjectRoot D:\work\blink -Generate -Toolchain gcc
powershell -ExecutionPolicy Bypass -File $S\flash_stm32.ps1 -HexPath D:\work\blink\build\Debug\blink.hex
```

已有的 Keil 工程想换成 GCC，加 `-Generate -Toolchain gcc` 跑一次就行，`MDK-ARM\` 不会被删，两条路线可以并存（并存时默认走 config 里的 `toolchain`，想换就写 `-Toolchain`）。

---

## 常见问题

**CubeMX 版本有要求吗？**
在 6.x 上用过（实测 6.16）。关键是安装目录里要有 `jre\bin\java.exe`。生成失败时看 `<工程>\.stm32auto\mx_gen.log`；最常见的原因是对应系列的固件包没装（无头模式下不一定会自动下载，先在图形界面里装好），或 `.ioc` 是更高版本 CubeMX 存的。工程路径别带空格和中文。

**Keil 编译器 V5 还是 V6？**
CubeMX 生成的工程会指定一个编译器版本。新版 Keil（5.37 起）默认只带 ARM Compiler 6，如果日志提示找不到 ARMCC / Compiler 5，在 `config.json` 里设 `"patch": {"force_compiler": "AC6"}` 再编译。`doctor.ps1` 会告诉你本机装了哪个。老代码从 AC5 换到 AC6 可能有少量语法警告（`__packed`、`__weak` 写法等）。

**提示 License 相关错误 / 代码超过 32KB 限制**
这是 Keil 授权问题，需要你自己去 Arm 官网申请社区版或购买授权，或者改走 GCC 路线。本项目不处理也不绕过授权。

**GCC 路线：用户代码、HAL 模块怎么进工程？**
CubeMX 每次生成都会重写 `cmake/stm32cubemx/CMakeLists.txt`，但顶层 `CMakeLists.txt` 只在第一次生成。脚本把 `app/`、`BSP/` 里的源文件、`hal_modules` 对应的 HAL 源文件、额外的 Include 和库写进 `cmake/stm32auto.cmake`（每次重写，不要手改），再在顶层 `CMakeLists.txt` 里加一行 `include(cmake/stm32auto.cmake OPTIONAL)`。顶层文件的其他地方你可以随便改，脚本不会覆盖。

**GCC 路线：printf 没输出 / %f 打印出空白**
CubeMX 给 GCC 生成的 `syscalls.c` 会把 printf 交给 `__io_putchar`，在 `main.c` 的 USER CODE 区实现它，里面调 `HAL_UART_Transmit` 就行。newlib-nano 默认不支持浮点格式化，要在顶层 `CMakeLists.txt` 里加 `target_link_options(${CMAKE_PROJECT_NAME} PRIVATE -u _printf_float)`。

**GCC 路线：编译报 `region FLASH overflowed`**
代码超出了芯片的 Flash。默认是 Debug（`-O0`），先试 `-BuildType Release`，或在 config 里把 `build_type` 改成 `Release`。

**烧录连不上（No ST-LINK detected / Cannot connect）**
先在设备管理器确认 ST-LINK 被识别；装 CubeProgrammer 或单独的 ST-LINK 驱动。连上了但连不上芯片：检查 SWDIO/SWCLK/GND 接线、板子是否上电；程序把 SWD 引脚改了功能时，脚本默认已用"复位下连接"，还不行就按住复位键再烧。旧版 ST-LINK 固件可以用 CubeProgrammer 升级。

**串口打不开 / 被占用（退出码 3）**
同一时间只有一个程序能打开串口。关掉串口助手、Keil 调试会话、其他终端里的监听脚本再试。`python serial_check.py --list` 看看口号对不对。

**串口一行都收不到**
波特率是否一致；TX/RX 是否交叉接；Nucleo 板的虚拟串口接的是 USART2（PA2/PA3），不是 USART1；`printf` 没重定向时什么都不会发出来；烧完是否复位了。

**改了代码但板上没生效**
按顺序查：
1. 代码是不是写在 `USER CODE BEGIN/END` 外面，被重新生成冲掉了；
2. 编译有没有真的跑：看 `Error(s)`，看 hex 的 SHA-256 有没有变化（脚本发现 hex 时间戳没更新会警告，GCC 路线没有改动时会提示 `no work to do`）；Keil 窗口开着时命令行编译可能不执行，先关掉；
3. 新建的 `.c` 是否放在 `app/`、`BSP/`（或你配置的 `user_dirs`）里，否则不会进工程；
4. 烧录后是否复位、BOOT0 是否为 0；
5. 是不是在看另一块板子 / 另一个串口。

**能在 Linux / macOS 上用吗？**
GCC 路线用到的 CubeMX、arm-none-eabi-gcc、CMake、Ninja、CubeProgrammer 都有 Linux/macOS 版，但脚本是 PowerShell 写的，只在 Windows 上测过。装了 PowerShell 7 理论上能跑，路径探测和 `cmd /c` 那几处要改，欢迎贡献。

---

## 更新记录

**v1.1（2026-12）** 介绍文章：https://zhuanlan.zhihu.com/p/2116645625622179906
- 新增 GCC 路线：`-Toolchain gcc`，CubeMX 生成 CMake 工程，用 arm-none-eabi-gcc + CMake + Ninja 编译，不需要 Keil，没有 32KB 限制。
- GCC 报错按 `文件:行:列` 列出前 10 条，能抓到链接错误（`undefined reference`）和 Flash 溢出；编译后打印 Flash / RAM 占用。
- 已有工程会自动认出是 Keil 还是 GCC；Keil 工程可以加 `-Toolchain gcc` 转过去，两套并存。
- `doctor.ps1` 会检查 GCC、CMake、Ninja，自动找 STM32CubeCLT 和 Arm GNU Toolchain 的安装位置，最后报告两条路线哪条能用。
- 修复：重新生成时没有合并 `Middlewares/`（用了 FreeRTOS、USB 等中间件的工程会缺文件）。

**v1.0（2026-12）** 首次发布。

## 免责声明

- 本项目与 STMicroelectronics、Arm、Keil 没有任何关系，也未获得其认可。STM32、STM32CubeMX、STM32CubeProgrammer、Keil、µVision、MDK 等是各自所有者的商标。
- 本仓库只包含作者编写的脚本和文档，不包含上述厂商的任何安装程序、库、源码或许可证文件；HAL/CMSIS 代码由你本机的 CubeMX 生成。请从官方渠道获取软件并遵守其许可协议。
- 烧录会擦写芯片 Flash。脚本按"现状"提供，不保证适用于你的硬件，使用风险自负。

## 许可证

MIT，见 [LICENSE](LICENSE)。

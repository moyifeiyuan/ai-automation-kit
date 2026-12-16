---
name: stm32-auto-dev
description: STM32 全流程自动化：CubeMX 无头生成工程 → 自动补丁 → 命令行编译（Keil UV4，或 CMake+Ninja+arm-none-eabi-gcc，不需要 Keil）→ ST-Link 烧录 → 串口回传验证。当用户要做 STM32 工程搭建、改 .ioc、加外设、写业务代码并编译烧录、串口调试，或排查"改了代码但板上没生效"这类问题时使用。Windows。
---

# STM32 全流程自动化

把「.ioc 配置 → CubeMX 生成 → 补丁 → Keil 编译 → 烧录 → 串口回传 → 再修改」串成可反复执行的闭环。
下面的 `<SKILL>` 指本技能目录（SKILL.md 所在目录），`<ROOT>` 指用户的工程根（放 `.ioc`、`Core/`、`MDK-ARM/` 的目录）。

## 文件

```
scripts/doctor.ps1        环境自检：找 CubeMX / UV4 / GCC+CMake+Ninja / 烧录工具 / Python+pyserial / COM 口，报告 Keil、GCC 两条路线哪条能用；-WriteConfig 写 config.json
scripts/mx_build.ps1      快照 → CubeMX 无头生成 → ioc 差异 → 补丁 → 编译（-Toolchain keil|gcc）→ 打印 hex 大小与 SHA-256
scripts/flash_stm32.ps1   烧录：CubeProgrammer CLI 或旧 ST-LINK_CLI；Device ID 防错料、UID、校验、重试、JSONL
scripts/serial_check.py   串口回传验证：--expect 正则全部命中才算过，--fail 命中即失败
scripts/ioc_tool.py       .ioc 摘要 / 差异 / 读写键值（纯文本，不需要 CubeMX）
scripts/common.ps1        路径解析：参数 > 环境变量 > config.json/stm32auto.json > 自动探测
config.example.json       配置模板（复制成 config.json）
docs/原理与踩坑.md         每一步的原理、命令和已知坑，出问题先读这个
examples/stm32f407_example.ioc  一个实测过的 F407 配置样例
```

## 工作流程（照这个顺序做）

1. **先自检**：`powershell -ExecutionPolicy Bypass -File <SKILL>\scripts\doctor.ps1 -ProjectRoot <ROOT>`。
   缺什么就告诉用户装什么/在 `<SKILL>\config.json` 填什么路径，不要猜路径。
   看最后两行 `Keil route` / `GCC route`，哪条是 READY 就用哪条。两条都能用时听用户的；用户没有 Keil 授权、代码超过 32KB 或者不想装 Keil，就用 GCC。
2. **确认工程**：`<ROOT>` 下要有 `.ioc`。没有就请用户在 CubeMX 图形界面里选芯片、配好引脚/时钟，
   Project Manager 里 Toolchain 选什么都可以（生成时脚本会按 `-Toolchain` 改掉），保存 `.ioc` 到 `<ROOT>`（这一步只需一次）。
   用 `python <SKILL>\scripts\ioc_tool.py show <ROOT>\xxx.ioc` 看芯片、外设、引脚，和用户的需求核对。
3. **生成 + 编译**：`powershell -ExecutionPolicy Bypass -File <SKILL>\scripts\mx_build.ps1 -ProjectRoot <ROOT> -Generate [-Toolchain gcc]`
   - 只改了 C 代码、没改 .ioc 时去掉 `-Generate`（只补丁+编译，更快）。工程生成过以后不用再写 `-Toolchain`，脚本会看工程里有 `MDK-ARM\` 还是 `CMakeLists.txt`。
   - GCC 路线：hex 在 `<ROOT>\build\Debug\<名字>.hex`。脚本自己维护 `cmake\stm32auto.cmake`（不要手改），并在顶层 `CMakeLists.txt` 里加一行 include。顶层 `CMakeLists.txt` CubeMX 只生成一次，用户可以自己改。
   - GCC 报错形如 `Core/Src/main.c:104:5: error: ...`，按文件和行号去改；`region FLASH overflowed` 表示代码超出芯片 Flash。
   - 看输出里的 `ioc diff`：有 `dropped` 说明 CubeMX 不认那些键，配置没生效，要回到 GUI 里配。
   - 看 `0 Error(s)`、`HEX: ... sha256:xxxx`。有 `WARN: hex timestamp did not change` 说明烧的会是旧固件。
4. **写代码的规矩**（最重要）：
   - CubeMX 生成的文件（`Core/`）里，**只能写在 `/* USER CODE BEGIN xxx */` 和 `/* USER CODE END xxx */` 之间**，写在外面下次生成就没了。
   - 大块业务代码放 `<ROOT>\app\`、板级驱动放 `<ROOT>\BSP\`（目录名可在配置 `patch.user_dirs` 改），
     脚本会自动把里面的 `.c` 加进 Keil 工程、加 Include 路径；在 `main.c` 的 USER CODE 区里调用即可。
   - `printf` 走串口需要重定向。Keil：重写 `fputc`，并勾 MicroLIB 或自己处理半主机。GCC：重写 `__io_putchar`（CubeMX 生成的 syscalls.c 会调它），要打印浮点 `%f` 还得在链接选项加 `-u _printf_float`。拿不准时用 `snprintf` + `HAL_UART_Transmit` 直接发字符串。
5. **烧录**：`powershell -ExecutionPolicy Bypass -File <SKILL>\scripts\flash_stm32.ps1 -HexPath <上一步打印的 HEX 路径>`
   - 已知芯片可加 `-ExpectDev 0x413`（F405/407）等防止烧错板。
6. **串口验证**：`python <SKILL>\scripts\serial_check.py --port auto --baud 115200 --expect "<期望输出正则>" --fail "HardFault|Error_Handler" --timeout 8`
   - 退出码 0 = 通过；2 = 超时/出现失败标记；3 = 串口被占用（让用户关掉串口助手）。
   - `--port auto` 优先选 ST-LINK 虚拟串口；多个口时会列出来，请用户指定。
7. **闭环**：根据串口输出判断，改代码 → 回到第 3 步。每轮把 hex 的 SHA-256 前 16 位记下来，对比"这次烧的到底是不是新固件"。
8. 出错回滚：`mx_build.ps1 -ProjectRoot <ROOT> -Restore latest`（每次 `-Generate` 前自动快照，保留最近 5 份）。

## 排查"改了代码但板上没生效"

按顺序查，前两条占绝大多数：
1. 代码写在 USER CODE 区外面，被重新生成冲掉了 → 打开文件确认代码还在。
2. 编译其实没跑 / 失败了，烧的是旧 hex → 看 `Error(s)`、hex 时间戳警告、SHA-256 有没有变。Keil 窗口开着时 UV4 命令行可能不执行，先关 Keil。
3. 新加的 `.c` 不在 `user_dirs` 指定的目录里，没进工程 → 编译日志会有 undefined symbol。
4. 烧录没复位 / 板子跳线在 BOOT0=1 → 手动按复位，或检查 BOOT0。
5. 串口看错了口或波特率 → `serial_check.py --list`。

## 约束

- 脚本会覆盖 `<ROOT>` 下的 `Core/`、`Drivers/`、`Middlewares/`，以及 `MDK-ARM/`（Keil）或 `cmake/`、启动文件、链接脚本、`CMakePresets.json`（GCC）。**不动 `user_dirs`（默认 app/、BSP/），也不动已经存在的顶层 `CMakeLists.txt`**。
- 不要替用户打开 Keil/CubeMX 图形界面做事；不要在用户没同意时烧录（烧录会擦掉板上原有程序）。
- 串口一次只能被一个程序打开；验证完就释放，不要留后台监听。
- 依赖的商业/厂商软件（Keil MDK、STM32CubeMX、STM32CubeProgrammer）由用户自行安装并取得授权。

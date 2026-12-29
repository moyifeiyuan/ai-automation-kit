# AI 自动化工具包

让 AI（Claude Code、Trae、Cursor 等）操作电子工程软件、开发流程和本地模拟器的几个小工具。每个子目录都可以单独使用，部署方法见各自的 README。

| 目录 | 是什么 | 介绍文章 |
|---|---|---|
| [proteus-auto-mcp](proteus-auto-mcp/) | Proteus 9.1 自动画原理图、校验网表、跑仿真的 MCP 服务器 | [知乎](https://zhuanlan.zhihu.com/p/2114434255543605199) |
| [stm32-auto-dev](stm32-auto-dev/) | STM32 全自动开发流程：CubeMX 无头生成 → Keil 或 GCC 编译 → 烧录 → 串口验证（Claude Code 技能） | [知乎](https://zhuanlan.zhihu.com/p/2114436387097334626)、[v1.1 GCC 版](https://zhuanlan.zhihu.com/p/2116645625622179906) |
| [jlc-board](jlc-board/) | 从板子描述到嘉立创下单页的 PCB 流水线：立创料号选件 → KiCad 自动布线 → 生产文件 → 嘉立创EDA 重建 → 填单（Claude Code 技能） | [知乎](https://zhuanlan.zhihu.com/p/2116985018673259918) |
| [tia-portal-mcp](tia-portal-mcp/) | 西门子博途 TIA Portal V21 的 MCP 服务器：打开工程、导出导入程序块、建变量表、编译读报错 | [知乎](https://zhuanlan.zhihu.com/p/2117068943911396289) |
| [claude-pet](claude-pet/) | 跟着 Claude Code 状态做动作的 Windows 任务栏桌宠 | [知乎](https://zhuanlan.zhihu.com/p/2114434530023039775) |
| [matlab-mcp-guide](matlab-mcp-guide/) | MathWorks 官方 MATLAB / Simulink MCP 的中文部署指南和踩坑记录（不含官方代码） | [知乎](https://zhuanlan.zhihu.com/p/2114433788029702965) |
| [xiaobai-memory](xiaobai-memory/) | 小白内存助手 · 查看物理内存，筛选已最小化的低负载应用，确认后整理工作集 | [下载单文件 EXE](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/xiaobai-memory-v1.0.0/XiaobaiMemory.exe) · [校验与说明](xiaobai-memory/) |
| [arknights-copilot](arknights-copilot/) | 小白方舟助手 · 用 DeepSeek、Kimi、通义千问对话配置日常、材料目标和险地推关，常用指令本机解析，支持对话式演习复盘、内存诊断、开荒分析、每日 Token 预算与失败换队 | [下载 Windows 版](https://github.com/moyifeiyuan/ai-automation-kit/releases/tag/arknights-desktop-v1.4.0) · [使用说明](arknights-copilot/DESKTOP.md) |

## 下载

- 用 git：`git clone https://github.com/moyifeiyuan/ai-automation-kit.git`
- 不用 git：点页面上的绿色 **Code** 按钮 → **Download ZIP**

## 许可

- 各子目录的代码按其中的 LICENSE（MIT）发布；matlab-mcp-guide 文字为 CC BY 4.0。
- claude-pet 的美术素材不在本仓库内，由脚本从原作者处下载，按其原许可（CC BY-NC-SA 4.0）使用。
- 本项目与 Labcenter、ST、Arm/Keil、MathWorks、Anthropic、嘉立创、KiCad、Siemens 均无关系，所需软件请自备正版。

有问题欢迎提 issue，或者在知乎文章下评论。

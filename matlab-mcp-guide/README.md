# 让 Claude Code 直接操作 MATLAB / Simulink：部署指南与踩坑记录

本仓库**不包含任何 MathWorks 的代码**，只是一份中文部署指南。用到的都是 MathWorks 官方开源项目，请从官方地址下载：

- MATLAB MCP Server：https://github.com/matlab/matlab-mcp-server
- MATLAB Agentic Toolkit（MCP Server + MATLAB 技能包）：https://github.com/matlab/matlab-agentic-toolkit
- Simulink Agentic Toolkit（Simulink 建模工具 + 技能包）：https://github.com/matlab/simulink-agentic-toolkit

装好以后，AI 能在你的 MATLAB 里执行代码、跑脚本和测试、做静态检查、查已装工具箱；装了 Simulink 扩展还能读模型、改模型、查参数、跑仿真。本文环境：Windows 11、MATLAB R2025a、Claude Code，工具包 2026.10.a、MCP Server 0.14.0。

## 一、要求

- MATLAB R2021a 及以上（Simulink 部分需要装 Simulink）
- 支持 MCP 的 AI 客户端：Claude Code、GitHub Copilot、Codex、Gemini CLI、Amp 等（安装器能自动配置这些）

## 二、安装（官方推荐方式，在 MATLAB 里装）

1. 下载安装器：https://github.com/matlab/simulink-agentic-toolkit/releases/latest/download/agenticToolkitInstaller.mltbx
2. 双击 `.mltbx`，用 MATLAB 打开安装这个附加功能。
3. 在 MATLAB 命令行运行：
   ```matlab
   setupAgenticToolkit("install")
   ```
4. 按提示勾选 MATLAB / Simulink 工具包，选你用得到的技能组就行，别全选（技能太多 AI 反而挑不准）。安装器会把 MCP Server 装到 `%USERPROFILE%\.matlab\agentic-toolkits\bin\`，并自动写入 Claude Code 等客户端的 MCP 配置。

命令行一键装（Claude Code / Codex）见官方：https://github.com/matlab/agentic-toolkit-installer

## 三、手动配置 Claude Code（安装器没配上时）

`claude mcp add` 或编辑 `~/.claude.json` 的 `mcpServers`：

```json
"matlab": {
  "type": "stdio",
  "command": "C:/Users/<你的用户名>/.matlab/agentic-toolkits/bin/matlab-mcp-server.exe",
  "args": [
    "--matlab-session-mode=existing",
    "--extension-file=C:/Users/<你的用户名>/.matlab/agentic-toolkits/simulink/tools/tools.json"
  ]
}
```

- `--extension-file` 指向 Simulink 工具定义，不用 Simulink 可以去掉。
- 会话模式二选一：
  - `existing`：连你**已经开着**的 MATLAB（推荐，图形和模型就在你眼前的窗口里，能看着 AI 干活）。
  - `auto`：AI 需要时自己启动一个 MATLAB，可再加 `--matlab-root=D:/MATLAB/R2025a --matlab-display-mode=desktop`。

## 四、连接已开着的 MATLAB（existing 模式）

在 MATLAB 命令行运行：

```matlab
shareMATLABSession()
```

建议写进 `startup.m`，以后每次开 MATLAB 自动共享。验证：问 AI “现在运行的是哪个 MATLAB 版本？列出已装工具箱。”

## 五、踩过的坑

1. **`shareMATLABSession` 没有任何输出**。看起来像没反应，其实已经成功了。它会写一个会话文件 `%APPDATA%\MathWorks\MATLAB MCP Server\v1\sessionDetails.json`（里面有端口、PID 和本地密钥，别发给别人）。看这个文件的修改时间就能确认。
2. **报 `failed to attach to MATLAB session`**：多半是 MCP Server 比会话文件先启动，读不到。先在 MATLAB 里跑一次 `shareMATLABSession`，再让 AI **重试一次**工具调用就能连上，不用重启 Claude Code。
3. **开了多个 MATLAB**：AI 连的是你**最后一次**运行 `shareMATLABSession` 的那个。
4. **`save_system(model, '别的路径/别的名字.slx')` 会把内存里的模型改名**。原模型在内存里就不叫原名了（磁盘上的原文件不变）。想“不动原文件试改一下”，先另存到临时目录，改完再 `save_system` 回原路径，名字会自动改回来。
5. 让 AI 改 Simulink 模型前，最好先让它把模型另存一份，或者你先提交到 git。

## 六、AI 能用的工具（MCP Server 0.14 + Simulink 扩展）

| 工具 | 作用 |
|---|---|
| evaluate_matlab_code | 执行一段 MATLAB 代码 |
| run_matlab_file / run_matlab_test_file | 跑脚本 / 跑测试 |
| check_matlab_code | 静态检查（Code Analyzer） |
| detect_matlab_toolboxes | 列出版本和已装工具箱 |
| model_overview / model_read / model_query_params / model_resolve_params | 读 Simulink 模型结构与参数 |
| model_edit | 改模型 |
| model_check / model_read_diagnostics / model_test | 检查、诊断、测试模型 |

## 七、适合拿它干什么

- 课程设计、实验报告：让 AI 按电路或控制框图搭 Simulink 模型，跑仿真，导出波形图；
- 改参数批量仿真、对比结果；
- 写脚本时让它边跑边改，报错自己看自己修。

## 许可

本指南文字以 CC BY 4.0 发布。MATLAB、Simulink 是 The MathWorks, Inc. 的注册商标；本仓库与 MathWorks 无关，所涉工具的许可以官方仓库为准。

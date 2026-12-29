# 小白内存助手

[直接下载 XiaobaiMemory.exe](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/xiaobai-memory-v1.0.0/XiaobaiMemory.exe) · [SHA-256 校验文件](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/xiaobai-memory-v1.0.0/XiaobaiMemory.exe.sha256)

Windows 10 / 11 x64，需 .NET Framework 4.8。双击运行，无需安装、管理员权限、网络或模型密钥。无需下载方舟助手。

打开后查看物理内存占用和可用量。点「智能勾选」可根据内存压力选出候选，确认名称和 PID，再点「整理所选」。可以手动改选，每次最多 3 个进程，成功后间隔至少一分钟。

- 低于 80% 不推荐整理。80% 起选工作集最大的 1 个，90% 起最多选 3 个。阈值是工具的推荐策略。
- 只列出当前用户会话中可见窗口都已最小化、工作集至少 96 MiB、采样期间占用不足单核 5% 的进程。跳过前台程序、常见系统组件、小白、MuMu、MAA 和 ADB 等。无符合条件的应用时，列表为空。
- 再次检查进程身份、窗口和负载后，才请求 Windows [收缩工作集](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-emptyworkingset)。不会结束进程、清空系统缓存、修改启动项或定时在后台运行。多进程应用只处理勾选的 PID。
- 显示的是系统可用内存的前后差值，可能为负。系统会按需重新载入内存页，切回应用可能短暂卡顿。请避开游戏、渲染、下载等仍在工作的程序。低 CPU 占用不代表任务已经结束。

## 本地构建

在本目录使用 PowerShell 运行 `./build.ps1 -Test`。输出在 `bin`，测试仅对专门启动的测试进程执行工作集操作。程序未经代码签名，下载后可用 `Get-FileHash .\XiaobaiMemory.exe` 对照发布页的 SHA-256。

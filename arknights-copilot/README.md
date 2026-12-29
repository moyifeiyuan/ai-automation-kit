# 小白值班记 02–04 · 小白方舟助手

**[下载小白方舟助手 · Windows x64](https://github.com/moyifeiyuan/ai-automation-kit/releases/tag/arknights-desktop-v1.4.0)** · [1.0.0 升级补丁](https://github.com/moyifeiyuan/ai-automation-kit/releases/download/arknights-desktop-v1.4.0/XiaobaiArk-v1.4.0-patch-windows-x64.zip) · [使用与更新说明](DESKTOP.md)

首次使用选完整包。1.0.1 及以后版本点左下角「检查更新」。1.0.0 用户退出助手，将补丁解压到原 EXE 所在目录，保留原来的 `_internal`。

**[1.4.0 对话引导](DESKTOP.md)**　打开首页，发「怎么用」「帮我练 EX-3」「演习复盘」或「电脑有点卡」。常用指令免密钥。支持《雪山降临》OS-EX-2、3、5 普通演习，确认战败后可选调整一次作业再练。另有[独立内存助手](https://github.com/moyifeiyuan/ai-automation-kit/releases/tag/xiaobai-memory-v1.0.0)。

**[1.3.1 稳定性修复](DESKTOP.md)**　战斗中遇到 ADB 读取中断可自动重试，点击和拖动不重发。修复了 OS-10 演习中缄默德克萨斯的名字误识别问题。

**[1.3.0 开荒分析](DESKTOP.md)**　在「单关作战」输入关卡号，点「开荒分析」查看地形，再点「更新公开数据」查看分波路线、站位建议和首领机制。分析不调用模型。OS-10 可选一次实验演习，使用固定阵容。

**[1.2.6 小白人格](DESKTOP.md)**　在首页切换元气小白、冷面吐槽、温柔前辈或简洁值班。直接发送“来一碗炒饭”试试本机回复。点「闲聊」只聊天，不生成任务。

**[1.2.5 口语指令](DESKTOP.md)**　首页新增「试一把」。能区分“最多试一次”和“只重试一次”，核对中文预算、演习与实战、定时和养成目标。明确的常用句式在本机处理。

**[1.2.4 战后剧情处理](DESKTOP.md)**　在「连续推关」中可选自动跳过已核实的本关战后剧情，默认关闭。剧情处理后仍要连续两帧核实本关满星才会继续。

**[1.2.3 稳定性更新](DESKTOP.md)**　修复日常任务成功却被判失败、部分仓库回调无法读取、停止等待后预算锁冲突等问题。增加设备连接诊断、关卡与定时范围核对。升级后请先核对原定时计划，确认任务和每日上限符合预期。

**[1.2.2 用量与预算](DESKTOP.md)**　先点首页示例再发送，无需连接模型。常用指令本机处理，复杂请求才调用已连接的模型。右下角可看输入、输出、缓存、思考与估算金额，设置每日 Token 和费用上限。

**[1.2.1 小白助手](DESKTOP.md)**　首页选服务商，填 API Key，点「开始配置」。小白会测试模型连接、检查本机环境，再按你的话填写计划。试试“推 17-9 到 17-11 险地，最多用 90 理智”，再说“预算改成 60”。确认前不会开战。原有六个页面收在「高级设置」。

**[1.2.0 智能日常](DESKTOP.md)**　可选 08:57 准备 MuMu、09:00 托管，记录断点并生成本地战报。可按目标库存规划材料，按指定关卡刷取。公招、购物和作战结果不明时不重复消费。运行前请核对任务偏好和资源上限。无需模型密钥。

**[1.1.0 连续推关、失败复盘与换队](DESKTOP.md)**　支持同章最多 10 关主线险地。每关可重试 0 到 2 次，自动挑选适配后备，可选让部分技能就绪即开。设定理智上限、核对队列后才会开始。遇到未核实的页面就停。已做离线预检和回放，连续实战仍待验证。

**1.0.2 新增设备自动识别。** 打开「本机设备」，助手会查找常用 MAA 安装目录，读取连接配置和本机 ADB 在线地址。多个候选地址可从下拉框选择。核对后点「保存设备」。

完整解压后双击 `XiaobaiArk.exe`。首页支持 DeepSeek、Kimi 和通义千问。也可以展开「高级设置」，在「单关作战」用「试用示例」体验 AI 选作业。实际打关还需要本机 MAA 和 ADB。下方的 Python 安装步骤适用于命令行版。

**[新增预防补位与只观察模式](ASSIST.md)**。第 17 章的 8 个险地关卡可按主力掉血情况派医疗、重装或快速复活干员。默认只预览。原有的 `--bench` 仍只把后备编进队伍。

**从第三期来的朋友先看 [17-8 险地使用说明](EP03.md)。** 新增 `ark_adverse.py`，支持对已有作业增加地面干员、设置就绪即开、带后备，以及从险地详情页核对首通后启动一局。另有路障冷却离线复核工具。先按下方“准备”安装依赖，再运行 `box` 扫描自己的干员。

把本机 [MAA](https://github.com/MaaAssistantArknights/MaaAssistantArknights) 和 [MAA 作业站](https://prts.maa.plus/) 接起来。可以扫描已持有干员、初筛作业、让本机 MaaCore 预检 JSON，再按一份选好的作业自动部署、撤退和开技能。你负责选关、检查练度和编队、决定是否开战。原单关模式失败后会停止。**没有自动生成新攻略的功能。**

## 准备

在 Windows 上使用国服简体中文、横屏 16∶9 的安卓模拟器。准备 Python 3.11 或更高版本、ADB 和带资源的 Windows MAA。实测核心版本为 6.23.5。MAA 根目录下应有 MaaCore.dll、resource 和 Python/asst/asst.py。若发行包缺少 Python 绑定，请从上游仓库匹配版本的 src/Python 获取。先在 MAA 内确认连接正常，关闭其他正在控制模拟器的任务。

在本目录打开 PowerShell，路径、端口按自己的电脑填写。只连接自己使用的本地模拟器。

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r requirements.txt
$env:MAA_DIR = 'C:\Games\MAA'
$env:ARK_ADB = 'C:\Android\platform-tools\adb.exe'
$env:ARK_ADDRESS = '127.0.0.1:5555'
& $env:ARK_ADB connect $env:ARK_ADDRESS
& $py -I -X utf8 test_arknights.py
```

## 找作业

游戏停在首页时执行 box。它会操作模拟器并把干员资料写到本地 operbox.json。pick 只发送关卡查询，check 还会按作业编号拉取详情并交给本机核心解析。两者使用网络，不开战。已持有的干员、等级和精英化只够初筛，专精、模组和特殊装置仍需进游戏核对。

```powershell
& $py -I -X utf8 ark_firstclear.py box
& $py -I -X utf8 ark_firstclear.py pick OS-EX-6
& $py -I -X utf8 ark_firstclear.py check OS-EX-6
Get-ChildItem .\firstclear\*.json
```

## 第二期的单关流程

选择刚才通过检查的本地 JSON 或自己从作业站导出的完整文件。下例假定你将其另存为 plan.json。先读文件和作者的要求，核对 stage_name、技能、动作、装置和难度。多人备选组建议自行替换为实际干员，同时修改动作中的组名。

1. 在游戏内选中**同一关**并进入编队页，手动配好阵容。编队页只能识别模式，无法再次核对关卡编号。
2. 先预览。第二条命令会启动一局，建议先用演习。模式有 Exercise（普通演习）、Normal（普通实战）、Raid（突袭实战）。实战会花理智。
3. 保持游戏前台，等结算。脚本比对启动模式、任务回调、结算关卡号、三星或突袭标记。证据保存在 firstclear 下，verified.json 表示核验通过。未确认时请检查屏幕，不要连续重跑。

```powershell
& $py -I -X utf8 ark_prepared.py OS-EX-6 .\plan.json Exercise
& $py -I -X utf8 ark_prepared.py OS-EX-6 .\plan.json Exercise --start
```

同目录还有实验命令 `ark_firstclear.py clear 关卡号 --start`，只适用于能导航到的普通关，默认只尝试一局，会改动第四队，可能借一位助战。它依赖核心回调，无法识别时返回未知。第二期用的是手动配队后的单局流程。

## 边界与排错

- 第二期的 `ark_prepared.py` 保留当前编队。险地入口 `ark_adverse.py --start` 会改动第四队。两者都不主动补充理智。一次只运行一个进程。游戏更新、端口、画面比例、技能和费用差异都可能使作业失败。自动操作可能受游戏规则限制，请自行核对并承担账号和资源风险。
- 提示模式不符时，先确认站在编队页，再核对 MAA 模板版本。未找到关卡时更新资源。网络失败时可改用已经下载并确认过的本地 JSON。
- 不要公开 operbox.json、firstclear、截图、设备标识或本地日志。这里没有打包 MaaCore、他人的作业、游戏素材、账号信息或桌宠美术。

本目录自编脚本采用 MIT 许可。上游项目及社区作业归各自作者所有，本工具与游戏、MAA 官方均无隶属关系。

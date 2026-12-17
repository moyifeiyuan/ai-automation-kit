# tia-portal-mcp：让 AI 直接操作博途 V21

一个给 TIA Portal V21 写的 MCP 服务器，一个 Python 文件。接上以后，Claude Code（或别的支持 MCP 的 AI 客户端）可以自己打开博途工程、看硬件和程序块、导出导入块、建变量表、编译并读回报错。

底层用的是西门子官方的 **TIA Portal Openness** 接口，通过 pythonnet 从 Python 调用。

## 14 个工具

| 工具 | 作用 |
|---|---|
| `tia_status` | 列出正在运行的博途进程，以及本服务器连着哪个 |
| `tia_attach` | 连到已经打开的博途（第一次会弹授权框，点"全部允许"） |
| `tia_start` | 新启动一个博途，可以带界面，也可以无界面 |
| `project_open` | 打开工程。老版本工程（.ap16 等）要加 `upgrade=true`，会在旁边生成一个 V21 的新工程，原工程不动 |
| `project_close` / `project_save` | 关闭、保存 |
| `project_info` | 设备、模块订货号、固件版本、PLC 名 |
| `list_blocks` | 程序块列表：分组、名字、类型编号、语言、是否一致 |
| `export_block` | 导出块。`xml` 是 SimaticML（梯形图也能导），`source` 是 SCL/STL/DB 文本 |
| `import_block_xml` | 导入 SimaticML 块，分组不存在会自动建 |
| `import_scl_source` | 导入 .scl / .db / .awl / .udt 源文件并生成块 |
| `compile` | 编译软件或硬件，返回错误和警告 |
| `list_tags` / `set_tags` | 读变量表 / 批量建变量 |

## 需要什么

- Windows，TIA Portal **V21**（STEP 7），安装时带上 Openness（默认会装）
- 你的 Windows 账号在 **Siemens TIA Openness** 用户组里（见下面第 1 步）
- Python 3.9 以上（64 位）
- 一个 MCP 客户端，比如 Claude Code

别的版本（V17 到 V20）没测过。它们的 Openness 库文件名不一样，要改 `_init()` 里加载的 dll 名和注册表路径。

## 安装

**1. 把自己加进 Openness 用户组。** 右键"此电脑"→ 管理 → 本地用户和组 → 组 → `Siemens TIA Openness` → 添加你的账号。加完要**注销重新登录**（或重启）才生效。不做这一步，连接时会报没有权限。

**2. 装依赖。**

```
cd tia-portal-mcp
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

**3. 注册到 Claude Code。**

```
claude mcp add --scope user tia-v21 -- C:\完整路径\tia-portal-mcp\.venv\Scripts\python.exe C:\完整路径\tia-portal-mcp\tia_mcp_server.py
```

别的客户端按它自己的方式配 stdio 类型的 MCP，命令就是上面那个 python 加脚本路径。

**4. 试一下。** 打开博途和一个工程，然后对 AI 说"连上博途，看看这个工程里有什么"。第一次连接博途会弹一个 Openness 授权框，点"全部允许"。

Openness 库的位置从注册表自动找。找不到的话设环境变量 `TIA_OPENNESS_DIR`，指到博途安装目录下的 `PublicAPI\V21\net48`。导出的文件默认放在脚本旁边的 `exports` 目录，可以用 `TIA_EXPORT_DIR` 改。日志在 `server.log`。

## 用法举例

- "把这个工程里 OB1 导出来，讲讲每个程序段在干什么"
- "按这张 IO 表建变量表"
- "写一个星三角启动的 FB，用 SCL，导进去编译，有错就改到没错"
- "把这个 V16 的工程升级到 V21，编译一遍看有没有问题"

梯形图的做法是让 AI 写 SimaticML（XML）再导入。能用，但格式很啰嗦，坑见 [docs/SimaticML梯形图笔记.md](docs/SimaticML梯形图笔记.md)。能用 SCL 的地方优先用 SCL。

## 注意

- **先备份工程。** 导入带 `overwrite=true` 会覆盖同名块，`set_tags` 带 `clear_all=true` 会清空所有变量表。
- 它**不会下载到 PLC**，也不碰 PLCSIM。这两个没做。
- 所有 Openness 调用都排在同一个线程里执行，所以一次只做一件事。启动博途要一分钟左右，编译大工程也慢，是正常的。
- 无界面启动的博途，用完记得让 AI 关掉工程，否则后台会留一个 `Siemens.Automation.Portal` 进程。
- 本仓库**不包含**任何西门子的库文件，运行时从你本机的博途安装目录加载。需要正版博途和授权。

本项目与西门子（Siemens）无关。MIT 许可。

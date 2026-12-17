# jlc-board：让 AI 从一句需求画到嘉立创下单页

一个给 Claude Code（或别的能跑命令的 AI）用的 PCB 流水线。你说要什么板子，AI 选料、写一份板子描述，后面全是脚本：

```
立创料号 → board.py（元件、坐标、网络） → KiCad 摆件 → freerouting 自动布线 → 铺地 → DRC
        → Gerber / BOM / 坐标文件（嘉立创格式）
        → 在嘉立创EDA 专业版里原样重建（用 EDA 专用免费券时需要） → 自动填下单页，停在提交之前
```

核心思路：**立创料号是唯一的元件来源**。封装和引脚名用 easyeda2kicad 从立创库转成 KiCad 格式，所以同一个料号在 KiCad 和嘉立创EDA 里焊盘位置一致，KiCad 里布好的线可以原样画回嘉立创EDA。

## 需要的软件

- Windows，Python 3.10 以上
- KiCad 9 或 10（用它自带的 python 和 kicad-cli）
- Java 17 以上，加 [freerouting](https://github.com/freerouting/freerouting/releases) 的 jar 包（放到本目录改名 `freerouting.jar`，或在 config.json 里填路径）
- Edge 浏览器（只有嘉立创EDA 重建、下单、搜料号用到）

## 安装

```
cd jlc-board
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

KiCad 装在默认位置能自动找到。找不到就把 `config.example.json` 复制成 `config.json` 改路径。

给 Claude Code 用：把整个目录放到技能目录下（`SKILL.md` 就是技能说明），或者在对话里让它先读 `SKILL.md`。

## 试一下

```
.venv\Scripts\python jb.py all examples\usb_uart
```

跑完看 `examples\usb_uart\build\routed_top.png`，生产文件在 `build\fab\`。

| 样例 | 内容 |
|---|---|
| examples/usb_uart | Type-C 转串口小板（CH340C），20×30mm |
| examples/f103_min | STM32F103C8T6 最小系统，46×38mm |
| examples/motor_daq | 实战板：STM32H743VIT6 + 三路电流模拟前端 + TF 卡 + SPI 屏，88×72mm，86 个元件 |
| examples/vib_probe | 配套的 IIS3DWB 振动探头小板 |

## 命令

| 命令 | 作用 |
|---|---|
| `jb.py part C8734` / `pins C8734` | 查料号的封装、库别、价格 / 列引脚名 |
| `jb.py search IIS3DWB` | 按型号搜料号（走已登录的嘉立创EDA 器件库） |
| `jb.py place <目录>` | 摆件，查重叠出界，列出没接线的引脚，出预览图 |
| `jb.py route <目录>` | 自动布线、铺地、DRC |
| `jb.py fab <目录>` | Gerber 压缩包、BOM、坐标文件 |
| `jb.py ioc <目录> <x.ioc>` | 和 STM32CubeMX 的引脚配置互相核对 |
| `jb.py browser` | 打开带调试端口的 Edge，嘉立创账号自己登录 |
| `jb.py eda <目录>` | 在嘉立创EDA 里重建工程并跑它的 DRC |
| `jb.py order <目录> eda\|gerber` | 填下单页到提交之前 |

board.py 的写法和踩过的坑都在 [SKILL.md](SKILL.md)。

## 必须知道的几件事

- **脚本不会点"提交订单"，也不会付款。** 填完表就停，你自己核对后再点。
- 自动布线只保证连通和间距，不懂信号完整性。高速、射频、大电流、强电的板子不要指望它。
- 规则检查过了不等于电路对。原理是 AI 定的，下单前自己过一遍，尤其是电源和引脚定义。
- 嘉立创的网页和免费券规则会变，重建和下单脚本是按 2026 年 12 月的页面写的，失效了欢迎提 issue。
- 只做了双面板。贴片下单只会勾选"需要贴片"，后面传 BOM 和坐标文件要手工走。
- 嘉立创EDA 重建用的是它自带的"运行脚本"功能和公开的扩展 API，操作的是你自己账号里的工程。

本项目与嘉立创、立创商城、KiCad、freerouting 均无关系。MIT 许可。

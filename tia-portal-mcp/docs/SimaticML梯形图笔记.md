# 让 AI 写梯形图：SimaticML 的坑

博途的梯形图没有文本源文件格式，只能导出导入 SimaticML（XML）。下面是在 V21 上实际踩出来的，写给 AI 看也行，直接贴进提示词。

最省事的办法：**先从工程里导出一个类似的块**（`export_block`，fmt 用 xml），让 AI 照着它的结构改，不要凭空写。

## 块头

`<SW.Blocks.OB>`（FC、FB 同理）的 AttributeList 里这几项必须有，缺了导入会报 `Missing 'Namespace' identifier attribute` 之类的错：

- HeaderAuthor、HeaderFamily、HeaderName（可以是空的，但要有这个元素）
- Namespace
- IsIECCheckEnabled
- SetENOAutomatically

## 常用指令的写法

| 指令 | Part Name | 要点 |
|---|---|---|
| 常开触点 | `Contact` | |
| 常闭触点 | `Contact` | 里面加 `<Negated Name="operand"/>` |
| 上升沿 / 下降沿触点 | `PContact` / `NContact` | 能流引脚叫 `pre`，边沿存储位引脚叫 `bit` |
| 线圈、置位、复位 | `Coil` / `SCoil` / `RCoil` | |
| 并联 | `O` | 用 `TemplateValue Name="Card"` 写分支数 |
| 比较 | `Eq` `Ne` `Gt` `Lt` `Ge` `Le` | 用 `SrcType` 写数据类型，能流引脚是 `pre` |
| 传送 | `Move` | `Card` 写输出个数，引脚 `en` / `in` / `out1` |
| 定时器、计数器 | `TON`、`CTUD` 等 | 要带 `<Instance>`，还要 `time_type` / `value_type` |
| 移位 | `SHR` / `SHL` | 只写 `SrcType`，**不要**写 Version 属性；引脚 `en` / `IN` / `N` / `OUT` |

## V21 里导不进去的指令

循环移位 `ROR` / `ROL` 在梯形图里用 Openness 导不进去。各种写法都报 `An instruction with the name 'ROR' cannot be found`，而 `SHR` / `SHL` 是好的。

绕过办法：写一个很小的 SCL 函数，里面调用 `ROR(...)`，梯形图里用 `<Call>` 调这个函数。

## 源文件编码

交给 `import_scl_source` 的 .scl / .db 文件要存成**带 BOM 的 UTF-8**（Python 里是 `utf-8-sig`）。存成普通 UTF-8，博途会按 ANSI 读，中文块名变成乱码。

## 其他

- 博途的界面不吃模拟的鼠标键盘消息，别指望用脚本去点它的窗口。要做的事都走 Openness。
- 后台截博途的窗口可以用 `PrintWindow(hwnd, hdc, 2)`，不抢焦点。配合 `block.ShowInEditor()` 能截到梯形图编辑器的画面。
- 编译报错信息是一棵树，服务器已经把非成功的节点摊平返回了。

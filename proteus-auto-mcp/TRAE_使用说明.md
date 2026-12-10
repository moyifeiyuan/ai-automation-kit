# 给 Trae AI 的使用说明（proteus-auto MCP）

MCP 已经装好并连接成功（服务器名 `proteus-auto`，12 个工具）。**不要再重装、不要改 mcp.json、不要自己写别的 Proteus 脚本**，直接调用工具即可。

## 固定流程
1. `proteus_start`：启动 Proteus 并开启原生 MCP。每次会话先调一次。
2. `search_parts`（关键字）→ `part_info`（器件名）：确认库里的器件名和引脚名。不要凭记忆猜器件名。
3. `build_schematic`：传 `spec`（components + nets）和 `project_path`（.pdsprj 的绝对路径）。
   返回里的 `verification.nets_ok / nets_checked` 相等才算画对；不相等就按返回的断开/短路信息改 spec 重画。
4. `run_simulation`：`sim_seconds` 给仿真时刻（如 2），返回各元件电压/电流/电平。
5. `component_image`：需要看数码管、LED、电机显示时用。
6. `stop_simulation`：结束。

## spec 写法
```json
{"title": "demo",
 "components": [{"ref": "R1", "part": "RES", "value": "1k"},
                {"ref": "D1", "part": "LED-RED"}],
 "nets": [{"name": "+5V", "pins": ["R1.1"]},
          {"name": "N1",  "pins": ["R1.2", "D1.A"]},
          {"name": "GND", "pins": ["D1.K"]}]}
```
- 引脚写 `位号.引脚名` 或 `位号.引脚号`。
- 网络名 `GND` 画接地，`+5V` / `VCC` / `+12V` 画电源端子，不需要放电池。
- 标题、位号、网络名只用英文和数字（ASCII）。
- 单片机固件：`"props": {"PROGRAM": "D:/fw/main.hex", "CLOCK": "12MHz"}`。
- 不给 x/y 就自动布局。

## 注意
- Proteus 原生的 37 个工具通过 `proteus_native_call` 调用（参数：`tool` = 工具名，`arguments` = 该工具的参数）。
- 仿真没运行过时不要调原生的 `interactive_get_status`。
- 仿真运行中不能点按键、调传感器；要测不同温度就改 spec 里的属性重画。
- 已知会让仿真卡死的器件：电机两端并电容、`MOTOR-DC`、带 SPICE 模型的三极管（用通用 `NPN` / `PNP`）。
- 入门示例：`examples/blink555.json`（NE555 闪烁电路）。

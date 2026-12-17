# -*- coding: utf-8 -*-
"""电机故障诊断采集主板：STM32H743VIT6 + 三路电流模拟前端 + 振动探头口(SPI) + 键相 + TF 卡 + SPI 屏 + Type-C 串口。
坐标 mm，原点板左上角。"""
BOARD = dict(name="motor_daq", w=88, h=72, layers=2, pour="GND")

C100N, C10U, C22P, C2U2, C1U, C4N7, C1N = "C14663", "C19702", "C1653", "C23630", "C15849", "C53987", "C1588"
R10K, R1K, R5K1, R33, R100, R0 = "C25804", "C21190", "C23186", "C23140", "C22775", "C21189"
LED, HDR4, XH3, SW, BAT54S, FB = "C2286", "C124378", "C144394", "C318884", "C408389", "C80165"

MX, MY = 46, 40          # 单片机中心
PARTS = {
    "U1": dict(lcsc="C114409", value="STM32H743VIT6", at=(MX, MY), rot=270),
    # ---------- 电源 ----------
    "J1": dict(lcsc="C165948", value="TYPE-C", at=(72, 4.5), rot=180, overhang=True),
    "R1": dict(lcsc=R5K1, value="5.1k", at=(78.5, 7), rot=90),
    "R2": dict(lcsc=R5K1, value="5.1k", at=(65.5, 7), rot=90),
    "U3": dict(lcsc="C84681", value="CH340C", at=(72, 16.5), rot=270),
    "C1": dict(lcsc=C100N, value="100nF", at=(65, 11)),
    "U2": dict(lcsc="C6186", value="AMS1117-3.3", at=(71, 28)),
    "C2": dict(lcsc=C10U, value="10uF", at=(78, 24.5)),
    "C3": dict(lcsc=C10U, value="10uF", at=(78, 28)),
    "C4": dict(lcsc=C10U, value="10uF", at=(78, 31.5)),
    "D1": dict(lcsc=LED, value="PWR", at=(83, 17), rot=90),
    "R3": dict(lcsc=R1K, value="1k", at=(83, 21), rot=90),
    # ---------- 单片机外围 ----------
    "Y1": dict(lcsc="C115962", value="8MHz", at=(30.5, 36.0), rot=270),
    "C5": dict(lcsc=C22P, value="22pF", at=(26.5, 33.95)),
    "C6": dict(lcsc=C22P, value="22pF", at=(26.5, 38.05)),
    "C7": dict(lcsc=C100N, value="100nF", at=(35.4, 36.6), rot=90),     # VDD11
    "C8": dict(lcsc=C100N, value="100nF", at=(39.4, 51), rot=0),        # VDD27
    "C9": dict(lcsc=C100N, value="100nF", at=(54.2, 51), rot=0),        # VDD50
    "C10": dict(lcsc=C100N, value="100nF", at=(57, 32.6), rot=0),       # VDD75
    "C11": dict(lcsc=C100N, value="100nF", at=(39.4, 29), rot=0),       # VDD100
    "C12": dict(lcsc=C2U2, value="2.2uF", at=(50.6, 51), rot=0),        # VCAP48
    "C13": dict(lcsc=C2U2, value="2.2uF", at=(57, 34.8), rot=0),        # VCAP73
    "C14": dict(lcsc=C10U, value="10uF", at=(35.6, 29), rot=0),
    "C15": dict(lcsc=C100N, value="100nF", at=(35.9, 47.6), rot=270),    # VDDA
    "C16": dict(lcsc=C1U, value="1uF", at=(33.8, 47.6), rot=270),        # VREF+
    "SW1": dict(lcsc=SW, value="RESET", at=(12, 7)),
    "C17": dict(lcsc=C100N, value="100nF", at=(18.5, 7), rot=90),
    "SW2": dict(lcsc=SW, value="BOOT", at=(25, 7)),
    "R4": dict(lcsc=R10K, value="10k", at=(31.5, 7), rot=90),
    "SW3": dict(lcsc=SW, value="KEY", at=(80, 56)),
    "D2": dict(lcsc=LED, value="LED1", at=(64, 41.8)),
    "R5": dict(lcsc=R1K, value="1k", at=(60, 41.8)),
    "D3": dict(lcsc=LED, value="LED2", at=(64, 39.6)),
    "R6": dict(lcsc=R1K, value="1k", at=(60, 39.6)),
    # ---------- 接口 ----------
    "J2": dict(lcsc=HDR4, value="SWD", at=(84.5, 40), rot=270, labels=["3V3", "DIO", "CLK", "GND"]),
    "J3": dict(lcsc="C91145", value="TF", at=(47, 11), rot=180),
    "C18": dict(lcsc=C100N, value="100nF", at=(43, 19.3)),
    "C19": dict(lcsc=C10U, value="10uF", at=(43, 21.5)),
    "R7": dict(lcsc=R33, value="33", at=(49.2, 20), rot=90),            # SD_CLK
    "J4": dict(lcsc="C5665", value="VIB", at=(66.5, 65.5)),
    "C20": dict(lcsc=C100N, value="100nF", at=(58, 59)),
    "R8": dict(lcsc=R33, value="33", at=(62, 52), rot=90),              # SCK
    "R9": dict(lcsc=R33, value="33", at=(64.2, 52), rot=90),            # MOSI
    "R10": dict(lcsc=R33, value="33", at=(66.4, 52), rot=90),           # CS
    "J5": dict(lcsc="C492407", value="LCD", at=(43, 68.5), labels=["GND", "3V3", "SCL", "SDA", "RES", "DC", "CS", "BLK"]),
    "J7": dict(lcsc=HDR4, value="I2C", at=(28.5, 13.5), labels=["3V3", "SCL", "SDA", "GND"]),
    "R11": dict(lcsc=R10K, value="10k", at=(32.6, 19.8), rot=90),
    "R12": dict(lcsc=R10K, value="10k", at=(35.2, 19.8), rot=90),
    # ---------- 模拟电源、中点 ----------
    "FB1": dict(lcsc=FB, value="220R@100M", at=(24, 51)),
    "C21": dict(lcsc=C10U, value="10uF", at=(27.5, 51)),
    "C22": dict(lcsc=C100N, value="100nF", at=(31, 51)),
    "U4": dict(lcsc="C7378", value="MCP6004", at=(23.5, 27.5), rot=270),
    "R13": dict(lcsc=R10K, value="10k", at=(30.5, 23.3)),
    "R14": dict(lcsc=R10K, value="10k", at=(30.5, 25.6)),
    "C23": dict(lcsc=C1U, value="1uF", at=(34.3, 24.5), rot=90),
    # ---------- 四个安装孔 ----------
    "H1": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(4, 4)),
    "H2": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(84, 4)),
    "H3": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(4, 68)),
    "H4": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(84, 68)),
}

NETS = {
    "+5V": ["J1.VBUS", "U2.VIN", "C2.1"],
    "+3V3": ["U2.VOUT", "C3.1", "C4.1", "U1.VDD", "U1.VBAT", "C7.1", "C8.1", "C9.1", "C10.1", "C11.1", "C14.1",
             "U3.VCC", "U3.V3", "C1.1", "R3.1", "J2.1", "J3.4", "C18.1", "C19.1", "J4.1", "C20.1", "J5.2", "J7.1",
             "R11.1", "R12.1", "SW2.1", "FB1.1"],
    "+3V3A": ["FB1.2", "C21.1", "C22.1", "U1.VDDA", "U1.VREF+", "C15.1", "C16.1", "U4.VDD", "R13.1"],
    "GND": ["J1.GND", "J1.EH", "R1.2", "R2.2", "U3.GND", "C1.2", "U2.GND", "C2.2", "C3.2", "C4.2", "D1.K",
            "U1.VSS", "U1.VSSA", "C5.1", "C6.1", "C7.2", "C8.2", "C9.2", "C10.2", "C11.2", "C12.2", "C13.2", "C14.2",
            "C15.2", "C16.2", "SW1.4", "C17.2", "R4.2", "SW3.4", "D2.K", "D3.K", "J2.4",
            "J3.6", "J3.10", "J3.11", "J3.12", "J3.13", "C18.2", "C19.2",
            "J4.2", "J4.4", "J4.6", "J4.8", "C20.2", "J5.1", "J7.4", "C21.2", "C22.2", "U4.VSS", "R14.2", "C23.2"],
    "CC1": ["J1.CC1", "R1.1"], "CC2": ["J1.CC2", "R2.1"],
    "USB_DP": ["J1.DP1", "J1.DP2", "U3.D+"], "USB_DN": ["J1.DN1", "J1.DN2", "U3.D-"],
    "PWR_A": ["R3.2", "D1.A"],
    "UART_TX": ["U1.PA9", "U3.RXD"], "UART_RX": ["U1.PA10", "U3.TXD"],
    "VCAP1": ["U1.48", "C12.1"], "VCAP2": ["U1.73", "C13.1"],
    "OSC_IN": ["U1.PH0", "Y1.1", "C5.2"], "OSC_OUT": ["U1.PH1", "Y1.2", "C6.2"],
    "NRST": ["U1.NRST", "SW1.1", "C17.1"],
    "BOOT0": ["U1.BOOT0", "R4.1", "SW2.4"],
    "KEY": ["U1.PD11", "SW3.1"],
    "LED1": ["U1.PD12", "R5.1"], "LED1_A": ["R5.2", "D2.A"],
    "LED2": ["U1.PD13", "R6.1"], "LED2_A": ["R6.2", "D3.A"],
    "SWDIO": ["U1.PA13", "J2.2"], "SWCLK": ["U1.PA14", "J2.3"],
    # TF 卡 SDMMC1
    "SD_D0": ["U1.PC8", "J3.7"], "SD_D1": ["U1.PC9", "J3.8"], "SD_D2": ["U1.PC10", "J3.1"], "SD_D3": ["U1.PC11", "J3.2"],
    "SD_CMD": ["U1.PD2", "J3.3"], "SD_CK": ["U1.PC12", "R7.1"], "SD_CLK": ["R7.2", "J3.5"], "SD_CD": ["U1.PD3", "J3.9"],
    # 振动探头 SPI2
    "VIB_SCK": ["U1.PB13", "R8.1"], "VIB_SCK_J": ["R8.2", "J4.3"],
    "VIB_MISO": ["U1.PB14", "J4.5"],
    "VIB_MOSI": ["U1.PB15", "R9.1"], "VIB_MOSI_J": ["R9.2", "J4.7"],
    "VIB_CS": ["U1.PB12", "R10.1"], "VIB_CS_J": ["R10.2", "J4.9"],
    "VIB_INT": ["U1.PD8", "J4.10"],
    # SPI 屏 SPI4
    "LCD_SCL": ["U1.PE12", "J5.3"], "LCD_SDA": ["U1.PE14", "J5.4"],
    "LCD_RES": ["U1.PE10", "J5.5"], "LCD_DC": ["U1.PE13", "J5.6"], "LCD_CS": ["U1.PE11", "J5.7"], "LCD_BLK": ["U1.PE9", "J5.8"],
    "I2C_SCL": ["U1.PB8", "J7.2", "R11.2"], "I2C_SDA": ["U1.PB9", "J7.3", "R12.2"],
    # 中点 1.65V
    "VMID_DIV": ["R13.2", "R14.1", "C23.1", "U4.VIND+"],
    "VMID": ["U4.VIND-", "U4.VOUTD"],
}

# ---------- 三路电流通道 + 键相 ----------
ADC_PIN = {"A": "PC0", "B": "PC1", "C": "PC2_C"}
OPA = {"A": "A", "B": "B", "C": "C"}
ROW = {"A": 19, "B": 30, "C": 41}
n = 30
for ch in "ABC":
    y = ROW[ch]
    j, rb, rs, rm, cf, d, ro, co = (f"J1{ch}", f"RB{ch}", f"RS{ch}", f"RM{ch}", f"CF{ch}", f"D{ch}", f"RO{ch}", f"CO{ch}")
    PARTS[j] = dict(lcsc=XH3, value=f"I{ch}", at=(5.5, y), rot=90, labels=["5V", "SIG", "GND"])
    PARTS[rb] = dict(lcsc=R100, value="burden", at=(10.8, y), rot=90, dnp=True)
    PARTS[rs] = dict(lcsc=R10K, value="10k", at=(13.6, y - 1.3))
    PARTS[rm] = dict(lcsc=R10K, value="10k", at=(13.6, y + 1.3))
    PARTS[d] = dict(lcsc=BAT54S, value="BAT54S", at=(17.2, y))
    PARTS[cf] = dict(lcsc=C4N7, value="4.7nF", at=(17.2, y + 2.8))
    NETS["+5V"].append(f"{j}.1")
    NETS["GND"] += [f"{j}.3", f"{rb}.2", f"{cf}.2", f"{d}.1"]
    NETS["+3V3A"].append(f"{d}.2")
    NETS[f"SIG_{ch}"] = [f"{j}.2", f"{rb}.1", f"{rs}.1"]
    NETS[f"IN_{ch}"] = [f"{rs}.2", f"{rm}.1", f"{cf}.1", f"{d}.3", f"U4.VIN{OPA[ch]}+"]
    NETS["VMID"].append(f"{rm}.2")
    NETS[f"BUF_{ch}"] = [f"U4.VIN{OPA[ch]}-", f"U4.VOUT{OPA[ch]}", f"{ro}.1"]
    NETS[f"ADC_I{ch}"] = [f"{ro}.2", f"{co}.1", f"U1.{ADC_PIN[ch]}"]
    NETS["GND"].append(f"{co}.2")
for i, ch in enumerate("ABCM"):                       # 运放输出到 ADC 脚的 RC，贴近单片机
    PARTS[f"RO{ch}"] = dict(lcsc=R100, value="100", at=(27.7, 41.0 + i * 2.0))
    PARTS[f"CO{ch}"] = dict(lcsc=C4N7, value="4.7nF", at=(31.0, 41.0 + i * 2.0))
NETS["VMID"].append("ROM.1")
NETS["ADC_VMID"] = ["ROM.2", "COM.1", "U1.PC3_C"]
NETS["GND"].append("COM.2")

# 键相/转速输入（集电极开路或 5V 推挽都行）
PARTS["J1T"] = dict(lcsc=XH3, value="TACH", at=(5.5, 52), rot=90, labels=["5V", "SIG", "GND"])
PARTS["RT1"] = dict(lcsc=R10K, value="10k", at=(11, 50.7))     # 上拉
PARTS["RT2"] = dict(lcsc=R10K, value="10k", at=(11, 53.3))     # 串联限流
PARTS["DT"] = dict(lcsc=BAT54S, value="BAT54S", at=(15, 52))
PARTS["CT"] = dict(lcsc=C1N, value="1nF", at=(18.5, 52), rot=90)
NETS["+5V"].append("J1T.1")
NETS["GND"] += ["J1T.3", "DT.1", "CT.2"]
NETS["+3V3"] += ["RT1.1", "DT.2"]
NETS["TACH_IN"] = ["J1T.2", "RT1.2", "RT2.1"]
NETS["TACH"] = ["RT2.2", "DT.3", "CT.1", "U1.PA5"]

POWER = {"+5V": 0.4, "+3V3": 0.3, "+3V3A": 0.3, "GND": 0.3}
SILK = [dict(text="MOTOR DAQ H743 V1", x=44, y=60.5, size=1.2),
        dict(text="IA", x=5.5, y=13.6, size=1.0), dict(text="IB", x=5.5, y=24.6, size=1.0),
        dict(text="IC", x=5.5, y=35.6, size=1.0), dict(text="TACH", x=5.5, y=46.6, size=1.0)]

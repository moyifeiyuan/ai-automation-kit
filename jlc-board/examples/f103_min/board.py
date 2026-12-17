# -*- coding: utf-8 -*-
"""STM32F103C8T6 最小系统板（工具自测用）。坐标单位 mm，原点在板左上角，at 是封装中心。"""
BOARD = dict(name="f103_min", w=46, h=38, layers=2, pour="GND")

C100N, C10U, C22P = "C14663", "C19702", "C1653"
R10K, R1K, LED = "C25804", "C21190", "C2286"
HDR4 = "C124378"

PARTS = {
    "U1": dict(lcsc="C8734", value="STM32F103C8T6", at=(25, 20)),
    # 3.3V 稳压
    "U2": dict(lcsc="C6186", value="AMS1117-3.3", at=(7.5, 7)),
    "C4": dict(lcsc=C10U, value="10uF", at=(14, 4.5)),
    "C5": dict(lcsc=C10U, value="10uF", at=(14, 9.5)),
    # 8MHz 晶振
    "Y1": dict(lcsc="C115962", value="8MHz", at=(12.5, 19.5), rot=90),
    "C1": dict(lcsc=C22P, value="22pF", at=(8, 16.5)),
    "C2": dict(lcsc=C22P, value="22pF", at=(8, 22.5)),
    # 复位
    "SW1": dict(lcsc="C318884", value="RESET", at=(7, 31)),
    "C3": dict(lcsc=C100N, value="100nF", at=(14, 26)),
    # 去耦
    "C6": dict(lcsc=C100N, value="100nF", at=(19.5, 13)),
    "C7": dict(lcsc=C100N, value="100nF", at=(32, 14), rot=90),
    "C8": dict(lcsc=C100N, value="100nF", at=(30.5, 27)),
    "C9": dict(lcsc=C100N, value="100nF", at=(18, 27)),
    # 启动配置
    "R1": dict(lcsc=R10K, value="10k", at=(24.5, 12.5)),
    "R2": dict(lcsc=R10K, value="10k", at=(24, 28)),
    # 用户灯 PC13（低电平亮）、电源灯
    "D1": dict(lcsc=LED, value="LED", at=(21, 4)),
    "R3": dict(lcsc=R1K, value="1k", at=(21, 7)),
    "D2": dict(lcsc=LED, value="PWR", at=(28, 4)),
    "R4": dict(lcsc=R1K, value="1k", at=(28, 7)),
    # 接口
    "J1": dict(lcsc=HDR4, value="SWD", at=(41.5, 11), rot=270, labels=["3V3", "DIO", "CLK", "GND"]),
    "J2": dict(lcsc=HDR4, value="UART", at=(41.5, 27), rot=270, labels=["5V", "TX", "RX", "GND"]),
    "J3": dict(lcsc=HDR4, value="PA0-3", at=(26, 34.5), labels=["PA0", "PA1", "PA2", "PA3"]),
}

NETS = {
    "+5V": ["J2.1", "U2.VIN", "C4.1"],
    "+3V3": ["U2.VOUT", "C5.1", "U1.VDD", "U1.VDDA", "U1.VBAT", "C6.1", "C7.1", "C8.1", "C9.1",
             "J1.1", "D1.A", "D2.A"],
    "GND": ["U2.GND", "C4.2", "C5.2", "U1.VSS", "U1.VSSA", "C6.2", "C7.2", "C8.2", "C9.2", "C1.2", "C2.2",
            "C3.2", "SW1.4", "R1.2", "R2.2", "R4.2", "J1.4", "J2.4"],
    "OSC_IN": ["U1.PD0", "Y1.1", "C1.1"],
    "OSC_OUT": ["U1.PD1", "Y1.2", "C2.1"],
    "NRST": ["U1.NRST", "SW1.1", "C3.1"],
    "BOOT0": ["U1.BOOT0", "R1.1"],
    "BOOT1": ["U1.PB2", "R2.1"],
    "LED": ["U1.PC13", "R3.1"],
    "LED_K": ["R3.2", "D1.K"],
    "PWR_K": ["D2.K", "R4.1"],
    "SWDIO": ["U1.PA13", "J1.2"],
    "SWCLK": ["U1.PA14", "J1.3"],
    "UART_TX": ["U1.PA9", "J2.2"],
    "UART_RX": ["U1.PA10", "J2.3"],
    "PA0": ["U1.PA0", "J3.1"], "PA1": ["U1.PA1", "J3.2"], "PA2": ["U1.PA2", "J3.3"], "PA3": ["U1.PA3", "J3.4"],
}

POWER = {"+5V": 0.4, "+3V3": 0.3, "GND": 0.3}     # 线宽 mm（0.5mm 脚距的芯片，电源线别超过 0.3）

SILK = [dict(text="F103 MIN", x=8, y=36.5, size=1.0)]

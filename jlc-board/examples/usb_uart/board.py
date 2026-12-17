# -*- coding: utf-8 -*-
"""Type-C 转串口小板（CH340C）。工具自测用的第二块板。"""
BOARD = dict(name="usb_uart", w=20, h=30, layers=2, pour="GND")

PARTS = {
    "J1": dict(lcsc="C165948", value="TYPE-C", at=(10, 25.5), overhang=True),
    "U1": dict(lcsc="C84681", value="CH340C", at=(10, 13.5), rot=90),
    "C1": dict(lcsc="C14663", value="100nF", at=(3, 20)),
    "C2": dict(lcsc="C14663", value="100nF", at=(17, 20)),
    "R1": dict(lcsc="C23186", value="5.1k", at=(3.5, 23), rot=90),
    "R2": dict(lcsc="C23186", value="5.1k", at=(16.5, 23), rot=90),
    "D1": dict(lcsc="C2286", value="PWR", at=(17.5, 12), rot=90),
    "R3": dict(lcsc="C21190", value="1k", at=(2.5, 12), rot=90),
    "J2": dict(lcsc="C124378", value="UART", at=(10, 2.5), labels=["5V", "TX", "RX", "GND"]),
}

NETS = {
    "VBUS": ["J1.VBUS", "U1.VCC", "C1.1", "J2.1", "R3.1"],
    "GND": ["J1.GND", "J1.EH", "U1.GND", "C1.2", "C2.2", "R1.2", "R2.2", "J2.4", "D1.K"],
    "V3": ["U1.V3", "C2.1"],
    "CC1": ["J1.CC1", "R1.1"],
    "CC2": ["J1.CC2", "R2.1"],
    "USB_DP": ["J1.DP1", "J1.DP2", "U1.D+"],
    "USB_DN": ["J1.DN1", "J1.DN2", "U1.D-"],
    "TXD": ["U1.TXD", "J2.2"],
    "RXD": ["U1.RXD", "J2.3"],
    "LED_A": ["R3.2", "D1.A"],
}
POWER = {"VBUS": 0.4, "GND": 0.3}
SILK = [dict(text="USB-UART", x=10, y=9, size=1.0, bottom=True)]

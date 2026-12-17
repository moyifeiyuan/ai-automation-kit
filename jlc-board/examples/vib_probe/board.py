# -*- coding: utf-8 -*-
"""振动探头小板：IIS3DWB 三轴加速度计，10 芯排线接主板 VIB 口。贴在电机壳上，用两颗 M3 螺丝或胶固定。"""
BOARD = dict(name="vib_probe", w=36, h=22, layers=2, pour="GND")

PARTS = {
    "U1": dict(lcsc="C717702", value="IIS3DWB", at=(11, 11)),
    "C1": dict(lcsc="C14663", value="100nF", at=(11, 14.5)),          # VDD_IO
    "C2": dict(lcsc="C14663", value="100nF", at=(15, 11.5), rot=90),  # VDD
    "C3": dict(lcsc="C19702", value="10uF", at=(15, 16)),
    "FB1": dict(lcsc="C80165", value="220R@100M", at=(15, 6.5)),
    "R1": dict(lcsc="C23140", value="33", at=(9.6, 7.6)),                 # MISO 串阻
    "R2": dict(lcsc="C25804", value="10k", at=(12.5, 4.6)),             # CS 上拉
    "J1": dict(lcsc="C5665", value="VIB", at=(27, 11), rot=90),
    "H1": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(4, 4)),
    "H2": dict(fp="MountingHole:MountingHole_3.2mm_M3", at=(4, 18)),
}
NETS = {
    "+3V3": ["J1.1", "FB1.1"],
    "VS": ["FB1.2", "U1.VDD", "U1.VDD_IO", "C1.1", "C2.1", "C3.1", "R2.1"],
    "GND": ["J1.2", "J1.4", "J1.6", "J1.8", "U1.6", "U1.7", "U1.2", "U1.3", "C1.2", "C2.2", "C3.2"],
    "SCK": ["J1.3", "U1.13"],
    "MISO_S": ["U1.1", "R1.1"], "MISO": ["R1.2", "J1.5"],
    "MOSI": ["J1.7", "U1.14"],
    "CS": ["J1.9", "U1.12", "R2.2"],
    "INT1": ["J1.10", "U1.4"],
}
POWER = {"+3V3": 0.3, "VS": 0.3, "GND": 0.3}
SILK = [dict(text="VIB PROBE", x=13, y=20.3, size=0.9)]

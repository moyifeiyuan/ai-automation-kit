# -*- coding: utf-8 -*-
"""立创料号 -> KiCad 封装 + 引脚表 + 元件信息。

每个料号在 cache/<Cxxx>/ 下各存一份：
  Cxxx.kicad_sym   符号（只用来读引脚名）
  Cxxx.pretty/     封装（和嘉立创EDA 里的封装同源，焊盘位置一致）
  info.json        名称、封装名、厂家、单价、库存、基础库/扩展库、引脚表
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "cache")

PIN_RE = re.compile(r'\(pin\s+\S+\s+\S+.*?\(name\s+"((?:[^"\\]|\\.)*)".*?\(number\s+"([^"]*)"', re.S)


def _no_proxy_env():
    env = dict(os.environ)
    env["NO_PROXY"] = "*"          # 立创接口在国内，直连更快更稳
    return env


def fetch(lcsc, refresh=False):
    """确保料号已下载，返回 info 字典。"""
    lcsc = lcsc.strip().upper()
    if not re.fullmatch(r"C\d+", lcsc):
        raise ValueError(f"不是立创料号: {lcsc}")
    d = os.path.join(CACHE, lcsc)
    info_path = os.path.join(d, "info.json")
    if os.path.exists(info_path) and not refresh:
        return json.load(open(info_path, encoding="utf-8"))
    os.makedirs(d, exist_ok=True)
    exe = os.path.join(os.path.dirname(sys.executable), "easyeda2kicad.exe")
    r = subprocess.run([exe, "--lcsc_id", lcsc, "--symbol", "--footprint", "--overwrite",
                        "--output", os.path.join(d, lcsc)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=_no_proxy_env())
    pretty = os.path.join(d, lcsc + ".pretty")
    mods = [f for f in os.listdir(pretty)] if os.path.isdir(pretty) else []
    sym = os.path.join(d, lcsc + ".kicad_sym")
    if not mods or not os.path.exists(sym):
        raise RuntimeError(f"{lcsc} 下载失败（料号不存在，或没有封装）:\n{r.stdout[-400:]}{r.stderr[-400:]}")
    pins = {}
    for name, num in PIN_RE.findall(open(sym, encoding="utf-8").read()):
        pins[num] = name
    meta = _meta(lcsc)
    info = {
        "lcsc": lcsc,
        "footprint": os.path.splitext(mods[0])[0],
        "pretty": pretty,
        "pins": pins,
        **meta,
    }
    json.dump(info, open(info_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return info


def _meta(lcsc):
    os.environ["NO_PROXY"] = "*"
    try:
        from easyeda2kicad.easyeda.easyeda_api import EasyedaApi
        d = EasyedaApi().get_cad_data_of_component(lcsc_id=lcsc)
        cp = d["dataStr"]["head"]["c_para"]
        sz = d.get("szlcsc") or {}
        return {
            "title": d.get("title", ""),
            "desc": (d.get("description") or "")[:200],
            "mpn": cp.get("Manufacturer Part", ""),
            "maker": cp.get("Manufacturer", ""),
            "package": cp.get("package", ""),
            "prefix": cp.get("pre", "").rstrip("?"),
            "basic": cp.get("JLCPCB Part Class", "") == "Basic Part",
            "smt": bool(d.get("SMT")),
            "price": sz.get("price"),
            "stock": sz.get("stock"),
        }
    except Exception as e:                      # 信息拿不到不影响画板
        return {"title": "", "meta_error": str(e)[:200]}


def resolve_pin(info, key):
    """把 'PA5' / 'VDD' / '12' 解析成焊盘号列表。
    先按焊盘号精确匹配；再按引脚名：完全相同，或名字被 - / _ 分段后有一段相同
    （STM32 的 'PA0-WKUP'、'PD0-OSC_IN' 这类复合名用 'PA0'、'PD0' 就能指到）。"""
    pins = info["pins"]
    if key in pins:
        return [key]
    # 引脚名里的低有效标记 ~{RTS}、结尾的点 "NC." 去掉再比
    pins = {n: re.sub(r"[~{}]|\.$", "", name) for n, name in pins.items()}
    k = key.upper()
    exact = [n for n, name in pins.items() if name.upper() == k]
    if exact:
        return exact
    seg = [n for n, name in pins.items() if k in re.split(r"[-/ ]", name.upper())]
    if seg:
        return seg
    # 'VDD' -> VDD_1, VDD_2 ...（同名电源脚带编号后缀）
    return [n for n, name in pins.items() if re.fullmatch(re.escape(k) + r"_?\d+", name.upper())]


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for c in sys.argv[1:]:
        i = fetch(c)
        kind = "基础库" if i.get("basic") else "扩展库"
        print(f"{i['lcsc']}  {i.get('title')}  [{i.get('package')}]  {kind}  {i.get('price')}  库存{i.get("stock")}  {len(i['pins'])}脚")

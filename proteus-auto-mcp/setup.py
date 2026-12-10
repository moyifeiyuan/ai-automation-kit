"""One-time setup: locate Proteus, write config.json, build the device index, print the MCP config.

Run through install.bat (which creates the virtual environment first)."""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.stdout.reconfigure(encoding="utf-8")


def find_pds():
    cands = []
    for root in (r"C:\Program Files (x86)\Labcenter Electronics", r"C:\Program Files\Labcenter Electronics"):
        cands += list(Path(root).glob("Proteus 9*/BIN/PDS.EXE")) if Path(root).exists() else []
    for drive in "CDEFG":
        for sub in ("Proteus", "Proteus 9 Professional", "Labcenter Electronics/Proteus 9 Professional"):
            p = Path(f"{drive}:/{sub}/BIN/PDS.EXE")
            if p.exists():
                cands.append(p)
    return cands


def find_library(pds: Path):
    cands = [pds.parent.parent / "LIBRARY", pds.parent.parent / "DATA" / "LIBRARY",
             Path(r"C:\ProgramData\Labcenter Electronics\Proteus 9 Professional\LIBRARY")]
    for drive in "CDEFG":
        cands.append(Path(f"{drive}:/Proteus/Library"))
    return [c for c in cands if c.exists() and any(f.suffix.lower() == ".lib" for f in c.iterdir())]


def ask(prompt, found):
    if found:
        print(f"{prompt}: {found[0]}")
        a = input("  回车确认，或输入其它路径: ").strip().strip('"')
        return Path(a) if a else found[0]
    while True:
        a = input(f"{prompt}（没有自动找到，请输入完整路径）: ").strip().strip('"')
        if a and Path(a).exists():
            return Path(a)
        print("  路径不存在")


pds = ask("Proteus 主程序 PDS.exe", find_pds())
lib = ask("Proteus 器件库目录（含 DEVICE.LIB 的 LIBRARY 文件夹）", find_library(pds))
(HERE / "config.json").write_text(json.dumps({"pds_exe": str(pds), "library": str(lib)}, ensure_ascii=False, indent=1),
                                  encoding="utf-8")

sys.path.insert(0, str(HERE))
import config  # noqa: E402

bad = config.check_build(str(pds))
if bad:
    print(f"\n[警告] 你的 Proteus 不是 {config.SUPPORTED_BUILD}（这些文件不同：{', '.join(bad)}）。")
    print("       本工具按地址调用 Proteus 内部函数，只支持这个版本；在其它版本上会拒绝运行。")
else:
    print(f"\nProteus 版本检查通过：{config.SUPPORTED_BUILD}")

print("\n正在扫描器件库建立索引（约 15 秒）...")
import libscan  # noqa: E402
idx = libscan.build_index([str(lib)], HERE / "device_index.json")
print(f"索引完成：{len(idx)} 个器件")

py = HERE / ".venv" / "Scripts" / "python.exe"
cfg = {"mcpServers": {"proteus-auto": {"command": str(py), "args": [str(HERE / "server.py")]}}}
(HERE / "mcp_config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
print("\n安装完成。")
print("Claude Code 接入命令：")
print(f'  claude mcp add proteus-auto -- "{py}" "{HERE / "server.py"}"')
print("Trae / Claude Desktop：把 mcp_config.json 的内容加入 MCP 配置。")

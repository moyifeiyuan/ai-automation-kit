"""在独立的 Windows x64 构建环境运行，产物只包含程序、依赖和说明。"""

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import ark_updates as updates
import ark_memory

NAME = "XiaobaiArk"
PY = Path(sys.base_prefix)


def freeze(out):
    if "--use-release-memory" in sys.argv:
        exe = out / "XiaobaiMemory.exe"
        if updates.digest(exe) != "fbebcf97b2fc31797e4573d5122c66f5763c0319a29bf5f75e2f839ca82c6985":
            raise ValueError("内存工具与已发布的独立版不一致。")
    else:
        exe = ark_memory.compile_tool(out)
    (out / "xiaobai_memory_payload.py").write_text("DATA = " + repr(exe.read_bytes()), encoding="ascii")
    exe.with_suffix(".exe.sha256").write_text(updates.digest(exe) + "  " + exe.name + chr(10), encoding="ascii")
    # 一些 Windows Python 3.13 虚拟环境不会自动找到 Tcl。
    for name in ("tcl", "tk"):
        lib = PY / "tcl" / f"{name}8.6"
        if lib.is_dir():
            os.environ[name.upper() + "_LIBRARY"] = str(lib)
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--paths", str(out),
            "--hidden-import", "xiaobai_memory_payload",
            "--onedir",
            "--windowed",
            "--noupx",
            "--name",
            NAME,
            "--specpath",
            str(out),
            "--workpath",
            str(out / "work"),
            "--distpath",
            str(out / "dist"),
            # RapidOCR 1.2.3 uses short imports for the three components named in config.yaml.
            "--paths",
            str(metadata.distribution("rapidocr-onnxruntime").locate_file("rapidocr_onnxruntime")),
            "--hidden-import",
            "ch_ppocr_v3_det",
            "--hidden-import",
            "ch_ppocr_v3_rec",
            "--hidden-import",
            "ch_ppocr_v2_cls",
            "--collect-data",
            "rapidocr_onnxruntime",
            "--collect-binaries",
            "onnxruntime",
            "--hidden-import",
            "ctypes.util",
            "--hidden-import",
            "PIL.ImageTk",
            str(ROOT / "ark_desktop.py"),
        ],
        cwd=ROOT,
        check=True,
    )


def notices(app):
    folder = app / "licenses"
    folder.mkdir(exist_ok=True)
    shutil.copyfile(PY / "LICENSE.txt", folder / "CPython.txt")
    for tcl in ("tcl8.6", "tk8.6"):
        license_file = PY / "tcl" / tcl / "license.terms"
        if license_file.exists():
            shutil.copyfile(license_file, folder / (tcl + ".txt"))
    versions = {}
    for dep in metadata.distributions():
        name = dep.metadata["Name"]
        if name.lower() in ("pip", "setuptools", "wheel"):
            continue
        versions[name] = dep.version
        for n, file in enumerate(dep.files or []):
            if not file.name.lower().startswith(("license", "copying", "notice", "thirdpartynotices")):
                continue
            src = Path(dep.locate_file(file))
            if src.is_file() and src.suffix not in (".py", ".pyc"):
                shutil.copyfile(src, folder / f"{name}_{n}_{file.name}")
    # RapidOCR 1.2.3 carries Apache-2.0 metadata but its wheel omits the license text.
    shutil.copyfile(next(folder.glob("packaging_*_LICENSE.APACHE")), folder / "RapidOCR-Apache-2.0.txt")
    (folder / "versions.json").write_text(
        json.dumps(versions, indent=2, sort_keys=True), encoding="utf-8"
    )


def package(out):
    app = out / "dist" / NAME
    if not (app / ("XiaobaiArk.exe")).is_file():
        raise FileNotFoundError("请先运行构建。")
    notices(app)
    for name in ("DESKTOP.md", "ASSIST.md", "EP03.md", "README.md", "LICENSE"):
        shutil.copyfile(ROOT / name, app / name)
    (app / "先读我.txt").write_text(
        "首次安装请完整解压，保留 _internal 文件夹，双击 XiaobaiArk.exe。\n"
        "从 1.0.0 升级请先退出旧版，将补丁解压并覆盖到原 XiaobaiArk.exe 所在目录。\n"
        "1.0.1 及以后可点左下角的检查更新，安装后重新打开助手。\n"
        "智能日常无需模型密钥。保存后可从定时管理启用 09:00 托管，移除时恢复旧开关。\n"
        "连续推关仅限主线险地首通。设置理智上限，核对每关备选后再启动。会改动第四队。\n"
        "自动跳过战后剧情默认关闭，可在连续推关预检前勾选。提示手动处理时请停在结算页。\n"
        "试一把默认失败即停。只重试一次允许再打一局。发送后请核对关卡、次数和理智预算。\n"
        "首页可切换四种人格。发「来一碗炒饭」体验本机回复。自由闲聊点「闲聊」，联网可能计费。\n"
        "单关作战 → 开荒分析。点击更新公开数据获取路线与图鉴，分析不调用模型。\n"
        "右下角的内存助手可独立使用。只整理勾选的后台工作集，应用可能重新占用内存。\n"
        "OS-EX-2、3、5 普通详情页可试用「演习与复盘」，默认一局。装置和技能见 DESKTOP.md。\n"
        "OS-10 可单独试用一次实验演习。请先读 DESKTOP.md，核对编队、技能和蓝色 PLAN。\n"
        "首页示例可直接发送。右下角可看用量与预算，默认每天 20000 Token。\n"
        "复杂目标可用自己的 API Key 连接模型。测试与联网对话可能计费。\n"
        "高级设置中的本机设备页可诊断连接。已设定时请核对任务与局数上限。多开时选择目标地址，核对后保存。详见 DESKTOP.md。\n",
        encoding="utf-8-sig",
    )
    version = re.search(
        r'^VERSION = "([0-9.]+)"', (ROOT / "ark_desktop.py").read_text("utf-8"), re.MULTILINE
    )[1]
    (app / updates.MARKER).write_text(updates.runtime_id(app) + "\n", encoding="ascii")
    patch = out / f"{NAME}-v{version}-patch-windows-x64.zip"
    with zipfile.ZipFile(patch, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for name in updates.FILES:
            z.write(app / name, arcname=name)
    archive = Path(
        shutil.make_archive(str(out / f"{NAME}-v{version}-windows-x64"), "zip", app.parent, NAME)
    )
    for path in (patch, archive):
        checksum = updates.digest(path)
        path.with_suffix(".zip.sha256").write_text(checksum + "  " + path.name + "\n", encoding="ascii")
        print(path, checksum)


if __name__ == "__main__":
    if os.name != "nt" or sys.maxsize < 2**32:
        sys.exit("需要 64 位 Windows Python。")
    target = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT / "build-desktop"
    target.mkdir(parents=True, exist_ok=True)
    if "--package-only" not in sys.argv:
        freeze(target)
    if "--freeze-only" not in sys.argv:
        package(target)

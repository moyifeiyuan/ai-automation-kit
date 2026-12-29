"""Launch the same optional memory window as the standalone Windows build."""

import hashlib
import os
import subprocess
import tempfile
from pathlib import Path


def payload():
    try:
        import xiaobai_memory_payload as built
    except ImportError:
        # Running the source tree without a PyInstaller build.
        with tempfile.TemporaryDirectory() as tmp:
            return compile_tool(Path(tmp)).read_bytes()
    return built.DATA


def compile_tool(folder):
    source = Path(__file__).resolve().parents[1] / "xiaobai-memory" / "Memory.cs"
    csc = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    target = folder / "XiaobaiMemory.exe"
    subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:winexe",
            "/platform:x64",
            "/optimize+",
            "/codepage:65001",
            "/out:" + str(target),
            str(source),
        ],
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return target


def materialize(home, data):
    # Keep the update protocol and the old shared runtime unchanged.
    folder = home / "tools" / hashlib.sha256(data).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "XiaobaiMemory.exe"
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as out:
            out.write(data)
        try:
            os.replace(out.name, target)
        finally:
            Path(out.name).unlink(missing_ok=True)
    if target.is_symlink() or target.read_bytes() != data:
        raise ValueError("内存工具文件与内置版本不一致，已停止。")
    return target


def launch(home):
    target = materialize(home, payload())
    subprocess.Popen([str(target)], cwd=target.parent)


def status():
    import ctypes as c

    class Info(c.Structure):
        _fields_ = [
            ("length", c.c_uint32),
            ("load", c.c_uint32),
            ("total", c.c_uint64),
            ("available", c.c_uint64),
            ("other", c.c_uint64 * 5),
        ]

    data = Info()
    data.length = c.sizeof(data)
    if not c.windll.kernel32.GlobalMemoryStatusEx(c.byref(data)):
        raise OSError("无法读取系统内存。")
    return data.load, data.available / 2**30, data.total / 2**30

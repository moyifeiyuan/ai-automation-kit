"""Windows 桌面版的最小 MaaCore C 接口。使用独立进程，每个进程只加载一个本机核心。"""

import ctypes as c
import json
import os
from pathlib import Path


class Native:
    CallBackType = c.CFUNCTYPE(None, c.c_int, c.c_char_p, c.c_void_p)
    current = None
    lib = None

    @classmethod
    def load(cls, path, user_dir):
        if cls.lib is not None:
            raise RuntimeError("请在新进程中加载 MAA。")
        root = Path(path).resolve()
        cls.directory = os.add_dll_directory(str(root))
        lib = cls.lib = c.WinDLL(str(root / "MaaCore.dll"))
        ptr, char, num, ok, size = c.c_void_p, c.c_char_p, c.c_int, c.c_bool, c.c_uint64
        specs = {
            "SetUserDir": (ok, char),
            "LoadResource": (ok, char),
            "CreateEx": (ptr, cls.CallBackType, ptr),
            "Destroy": (None, ptr),
            "SetInstanceOption": (ok, ptr, num, char),
            "Connect": (ok, ptr, char, char, char),
            "AppendTask": (num, ptr, char, char),
            "Start": (ok, ptr),
            "Stop": (ok, ptr),
            "Running": (ok, ptr),
            "GetImage": (size, ptr, ptr, size),
        }
        for name, (result, *args) in specs.items():
            func = getattr(lib, "Asst" + name)
            func.argtypes, func.restype = args, result
        return lib.AsstSetUserDir(user_dir.encode()) and lib.AsstLoadResource(path.encode())

    def __init__(self, callback):
        self.callback = callback
        self.ptr = self.lib.AsstCreateEx(callback, None)
        if not self.ptr:
            raise RuntimeError("MAA 初始化失败，请检查本机资源是否匹配。")
        Native.current = self

    @classmethod
    def close(cls):
        obj = cls.current
        if obj:
            if obj.running():
                obj.stop()
            obj.lib.AsstDestroy(obj.ptr)
            cls.current = None

    def set_instance_option(self, kind, value):
        return self.lib.AsstSetInstanceOption(self.ptr, kind, value.encode())

    def connect(self, adb, address):
        return self.lib.AsstConnect(self.ptr, adb.encode(), address.encode(), b"General")

    def append_task(self, task, params):
        return self.lib.AsstAppendTask(
            self.ptr, task.encode(), json.dumps(params, ensure_ascii=False).encode()
        )

    def start(self):
        return self.lib.AsstStart(self.ptr)

    def running(self):
        return self.lib.AsstRunning(self.ptr)

    def stop(self):
        return self.lib.AsstStop(self.ptr)

    def get_image(self, size):
        buf = c.create_string_buffer(size)
        used = self.lib.AsstGetImage(self.ptr, buf, size)
        return buf[:used] if 0 < used <= size else None


def native_binding():
    return Native, 2  # InstanceOptionType.touch_type

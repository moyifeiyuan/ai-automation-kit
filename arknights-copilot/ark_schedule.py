"""Windows 交互用户日常定时。只接管同一时间的 MAA 开关。"""
import json
import os
import subprocess
import sys
import time
import shutil
from pathlib import Path
from datetime import datetime
import ark_daily as daily
from ark_firstclear import save

MARKER = daily.BASE / "schedule.json"
TASK = "XiaobaiArk-Daily"
PREP = "XiaobaiArk-Prepare"
PACKAGE = "com.hypergryph.arknights"

REGISTER = r"""
$ErrorActionPreference='Stop'
$name=$env:XB_TASK
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) { throw 'Task name already exists' }
$at=[datetime]::Today.AddMinutes([int]$env:XB_MINUTES)
if ($at -le (Get-Date)) { $at=$at.AddDays(1) }
$trigger=New-ScheduledTaskTrigger -Daily -At $at
$action=New-ScheduledTaskAction -Execute $env:XB_EXE -Argument $env:XB_ARG -WorkingDirectory (Split-Path -Parent $env:XB_EXE)
$settings=New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal=New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description 'XiaobaiArk scheduled daily tasks' | Out-Null
"""
REMOVE = r"""
$ErrorActionPreference='Stop'
$t=Get-ScheduledTask -TaskName $env:XB_TASK -ErrorAction SilentlyContinue
if ($t) {
 if ($t.Actions.Count -ne 1 -or $t.Actions[0].Execute -ne $env:XB_EXE -or $t.Actions[0].Arguments -ne $env:XB_ARG -or $t.State -eq 'Running') { throw 'Task changed or running' }
 Unregister-ScheduledTask -TaskName $env:XB_TASK -Confirm:$false
}
"""


def task(name, exe, create):
    prep = name == PREP
    env = dict(os.environ, XB_TASK=name, XB_EXE=str(exe), XB_MINUTES="537" if prep else "540",
               XB_ARG="--daily-prepare" if prep else "--daily-auto")
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    proc = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", REGISTER if create else REMOVE],
                          capture_output=True, env=env, creationflags=subprocess.CREATE_NO_WINDOW, timeout=40)
    if proc.returncode:
        raise ValueError(f"{name} 定时修改失败，检查任务是否已存在、正在运行或已被改动。")


def switches(doc, when):
    return [t for t in doc["Timers"]["List"] if (t.get("Hour"), t.get("Minute")) == when]


def install(profile, exe, index="", external=False):
    daily.build(profile)
    if not profile.get("enabled"):
        raise ValueError("请勾选「允许定时执行」并保存。")
    if not Path(exe).is_file() or Path(exe).name.lower() != "xiaobaiark.exe":
        raise ValueError("请在完整解压的 Windows 便携版中安装定时。")
    if MARKER.exists():
        raise ValueError("已有定时，修改计划直接保存即可。更换路径请先移除旧定时。")
    if daily.maa_running():
        raise ValueError("请退出 MAA 后再安装定时。")
    device = profile["device"]
    cfg = Path(device["maa"]) / "config/gui.new.json"
    doc = daily.read(cfg)
    if not doc:
        raise ValueError("未找到 MAA 的 gui.new.json，请先配置并退出 MAA。")
    timers = [t for t in switches(doc, (9, 0)) if t.get("IsEnabled")]
    ids = [t["Id"] for t in timers]
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    folder = daily.BASE / "backup" / stamp
    folder.mkdir(parents=True)
    backup = folder / cfg.name
    shutil.copy2(cfg, backup)
    names = [TASK]
    if index != "":
        if not str(index).isdecimal() or not (Path(device["adb"]).parent / "MuMuManager.exe").is_file():
            raise ValueError("MuMu 多开编号无效，或 ADB 旁没有 MuMuManager.exe。")
        names.insert(0, PREP)
    created = []
    try:
        for name in names:
            task(name, exe, True)
            created.append(name)
        if timers:
            if cfg.read_bytes() != backup.read_bytes() or daily.maa_running():
                raise ValueError("MAA 配置已变化，请退出后重新安装。")
            for timer in timers:
                timer["IsEnabled"] = False
            save(cfg, doc)
        save(MARKER, dict(exe=str(exe), tasks=names, config=str(cfg), backup=str(backup),
                          ids=ids, index=str(index), external=external))
    except Exception:
        if timers and daily.read(cfg) == doc:
            shutil.copy2(backup, cfg)
        for name in reversed(created):
            task(name, exe, False)
        raise


def uninstall():
    info = daily.read(MARKER)
    if not info:
        raise ValueError("没有小白定时安装记录。")
    if daily.maa_running():
        raise ValueError("先退出 MAA，避免配置冲突。")
    for name in info["tasks"]:
        if name not in (PREP, TASK):
            raise ValueError("定时任务名异常。")
        task(name, info["exe"], False)
    if info["ids"]:
        path = Path(info["config"])
        cfg = daily.read(path)
        for item in switches(cfg, (9, 0)):
            if item["Id"] in info["ids"]:
                item["IsEnabled"] = True
        save(path, cfg)
    MARKER.unlink()


def prepare():
    profile = daily.read(daily.PROFILE)
    info = daily.read(MARKER)
    if not info or not profile or not profile.get("enabled"):
        return 0
    if (datetime.now().hour, datetime.now().minute) < (8, 57):
        return 0
    index = info["index"]
    if not index.isdecimal():
        return 1
    marker = daily.BASE / "prepare.json"
    manager = Path(profile["device"]["adb"]).parent / "MuMuManager.exe"
    if not manager.is_absolute() or not manager.is_file():
        raise ValueError("请检查 MuMu 安装目录")
    def cmd(action, *args):
        p = subprocess.run([str(manager), action, "-v", index, *args], capture_output=True, check=True,
                           creationflags=subprocess.CREATE_NO_WINDOW, timeout=25)
        data = json.loads(p.stdout)
        if data.get("errcode") or data.get("error_code"):
            raise ValueError("MuMu 管理器返回错误")
        return data
    save(marker, dict(at=daily.stamp(), status="启动中"))
    try:
        if not cmd("info").get("is_process_started"):
            cmd("control", "launch", "-pkg", PACKAGE)
        for _ in range(50):
            current = cmd("info")
            if current.get("is_android_started") and current.get("adb_port"):
                if "127.0.0.1:" + str(current["adb_port"]) != profile["device"]["address"]:
                    raise ValueError("模拟器编号和 ADB 端口不一致，停止。")
                if cmd("control", "app", "info", "-pkg", PACKAGE).get("state") != "running":
                    cmd("control", "app", "launch", "-pkg", PACKAGE)
                save(marker, dict(at=daily.stamp(), status="就绪"))
                return 0
            time.sleep(3)
        raise ValueError("MuMu 启动超时")
    except Exception as exc:
        save(marker, dict(at=daily.stamp(), status=str(exc)[:150]))
        return 1

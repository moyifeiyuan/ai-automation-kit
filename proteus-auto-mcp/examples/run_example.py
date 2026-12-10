"""不经过 AI，直接跑一个例子：画 555 闪烁电路并仿真 3 秒。
用法（在解压目录下）： .venv/Scripts/python examples/run_example.py
"""
import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.stdout.reconfigure(encoding="utf-8")
import pipeline

spec = json.loads((HERE / "blink555.json").read_text(encoding="utf-8"))
out = HERE / "output" / "blink555.pdsprj"
rep = pipeline.build_project(spec, str(out))
print("工程:", rep["project"])
print("网表校验:", rep["verification"])
res = pipeline.run_until(3.0)
print("仿真:", res)
snap = pipeline.snapshot(["U1", "D1", "C1"])
for k, v in snap.items():
    print(k, v.get("TERMINALS"))
pipeline.proteus().stop_sim()

"""Installation settings: environment variables > config.json (written by setup.py) > defaults.

See config.example.json for the file format."""
from __future__ import annotations

import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
_cfg = {}
try:
    _cfg = json.loads((HERE / "config.json").read_text(encoding="utf-8"))
except Exception:
    pass

PDS_EXE = os.environ.get("PROTEUS_PDS") or _cfg.get("pds_exe") or r"C:\Program Files (x86)\Labcenter Electronics\Proteus 9 Professional\BIN\PDS.EXE"
LIBRARY_DIRS = [d for d in (os.environ.get("PROTEUS_LIBRARY") or _cfg.get("library") or r"C:\ProgramData\Labcenter Electronics\Proteus 9 Professional\LIBRARY").split(";") if d]

# The in-process agent calls internal functions by address, so it only works with the exact
# Proteus build it was reverse engineered on: 9.1 SP2 (Build 42460). File sizes are the check.
SUPPORTED_BUILD = "Proteus 9.1 SP2 (Build 42460)"
EXPECTED_SIZES = {"PDS.exe": 2092744, "IMPORTER.dll": 800768, "AppFrame.dll": 1542656,
                  "LxlQt.dll": 479232, "LxlCore.dll": 644608, "VSMDEBUG.dll": 1414656}


def check_build(pds_exe: str | None = None) -> list[str]:
    """Names of binaries whose size differs from the supported build (empty list = OK)."""
    bin_dir = Path(pds_exe or PDS_EXE).parent
    bad = []
    for name, size in EXPECTED_SIZES.items():
        f = bin_dir / name
        if not f.exists() or f.stat().st_size != size:
            bad.append(name)
    return bad

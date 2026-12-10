"""Set the sheet size of a saved .pdsprj (same-length edit of the two size integers).

The design header (first 4 KB of ROOT.DSN) holds the size as two identical (width, height) i32 pairs;
the byte 10 bytes before them is the standard-size index (A4=4, A3=3 verified; A2..A0 assumed 2..0)
which is what the sheet frame is drawn from. In addition each sheet in ROOT.DSN starts with  "ISIS CIRCUIT FILE" 0x1A 0x00, three u16, then
i32 width and i32 height in units of 2540 per thou (A4 work area = 10000 x 7000 thou).
Proteus must not have the project open while the file is patched.
"""
from __future__ import annotations

import struct
import zipfile
from pathlib import Path

MAGIC = b"ISIS CIRCUIT FILE" + bytes([0x1A, 0x00])
UNIT = 2540
SIZE_INDEX = {(44000, 32000): 0, (32000, 21000): 1, (21000, 15000): 2, (15000, 10000): 3, (10000, 7000): 4}


def set_sheet_size(path: str | Path, width_thou: int, height_thou: int) -> int:
    """Returns the number of sheets changed."""
    path = Path(path)
    with zipfile.ZipFile(path) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    n = 0
    out = []
    for info, data in items:
        if info.filename.upper().endswith(".DSN"):
            buf = bytearray(data)
            # design header: the sheet size is stored as two identical (width, height) pairs
            for off in range(0, min(len(buf), 0x1000) - 16):
                w, h, w2, h2 = struct.unpack_from("<4i", buf, off)
                if (w, h) == (w2, h2) and 1000 * UNIT <= w <= 60000 * UNIT and 1000 * UNIT <= h <= 60000 * UNIT                         and w % UNIT == 0 and h % UNIT == 0:
                    struct.pack_into("<4i", buf, off, width_thou * UNIT, height_thou * UNIT,
                                     width_thou * UNIT, height_thou * UNIT)
                    # 10 bytes before the pair: sheet-size index (A0=0 .. A4=4) that the frame is drawn from
                    idx = SIZE_INDEX.get((width_thou, height_thou))
                    if idx is not None and off >= 10 and buf[off - 10] <= 4:
                        buf[off - 10] = idx
                    n += 1
                    break
            pos = 0
            while True:
                pos = buf.find(MAGIC, pos)
                if pos < 0:
                    break
                off = pos + len(MAGIC) + 6
                w, h = struct.unpack_from("<ii", buf, off)
                if 1000 * UNIT <= w <= 60000 * UNIT and 1000 * UNIT <= h <= 60000 * UNIT:
                    struct.pack_into("<ii", buf, off, width_thou * UNIT, height_thou * UNIT)
                    n += 1
                pos = off
            data = bytes(buf)
        out.append((info, data))
    if n:
        tmp = path.with_suffix(".tmp")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            for info, data in out:
                z.writestr(info, data)
        tmp.replace(path)
    return n

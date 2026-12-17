import sys, json
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8")
from playwright.sync_api import sync_playwright
from web.eda import Eda
qs = sys.argv[1:]
with sync_playwright() as pw:
    e = Eda(pw)
    for q in qs:
        js = """const r = await eda.lib_Device.search(%s, undefined, undefined, undefined, 12, 1);
        return (r||[]).map(d=>[d.supplierId||d.lcscId||'', d.name, d.manufacturer||'', (d.footprint&&d.footprint.name)||d.footprintName||'', d.description||'', d.jlcInventory, d.lcscInventory, d.jlcPrice||d.lcscPrice, d.jlcLibraryClassification||d.libraryType||'']);""" % json.dumps(q)
        try:
            r = e.run(js, 40)
        except Exception as ex:
            print("==", q, "ERR", str(ex)[:300]); continue
        print("==", q)
        for x in r: print("  ", x)

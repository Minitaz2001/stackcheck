import json, sys
from pathlib import Path
import openpyxl

RAW = Path(__file__).resolve().parents[1] / "handoff" / "v0.1" / "sources" / "raw"
for f in ["opendata_ll84_meta", "opendata_pluto_meta"]:
    m = json.loads((RAW / f"{f}.json").read_text(encoding="utf-8"))
    cols = [c["fieldName"] for c in m["columns"]]
    print("==", f, m.get("name"), len(cols))
    print(cols)

wb = openpyxl.load_workbook(RAW / "ll97_cbl26.xlsx", read_only=True)
ws = wb["Sustainability_CBL"]
for i, r in enumerate(ws.iter_rows(min_row=1, max_row=12, values_only=True)):
    print(i + 1, r)
print("rows", ws.max_row)
dd = wb["Data_Dictionary"]
for r in dd.iter_rows(min_row=1, max_row=40, values_only=True):
    if any(r):
        print([x for x in r if x])

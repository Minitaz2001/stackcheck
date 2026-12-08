"""Parse the ESPM emissions-factor tables out of 1 RCNY 103-14 page text (raw reading order)
and write handoff/v0.1/rules/ll97_factors.yaml with a per-row page citation.

Periods are detected by their table headers ("2024 – 2029 Emissions Factor", ...). A row is
"<ESPM name> <decimal>"; names that wrap onto two lines are joined. Every parsed row records the
PDF page it was found on, and gates.py re-checks each row against that page.
"""
import re
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[1]
TXT = ROOT / "handoff/v0.1/sources/text/ll97_rule_103_14"
OUT = ROOT / "handoff/v0.1/rules/ll97_factors.yaml"
HDR = re.compile(r"(20\d\d)\s*[–-]\s*(20\d\d)\s+Emissions\s+Factor", re.I)
ROW = re.compile(r"^(?P<name>[A-Za-z].*?)\s+(?P<val>0(?:\.\d+)?)\s*$")  # names may hold digits (K-12); "0" is a valid factor


def main():
    tables, period, pending = {}, None, ""
    for pg in range(4, 12):
        f = TXT / f"p{pg:04d}.raw.txt"
        if not f.exists():
            continue
        for line in f.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            h = HDR.search(s)
            if h:
                period, pending = f"{h.group(1)}_{h.group(2)}", ""
                tables.setdefault(period, {})
                continue
            if period is None or not s:
                continue
            if s.startswith("ESPM Property Type") or s.startswith("tCO2") or "per sf" in s:
                continue
            m = ROW.match(s)
            if m:
                name = (pending + " " + m.group("name")).strip() if pending else m.group("name").strip()
                name = re.sub(r"\s+", " ", name)
                tables[period][name] = {"factor_tco2e_per_sf": m.group("val"), "page": pg}
                pending = ""
            elif re.match(r"^\(?[ivx]+\)|^\([a-z0-9]+\)|^[a-z]\.", s) or len(s) > 70:
                # prose (next subparagraph) ends the table
                if tables.get(period):
                    period, pending = None, ""
            else:
                pending = (pending + " " + s).strip()
    doc = {
        "doc_id": "ll97_rule_103_14",
        "description": "ESPM property-type emissions factors (tCO2e per sf of that use's gross floor area), parsed from 1 RCNY 103-14 subdivision (c)(3).",
        "section": "1 RCNY 103-14(c)(3)",
        "periods": {p: {"row_count": len(rows), "rows": rows} for p, rows in tables.items()},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True), encoding="utf-8")
    for p, rows in tables.items():
        print(p, len(rows), "rows; Office =", rows.get("Office"), "; pages", sorted({r["page"] for r in rows.values()}))


if __name__ == "__main__":
    main()

"""Silent-bug lint over decompiled ConEd calculators (tools/xlsx_decompile.py JSON), v27 against its v26 twin.

    python -I tools/xlsx_lint.py                       # every v27 workbook in pairs.json -> coned_tools/lint.json
    python -I tools/xlsx_lint.py --only dcv-calculator-v-27,elevator-drive-system-upgrade-v27

Each check generalises a defect already confirmed by hand in CONED_XLSX_BUGS.md Part B, so the lint is calibrated:
it must re-find B1/B2/B3/B5/B7 and B11 on the workbooks they came from (tests/test_xlsx_lint.py checks that).

  L1 REF       a formula containing #REF! (B2, B7, B8)
  L2 HOLE      a formula column with a constant or blank where the copied-down formula should be (B1: a stray
               backtick in place of the total), or a cell that is a formula in v26 and a constant in v27
  L3 DATE_EQ   an equality test against a date (B3: C7=DATE(2027,1,1), meant >=)
  L4 EXPIRED   a comparison against a date cell or DATE() literal that is before the program year (B3's bonus
               window 2024-12-01..2025-05-01)
  L5 STALE     a v26 C&I rate or cap literal (0.19, 0.30, 0.35, 1,000,000) still inside a v27 formula, or a constant
               cell holding one under an incentive / rate label (B4, chiller D48)
  L6 ROW_CAP   an absolute cap inside a formula that is copied down a column (B5: the 2.5M cap per row, nothing on
               the project total)
  L7 NEW_ERR   a formula cell whose cached value is an Excel error in v27 where the same sheet!cell was not in v26
  L8 LIST_DRIFT  list validations on one column of one sheet whose source ranges cover the same column of the
               same sheet but end on different rows (B11: F7 lists AJ7:AJ840, F8:F64 list AJ7:AJ415). Read from the
               raw xlsx: openpyxl drops x14 (cross-sheet) validations, so the decompiler JSON never sees them

Findings are leads for a human read, not verdicts; the md report says which were read and what they turned out to be.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "build" / "audit" / "coned_tools"
JSON_DIR = TOOLS / "json"

REF = re.compile(r"(\$?)([A-Z]{1,3})(\$?)(\d+)(?![\d(])")
DATE_EQ = re.compile(r"(?<![<>!])=\s*DATE\(|DATE\([^)]*\)\s*=(?![=<>])", re.I)
DATE_LIT = re.compile(r"DATE\((\d{4}),\s*(\d{1,2}),\s*(\d{1,2})\)", re.I)
CMP_REF = re.compile(r"(\$?[A-Z]{1,3}\$?\d+|'?[^'!,()]+'?!\$?[A-Z]{1,3}\$?\d+)\s*(>=|<=|>|<)\s*('?[^'!,()]+'?!)?(\$?[A-Z]{1,3}\$?\d+)")
STALE = {"0.19", "0.3", "0.30", "0.35", "1000000"}
NUM = re.compile(r"(?<![A-Za-z$\d.])(\d+(?:\.\d+)?)(?![\d.])")
CAP_LIT = re.compile(r"MIN\([^()]*(?:\([^()]*\)[^()]*)*\b(2500000|1000000)\b", re.I)
PROGRAM_YEAR_START = 46388  # 2027-01-01 as an Excel serial (1900 system)
DATE_LO, DATE_HI = 40000, 50000  # plausible date serials (2009..2036)
LABEL_HINT = re.compile(r"incentive|rate|\$/|cap", re.I)


def load(stem: str) -> dict:
    return json.loads((JSON_DIR / f"{stem}.json").read_text(encoding="utf-8"))


def cells(d: dict) -> dict:
    """sheet -> {coord: (value, formula, cached, number_format)}"""
    out = {}
    for sh, rows in d["cells"].items():
        out[sh] = {r[0]: (r[1], r[2], r[3], r[4]) for r in rows}
    return out


def split(coord: str):
    m = re.match(r"([A-Z]+)(\d+)$", coord)
    return m.group(1), int(m.group(2))


def r1c1(formula: str, row: int) -> str:
    """Row-relative shape of a formula, so copied-down cells compare equal."""
    return REF.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{m.group(4) if m.group(3) else 'R[' + str(int(m.group(4)) - row) + ']'}",
                   formula or "")


def is_err(v) -> str | None:
    return v.get("error") if isinstance(v, dict) and "error" in v else None


def lint(stem: str, twin: str | None) -> list[dict]:
    d = load(stem)
    C = cells(d)
    T = cells(load(twin)) if twin else {}
    labels = d.get("label_text") or {}
    lab = d.get("labels") or {}
    F = []

    def label_of(sh, coord):
        ls = (lab.get(sh) or {}).get(coord) or []
        return " / ".join(labels.get(f"{sh}!{x}", "") for x in ls if x)[:120]

    def add(check, sh, coord, detail, formula=None):
        F.append({"workbook": stem, "check": check, "cell": f"{sh}!{coord}", "label": label_of(sh, coord),
                  "detail": detail, "formula": (formula or "")[:300]})

    for sh, cs in C.items():
        # L2 column holes: group formula cells by (column, shape); a constant/blank between two of the same shape
        by_col = defaultdict(dict)
        for coord, (v, f, cached, nf) in cs.items():
            col, row = split(coord)
            by_col[col][row] = (v, f)
        for col, rows in by_col.items():
            fr = sorted(r for r, (v, f) in rows.items() if f and not f.startswith("{array"))
            shapes = {r: r1c1(rows[r][1], r) for r in fr}
            for a, b in zip(fr, fr[1:]):
                if b - a == 2 and shapes[a] == shapes[b]:
                    mid = a + 1
                    v, f = rows.get(mid, (None, None))
                    if not f:
                        add("L2 HOLE", sh, f"{col}{mid}", f"formula column {col}{a}/{col}{b} has "
                            f"{'a constant ' + repr(v)[:40] if v is not None else 'a blank'} between two copies", rows[a][1])
        for coord, (v, f, cached, nf) in cs.items():
            if f and "#REF!" in f:
                add("L1 REF", sh, coord, "formula references a deleted range", f)
            if f and DATE_EQ.search(f):
                add("L3 DATE_EQ", sh, coord, "equality test against a date", f)
            if f:
                for y, mo, dd in DATE_LIT.findall(f):
                    if int(y) < 2027 and re.search(r"[<>]=?\s*DATE\(" + y, f):
                        add("L4 EXPIRED", sh, coord, f"compares against DATE({y},{mo},{dd}), before the program year", f)
                for m in CMP_REF.finditer(f):
                    other_sh = (m.group(3) or "").strip("'!") or sh
                    tgt = C.get(other_sh, {}).get(m.group(4).replace("$", ""))
                    if tgt and isinstance(tgt[0], (int, float)) and DATE_LO < tgt[0] < PROGRAM_YEAR_START \
                            and tgt[3] and re.search(r"[dmy]", str(tgt[3]), re.I):
                        add("L4 EXPIRED", sh, coord, f"compares against {other_sh}!{m.group(4)} = date serial {tgt[0]} "
                            "(before 2027-01-01)", f)
                lits = {x for x in NUM.findall(f.replace(",", "")) if x in STALE}
                if lits:
                    add("L5 STALE", sh, coord, f"v26 rate/cap literal(s) {sorted(lits)} inside a v27 formula", f)
            elif isinstance(v, (int, float)) and str(v) in STALE | {"0.3"} and LABEL_HINT.search(label_of(sh, coord)):
                add("L5 STALE", sh, coord, f"constant {v} under a rate/cap label")
            tw = T.get(sh, {}).get(coord)
            if tw and tw[1] and not f and v is not None and not (isinstance(v, str) and v.strip() == ""):
                add("L2 HOLE", sh, coord, f"formula in v26, constant {repr(v)[:40]} in v27", tw[1])
            if f and is_err(cached) and tw and tw[1] and not is_err(tw[2]):
                add("L7 NEW_ERR", sh, coord, f"cached {is_err(cached)} in v27; v26 cached {repr(tw[2])[:30]}", f)
        # L6 caps copied down a column
        shape_rows = defaultdict(list)
        for coord, (v, f, cached, nf) in cs.items():
            if f and CAP_LIT.search(f):
                col, row = split(coord)
                shape_rows[(col, r1c1(f, row))].append(row)
        for (col, shape), rs in shape_rows.items():
            if len(rs) >= 3:
                rs.sort()
                add("L6 ROW_CAP", sh, f"{col}{rs[0]}", f"absolute cap inside a formula copied down {len(rs)} rows "
                    f"({col}{rs[0]}:{col}{rs[-1]}); check the project total is capped too", cs[f"{col}{rs[0]}"][1])
    # collapse L1 / L5 / L7 runs of the same copied-down shape into one finding with a count
    F += list_drift(stem)
    out, seen = [], {}
    for x in F:
        sh, coord = x["cell"].split("!", 1)
        col, row = split(coord)
        key = (x["check"], sh, col, r1c1(x["formula"], row) if x["formula"] else x["detail"])
        if key in seen:
            seen[key]["n"] += 1
            seen[key]["last"] = x["cell"]
            continue
        x["n"] = 1
        seen[key] = x
        out.append(x)
    return out


def _xlsx_path(stem: str) -> Path | None:
    try:
        man = json.loads((TOOLS / "MANIFEST.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    for e in man.get("files", []):
        if Path(e["filename"]).stem == stem:
            return ROOT / e["local_path"]
    return None


def list_drift(stem: str, path: Path | None = None) -> list[dict]:
    """L8 from the raw sheet XML: <dataValidation type=list> and <x14:dataValidation> source ranges per target column."""
    import zipfile
    path = path or _xlsx_path(stem)
    if path is None or not path.exists():
        return []
    z = zipfile.ZipFile(path)
    wb, rels = z.read("xl/workbook.xml").decode("utf-8", "replace"), z.read("xl/_rels/workbook.xml.rels").decode("utf-8", "replace")
    tgt = {m.group(1): m.group(2) for m in re.finditer(r'<Relationship [^>]*?Id="(rId\d+)"[^>]*?Target="([^"]+)"', rels)}
    tgt.update({m.group(2): m.group(1) for m in re.finditer(r'<Relationship [^>]*?Target="([^"]+)"[^>]*?Id="(rId\d+)"', rels)})
    out = []
    for m in re.finditer(r'<sheet [^>]*?name="([^"]+)"[^>]*?r:id="(rId\d+)"', wb):
        name, rid = m.group(1).replace("&amp;", "&"), m.group(2)
        t = tgt.get(rid)
        if not t:
            continue
        x = z.read("xl/" + t.split("xl/")[-1].lstrip("/")).decode("utf-8", "replace")
        dv = []
        for v in re.finditer(r"<x14:dataValidation\s([^>]*)>(.*?)</x14:dataValidation>", x, re.S):
            if 'type="list"' not in v.group(1):
                continue
            f = re.findall(r"<xm:f>(.*?)</xm:f>", v.group(2))
            for sq in re.findall(r"<xm:sqref>(.*?)</xm:sqref>", v.group(2)):
                dv.append((sq, (f[0] if f else "").replace("&amp;", "&").replace("&apos;", "'")))
        for v in re.finditer(r'<dataValidation\s([^>]*?)sqref="([^"]+)"[^>]*>(.*?)</dataValidation>', x, re.S):
            if 'type="list"' in v.group(1):
                f = re.findall(r"<formula1>(.*?)</formula1>", v.group(3))
                dv.append((v.group(2), (f[0] if f else "").replace("&amp;", "&").replace("&apos;", "'")))
        groups = defaultdict(list)  # (target column, source sheet, source column, start row) -> [(sqref, end row, formula)]
        for sq, f in dv:
            src = re.fullmatch(r"=?('?[^!]+'?)!\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)", f.strip())
            if not src or src.group(2) != src.group(4):
                continue
            for part in sq.split():
                tc = re.match(r"([A-Z]{1,3})\d+", part)
                if tc:
                    groups[(tc.group(1), src.group(1), src.group(2), int(src.group(3)))].append((part, int(src.group(5)), f))
        for (col, ssh, scol, _start), items in groups.items():
            ends = {e for _, e, _ in items}
            if len(ends) > 1:
                hi = max(ends)
                short = [(p, e, f) for p, e, f in items if e < hi]
                full = next(p for p, e, _ in items if e == hi)
                for p, e, f in short:
                    out.append({"workbook": stem, "check": "L8 LIST_DRIFT", "cell": f"{name}!{p.split(':')[0]}", "label": "",
                                "detail": f"list validation on {name}!{p} ends at row {e}; {name}!{full} ends at row {hi} "
                                          f"(same source column {ssh}!{scol})", "formula": f, "last": f"{name}!{p}"})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--out", default=str(TOOLS / "lint.json"))
    a = ap.parse_args()
    pairs = json.loads((TOOLS / "pairs.json").read_text(encoding="utf-8"))["pairs"]
    twin = {Path(p["v27"]).stem: Path(p["v26"]).stem for p in pairs}
    stems = a.only.split(",") if a.only else sorted(twin)
    res = {}
    for s in stems:
        res[s] = lint(s, twin.get(s))
        c = Counter(x["check"] for x in res[s])
        print(f"{s}: {dict(c)}", flush=True)
    Path(a.out).write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()

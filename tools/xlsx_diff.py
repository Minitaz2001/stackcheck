"""Diff two decompiled ConEd calculator workbooks (old PY2026 vs new PY2027) cell by cell.

    python -I tools/xlsx_diff.py               # every pair in build/audit/coned_tools/pairs.json
    python -I tools/xlsx_diff.py --pair Chiller

Reads build/audit/coned_tools/json/<stem>.json (tools/xlsx_decompile.py). Writes
build/audit/coned_tools/diff/<slug>.json with:
  sheets      matched sheets (renames matched by content), sheets only in one version, visibility changes
  changes     one entry per change group: kind (const | formula | added | removed | formula_to_const |
              const_to_formula), sheet (old/new), cells (coordinates; copied-down formulas collapse into one
              group with their range), old/new value or formula, labels (nearest text left / above, both
              versions), flags (broken_ref when the new formula holds #REF!, incentive when a label or formula
              mentions incentive / cap / rate / $)
Every coordinate is exact; tools/xlsx_verify_claims.py re-checks them against the .xlsx files.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

from openpyxl.formula.tokenizer import Tokenizer

ROOT = Path(__file__).resolve().parents[1]
CT = ROOT / "build" / "audit" / "coned_tools"
JSON_DIR, OUT = CT / "json", CT / "diff"
CELL = re.compile(r"^(\$?)([A-Z]{1,3})(\$?)(\d+)$")
MONEY = re.compile(r"incentive|cap\b|rate|\$|/kwh|/therm|/mmbtu|/mlbs|/ton|/hp|bonus|max", re.I)


def slug(s):
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def col2num(s):
    n = 0
    for ch in s:
        n = n * 26 + ord(ch) - 64
    return n


def rc(coord):
    m = re.match(r"([A-Z]+)(\d+)", coord)
    return int(m.group(2)), col2num(m.group(1))


def _num(v):
    if isinstance(v, dict) and "frac" in v:
        return v.get("approx")
    return v


def load(stem):
    d = json.loads((JSON_DIR / f"{stem}.json").read_text(encoding="utf-8"))
    cells = {}
    for sh, rows in d["cells"].items():
        for r in rows:
            cells[(sh, r[0])] = {"value": _num(r[1]), "formula": r[2], "cached": _num(r[3])}
    lab = d.get("labels", {})
    lt = d.get("label_text", {})
    states = {s["name"]: s["state"] for s in d["sheets"]}
    return {"cells": cells, "labels": lab, "label_text": lt, "states": states, "sha256": d["workbook"].get("sha256"),
            "file": d["workbook"].get("file")}


def label_of(wb, sheet, coord):
    """Nearest text label left and above (from the decompiler), falling back to a scan of the row and column."""
    out = []
    ent = (wb["labels"].get(sheet) or {}).get(coord)
    if ent:
        for c in ent:
            out.append(wb["label_text"].get(f"{sheet}!{c}") if c else None)
    if not any(out):
        r, c = rc(coord)
        left = above = None
        for cc in range(c - 1, 0, -1):
            v = _cell_text(wb, sheet, r, cc)
            if v:
                left = v
                break
        for rr in range(r - 1, max(0, r - 40), -1):
            v = _cell_text(wb, sheet, rr, c)
            if v:
                above = v
                break
        out = [left, above]
    return [str(x)[:120] if x else None for x in out]


def _a1(r, c):
    s = ""
    while c:
        c, m = divmod(c - 1, 26)
        s = chr(65 + m) + s
    return f"{s}{r}"


def _cell_text(wb, sheet, r, c):
    x = wb["cells"].get((sheet, _a1(r, c)))
    if x and isinstance(x["value"], str) and x["value"].strip() and not x["formula"]:
        return x["value"].strip()
    return None


def template(formula, coord, rename):
    """Relative form of a formula (R[dr]C[dc] for relative refs) with sheet renames applied, so copies collapse."""
    if not formula or not isinstance(formula, str) or not formula.startswith("="):
        return formula
    for a, b in rename.items():
        formula = formula.replace(f"'{a}'!", f"'{b}'!").replace(f"{a}!", f"{b}!")
    r0, c0 = rc(coord)
    try:
        tok = Tokenizer(formula)
    except Exception:
        return formula
    parts = []
    for t in tok.items:
        v = t.value
        if t.type == "OPERAND" and t.subtype == "RANGE":
            sheet, _, ref = v.rpartition("!")
            segs = []
            for seg in ref.split(":"):
                m = CELL.match(seg)
                if not m:
                    segs.append(seg)
                    continue
                cabs, col, rabs, row = m.groups()
                cs = f"C{col2num(col)}" if cabs else f"C[{col2num(col) - c0}]"
                rs = f"R{row}" if rabs else f"R[{int(row) - r0}]"
                segs.append(rs + cs)
            v = (sheet + "!" if sheet else "") + ":".join(segs)
        parts.append(v)
    return "=" + "".join(parts)


def match_sheets(a, b):
    sa, sb = set(a["states"]), set(b["states"])
    rename = {}
    only_a, only_b = sorted(sa - sb), sorted(sb - sa)

    def strings(wb, sh):
        return {str(x["value"]) for (s, _), x in wb["cells"].items() if s == sh and x["value"] is not None}
    for x in list(only_a):
        best, score = None, 0.0
        for y in only_b:
            A, B = strings(a, x), strings(b, y)
            j = len(A & B) / max(1, len(A | B))
            if j > score:
                best, score = y, j
        if best and score >= 0.3:
            rename[x] = best
            only_a.remove(x)
            only_b.remove(best)
    return rename, only_a, only_b


def diff_pair(p):
    sa, sb = Path(p["v26"]).stem, Path(p["v27"]).stem
    a, b = load(sa), load(sb)
    rename, only_a, only_b = match_sheets(a, b)
    inv = {v: k for k, v in rename.items()}
    groups = defaultdict(list)
    keys = set()
    for (sh, co) in a["cells"]:
        if sh in only_a:
            continue
        keys.add((rename.get(sh, sh), co))
    for (sh, co) in b["cells"]:
        if sh in only_b:
            continue
        keys.add((sh, co))
    for shb, co in keys:
        sha = inv.get(shb, shb)
        x, y = a["cells"].get((sha, co)), b["cells"].get((shb, co))
        if x and y and x["formula"] == y["formula"] and (x["formula"] or x["value"] == y["value"]):
            continue
        if x and y and x["formula"] and y["formula"] and template(x["formula"], co, rename) == template(y["formula"], co, {}):
            continue  # only the sheet rename differs
        if x is None:
            kind = "added"
        elif y is None:
            kind = "removed"
        elif x["formula"] and y["formula"]:
            kind = "formula"
        elif x["formula"]:
            kind = "formula_to_const"
        elif y["formula"]:
            kind = "const_to_formula"
        else:
            kind = "const"
        if kind in ("formula", "added", "removed", "formula_to_const", "const_to_formula"):
            k = (kind, shb, template(x["formula"], co, rename) if x else None, template(y["formula"], co, {}) if y else None,
                 None if (x and x["formula"]) else (x or {}).get("value"), None if (y and y["formula"]) else (y or {}).get("value"))
            if kind in ("added", "removed") and not ((x or {}).get("formula") or (y or {}).get("formula")):
                k = (kind, shb, co)  # constants added/removed: keep each cell
        else:
            k = (kind, shb, co)
        groups[k].append((sha, shb, co, x, y))
    changes = []
    for k, items in groups.items():
        items.sort(key=lambda t: rc(t[2]))
        sha, shb, co, x, y = items[0]
        cells = [t[2] for t in items]
        newf = (y or {}).get("formula")
        oldf = (x or {}).get("formula")
        lab_old = label_of(a, sha, co) if x else None
        lab_new = label_of(b, shb, co) if y else None
        text = " ".join(str(s) for s in [oldf, newf, *(lab_old or []), *(lab_new or [])] if s)
        flags = []
        if newf and "#REF!" in str(newf) and "#REF!" not in str(oldf or ""):
            flags.append("broken_ref")
        if MONEY.search(text):
            flags.append("incentive")
        changes.append({
            "kind": k[0], "sheet_old": sha if x else None, "sheet_new": shb if y else None,
            "cells": cells if len(cells) <= 12 else cells[:6] + ["..."] + cells[-3:], "n_cells": len(cells),
            "first": co,
            "old": None if x is None else {"value": x["value"], "formula": oldf, "cached": x["cached"]},
            "new": None if y is None else {"value": y["value"], "formula": newf, "cached": y["cached"]},
            "labels_old": lab_old, "labels_new": lab_new, "flags": flags,
        })
    changes.sort(key=lambda c: ("broken_ref" not in c["flags"], "incentive" not in c["flags"], c["sheet_new"] or c["sheet_old"] or "",
                                rc(c["first"])))
    return {
        "calc": p["calc"], "old": {"file": a["file"], "sha256": a["sha256"]}, "new": {"file": b["file"], "sha256": b["sha256"]},
        "sheets": {"renamed": rename, "only_old": only_a, "only_new": only_b,
                   "visibility": {s: [a["states"][s], b["states"][s]] for s in set(a["states"]) & set(b["states"])
                                  if a["states"][s] != b["states"][s]}},
        "only_sheet_cells": {
            "old": {s: sum(1 for (sh, _) in a["cells"] if sh == s) for s in only_a},
            "new": {s: sum(1 for (sh, _) in b["cells"] if sh == s) for s in only_b}},
        "changes": changes,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair")
    args = ap.parse_args(argv)
    pairs = json.loads((CT / "pairs.json").read_text(encoding="utf-8"))
    pairs = pairs["pairs"] if isinstance(pairs, dict) else pairs
    OUT.mkdir(parents=True, exist_ok=True)
    for p in pairs:
        if args.pair and args.pair.lower() not in p["calc"].lower():
            continue
        d = diff_pair(p)
        (OUT / f"{slug(p['calc'])}.json").write_text(json.dumps(d, indent=1, default=str), encoding="utf-8")
        n = len(d["changes"])
        nb = sum(1 for c in d["changes"] if "broken_ref" in c["flags"])
        ni = sum(1 for c in d["changes"] if "incentive" in c["flags"])
        print(f"{p['calc'][:45]:45s} groups {n:5d}  incentive-flagged {ni:4d}  broken_ref {nb:3d}  renamed {d['sheets']['renamed']}")


if __name__ == "__main__":
    main()

"""Decompile Excel workbooks into JSON for agents: cells, formulas, ASTs, dependency DAG,
defined names, data validations, constant tables, labels, input cells, and a check of
the exact evaluator (tools/xlsx_formula.py) against Excel's cached values.

Usage (workbooks are untrusted data: always run with python -I):
  python -I tools/xlsx_decompile.py <workbook.xlsx> [--out DIR]
  python -I tools/xlsx_decompile.py --all build/audit/coned_tools/files [--out DIR] [--workers 4]
  options: --no-check (skip the evaluator check), --z3-sinks N (translator-vs-evaluator
           property check on up to N formula sinks per workbook), --samples K, --seed S

Output: <out>/<stem>.json (default out: build/audit/coned_tools/json); with --all also
<out>/_summary.json (per-workbook counts, agreement, misses, function inventory).

JSON layout of <stem>.json (compact, utf-8):
  workbook      file, sha256, bytes, properties, calc settings, date epoch, external links
  sheets        [{name, index, state (visible|hidden|veryHidden), dimensions, max_row, max_col,
                  protection, merged, hidden_rows, hidden_cols, n_cells, n_formulas}]
  cell_columns  names of the positional fields used in `cells`
  cells         {sheet: [[coord, value, formula, cached, number_format, fill, locked, ast_id], ...]}
                every non-empty cell.  value: constant (null for formula cells); formula: text
                (array formulas as "{=...}" on the anchor, "{array member of A1}" on members);
                cached: Excel's cached value for formula cells; number_format null = General;
                fill: "FFRRGGBB" | "theme:N[:tint]" | "indexed:N" | null; locked: bool;
                ast_id: index into `asts` (formula cells).  Numbers are JSON numbers when exact,
                else {"frac": "p/q", "approx": x}; errors {"error": "#N/A"}; dates are serials.
  asts          [ast, ...] nested lists, one per distinct formula text (see xlsx_formula.ast_json)
  tables        Excel ListObjects [{name, sheet, ref, header_rows, totals_rows, columns}]
  defined_names [{name, scope, text, kind (range|constant|formula|error), destinations}]
  data_validations [{sheet, type, operator, formula1, formula2, allow_blank, source (classic|x14),
                  targets, list_source, items}]  (dropdown menus: type == "list")
  constant_tables [{sheet, anchor, range, header, n_rows, n_cols, rows|null, density}]
  dag           {ranges: [range strings], prec: {cell: [range ids]}, info: {cell: {names,
                  dynamic, external, array_anchor}}, topo: [cells, precedents first],
                  sinks: [formula cells no formula references], cycles: [[precedent, dependent]]
                  (static: a range that contains its own formula cell, or a loop)}
  labels        {sheet: {coord: [left_label_coord|null, above_label_coord|null]}} for every
                formula cell and numeric constant; label_text {"Sheet!A1": text}
  inputs        inputs_of() result (see xlsx_formula.inputs_of), each with labels
  functions     {NAME: count of formula cells using it}, unsupported_functions [...]
  check         evaluator vs Excel cache: formula_cells, agree, agreement_pct, misses
                [{cell, reason, formula, ours, cached}] (all of them), reason counts
  z3_check      (with --z3-sinks) per-sink translator-vs-evaluator results
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import os
import random
import sys
import time
import warnings
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I drops the script dir
import xlsx_formula as X  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "build" / "audit" / "coned_tools" / "json"
CELL_COLUMNS = ["coord", "value", "formula", "cached", "number_format", "fill", "locked", "ast_id"]
TABLE_ROWS_MAX_CELLS = 20000


def _a1(r, c):
    return "%s%d" % (X.num2col(c), r)


def _rng(sheet, r1, c1, r2, c2):
    return X.fmt_ref(sheet, r1, c1, r2, c2)


# ---------------------------------------------------------------------------
# formula cell index and DAG
# ---------------------------------------------------------------------------

class CellIndex:
    """Formula cells per sheet, by column, for fast 'which formula cells lie in this range'."""

    def __init__(self, keys):
        self.by = {}
        for sheet, r, c in keys:
            self.by.setdefault(sheet, {}).setdefault(c, []).append(r)
        self.cols = {}
        for sheet, d in self.by.items():
            for rows in d.values():
                rows.sort()
            self.cols[sheet] = sorted(d)

    def cells_in(self, sheet, r1, c1, r2, c2):
        d = self.by.get(sheet)
        if not d:
            return
        cols = self.cols[sheet]
        i = bisect.bisect_left(cols, c1)
        j = bisect.bisect_right(cols, c2)
        for c in cols[i:j]:
            rows = d[c]
            a = bisect.bisect_left(rows, r1)
            b = bisect.bisect_right(rows, r2)
            for r in rows[a:b]:
                yield (sheet, r, c)


def build_dag(book):
    """Static dependency DAG over formula cells.

    Precedent ranges come from xlsx_formula.precedents (defined names, structured refs and
    whole-column refs resolved).  Topological order is a DFS post-order (precedents first);
    a range whose cells were all completed is not rescanned for later users.
    """
    cells = list(book.formula_cells())
    fset = set(cells)
    idx = CellIndex(cells)
    rid, ranges, prec, info = {}, [], {}, {}
    for k in cells:
        refs, inf = X.precedents(book, *k)
        ids = []
        for r in refs:
            i = rid.get(r)
            if i is None:
                i = rid[r] = len(ranges)
                ranges.append(r)
            ids.append(i)
        prec[k] = ids
        if inf["names"] or inf["dynamic"] or inf["external"] or inf["array_anchor"]:
            info[k] = {kk: vv for kk, vv in inf.items() if vv}
    # cells per unique range (formula cells only)
    members = [None] * len(ranges)

    def mem(i):
        m = members[i]
        if m is None:
            m = members[i] = list(idx.cells_in(*ranges[i]))
        return m

    state = {}
    order = []
    cycles = []
    done_rng = set()
    n_edges = 0
    for start in cells:
        if state.get(start) == 2:
            continue
        state[start] = 1
        stack = [[start, 0, 0]]  # node, range position, member position
        while stack:
            top = stack[-1]
            node, pi, mi = top
            ids = prec.get(node, ())
            pushed = False
            while pi < len(ids):
                rgi = ids[pi]
                if rgi in done_rng:
                    pi += 1
                    mi = 0
                    continue
                m = mem(rgi)
                while mi < len(m):
                    x = m[mi]
                    mi += 1
                    n_edges += 1
                    st = state.get(x, 0)
                    if x == node or st == 1:
                        cycles.append([X.fmt_ref(*x), X.fmt_ref(*node)])
                        continue
                    if st == 0:
                        state[x] = 1
                        top[1], top[2] = pi, mi
                        stack.append([x, 0, 0])
                        pushed = True
                        break
                if pushed:
                    break
                if all(state.get(x) == 2 for x in m):
                    done_rng.add(rgi)
                pi += 1
                mi = 0
            if pushed:
                continue
            stack.pop()
            state[node] = 2
            order.append(node)
    covered = set()
    for i in range(len(ranges)):
        covered.update(mem(i))
    sinks = [k for k in cells if k not in covered]
    return {"cells": cells, "fset": fset, "index": idx, "ranges": ranges, "prec": prec, "info": info,
            "topo": order, "sinks": sinks, "cycles": cycles, "n_edges": n_edges, "members": mem}


def closure_inputs(dag, start, input_keys, max_cells=200000):
    """Input cells (input_keys: list of keys or a CellIndex) that the formula cell `start`
    transitively reads.  Returns (inputs set, n formula cells visited) or (None, n) when
    the walk exceeds max_cells.
    """
    inp_idx = input_keys if isinstance(input_keys, CellIndex) else CellIndex(input_keys)
    seen = {start}
    stack = [start]
    found = set()
    seen_rng = set()
    while stack:
        node = stack.pop()
        for rgi in dag["prec"].get(node, ()):
            if rgi in seen_rng:
                continue
            seen_rng.add(rgi)
            rg = dag["ranges"][rgi]
            found.update(inp_idx.cells_in(*rg))
            for x in dag["members"](rgi):
                if x not in seen:
                    seen.add(x)
                    stack.append(x)
                    if len(seen) > max_cells:
                        return None, len(seen)
    return found, len(seen)


# ---------------------------------------------------------------------------
# names, validations, constant tables, labels
# ---------------------------------------------------------------------------

def _ast_refs(book, ast, sheet, depth=0):
    """Resolved ranges a name/validation formula points at (names followed, max depth 8)."""
    out = []
    k = ast[0]
    if k == "ref":
        _, sh, ext, r1, c1, r2, c2, _flags, text = ast
        if ext is not None:
            out.append("[external %d]%s" % (ext, text))
            return out
        try:
            sh = book.sheet_title(sh) if sh else sheet
        except KeyError:
            out.append("#REF!(%s)" % text)
            return out
        if sh is None:
            out.append(text)
            return out
        sd = book.sheets[sh]
        if r1 is None:
            r1, r2 = 1, max(sd.max_row, 1)
        if c1 is None:
            c1, c2 = 1, max(sd.max_col, 1)
        out.append(_rng(sh, r1, c1, r2, c2))
    elif k == "name" and depth < 8:
        ent = X.resolve_name(book, ast[1], sheet, ast[3] if len(ast) > 3 else None)
        if ent is not None:
            out += _ast_refs(book, ent[1], sheet, depth + 1)
        else:
            t = book.tables.get(ast[1].lower())
            if t is not None:
                out.append(_rng(t.sheet, t.r1 + t.header_rows, t.c1, t.r2 - t.totals_rows, t.c2))
    elif k == "sref":
        t = book.tables.get((ast[1] or "").lower())
        if t is not None:
            ctx = X.Ctx(None, t.sheet, t.r1 + t.header_rows, t.c1, False)
            r = X._sref_resolve(book, t, ast[2], ctx)
            if type(r) is X.Ref:
                out.append(_rng(*r.key()))
    elif k == "fn":
        for a in ast[2]:
            out += _ast_refs(book, a, sheet, depth)
    elif k == "op":
        if ast[1] == ":":
            a = _ast_refs(book, ast[2], sheet, depth)
            b = _ast_refs(book, ast[3], sheet, depth)
            try:
                if len(a) == 1 and len(b) == 1:
                    s1 = X.split_ref(a[0])
                    s2 = X.split_ref(b[0])
                    if s1[0] == s2[0]:
                        return [_rng(s1[0], min(s1[1], s2[1]), min(s1[2], s2[2]),
                                     max(s1[3], s2[3]), max(s1[4], s2[4]))]
            except ValueError:
                pass
            return a + b
        out += _ast_refs(book, ast[2], sheet, depth) + _ast_refs(book, ast[3], sheet, depth)
    elif k in ("neg", "pos", "pct"):
        out += _ast_refs(book, ast[1], sheet, depth)
    elif k == "union":
        for x in ast[1]:
            out += _ast_refs(book, x, sheet, depth)
    return out


def defined_names(book):
    out = []
    ents = [(None, v) for v in book.names.values()]
    for sheet, d in book.local_names.items():
        ents += [(sheet, v) for v in d.values()]
    for scope, ent in ents:
        text = ent[0] or ""
        name = ent[2]
        try:
            ast = X._parse_name_text(text)
        except Exception as e:  # unparseable name text
            out.append({"name": name, "scope": scope, "text": text, "kind": "unparsed",
                        "error": repr(e)[:200], "destinations": []})
            continue
        k = ast[0]
        if k in ("num", "str", "bool"):
            kind = "constant"
        elif k == "err":
            kind = "error"
        elif k in ("ref", "union", "sref") or (k == "op" and ast[1] in (":", " ")):
            kind = "range"
        else:
            kind = "formula"
        dests = _ast_refs(book, ast, scope)
        ent_out = {"name": name, "scope": scope, "text": text, "kind": kind, "destinations": dests}
        if kind == "constant":
            ent_out["value"] = X._jsonable(ast[1])
        out.append(ent_out)
    out.sort(key=lambda e: (e["scope"] or "", e["name"].lower()))
    return out


def validations(book):
    out = []
    for sheet in book.sheet_order:
        sd = book.sheets[sheet]
        for dv in sd.validations:
            targets = [_rng(sheet, r1, c1, r2, c2) for (r1, c1, r2, c2) in X.sqref_ranges(dv["sqref"])]
            ent = {"sheet": sheet, "type": dv["type"], "operator": dv["operator"],
                   "formula1": dv["formula1"], "formula2": dv["formula2"],
                   "allow_blank": dv["allow_blank"], "source": dv["source"], "targets": targets}
            if dv["type"] == "list" and dv["formula1"]:
                f = dv["formula1"].strip()
                if not (f.startswith('"') and f.endswith('"')):
                    try:
                        ent["list_source"] = _ast_refs(book, X.parse("=" + f), sheet)
                    except Exception:
                        ent["list_source"] = None
                ent["items"] = X.dv_items(book, sheet, dv)
            out.append(ent)
    return out


def _is_const(v):
    return v is not None and type(v) is not X.Formula and not (type(v) is str and not v.strip())


def constant_tables(book, min_data_rows=2, min_density=0.5):
    """Maximal rectangular blocks of constants with a text header row.

    Constant cells (non-formula, non-empty) are grouped into 4-connected components; a
    component's bounding box is a table when its first row is all text (at least half of
    the columns filled), it has at least min_data_rows rows below, and at least
    min_density of the box is filled.  Leading text-only title rows that span fewer than
    half the columns are peeled off before the header test.
    """
    out = []
    for sheet in book.sheet_order:
        sd = book.sheets[sheet]
        consts = {k for k, v in sd.cells.items() if _is_const(v)}
        seen = set()
        for start in sorted(consts):
            if start in seen:
                continue
            comp = []
            stack = [start]
            seen.add(start)
            while stack:
                r, c = stack.pop()
                comp.append((r, c))
                for nb in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                    if nb in consts and nb not in seen:
                        seen.add(nb)
                        stack.append(nb)
            if len(comp) < 3:
                continue
            cset = set(comp)
            r1 = min(r for r, _ in comp)
            r2 = max(r for r, _ in comp)
            c1 = min(c for _, c in comp)
            c2 = max(c for _, c in comp)
            ncols = c2 - c1 + 1
            # peel title rows (sparse rows above the header)
            while r1 < r2 and sum(1 for c in range(c1, c2 + 1) if (r1, c) in cset) < max(1, (ncols + 1) // 2):
                r1 += 1
            hdr = [sd.cells.get((r1, c)) if (r1, c) in cset else None for c in range(c1, c2 + 1)]
            filled = [h for h in hdr if h is not None]
            if len(filled) < max(1, (ncols + 1) // 2) or not all(type(h) is str for h in filled):
                continue
            nrows = r2 - r1
            if nrows < min_data_rows:
                continue
            n_in = sum(1 for (r, c) in comp if r1 <= r <= r2)
            density = n_in / float((nrows + 1) * ncols)
            if density < min_density:
                continue
            ent = {"sheet": sheet, "anchor": X.fmt_ref(sheet, r1, c1), "range": _rng(sheet, r1, c1, r2, c2),
                   "header": [X._jsonable(h) if h is not None else None for h in hdr],
                   "n_rows": nrows, "n_cols": ncols, "density": round(density, 3)}
            if nrows * ncols <= TABLE_ROWS_MAX_CELLS:
                ent["rows"] = [[X._jsonable(sd.cells.get((r, c))) if (r, c) in cset else None
                                for c in range(c1, c2 + 1)] for r in range(r1 + 1, r2 + 1)]
            else:
                ent["rows"] = None
                ent["rows_note"] = "more than %d cells: read them from `cells`" % TABLE_ROWS_MAX_CELLS
            out.append(ent)
    return out


def _mark_referenced(tables, dag, book):
    """Add referenced_by_formulas (formula precedent ranges overlapping the table) and
    referenced_by_validations (list-validation sources overlapping it) to each table."""
    by_sheet = {}
    for (sh, r1, c1, r2, c2) in dag["ranges"]:
        by_sheet.setdefault(sh, []).append((r1, c1, r2, c2))
    dv_src = {}
    for sheet in book.sheet_order:
        for dv in book.sheets[sheet].validations:
            if dv["type"] != "list" or not dv["formula1"] or dv["formula1"].strip().startswith('"'):
                continue
            try:
                for rs in _ast_refs(book, X.parse("=" + dv["formula1"].strip()), sheet):
                    sh, r1, c1, r2, c2 = X.split_ref(rs)
                    dv_src.setdefault(sh, []).append((r1, c1, r2, c2))
            except (ValueError, Exception):
                continue
    for t in tables:
        sh, r1, c1, r2, c2 = X.split_ref(t["range"])

        def overlaps(lst):
            return sum(1 for (a1, b1, a2, b2) in lst if a1 <= r2 and r1 <= a2 and b1 <= c2 and c1 <= b2)
        t["referenced_by_formulas"] = overlaps(by_sheet.get(sh, ()))
        t["referenced_by_validations"] = overlaps(dv_src.get(sh, ()))
    return tables


def _label_text(v):
    if type(v) is str:
        t = v.strip()
        if t and any(ch.isalpha() for ch in t):
            return t
    return None


def input_like_cells(book):
    """Cells a user types into (unlocked, or a data-validation target): never used as labels."""
    out = set()
    for sheet, sd in book.sheets.items():
        for (r, c), st in sd.styles.items():
            if not st[0]:
                out.add((sheet, r, c))
        for dv in sd.validations:
            for (r1, c1, r2, c2) in X.sqref_ranges(dv["sqref"]):
                r2 = min(r2, max(sd.max_row, r1))
                c2 = min(c2, max(sd.max_col, c1))
                if (r2 - r1 + 1) * (c2 - c1 + 1) > 200000:
                    continue
                for rr in range(r1, r2 + 1):
                    for cc in range(c1, c2 + 1):
                        out.add((sheet, rr, cc))
    return out


def labels(book, skip):
    """Nearest text label to the left (same row) and above (same column) of every formula
    cell and numeric constant.  Label cells are text constants or formula cells whose
    cached value is text with a letter in it; cells in `skip` (input-like cells) are not
    labels."""
    lab = {}
    texts = {}
    for sheet in book.sheet_order:
        sd = book.sheets[sheet]
        rows, cols = {}, {}
        for (r, c), v in sd.cells.items():
            if (sheet, r, c) in skip:
                continue
            t = _label_text(book.cache.get((sheet, r, c)) if type(v) is X.Formula else v)
            if t is not None:
                rows.setdefault(r, []).append(c)
                cols.setdefault(c, []).append(r)
        for lst in rows.values():
            lst.sort()
        for lst in cols.values():
            lst.sort()
        out = {}
        keys = [k for k, v in sd.cells.items() if type(v) is X.Formula or type(v) in X.NUMT]
        keys += list(sd.array_members)
        for (r, c) in keys:
            left = above = None
            lst = rows.get(r)
            if lst:
                i = bisect.bisect_left(lst, c)
                if i > 0:
                    left = (r, lst[i - 1])
            lst = cols.get(c)
            if lst:
                i = bisect.bisect_left(lst, r)
                if i > 0:
                    above = (lst[i - 1], c)
            if left is None and above is None:
                continue
            out[_a1(r, c)] = [_a1(*left) if left else None, _a1(*above) if above else None]
            for p in (left, above):
                if p is not None:
                    key = X.fmt_ref(sheet, *p)
                    if key not in texts:
                        v = sd.cells.get(p)
                        texts[key] = _label_text(book.cache.get((sheet,) + p) if type(v) is X.Formula else v)
        if out:
            lab[sheet] = out
    return lab, texts


# ---------------------------------------------------------------------------
# cells
# ---------------------------------------------------------------------------

def cells_json(book):
    asts, ast_id = [], {}
    out = {}
    for sheet in book.sheet_order:
        sd = book.sheets[sheet]
        rows = []
        keys = sorted(set(sd.cells) | set(sd.array_members))
        for (r, c) in keys:
            v = sd.cells.get((r, c))
            st = sd.styles.get((r, c))
            locked, fill, nf = (st[0], st[1], st[2]) if st else (True, None, "General")
            nf = None if nf == "General" else nf
            if type(v) is X.Formula:
                aid = None
                if v.ast is not None:
                    aid = ast_id.get(v.text)
                    if aid is None:
                        aid = ast_id[v.text] = len(asts)
                        asts.append(X.ast_json(v.ast))
                text = v.text
                if v.is_array:
                    text = "{%s}" % v.text
                rows.append([_a1(r, c), None, text, X._jsonable(book.cache.get((sheet, r, c))), nf, fill,
                             locked, aid])
            elif v is None:  # array member
                ar, ac = sd.array_members[(r, c)]
                rows.append([_a1(r, c), None, "{array member of %s}" % _a1(ar, ac),
                             X._jsonable(book.cache.get((sheet, r, c))), nf, fill, locked, None])
            else:
                rows.append([_a1(r, c), X._jsonable(v), None, None, nf, fill, locked, None])
        out[sheet] = rows
    return out, asts


def function_inventory(book):
    counts = {}
    for sheet, r, c in book.formula_cells():
        raw = book.sheets[sheet].cells.get((r, c))
        if type(raw) is X.Formula and raw.ast is not None:
            for f in X.ast_functions(raw.ast):
                counts[f] = counts.get(f, 0) + 1
    # functions used inside defined names and validation formulas
    extra = {}
    for ent in list(book.names.values()) + [e for d in book.local_names.values() for e in d.values()]:
        try:
            for f in X.ast_functions(X._parse_name_text(ent[0] or "")):
                extra[f] = extra.get(f, 0) + 1
        except Exception:
            pass
    for sd in book.sheets.values():
        for dv in sd.validations:
            for key in ("formula1", "formula2"):
                f = dv.get(key)
                if f and not f.strip().startswith('"'):
                    try:
                        for fn in X.ast_functions(X.parse("=" + f)):
                            extra[fn] = extra.get(fn, 0) + 1
                    except Exception:
                        pass
    return dict(sorted(counts.items())), dict(sorted(extra.items()))


# ---------------------------------------------------------------------------
# Z3 translator vs evaluator property check
# ---------------------------------------------------------------------------

def z3_check(book, dag, inputs, max_sinks=20, samples=6, seed=0, max_inputs=10, time_budget=150.0,
             pool_size=800, max_closure=4000):
    """Translator-vs-evaluator property check on formula sinks.

    Up to pool_size random sinks are screened: a sink qualifies when its transitive
    precedents reach 1..max_inputs input cells within max_closure formula cells.  The
    qualifying sinks are tried round-robin across sheets, cheapest closure first, until
    max_sinks are 'checked' (symbolic result) or the time budget is spent.
    """
    rnd = random.Random(seed)
    inp = {(book.sheet_title(e["sheet"]), e["row"], e["col"]): e for e in inputs}
    keys = CellIndex(list(inp))
    sinks = list(dag["sinks"])
    rnd.shuffle(sinks)
    t0 = time.time()
    cands = {}
    screened = 0
    for s in sinks[:pool_size]:
        if time.time() - t0 > time_budget / 3:
            break
        screened += 1
        found, nvis = closure_inputs(dag, s, keys, max_cells=max_closure)
        if found and len(found) <= max_inputs:
            cands.setdefault(s[0], []).append((nvis, s, found))
    for lst in cands.values():
        lst.sort(key=lambda x: (x[0], x[1]))
    order = []
    while any(cands.values()):
        for sh in sorted(cands):
            if cands[sh]:
                order.append(cands[sh].pop(0))
    results = []
    tried = 0
    for nvis, s, found in order:
        if sum(1 for r in results if r["status"] == "checked") >= max_sinks:
            break
        if time.time() - t0 > time_budget:
            break
        tried += 1
        doms = {X.fmt_ref(*k): X.input_domain(inp[k], rnd) for k in sorted(found)}
        res = X.z3_crosscheck(book, X.fmt_ref(*s), doms, samples=samples, seed=rnd.randrange(1 << 30))
        res["n_inputs"] = len(found)
        res["closure_formula_cells"] = nvis
        results.append(res)
    return {"sinks_total": len(dag["sinks"]), "screened": screened,
            "qualifying": len(order), "tried": tried, "results": results,
            "checked": sum(1 for r in results if r["status"] == "checked"),
            "agree": sum(1 for r in results if r["status"] == "checked" and r["disagree"] == 0),
            "seconds": round(time.time() - t0, 1)}


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------

def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def decompile(path, check=True, z3_sinks=0, samples=6, seed=0):
    """Decompile one workbook; returns the JSON-ready dict."""
    path = str(path)
    t0 = time.time()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        book = X.load_book(path)
    t_load = time.time() - t0
    cells, asts = cells_json(book)
    sheets = []
    for sheet in book.sheet_order:
        sd = book.sheets[sheet]
        nf = sum(1 for v in sd.cells.values() if type(v) is X.Formula) + len(sd.array_members)
        sheets.append({"name": sheet, "index": sd.index, "state": sd.state, "dimensions": sd.dims,
                       "max_row": sd.max_row, "max_col": sd.max_col, "protection": sd.protection,
                       "merged": sd.merged, "hidden_rows": sorted(sd.hidden_rows),
                       "hidden_cols": [X.num2col(c) for c in sorted(sd.hidden_cols)],
                       "n_cells": len(cells[sheet]), "n_formulas": nf})
    tables = [{"name": t.name, "sheet": t.sheet, "ref": _rng(t.sheet, t.r1, t.c1, t.r2, t.c2),
               "header_rows": t.header_rows, "totals_rows": t.totals_rows, "columns": t.columns}
              for t in book.tables.values()]
    dag = build_dag(book)
    skip = input_like_cells(book)
    lab, label_text = labels(book, skip)
    inputs = X.inputs_of(book)
    for e in inputs:
        left, above = _labels_for(book, e["sheet"], e["row"], e["col"], skip)
        e["label_left"] = _label_at(book, e["sheet"], left)
        e["label_above"] = _label_at(book, e["sheet"], above)
    funcs, extra_funcs = function_inventory(book)
    unsupported = sorted(f for f in set(funcs) | set(extra_funcs) if f not in X.FUNCTIONS)
    out = {
        "generated_by": "tools/xlsx_decompile.py",
        "workbook": {"file": os.path.basename(path), "path": Path(path).as_posix(), "sha256": _sha256(path),
                     "bytes": os.path.getsize(path), "properties": book.properties, "calc": book.calc,
                     "epoch": str(book.epoch.date()), "external_links": {str(k): v for k, v in book.ext_books.items()},
                     "external_sheet_names": {str(k): v for k, v in book.ext_sheet_names.items()},
                     "load_errors": [list(map(str, e)) for e in book.parse_errors]},
        "sheets": sheets,
        "cell_columns": CELL_COLUMNS,
        "cells": cells,
        "asts": asts,
        "tables": tables,
        "defined_names": defined_names(book),
        "data_validations": validations(book),
        "constant_tables": _mark_referenced(constant_tables(book), dag, book),
        "dag": {"ranges": [_rng(*r) for r in dag["ranges"]],
                "prec": {X.fmt_ref(*k): v for k, v in dag["prec"].items() if v},
                "info": {X.fmt_ref(*k): v for k, v in dag["info"].items()},
                "topo": [X.fmt_ref(*k) for k in dag["topo"]],
                "sinks": [X.fmt_ref(*k) for k in dag["sinks"]],
                "cycles": dag["cycles"][:200], "n_cycles": len(dag["cycles"])},
        "labels": lab,
        "label_text": label_text,
        "inputs": inputs,
        "functions": funcs,
        "functions_in_names_and_validations": extra_funcs,
        "unsupported_functions": unsupported,
    }
    if check:
        t1 = time.time()
        res = X.check_book(book, max_examples=0)
        misses = []
        for k, reason in sorted(res["miss_cells"].items()):
            raw = book.sheets[k[0]].cells.get(k[1:])
            misses.append({"cell": X.fmt_ref(*k), "reason": reason,
                           "formula": raw.text if type(raw) is X.Formula else "(array member)",
                           "ours": X._jsonable(res["full_values"].get(k)), "cached": X._jsonable(book.cache.get(k))})
        out["check"] = {"formula_cells": res["formula_cells"], "agree": res["agree"], "agree_by": res["agree_by"],
                        "miss": res["miss"], "agreement_pct": res["agreement_pct"],
                        "supported_cells": res["supported_cells"],
                        "agreement_pct_supported": res["agreement_pct_supported"],
                        "reasons": res["reasons"], "unsupported": res["unsupported"],
                        "circular": res["circular"], "misses": misses,
                        "seconds": round(time.time() - t1, 1),
                        "tolerance": {"rel": X.REL_TOL, "abs": X.ABS_TOL}}
    if z3_sinks:
        out["z3_check"] = z3_check(book, dag, inputs, max_sinks=z3_sinks, samples=samples, seed=seed)
    out["seconds"] = {"load": round(t_load, 1), "total": round(time.time() - t0, 1)}
    return out


def _label_at(book, sheet, coord):
    if not coord:
        return None
    _, r, c, _, _ = X.split_ref(coord)
    v = book.sheets[sheet].cells.get((r, c))
    return _label_text(book.cache.get((sheet, r, c)) if type(v) is X.Formula else v)


def _labels_for(book, sheet, r, c, skip):
    sd = book.sheets[sheet]
    left = above = None
    for cc in range(c - 1, 0, -1):
        if (sheet, r, cc) in skip:
            continue
        v = sd.cells.get((r, cc))
        t = _label_text(book.cache.get((sheet, r, cc)) if type(v) is X.Formula else v)
        if t is not None:
            left = _a1(r, cc)
            break
    for rr in range(r - 1, 0, -1):
        if (sheet, rr, c) in skip:
            continue
        v = sd.cells.get((rr, c))
        t = _label_text(book.cache.get((sheet, rr, c)) if type(v) is X.Formula else v)
        if t is not None:
            above = _a1(rr, c)
            break
    return [left, above]


def summary_entry(d):
    chk = d.get("check", {})
    z = d.get("z3_check")
    ent = {"file": d["workbook"]["file"], "sha256": d["workbook"]["sha256"],
           "sheets": len(d["sheets"]),
           "hidden_sheets": sum(1 for s in d["sheets"] if s["state"] != "visible"),
           "very_hidden_sheets": sum(1 for s in d["sheets"] if s["state"] == "veryHidden"),
           "cells": sum(s["n_cells"] for s in d["sheets"]),
           "formula_cells": sum(s["n_formulas"] for s in d["sheets"]),
           "distinct_formulas": len(d["asts"]), "defined_names": len(d["defined_names"]),
           "data_validations": len(d["data_validations"]),
           "list_validations": sum(1 for v in d["data_validations"] if v["type"] == "list"),
           "constant_tables": len(d["constant_tables"]), "excel_tables": len(d["tables"]),
           "inputs": len(d["inputs"]), "sinks": len(d["dag"]["sinks"]), "cycles": d["dag"]["n_cycles"],
           "agreement_pct": chk.get("agreement_pct"), "agree": chk.get("agree"), "miss": chk.get("miss"),
           "miss_reasons": chk.get("reasons"), "unsupported_functions": d["unsupported_functions"],
           "seconds": d["seconds"]}
    if z:
        ent["z3"] = {k: z[k] for k in ("sinks_total", "screened", "qualifying", "tried", "checked", "agree", "seconds")}
        ent["z3"]["statuses"] = {}
        for r in z["results"]:
            ent["z3"]["statuses"][r["status"]] = ent["z3"]["statuses"].get(r["status"], 0) + 1
    return ent


def _run_one(args):
    path, out_dir, check, z3_sinks, samples, seed = args
    d = decompile(path, check=check, z3_sinks=z3_sinks, samples=samples, seed=seed)
    stem = Path(path).stem
    dest = Path(out_dir) / (stem + ".json")
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, separators=(",", ":"))
    ent = summary_entry(d)
    ent["json"] = dest.as_posix()
    ent["json_bytes"] = os.path.getsize(dest)
    ent["functions"] = d["functions"]
    ent["functions_in_names_and_validations"] = d["functions_in_names_and_validations"]
    if d.get("z3_check"):
        ent["z3_results"] = d["z3_check"]["results"]
    return ent


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("workbook", nargs="?", help="a .xlsx/.xlsm file (or a directory, same as --all)")
    ap.add_argument("--all", metavar="DIR", help="decompile every .xlsx/.xlsm in DIR")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--no-check", action="store_true", help="skip the evaluator-vs-cache check")
    ap.add_argument("--z3-sinks", type=int, default=0, help="translator property check: sinks per workbook")
    ap.add_argument("--samples", type=int, default=6, help="random assignments per checked sink")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, default=1, help="processes for --all (max 4)")
    ap.add_argument("--summary", default=None, help="summary path for --all (default <out>/_summary.json)")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    target = a.all or a.workbook
    if not target:
        ap.error("give a workbook or --all DIR")
    os.makedirs(a.out, exist_ok=True)
    tp = Path(target)
    if tp.is_dir():
        paths = sorted(str(p) for p in tp.iterdir() if p.suffix.lower() in (".xlsx", ".xlsm"))
    else:
        paths = [str(tp)]
    jobs = [(p, a.out, not a.no_check, a.z3_sinks, a.samples, a.seed) for p in paths]
    jobs.sort(key=lambda j: -os.path.getsize(j[0]))
    ents = []
    workers = max(1, min(4, a.workers))
    if workers > 1 and len(jobs) > 1:
        from multiprocessing import Pool
        with Pool(workers) as pool:
            for ent in pool.imap_unordered(_run_one, jobs):
                ents.append(ent)
                print(json.dumps({k: ent[k] for k in ("file", "formula_cells", "agreement_pct", "miss", "sinks",
                                                      "inputs", "json_bytes")} | ({"z3": ent["z3"]} if "z3" in ent else {})),
                      flush=True)
    else:
        for j in jobs:
            ent = _run_one(j)
            ents.append(ent)
            print(json.dumps({k: ent[k] for k in ("file", "formula_cells", "agreement_pct", "miss", "sinks",
                                                  "inputs", "json_bytes")} | ({"z3": ent["z3"]} if "z3" in ent else {})),
                  flush=True)
    if tp.is_dir() or a.summary:
        write_summary(ents, a.summary or str(Path(a.out) / "_summary.json"))
    return 0


def write_summary(ents, dest):
    ents = sorted(ents, key=lambda e: e["file"])
    inv = {}
    for e in ents:
        for f, n in e["functions"].items():
            d = inv.setdefault(f, {"cells": 0, "workbooks": 0})
            d["cells"] += n
            d["workbooks"] += 1
        for f in e["functions_in_names_and_validations"]:
            inv.setdefault(f, {"cells": 0, "workbooks": 0}).setdefault("in_names_or_validations", True)
    for f, d in inv.items():
        d["implemented"] = f in X.FUNCTIONS
        d["z3"] = X.Z3_SUPPORT.get(f, "concrete-only (inputs must not flow through it)")
    total = sum(e["formula_cells"] for e in ents)
    agree = sum(e["agree"] or 0 for e in ents)
    z3_checked = sum(e.get("z3", {}).get("checked", 0) for e in ents)
    z3_agree = sum(e.get("z3", {}).get("agree", 0) for e in ents)
    summ = {"generated_by": "tools/xlsx_decompile.py --all",
            "workbooks": len(ents), "formula_cells": total, "agree": agree,
            "agreement_pct": round(100.0 * agree / total, 4) if total else None,
            "unsupported_functions": sorted(f for f, d in inv.items() if not d["implemented"]),
            "function_inventory": dict(sorted(inv.items())),
            "z3_sinks_checked": z3_checked, "z3_sinks_agree": z3_agree,
            "per_workbook": [{k: v for k, v in e.items() if k not in ("functions", "functions_in_names_and_validations",
                                                                    "z3_results")} for e in ents],
            "z3_results": {e["file"]: e["z3_results"] for e in ents if e.get("z3_results")}}
    with open(dest, "w", encoding="utf-8") as f:
        json.dump(summ, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.exit(main())

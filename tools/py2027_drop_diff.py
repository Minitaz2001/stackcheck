"""One command for ConEd's PY2027 drop (manual scheduled for 2026-12-15): fetch, diff, check the workbook bugs, render.

    python -I tools/py2027_drop_diff.py                     # live: fetch everything, write build/audit/py2027_drop/<date>/
    python -I tools/py2027_drop_diff.py --calibrate         # offline: run the locator on the v0.3 pins (must recover all)
    python -I tools/py2027_drop_diff.py --docs DIR          # offline: use PDFs already in DIR (ci_factsheet.pdf, ...)
    python -I tools/py2027_drop_diff.py --no-render         # skip the draft contractor samples

What it does, in order:

1. Documents. Downloads the C&I fact sheet, the C&I program manual (link read off the tools page), the MF program
   manual and the MF fact sheet; SHA-256 each against the v0.3 pin in handoff/v0.3/sources.lock.json. SAME_AS_PIN means
   ConEd has not posted the PY2027 version yet; the rest of the report is then a no-op for that document.
2. Rates. Every rate row in handoff/v0.3/rules/coned_rates.yaml cites a fact-sheet or manual quote such as
   "Building Automation System Electric $0.35 / kWh". The quote's words before the first value are a locator: find them
   in the new document's text and read the value token(s) that follow. `--calibrate` runs the same locator on the v0.3
   pins and must recover every row's own value (rows it cannot locate uniquely are listed for a human read, on drop day
   too). Each row is reported UNCHANGED / CHANGED (and whether the change matches the v27-workbook preview,
   build/audit/coned_rates_v27_preview.yaml) / NOT_LOCATED.
3. Caps, deadlines and every other dollar figure. The manual's absolute-cap sentence (v0.3: "$1,000,000 for all projects,
   per account per year"; the v27 workbooks say 2.5M per project), every date, and every "$X per/ unit" token, diffed
   old vs new by text, so a change no rate row cites still shows up.
4. Workbook bugs. Re-reads the tools page, downloads any v27 workbook whose rev or bytes changed, and re-tests the bugs in
   CONED_XLSX_BUGS.md Parts B-D (B1-B7, B11-B15) on whatever is live: PATCHED / STILL_PRESENT / MOVED (cell no longer where it
   was: re-run tools/xlsx_decompile.py + tools/xlsx_lint.py on that workbook).
5. Draft samples. If any C&I rate or the cap changed, writes a SCRATCH handoff (v0.3 + only the values this run located
   in ConEd's own PY2027 document), and renders the O3 / O4 / MF-P14 contractor sheets from it, each stamped DRAFT, under
   build/examples/contractor/py2027/. handoff/ is never written.

Nothing here calls a model. Output: build/audit/py2027_drop/<date>/PY2027_DROP.md + drop.json + docs/ + files/.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
V03 = ROOT / "handoff" / "v0.3"
LOCK = V03 / "sources.lock.json"
TOOLS = ROOT / "build" / "audit" / "coned_tools"
OUT_BASE = ROOT / "build" / "audit" / "py2027_drop"
sys.path.insert(0, str(ROOT / "tools"))

FACT_URL = ("https://www.coned.com/-/media/files/coned/documents/save-energy-money/rebates-incentives-tax-credits/"
            "rebates-incentives-tax-credits-for-commercial-industrial-buildings-customers/commercial-and-industrial-program/"
            "incentive-fact-sheet.pdf")
DOCS = {  # name -> (v0.3 pin doc_id, how to find the live URL)
    "ci_factsheet": ("coned_ci_factsheet_2026", ("url", FACT_URL)),
    "ci_manual": ("coned_ci_manual_2026", ("tools_page", "program-manual.pdf")),
    "mf_manual": ("coned_mf_manual_2026", ("lock", None)),
    "mf_factsheet": ("coned_mf_factsheet_2026", ("lock", None)),
}
PIN_TO_DOC = {v[0]: k for k, v in DOCS.items()}
# the v27 workbooks' values (CONED_V26_VS_V27_DIFF.md section 5): what drop day is expected to confirm or refute
PREVIEW = {"bas_electric": "0.45", "custom_electric": "0.45", "bas_gas": "8", "custom_gas": "8", "bas_steam": "100",
           "vfd_prescriptive": "0.45", "refrig_case_replace": "0.45", "elevator_modernization": "0.45",
           "air_compressor": "300", "envelope_electric": "1.10", "envelope_steam": "250", "envelope_gas": "32.5",
           "pipe_insul_le2in": "12", "elec_space_heat_full": "200", "elec_space_heat_phased": "200"}
PREVIEW_CAP = "2500000"
VAL = r"(?:n/a|\$\s?[\d,]+(?:\.\d+)?)"
TOKENS = re.compile(rf"((?:{VAL}\s*){{1,3}})\s*(?:/|per)\s*([a-z][a-z .]{{0,24}}?)(?=[\s\d*,;.)]|$)", re.I)
MONEY = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)")
DATE_RE = re.compile(r"\b(?:(?:January|February|March|April|May|June|July|August|September|October|November|December)"
                     r"\s+\d{1,2},\s+20\d\d|\d{1,2}/\d{1,2}/20\d\d|20\d\d-\d\d-\d\d)\b")
CAP_RE = re.compile(r"capped at \$([\d,]+) for all projects,? per ([a-z ]+?)(?:\.|,|$)", re.I)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def lock() -> dict:
    return {d["doc_id"]: d for d in json.loads(LOCK.read_text(encoding="utf-8"))["documents"]}


def norm(t: str) -> str:
    t = t.replace("—", "-").replace("–", "-").replace("“", '"').replace("”", '"')
    t = t.replace("’", "'").replace("\xa0", " ").replace("≤", "=<").replace("≥", ">=")
    return " ".join(t.lower().split())


def pdf_text(p: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(p)).pages)


def dec(s) -> Decimal | None:
    try:
        return Decimal(str(s).replace(",", "").replace("$", "").strip())
    except (InvalidOperation, AttributeError):
        return None


# ---------------------------------------------------------------- 1. documents
def fetch_docs(out: Path, offline_dir: Path | None) -> dict:
    import coned_tools_fetch as F
    L, res = lock(), {}
    page_links = None
    (out / "docs").mkdir(parents=True, exist_ok=True)
    for name, (pin, (how, arg)) in DOCS.items():
        dst = out / "docs" / f"{name}.pdf"
        e = {"pin": pin, "pinned_sha256": L[pin]["sha256"]}
        try:
            if offline_dir:
                src = offline_dir / f"{name}.pdf"
                if not src.exists():
                    e.update(status="NOT_GIVEN")
                    res[name] = e
                    continue
                body, url = src.read_bytes(), str(src)
            else:
                if how == "url":
                    url = arg
                elif how == "lock":
                    url = L[pin]["url"]
                else:
                    if page_links is None:
                        raw, _ = F.http(F.PAGE_URL)
                        page_links, notes = F.parse_page(raw.decode("utf-8", "replace"))
                        res["_tools_page_notice"] = notes.get("2027 Tools")
                    url = next((h for h, *_ in page_links if arg in h.lower()), None)
                    if url is None:
                        raise RuntimeError(f"no {arg} link on the tools page")
                body, _meta = F.http(url)
            dst.write_bytes(body)
            e.update(url=url, sha256=sha256(body), bytes=len(body))
            e["status"] = "SAME_AS_PIN" if e["sha256"] == e["pinned_sha256"] else "CHANGED"
        except Exception as ex:
            e.update(status="FETCH_ERROR", error=repr(ex)[:300])
        res[name] = e
    return res


# ---------------------------------------------------------------- 2. rates
UNIT_ALIASES = {"kwh": "kwh", "therm": "therm", "therms": "therm", "mlbs": "mlbs", "mlb": "mlbs", "gal": "gal",
                "hp": "hp", "mmbtu": "mmbtu", "linear foot": "lf", "lf": "lf", "door": "door", "sq ft": "sqft", "sqft": "sqft",
                "ft": "ft", "mbh": "mbh", "tank": "tank", "kw": "kw", "unit": "unit", "du": "unit", "dwelling unit": "unit"}
ROW_UNIT = {"LF": "lf", "sqft": "sqft", "Mlbs": "mlbs", "gal": "gal", "HP": "hp", "MMBtu": "mmbtu", "kWh": "kwh",
            "therm": "therm", "door": "door"}
SEG = re.compile(rf"({VAL})(\s*(?:/|per)\s*([a-z][a-z .]{{0,14}}?))?(?=\s|$|[*,;.)])", re.I)


def unit_key(u: str | None) -> str | None:
    if not u:
        return None
    u = " ".join(re.sub(r"[^a-z ]", " ", u.lower()).split())
    for k in sorted(UNIT_ALIASES, key=len, reverse=True):
        if u.startswith(k):
            return UNIT_ALIASES[k]
    return u.split(" ")[0] if u else None


def quote_regex(quote: str, row: dict):
    """(regex, n_target) from a citation quote: literal words (footnote digits optional), every value a wildcard, and
    a capture group around the value token(s) that belong to this row (the segment whose unit is the row's unit)."""
    q = norm(quote)
    segs = list(SEG.finditer(q))
    if not segs:
        return None, 0
    want = ROW_UNIT.get(row.get("unit"), unit_key(row.get("unit")))
    pick = [k for k, m in enumerate(segs) if unit_key(m.group(3)) == want] or list(range(len(segs)))
    # several segments share the unit ('Prescriptive $0.19 / kWh Custom $0.35 / kWh'): the quote is v0.3's own text,
    # so the row's segment is the one carrying the row's v0.3 value; drop day reads the same position
    own = [k for k in pick if (Decimal(0) if segs[k].group(1).lower() == "n/a" else dec(segs[k].group(1))) == expected(row)[0]]
    first = (own or pick)[0]
    # a two-column row (market rate, affordable) is two adjacent segments, or 'n/a $x per unit' (unitless first column)
    if "usd_mr" in row and first > 0 and segs[first - 1].group(3) is None and segs[first].start() - segs[first - 1].end() < 3:
        first -= 1
    n_target = 2 if ("usd_mr" in row and first + 1 < len(segs) and segs[first + 1].start() - segs[first].end() < 3) else 1
    def lit(t):
        t = re.escape(t)
        t = re.sub(r"([a-z])\d{1,2}(?=\\\s|$)", r"\1\\d{0,2}", t)  # glued footnote markers optional
        return t.replace("\\ ", "\\s*")
    parts, pos = [], 0
    for k, m in enumerate(segs[:first + n_target]):
        parts.append(lit(q[pos:m.start()]))
        unit = r"(?:\s*(?:/|per)\s*[a-z][a-z .]{0,14}?)?"
        parts.append(f"({VAL}){unit}" if k >= first else f"{VAL}{unit}")
        pos = m.end()
    return "".join(parts), n_target


def locate(text_n: str, quote: str, row: dict, pin_text: str | None = None):
    """(values as strings, status note) for one rate row in normalised text. Ambiguous quotes are resolved by the
    occurrence index that reproduces the row's own value in the pinned document, when the counts agree."""
    rx, n_target = quote_regex(quote, row)
    if rx is None:
        return None, "no value in quote"
    hits = list(re.finditer(rx, text_n))
    if not hits:
        return None, "quote not found"
    k = 0
    if len(hits) > 1:
        if pin_text is None:
            return None, f"{len(hits)} matches"
        ph = list(re.finditer(rx, pin_text))
        own = [i for i, h in enumerate(ph) if [Decimal(0) if g == "n/a" else dec(g) for g in h.groups()] ==
               expected(row)[:len(h.groups())] or (len(h.groups()) == 1 and dec(h.group(1)) == expected(row)[0])]
        if len(ph) != len(hits) or len(own) != 1:
            return None, f"{len(hits)} matches (pinned {len(ph)}, own-value {len(own)})"
        k = own[0]
    return [g.replace(" ", "") for g in hits[k].groups()], ("occurrence %d of %d" % (k + 1, len(hits)) if len(hits) > 1 else "unique")


def expected(row: dict) -> list[Decimal]:
    if "usd_per_unit" in row:
        return [dec(row["usd_per_unit"])]
    return [dec(row.get("usd_mr")), dec(row.get("usd_aff"))]


def read_values(toks: list[str], row: dict) -> list[Decimal] | None:
    vals = [Decimal(0) if t.lower() == "n/a" else dec(t) for t in toks]
    if "usd_per_unit" in row:
        return vals[:1] if vals else None
    if len(vals) == 1:
        return [vals[0], vals[0]]
    return vals[:2]


def rate_rows(texts: dict, pinned: dict | None = None) -> list[dict]:
    rates = yaml.safe_load((V03 / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
    out = []
    for rid, row in rates.items():
        c = row.get("citation") or {}
        doc = PIN_TO_DOC.get(c.get("doc_id"))
        r = {"rate_id": rid, "doc": doc, "quote": c.get("quote"), "v03": [str(x) for x in expected(row)],
             "preview": PREVIEW.get(rid)}
        if row.get("commodity") == "mf_points":
            r["status"] = "POINTS_ROW"  # Table 4 points, no dollar: covered by the token / text diff, not this locator
            out.append(r)
            continue
        if doc is None or doc not in texts:
            r["status"] = "NO_DOC"
            out.append(r)
            continue
        toks, note = locate(texts[doc], c.get("quote") or "", row, (pinned or {}).get(doc))
        if toks is None:
            r.update(status="NOT_LOCATED", note=note)
            out.append(r)
            continue
        got = read_values(toks, row)
        r.update(found=[str(x) for x in got], note=note)
        if got == expected(row):
            r["status"] = "UNCHANGED"
        else:
            r["status"] = "CHANGED"
            if r["preview"] is not None:
                r["vs_preview"] = "matches preview" if got and got[0] == dec(r["preview"]) else "DIFFERS from preview"
        out.append(r)
    return out


# ---------------------------------------------------------------- 3. caps, dates, all dollar tokens
def token_set(text: str) -> dict[str, str]:
    """'$X / unit' and '$X per unit' tokens keyed by the four words before them (numbers masked), so a token whose
    label survives but whose value moved shows up as changed in place."""
    t = " ".join(text.split())
    out = {}
    for m in re.finditer(r"\$\s?[\d,]+(?:\.\d+)?\s*(?:/|per)\s*[A-Za-z]+", t):
        words = re.sub(r"[\d$.,]+", "#", t[max(0, m.start() - 120):m.start()]).split()[-4:]
        ctx = " ".join(words)
        k, n = ctx, 2
        while k in out:  # repeated labels: keep them apart by order
            k, n = f"{ctx} [{n}]", n + 1
        out[k] = m.group(0)
    return out


def manual_diff(old: str, new: str) -> dict:
    cap = lambda t: [(dec(a), " ".join(b.split())) for a, b in CAP_RE.findall(" ".join(t.split()))]
    do, dn = set(DATE_RE.findall(old)), set(DATE_RE.findall(new))
    to, tn = token_set(old), token_set(new)
    changed = []
    for ctx, tok in tn.items():
        if ctx in to and to[ctx] != tok:
            changed.append({"context": ctx[-60:], "old": to[ctx], "new": tok})
    only_new = [{"context": c[-60:], "new": t} for c, t in tn.items() if c not in to]
    only_old = [{"context": c[-60:], "old": t} for c, t in to.items() if c not in tn]
    return {"cap_old": [(str(a), b) for a, b in cap(old)], "cap_new": [(str(a), b) for a, b in cap(new)],
            "dates_added": sorted(dn - do), "dates_removed": sorted(do - dn),
            "tokens_changed": changed, "tokens_only_new": only_new[:80], "tokens_only_old": only_old[:80],
            "n_only_new": len(only_new), "n_only_old": len(only_old)}


# ---------------------------------------------------------------- 4. workbook bugs
def _cell(path: Path, sheet: str, coord: str):
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=False, data_only=False)
    try:
        if sheet not in wb.sheetnames:
            return "NO_SHEET"
        return wb[sheet][coord].value
    finally:
        wb.close()


def _x14_list_ranges(path: Path, sheet: str) -> dict[str, str]:
    z = zipfile.ZipFile(path)
    wb, rels = z.read("xl/workbook.xml").decode(), z.read("xl/_rels/workbook.xml.rels").decode()
    m = re.search(r'<sheet [^>]*name="' + re.escape(sheet) + r'"[^>]*r:id="(rId\d+)"', wb)
    if not m:
        return {}
    t = re.search(r'Id="' + m.group(1) + r'"[^>]*Target="([^"]+)"', rels) or \
        re.search(r'Target="([^"]+)"[^>]*Id="' + m.group(1) + '"', rels)
    x = z.read("xl/" + t.group(1).lstrip("/").replace("xl/", "")).decode()
    out = {}
    for v in re.finditer(r"<x14:dataValidation\b[^>]*>(.*?)</x14:dataValidation>", x, re.S):
        f = re.findall(r"<xm:f>(.*?)</xm:f>", v.group(1))
        for sq in re.findall(r"<xm:sqref>(.*?)</xm:sqref>", v.group(1)):
            out[sq] = f[0] if f else ""
    return out


def bug_checks(files: dict[str, Path]) -> list[dict]:
    """files: v27 workbook filename -> local path (live if re-downloaded, else the 12-10 copy)."""
    def run(bid, fname, fn, what, tier="live"):
        """tier: live = reaches a payout or the applicant's ability to price; inactive = no live payout reads it
        (CONED_XLSX_BUGS.md Part D)."""
        p = files.get(fname)
        if p is None or not p.exists():
            return {"bug": bid, "file": fname, "status": "FILE_GONE", "what": what, "tier": tier}
        try:
            st, ev = fn(p)
        except Exception as ex:
            st, ev = "CHECK_ERROR", repr(ex)[:200]
        return {"bug": bid, "file": fname, "status": st, "evidence": str(ev)[:240], "what": what, "tier": tier}

    def b14(p):
        v = _cell(p, "2027 Incentive Calc", "D26")
        if not isinstance(v, str):
            return "MOVED", v
        if "D10:G13" in v.replace("$", ""):
            g, st = _cell(p, "2027 Incentive Calc", "D10"), _cell(p, "2027 Incentive Calc", "E10")
            return ("STILL_PRESENT" if (g, st) == (5, 80) else "PATCHED"), f"{v} | D10={g} E10={st}"
        return "PATCHED", v

    def b15a(p):
        v = _cell(p, "Evaporator Fan Control", "W8")
        if not isinstance(v, str):
            return "MOVED", v
        return ("STILL_PRESENT" if re.search(r"(?<![\d.])0\.19\s*\*", v) else "PATCHED"), v

    def b15b(p):
        v = _cell(p, "Evaporator Fan Control", "S8")
        if not isinstance(v, str):
            return "MOVED", v
        return ("STILL_PRESENT" if re.search(r"\$?M\$?7(?!\d)", v) else "PATCHED"), v

    def b1(p):
        v = _cell(p, "Chiller_Inputs", "C48")
        return ("PATCHED" if isinstance(v, str) and v.startswith("=") else "STILL_PRESENT" if v == "`" else "MOVED"), v

    def b2(p):
        v = _cell(p, "EC Motors - HVAC Blower Fan", "AA8")
        return ("STILL_PRESENT" if isinstance(v, str) and "#REF!" in v else "PATCHED" if isinstance(v, str) and v.startswith("=")
                else "MOVED"), v

    def b3(p):
        v = _cell(p, "Booster Pump Tool", "M9")
        if not isinstance(v, str):
            return "MOVED", v
        return ("STILL_PRESENT" if re.search(r"C7\s*=\s*DATE\(2027", v) else "PATCHED"), v

    def b4(p):
        v = _cell(p, "Measure&Incentive Picklist", "I186")
        return ("STILL_PRESENT" if str(v) in ("0.35", "0.35000000000000003") else "CHANGED" if isinstance(v, (int, float)) else "MOVED"), v

    def b5(p):
        v = _cell(p, "Refrigeration Components", "CE7")
        if not isinstance(v, str):
            return "MOVED", v
        return ("STILL_PRESENT" if "2500000" in v else "PATCHED"), v[:200]

    def b6(p):
        v = _cell(p, "Project Summary", "E36")
        if not isinstance(v, str):
            return "MOVED", v
        flat = "2500000" in v and not re.search(r"IF\(|LOOKUP|INDEX|1000000", v)
        return ("STILL_PRESENT" if flat else "PATCHED"), v

    def b7(p):
        v = _cell(p, "Evaporator Fan Control", "Y8")
        return ("STILL_PRESENT" if isinstance(v, str) and "#REF!" in v else "PATCHED" if isinstance(v, str) else "MOVED"), v

    def b11(p):
        r = _x14_list_ranges(p, "Refrigeration Components")
        f = r.get("F8:F64")
        if f is None:
            return "MOVED", sorted(r)[:6]
        end = int(re.findall(r"\$?(\d+)$", f)[0]) if re.findall(r"\$?(\d+)$", f) else 0
        return ("STILL_PRESENT" if end < 840 else "PATCHED"), f

    def first_row(sheet, short_end):
        def f(p):
            r = _x14_list_ranges(p, sheet)
            v = r.get("B7")
            if v is None:
                return "MOVED", sorted(r)[:6]
            end = re.findall(r"\$?(\d+)$", v)
            return ("STILL_PRESENT" if end and int(end[0]) == short_end else "PATCHED"), v
        return f

    return [
        run("B1", "chiller-calculator-v27.xlsx", b1, "chiller total incentive is a stray backtick"),
        run("B2", "electric-measure-tool-v27.xlsx", b2, "EC motor blower INDEX(#REF!) on a hidden, unsummed sheet", "inactive"),
        run("B3", "domestic-water-booster-pump-calculator-v27.xlsx", b3, "0.45 only on a submission dated exactly 2027-01-01"),
        run("B4", "electric-measure-tool-v27.xlsx", b4, "EC motor HVAC blower left at 0.35 $/kWh (hidden, unsummed sheet)", "inactive"),
        run("B5", "display-case-refrigeration-components-tool-v-27.xlsx", b5, "2.5M cap per case row, project total uncapped"),
        run("B6", "energy-valve-savings-calculator-v27.xlsx", b6, "flat 2.5M cap for every program incl. MF"),
        run("B7", "electric-measure-tool-v27.xlsx", b7, "evaporator fan error-check flag #REF! (flag, not dollars)", "inactive"),
        run("B11", "display-case-refrigeration-components-tool-v-27.xlsx", b11,
            "case rows 2-58 model dropdown stops at AJ415: 425 of 834 models unselectable"),
        run("B12", "electric-measure-tool-v27.xlsx", first_row("Bi-Level Lighting Control", 141),
            "Bi-Level sheet row 1 lists none of its six bi-level measures (v26 too; hidden sheet)", "inactive"),
        run("B13", "electric-measure-tool-v27.xlsx", first_row("Air Sourced Heat Pump", 35),
            "ASHP row 1 can't pick GTE 20 Tons (v26 too; hidden sheet)", "inactive"),
        run("B14", "bas-calculator-v27.xlsx", b14, "C&I fuel rate reads stale D10:G13 (gas 5, steam 80) not row 3 (8, 100)"),
        run("B15a", "electric-measure-tool-v27.xlsx", b15a, "evaporator fan incentive hardcodes 0.19, picklist I167 says 0.45"),
        run("B15b", "electric-measure-tool-v27.xlsx", b15b, "evaporator fan kWh uses the row above's COP (S8 reads M7)"),
    ]


def refresh_workbooks(out: Path, offline: bool) -> tuple[dict, list]:
    """Live: re-read the tools page; download v27 workbooks whose rev or bytes changed. -> (filename -> path, changes)."""
    man = json.loads((TOOLS / "MANIFEST.json").read_text(encoding="utf-8"))
    pinned = {e["filename"]: e for e in man["files"] if e.get("kind") == "workbook"}
    files = {f: ROOT / e["local_path"] for f, e in pinned.items()}
    changes = []
    if offline:
        return files, changes
    import coned_tools_fetch as F
    raw, _ = F.http(F.PAGE_URL)
    links, _ = F.parse_page(raw.decode("utf-8", "replace"))
    (out / "files").mkdir(parents=True, exist_ok=True)
    seen = set()
    for href, text, section, label in links:
        name, folder, rev = F.url_parts(href)
        if not name.lower().endswith(F.SHEET_EXT) or name in seen:
            continue
        seen.add(name)
        old = pinned.get(name)
        if old and old.get("rev") == rev:
            continue
        body, _ = F.http(href)
        p = out / "files" / name
        p.write_bytes(body)
        h = sha256(body)
        if old and old["sha256"] == h:
            continue
        files[name] = p
        changes.append({"file": name, "section": section, "label": label, "old_rev": (old or {}).get("rev"), "rev": rev,
                        "old_sha256": (old or {}).get("sha256"), "sha256": h, "new_file": old is None})
    for name in pinned:
        if name not in seen:
            changes.append({"file": name, "status": "no longer on the page"})
    return files, changes


# ---------------------------------------------------------------- 5. draft samples
def scratch_handoff(rows: list[dict], cap: Decimal | None, dst: Path) -> Path:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(V03, dst, ignore=shutil.ignore_patterns("__pycache__"))
    rp = dst / "rules" / "coned_rates.yaml"
    d = yaml.safe_load(rp.read_text(encoding="utf-8"))
    for r in rows:
        if r.get("status") == "CHANGED" and r["doc"] == "ci_factsheet" and r.get("found"):
            d["rates"][r["rate_id"]]["usd_per_unit"] = r["found"][0]
            d["rates"][r["rate_id"]]["rate_text"] = f"${r['found'][0]} / {r.get('unit')} (PY2027 DRAFT, located by py2027_drop_diff)"
    rp.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=10_000), encoding="utf-8")
    if cap is not None:
        cp = dst / "rules" / "coned_ci.yaml"
        c = yaml.safe_load(cp.read_text(encoding="utf-8"))
        c["params"]["cap_per_account_year_usd"] = str(cap)
        cp.write_text(yaml.safe_dump(c, sort_keys=False, allow_unicode=True, width=10_000), encoding="utf-8")
    return dst


def render(handoff: Path, label: str, outdir: Path) -> list[str]:
    """O3 / O4 / MF-P14 contractor sheets from the scratch handoff, each stamped DRAFT (in-process, so the stamp is
    the same one `stackcheck solve --draft` uses)."""
    sys.path.insert(0, str(ROOT / "build"))
    from stackcheck import dossier as D
    from stackcheck.solve import Solver
    from stackcheck.cli import html_to_pdf
    outdir.mkdir(parents=True, exist_ok=True)
    cat, solver, done = D.Catalogue(handoff), Solver(handoff), []
    for v in ("O3", "O4", "MF-P14"):
        st = json.loads((ROOT / "build" / "examples" / f"{v}.json").read_text(encoding="utf-8"))
        S = D.contractor_sections(D.analyse(st, solver, cat), cat.describe, draft=label)
        (outdir / f"{v}.md").write_text(D.to_markdown(S), encoding="utf-8")
        html = D.to_html(S, "stackcheck bid sheet (PY2027 draft)", css=D._PRINT_CSS)
        (outdir / f"{v}.html").write_text(html, encoding="utf-8")
        try:
            html_to_pdf(html, str(outdir / f"{v}.pdf"))
            done.append(f"{v} (md/html/pdf)")
        except Exception as ex:
            done.append(f"{v} (md/html; pdf failed: {repr(ex)[:80]})")
    return done


# ---------------------------------------------------------------- report
def report(R: dict) -> str:
    L = [f"# PY2027 drop diff ({R['run_at']})", "", f"Mode: **{R['mode']}**. Generated by `tools/py2027_drop_diff.py`. "
         "Nothing under handoff/ was written; every value below was read out of ConEd's own document by the quote "
         "locator, or is flagged.", ""]
    if R.get("tools_page_notice"):
        L += [f"Tools-page notice under '2027 Tools': \"{' '.join(R['tools_page_notice'])}\"", ""]
    st = {k: e.get("status") for k, e in R["docs"].items() if not k.startswith("_")}
    if R["mode"] != "calibrate":
        if all(v == "SAME_AS_PIN" for v in st.values()):
            L += ["**Verdict: PY2027 not published yet.** Every document is byte-identical to its v0.3 pin; sections 2-3 "
                  "re-read the PY2026 text and are a no-op. Run again after ConEd posts.", ""]
        elif any(v == "CHANGED" for v in st.values()):
            L += ["**Verdict: new documents are live:** " + ", ".join(k for k, v in st.items() if v == "CHANGED") +
                  ". Read section 2's CHANGED and NOT_LOCATED rows by hand before anything moves into a rule file.", ""]
    L += ["## 1. Documents", "", "| doc | status | sha256 | pinned (v0.3) |", "|---|---|---|---|"]
    for k, e in R["docs"].items():
        if k.startswith("_"):
            continue
        L.append(f"| {k} | **{e['status']}** | `{(e.get('sha256') or '')[:16]}` | `{e['pinned_sha256'][:16]}` |")
    rows = R["rates"]
    from collections import Counter
    c = Counter(r["status"] for r in rows)
    L += ["", "## 2. Rate rows (handoff/v0.3/rules/coned_rates.yaml)", "",
          f"{len(rows)} rows: " + ", ".join(f"{v} {k}" for k, v in sorted(c.items())) + ".", ""]
    ch = [r for r in rows if r["status"] == "CHANGED"]
    if ch:
        L += ["| rate_id | doc | v0.3 | PY2027 | located | preview (v27 workbooks) |", "|---|---|---|---|---|---|"]
        for r in ch:
            L.append(f"| {r['rate_id']} | {r['doc']} | {' / '.join(r['v03'])} | **{' / '.join(r['found'])}** | {r.get('note')} | "
                     f"{r.get('preview') or '—'} {('(' + r['vs_preview'] + ')') if r.get('vs_preview') else ''} |")
        L.append("")
    pv = [r for r in rows if r.get("preview") and r["status"] == "UNCHANGED"
          and R["docs"].get(r["doc"], {}).get("status") == "CHANGED"]
    if pv and R["mode"] != "calibrate":
        L += ["Preview values the document did NOT adopt (still at the v0.3 value): " +
              ", ".join(f"{r['rate_id']} (preview {r['preview']})" for r in pv), ""]
    nl = [r for r in rows if r["status"] in ("NOT_LOCATED", "NO_DOC")]
    if nl:
        L += ["Rows the locator could not place (read these by hand against the document):", ""]
        L += [f"- `{r['rate_id']}` ({r['status']}{': ' + r['note'] if r.get('note') else ''}): "
              f"\"{(r.get('quote') or '')[:90]}\"" for r in nl]
        L.append("")
    for k, md in R.get("manual_diff", {}).items():
        L += [f"## 3. {k}: caps, dates, every dollar token", "",
              f"- absolute cap, pinned: {md['cap_old'] or 'sentence not found'}; live: {md['cap_new'] or 'sentence not found'} "
              f"(v27 workbooks: ${int(PREVIEW_CAP):,} per project)",
              f"- dates added: {', '.join(md['dates_added'][:30]) or 'none'}",
              f"- dates removed: {', '.join(md['dates_removed'][:30]) or 'none'}",
              f"- dollar tokens changed in place: {len(md['tokens_changed'])}; only in live: {md['n_only_new']}; only in pinned: {md['n_only_old']}", ""]
        for t in md["tokens_changed"][:40]:
            L.append(f"  - …{t['context']} **{t['old']} → {t['new']}**")
        L.append("")
    if not R.get("manual_diff") and R["mode"] != "calibrate":
        L += ["## 3. Caps, dates, every dollar token", "", "Not run: no document changed.", ""]
    if R.get("bugs"):
        L += ["## 4. Workbook bugs (CONED_XLSX_BUGS.md Parts B-D)", "", "Live: reaches a payout or blocks pricing. "
              "B11 was held back from the 12-10 report to ConEd for the reply thread.", "",
              "| bug | file | status | what | evidence |", "|---|---|---|---|---|"]
        for b in [x for x in R["bugs"] if x.get("tier", "live") == "live"]:
            L.append(f"| {b['bug']} | {b['file']} | **{b['status']}** | {b['what']} | `{(b.get('evidence') or '')[:90]}` |")
        ina = [x for x in R["bugs"] if x.get("tier") == "inactive"]
        if ina:
            L += ["", "Inactive (no live payout reads them; checked so a patch or a move is noticed): " +
                  "; ".join(f"{b['bug']} {b['status']}" for b in ina)]
        if R.get("workbook_changes"):
            L += ["", "Workbooks changed on the page since 2026-12-10:", ""]
            L += [f"- {x['file']}: {x.get('status') or ('new' if x.get('new_file') else 'rev ' + str(x.get('old_rev')) + ' -> ' + str(x.get('rev')))}"
                  for x in R["workbook_changes"]]
        L.append("")
    if R.get("render"):
        L += ["## 5. Draft contractor samples", "", f"Scratch handoff: v0.3 + the {R['render']['n_changed']} C&I value(s) located "
              f"above{' + cap ' + R['render']['cap'] if R['render'].get('cap') else ''}. Rendered: {', '.join(R['render']['done'])} "
              f"under `{R['render']['dir']}`, each stamped DRAFT.", ""]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--docs", help="offline: a directory holding ci_factsheet.pdf / ci_manual.pdf / mf_manual.pdf / mf_factsheet.pdf")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--no-workbooks", action="store_true")
    ap.add_argument("--out")
    a = ap.parse_args()
    out = Path(a.out) if a.out else OUT_BASE / (("calibrate-" if a.calibrate else "") + date.today().isoformat())
    out.mkdir(parents=True, exist_ok=True)
    L = lock()
    pinned_text = {name: norm(pdf_text(V03 / L[pin]["local_path"])) for name, (pin, _) in DOCS.items()}
    pinned_raw = {name: pdf_text(V03 / L[pin]["local_path"]) for name, (pin, _) in DOCS.items() if name == "ci_manual"}
    R = {"run_at": now(), "mode": "calibrate" if a.calibrate else ("offline" if a.docs else "live")}
    if a.calibrate:
        R["docs"] = {k: {"status": "PINNED", "pinned_sha256": L[p]["sha256"], "sha256": L[p]["sha256"]} for k, (p, _) in DOCS.items()}
        R["rates"] = rate_rows(pinned_text, pinned_text)
    else:
        R["docs"] = fetch_docs(out, Path(a.docs) if a.docs else None)
        R["tools_page_notice"] = R["docs"].pop("_tools_page_notice", None)
        live = {k: norm(pdf_text(out / "docs" / f"{k}.pdf")) for k, e in R["docs"].items() if e.get("status") in ("CHANGED", "SAME_AS_PIN")}
        R["rates"] = rate_rows(live, pinned_text)
        if R["docs"].get("ci_manual", {}).get("status") == "CHANGED":
            R["manual_diff"] = {"ci_manual": manual_diff(pinned_raw["ci_manual"], pdf_text(out / "docs" / "ci_manual.pdf"))}
        for k in ("mf_manual", "mf_factsheet", "ci_factsheet"):
            if R["docs"].get(k, {}).get("status") == "CHANGED":
                R.setdefault("manual_diff", {})[k] = manual_diff(pdf_text(V03 / L[DOCS[k][0]]["local_path"]),
                                                                 pdf_text(out / "docs" / f"{k}.pdf"))
    if not a.no_workbooks:
        files, changes = refresh_workbooks(out, offline=a.calibrate or bool(a.docs))
        R["workbook_changes"] = changes
        R["bugs"] = bug_checks(files)
    ci_changed = [r for r in R["rates"] if r["status"] == "CHANGED" and r["doc"] == "ci_factsheet"]
    cap_new = None
    md = (R.get("manual_diff") or {}).get("ci_manual")
    if md and md["cap_new"] and md["cap_new"] != md["cap_old"]:
        cap_new = Decimal(md["cap_new"][0][0])
    if not a.no_render and not a.calibrate and (ci_changed or cap_new is not None):
        h = scratch_handoff(R["rates"], cap_new, Path(tempfile.mkdtemp(prefix="py2027_")) / "v0.3-py2027-draft")
        d = ROOT / "build" / "examples" / "contractor" / "py2027"
        done = render(h, "PY2027 rates read from ConEd's 2027 documents by py2027_drop_diff; rules otherwise v0.3; not frozen", d)
        R["render"] = {"n_changed": len(ci_changed), "cap": str(cap_new) if cap_new else None, "done": done,
                       "dir": str(d.relative_to(ROOT)).replace("\\", "/")}
    (out / "drop.json").write_text(json.dumps(R, indent=1, default=str), encoding="utf-8")
    (out / "PY2027_DROP.md").write_text(report(R), encoding="utf-8")
    print(report(R))
    print(f"wrote {out}")
    if a.calibrate:
        bad = [r["rate_id"] for r in R["rates"] if r["status"] == "CHANGED"]
        sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()

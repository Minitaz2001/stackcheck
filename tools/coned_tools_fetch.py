"""Fetch and pin Con Edison's C&I program-tools page: every calculator workbook
(.xlsx/.xlsm/.xls) plus four PDF forms, with hashes, HTTP validators, sheet
visibility and version labels found in workbook cells.

Outputs (all under build/audit/coned_tools/):
  files/<name>        every spreadsheet linked from the page (folder-prefixed only on a name collision)
  forms/<name>        scope-of-work-change-order-form.pdf, project-completion-form.pdf,
                      program-manual.pdf, program-application.pdf
  MANIFEST.json       per file: url, local path, bytes, sha256, Last-Modified/ETag/Content-Type,
                      fetched_at (UTC), page section + label; workbooks: sheets with visibility,
                      version/program-year strings found in cells, the value next to 'Tool version'
                      labels (often numeric) and a check against the version the page label announces;
                      forms: page count, page-1 text and year mentions, comparison with
                      handoff/v0.3/sources.lock.json; a top-level summary of all of the above
  pairs.json          (only with --pairs) old workbook <-> 2027 workbook pairing by content

Modes:
  (default)      fetch the page; download files not yet pinned; for pinned files verify the local
                 sha256 against MANIFEST.json and HEAD the URL to report ETag/Last-Modified drift.
                 Never overwrites a pinned file.
  --refresh      re-download every file and compare its sha256 with the pin; drifted files are
                 reported and left untouched unless --accept-drift is also given.
  --offline      no network: verify every local file against MANIFEST.json and exit.
  --pairs        (re)write pairs.json from the pinned workbooks (no network).

Downloaded files are untrusted data: run this with `python -I` and keep it outside the output dir.
Exit code 0 = all hashes verified / downloads OK, 1 = mismatch or drift, 2 = fetch/parse failure.
"""
import argparse, hashlib, html, json, re, sys, urllib.parse, urllib.request, warnings, zipfile
from collections import Counter

warnings.filterwarnings("ignore", module="openpyxl")  # unsupported-extension notices on every workbook
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE_URL = ("https://www.coned.com/en/save-money/rebates-incentives-tax-credits/"
            "rebates-incentives-tax-credits-for-commercial-industrial-buildings-customers/"
            "save-with-energy-efficiency-upgrades/program-tools-technical-guidelines")
UA = "stackcheck"
SHEET_EXT = (".xlsx", ".xlsm", ".xls")
FORMS = ("scope-of-work-change-order-form.pdf", "project-completion-form.pdf",
         "program-manual.pdf", "program-application.pdf")
LOCK = ROOT / "handoff" / "v0.3" / "sources.lock.json"
PDF_DOC_IDS = {"program-manual.pdf": "coned_ci_manual_2026", "program-application.pdf": "coned_ci_application"}

# version / program-year labels searched in every string cell
LABEL_RES = [
    ("version", re.compile(r"(?i)\bver(?:sion)?\.?\s*[:#]?\s*\d+(?:\.\d+)*")),
    ("v_number", re.compile(r"(?i)(?<![a-z0-9])v\s?-?\s?\d{1,2}(?:\.\d+)*(?![a-z0-9])")),
    ("rev", re.compile(r"(?i)\brev(?:ision)?\.?\s*[:#]?\s*[a-z]?\d[\w.\-]*")),
    ("program_year", re.compile(r"(?i)\b(?:PY|program\s+year)\s*-?\s*20\d{2}\b")),
    ("year", re.compile(r"(?<!\d)20(?:2[4-9])(?!\d)")),
    ("version_word", re.compile(r"(?i)\b(?:version|revision|rev)\b")),
]
TOOL_VER_RE = re.compile(r"(?i)(?<![a-z0-9])(?:version|ver\.?|v)\s*[:#]?\s*-?\s*(\d{1,2}\.\d+)(?!\d)")
PROG_YEAR_RE = re.compile(r"(?i)\bprogram\s+(20\d\d)\b")
# label cells whose value sits in a cell to the right (often a number, e.g. 'Tool version' | 27)
LABEL_CELL_RE = re.compile(r"(?i)^\s*(tool\s+version(\s+date)?|tool\s+published\s+date|version(\s+date)?|"
                           r"most\s+recent\s+version|rev(ision)?(\s+date)?)\s*:?\s*$")
PAGE_VER_RE = re.compile(r"(?i)\bversion\s+(\d+(?:\.\d+)?)\s*$")
YEAR_CTX_RE = re.compile(r".{0,40}(?<!\d)20[2-3]\d(?!\d).{0,40}")
LOG_SHEET_RE = re.compile(r"(?i)tracker|revision|updates?\b|\blog\b|history|comments")


def norm_ver(v):
    """'v27.0' / 27 / '27' / 26.4 -> '27.0' / '27.0' / '27.0' / '26.4' (None if not a version number)."""
    if isinstance(v, bool) or v is None:
        return None
    m = re.fullmatch(r"(?i)\s*v?\s*(\d{1,2}(?:\.\d+)?)\s*", str(v))
    if not m:
        return None
    return m.group(1) if "." in m.group(1) else m.group(1) + ".0"


def cell_json(v):
    if hasattr(v, "isoformat"):
        return v.isoformat()[:10]
    if isinstance(v, str):
        return " ".join(v.split())[:200]
    return v


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def http(url, method="GET"):
    req = urllib.request.Request(url, headers={"User-Agent": UA}, method=method)
    with urllib.request.urlopen(req, timeout=90) as r:
        body = r.read() if method == "GET" else b""
        hd = r.headers
        meta = {"status": r.status, "final_url": r.geturl(),
                "last_modified": hd.get("Last-Modified"), "etag": hd.get("ETag"),
                "content_type": hd.get("Content-Type"), "content_length": hd.get("Content-Length"),
                "content_disposition": hd.get("Content-Disposition")}
    return body, meta


# ---------------------------------------------------------------- page parsing
def parse_page(raw_html):
    """Return [(href, anchor_text, section, label)] for every <a href> in document order,
    plus {section: [notice lines]} for text lines between a heading and its first link."""
    s = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", raw_html)
    hdr = lambda m: "\n[[H:%s]]\n" % re.sub(r"<[^>]+>", " ", m.group(1)).replace("\n", " ")
    s = re.sub(r"(?is)<h[1-4][^>]*>(.*?)</h[1-4]>", hdr, s)
    s = re.sub(r"(?is)<p[^>]*>(?:\s|&nbsp;)*<strong>(.*?)</strong>(?:\s|&nbsp;)*</p>", hdr, s)
    anchors = []

    def amark(m):
        anchors.append((html.unescape(m.group(1)), m.group(2)))
        return "[[A:%d]]" % (len(anchors) - 1)
    s = re.sub(r'(?is)<a\b[^>]*?\bhref="([^"]*)"[^>]*>(.*?)</a>', amark, s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr|ul)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    clean = lambda t: " ".join(html.unescape(t).replace("\xa0", " ").split())
    out, notes, section, seen_link_in_section = [], {}, None, False
    for line in s.split("\n"):
        line = line.strip()
        if not line:
            continue
        h = re.fullmatch(r"\[\[H:(.*)\]\]", line)
        if h:
            section, seen_link_in_section = clean(h.group(1)), False
            continue
        ids = [int(x) for x in re.findall(r"\[\[A:(\d+)\]\]", line)]
        label = clean(re.sub(r"\[\[A:(\d+)\]\]", lambda m: " " + re.sub(r"<[^>]+>", " ", anchors[int(m.group(1))][1]) + " ", line))
        if not ids:
            if section and not seen_link_in_section and label:
                notes.setdefault(section, []).append(label)
            continue
        seen_link_in_section = True
        for i in ids:
            href, inner = anchors[i]
            out.append((href, clean(re.sub(r"<[^>]+>", " ", inner)), section, label))
    return out, notes


def url_parts(href):
    u = urllib.parse.urlsplit(href)
    segs = u.path.rstrip("/").split("/")
    q = urllib.parse.parse_qs(u.query)
    return segs[-1], segs[-2] if len(segs) > 1 else "", (q.get("rev") or [None])[0]


def url_key(href):
    """Identity of a linked file: path + rev + hash query values. The azurefd.net host
    prefix rotates between fetches (edge-c-... / edge-e-...) for identical files."""
    u = urllib.parse.urlsplit(href)
    q = urllib.parse.parse_qs(u.query)
    return u.path, (q.get("rev") or [None])[0], (q.get("hash") or [None])[0]


def plan_targets(links):
    """Spreadsheet links + the four forms, deduplicated by URL, with local filenames."""
    sheets, forms, seen = [], {}, set()
    for href, text, section, label in links:
        name, folder, rev = url_parts(href)
        low = name.lower()
        if low.endswith(SHEET_EXT) and href not in seen:
            seen.add(href)
            sheets.append(dict(kind="workbook", url=href, filename=name, url_folder=folder, rev=rev,
                               link_text=text, page_section=section, page_label=label))
        elif low in FORMS and low not in forms:
            forms[low] = dict(kind="form", url=href, filename=name, url_folder=folder, rev=rev,
                              link_text=text, page_section=section, page_label=label)
    counts = Counter(t["filename"].lower() for t in sheets)
    for t in sheets:
        t["local_name"] = (f"{t['url_folder']}__{t['filename']}" if counts[t["filename"].lower()] > 1
                           else t["filename"])
    for t in forms.values():
        t["local_name"] = t["filename"]
    return sheets, [forms[k] for k in FORMS if k in forms], [k for k in FORMS if k not in forms]


# ---------------------------------------------------------------- inspection
def inspect_workbook(path):
    """Sheet names + visibility from xl/workbook.xml, plus every string cell matching a
    version / program-year pattern (cached values, so formula-built labels are included)."""
    import openpyxl
    info = {"format": path.suffix.lower()}
    if path.suffix.lower() == ".xls":
        info["error"] = "legacy .xls not inspected (openpyxl reads OOXML only)"
        return info
    with zipfile.ZipFile(path) as z:
        info["has_vba_project"] = any(n.lower().endswith("vbaproject.bin") for n in z.namelist())
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    sheets, hits, titles, n_str, labelled, tool_ver, prog_year = [], {}, {}, 0, [], {}, {}
    for name in wb.sheetnames:
        ws = wb[name]
        sheets.append({"name": name, "state": getattr(ws, "sheet_state", "visible"),
                       "type": type(ws).__name__})
        if not hasattr(ws, "iter_rows"):
            continue
        top, is_log = [], bool(LOG_SHEET_RE.search(name))
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                if not isinstance(v, str) or not v.strip():
                    continue
                n_str += 1
                if not is_log and c.row <= 12 and c.column <= 12 and len(top) < 4:
                    top.append({"cell": c.coordinate, "text": " ".join(v.split())[:160]})
                if LABEL_CELL_RE.match(v):
                    val = vcell = None
                    for k in (1, 2, 3):
                        rv = ws.cell(c.row, c.column + k).value
                        if rv is not None and str(rv).strip():
                            val, vcell = rv, ws.cell(c.row, c.column + k).coordinate
                            break
                    below = ws.cell(c.row + 1, c.column).value
                    labelled.append({"cell": f"{name}!{c.coordinate}", "label": " ".join(v.split()),
                                     "value": cell_json(val), "value_cell": f"{name}!{vcell}" if vcell else None,
                                     "label_below": " ".join(below.split()) if isinstance(below, str) else None})
                kinds = [k for k, rx in LABEL_RES if rx.search(v)]
                if not kinds:
                    continue
                matches = sorted({m.group(0).strip() for k, rx in LABEL_RES if k != "version_word"
                                  for m in rx.finditer(v)})
                where = f"{name}!{c.coordinate}"
                for num in TOOL_VER_RE.findall(v):
                    tool_ver.setdefault(num, []).append(where)
                for yr in PROG_YEAR_RE.findall(v):
                    prog_year.setdefault(yr, []).append(where)
                # change-log / comment sheets hold free-text notes that can name staff: keep only the
                # matched tokens and the cell, not the note itself
                key = f"[{name}] {matches}" if is_log else " ".join(v.split())[:300]
                e = hits.setdefault(key, {"text": None if is_log else key, "cells": [], "n_cells": 0,
                                          "patterns": kinds, "matches": matches})
                if is_log:
                    e["text_withheld"] = "change-log/comment sheet"
                e["n_cells"] += 1
                if len(e["cells"]) < 6:
                    e["cells"].append(where)
        titles[name] = top if not is_log else "skipped (change-log/comment sheet)"
    wb.close()
    tokens = Counter()
    for e in hits.values():
        for m in e["matches"]:
            tokens[" ".join(m.split()).lower()] += e["n_cells"]
    # declared tool version: a 'Tool version' label with a value to its right and a
    # 'Tool version date' / 'Tool published date' label directly below it
    declared = None
    for lab in labelled:
        if (re.fullmatch(r"(?i)tool version", lab["label"]) and lab["value"] is not None
                and re.fullmatch(r"(?i)tool (version|published) date", lab["label_below"] or "")):
            sheet, coord = lab["cell"].split("!")
            col, row = re.fullmatch(r"([A-Z]+)(\d+)", coord).groups()
            date = next((x for x in labelled if x["cell"] == f"{sheet}!{col}{int(row) + 1}"), None)
            declared = {"value": lab["value"], "cell": lab["value_cell"],
                        "date": date["value"] if date else None, "date_cell": date["value_cell"] if date else None}
            break
    info.update(sheets=sheets, n_string_cells=n_str, title_cells=titles,
                version_summary={"declared_tool_version": declared,
                                 "tool_version_numbers": tool_ver, "program_year_in_text": prog_year,
                                 "note": "declared_tool_version = value right of a 'Tool version' label that has a "
                                         "'Tool version date'/'Tool published date' label below it (any cell type); "
                                         "tool_version_numbers = 'Version N.N' / 'vN.N' strings in cells (some "
                                         "refer to older tool or guide versions; see cells); program_year_in_text"
                                         " = 'Program 20NN' strings, usually the title banner"},
                labelled_version_cells={"n": len(labelled), "first_12": labelled[:12]},
                version_label_tokens=dict(tokens.most_common()),
                version_label_cells=sorted(hits.values(), key=lambda e: e["cells"][0]))
    return info


def version_check(e):
    """Does the workbook carry the version the page label announces?"""
    w = e.get("workbook") or {}
    vs = w.get("version_summary") or {}
    m = PAGE_VER_RE.search(e.get("page_label") or "")
    page_v = m.group(1) if m else None
    dec = vs.get("declared_tool_version")
    dec_v = norm_ver(dec["value"]) if dec else None
    str_v = sorted({norm_ver(x) for x in vs.get("tool_version_numbers", {})} - {None})
    if page_v is None:
        verdict = "page label has no version"
    elif dec_v is not None:
        verdict = "agrees (declared cell)" if dec_v == norm_ver(page_v) else "DIFFERS (declared cell)"
    elif norm_ver(page_v) in str_v:
        verdict = "agrees (version string in cells)"
    else:
        verdict = "no matching version in cells"
    return {"page_label_version": page_v, "declared_tool_version": dec_v,
            "declared_cell": dec["cell"] if dec else None, "declared_date": dec["date"] if dec else None,
            "version_strings_in_cells": str_v, "verdict": verdict}


def pdf_info(path):
    out = {}
    try:
        from pypdf import PdfReader
        r = PdfReader(str(path))
        out["pages"] = len(r.pages)
        t = " ".join((r.pages[0].extract_text() or "").split())
        out["page1_text"] = t[:1500]
        out["page1_year_mentions"] = [m.group(0).strip() for m in YEAR_CTX_RE.finditer(t)][:12]
        out["text_extractor"] = "pypdf"
    except Exception as ex:  # pypdf missing or unreadable
        out["error"] = f"pypdf failed: {ex!r}"
    return out


def pinned_lock():
    return {d["doc_id"]: d for d in json.loads(LOCK.read_text(encoding="utf-8"))["documents"]}


def compare_pin(filename, sha):
    did = PDF_DOC_IDS.get(filename.lower())
    if not did:
        return None
    d = pinned_lock().get(did)
    if not d:
        return {"doc_id": did, "error": "not in sources.lock.json"}
    return {"doc_id": did, "lock": str(LOCK.relative_to(ROOT)).replace("\\", "/"),
            "pinned_sha256": d.get("sha256"), "pinned_url": d.get("url"),
            "pinned_retrieved_at": d.get("retrieved_at"), "same_sha256": d.get("sha256") == sha}


# ---------------------------------------------------------------- main
def rel(p):
    return str(p.relative_to(ROOT)).replace("\\", "/")


def annotate(e, path):
    """Content-derived fields, recomputed from the pinned local bytes on every run."""
    if e["kind"] == "workbook":
        try:
            e["workbook"] = inspect_workbook(path)
        except Exception as ex:
            e["workbook"] = {"error": repr(ex)}
        e["version_check"] = version_check(e)
    else:
        e["pdf"] = pdf_info(path)
        cp = compare_pin(e["filename"], e["sha256"])
        if cp:
            e["pinned_comparison"] = cp
    return e


def build_entry(t, path, data_sha, nbytes, meta, fetched_at):
    e = {k: t[k] for k in ("kind", "filename", "url", "url_folder", "rev", "page_section",
                           "page_label", "link_text")}
    e.update(local_path=rel(path), bytes=nbytes, sha256=data_sha, fetched_at=fetched_at,
             http={k: meta.get(k) for k in ("status", "final_url", "last_modified", "etag",
                                            "content_type", "content_length", "content_disposition")})
    return annotate(e, path)


def check_magic(t, data):
    if t["kind"] == "form" and not data.startswith(b"%PDF"):
        raise RuntimeError(f"{t['filename']}: not a PDF")
    if t["filename"].lower().endswith((".xlsx", ".xlsm")) and not data.startswith(b"PK\x03\x04"):
        raise RuntimeError(f"{t['filename']}: not an OOXML zip")


def run(args):
    out = Path(args.out).resolve()
    files_dir, forms_dir, man_path = out / "files", out / "forms", out / "MANIFEST.json"
    old = json.loads(man_path.read_text(encoding="utf-8")) if man_path.exists() else {}
    pinned = {e["local_path"]: e for e in old.get("files", []) + old.get("forms", [])}
    problems = []

    if args.offline:
        for lp, e in pinned.items():
            p = ROOT / lp
            got = sha256_file(p) if p.exists() else None
            ok = got == e["sha256"]
            print(("OK      " if ok else "MISMATCH"), lp)
            if not ok:
                problems.append(lp)
        print(f"{len(pinned) - len(problems)}/{len(pinned)} files verified against {rel(man_path)}")
        return 1 if problems else 0

    page_at = now_iso()
    raw, page_meta = http(PAGE_URL)
    links, notes = parse_page(raw.decode("utf-8", "replace"))
    sheets, forms, missing_forms = plan_targets(links)
    files_dir.mkdir(parents=True, exist_ok=True)
    forms_dir.mkdir(parents=True, exist_ok=True)

    entries = {"files": [], "forms": []}
    for t in sheets + forms:
        path = (files_dir if t["kind"] == "workbook" else forms_dir) / t["local_name"]
        lp = rel(path)
        prev = pinned.get(lp)
        if prev and path.exists() and not args.refresh:
            local = sha256_file(path)
            if local != prev["sha256"]:
                problems.append(f"{lp}: local sha256 {local} != pinned {prev['sha256']}")
                print("MISMATCH", lp)
                entries["forms" if t["kind"] == "form" else "files"].append(prev)
                continue
            status = "hash_ok"
            if url_key(prev["url"]) != url_key(t["url"]):
                status = "url_changed"
                problems.append(f"{lp}: page now links {t['url']} (pinned {prev['url']}); rerun with --refresh")
            else:
                try:
                    _, hm = http(t["url"], "HEAD")  # CDN host rotates (edge-c/edge-e); path+rev must match
                    if (hm.get("etag"), hm.get("last_modified")) != (prev["http"].get("etag"), prev["http"].get("last_modified")):
                        status = "remote_validators_changed"
                        problems.append(f"{lp}: remote ETag/Last-Modified changed; rerun with --refresh")
                except Exception as ex:
                    status = f"hash_ok_head_failed: {ex!r}"
            e = dict(prev)
            e.update({k: t[k] for k in ("page_section", "page_label", "link_text")})
            e["last_seen_url"] = t["url"]
            annotate(e, path)
            e["last_verified_at"], e["verify_status"] = now_iso(), status
            print(f"{status:9s}", lp)
        else:
            at = now_iso()
            data, meta = http(t["url"])
            check_magic(t, data)
            sha = sha256_bytes(data)
            if prev and prev["sha256"] != sha:
                problems.append(f"{lp}: remote sha256 {sha} != pinned {prev['sha256']}")
                print("DRIFT   ", lp)
                if not args.accept_drift:
                    e = dict(prev)
                    e["verify_status"], e["last_verified_at"] = f"drift_remote_sha256={sha}", now_iso()
                    entries["forms" if t["kind"] == "form" else "files"].append(e)
                    continue
            elif path.exists() and not prev and sha256_file(path) != sha:
                problems.append(f"{lp}: unpinned local file differs from download; not overwritten")
                print("CONFLICT", lp)
                continue
            if not (path.exists() and sha256_file(path) == sha):  # identical bytes already on disk: leave them
                tmp = path.with_suffix(path.suffix + ".part")
                tmp.write_bytes(data)
                tmp.replace(path)
            e = build_entry(t, path, sha, len(data), meta, at)
            e["verify_status"] = "downloaded" if not prev else ("refreshed_same" if prev["sha256"] == sha else "refreshed_drift_accepted")
            if prev and prev["sha256"] == sha:
                e["fetched_at"], e["first_fetched_at"] = prev["fetched_at"], prev.get("first_fetched_at", prev["fetched_at"])
                e["last_verified_at"] = at
            print(f"{e['verify_status']:9s}", lp, len(data), sha[:12])
        entries["forms" if t["kind"] == "form" else "files"].append(e)

    on_page = {e["local_path"] for e in entries["files"] + entries["forms"]}
    gone = sorted(lp for lp in pinned if lp not in on_page)
    for lp in gone:
        problems.append(f"{lp}: pinned but no longer linked from the page")
    by_section = Counter(e["page_section"] for e in entries["files"])
    target_sections = {t["page_section"] for t in sheets + forms}
    notes = {k: v for k, v in notes.items() if k in target_sections}
    summary = {
        "workbooks": [{"file": e["filename"], "section": e["page_section"], "url_folder": e["url_folder"],
                       "page_label": e["page_label"], "sha256": e["sha256"],
                       "sheets_visible_hidden_veryhidden": [sum(s["state"] == st for s in e["workbook"].get("sheets", []))
                                                            for st in ("visible", "hidden", "veryHidden")],
                       "program_year_in_text": sorted((e["workbook"].get("version_summary") or {}).get("program_year_in_text", {})),
                       "version_check": e.get("version_check")} for e in entries["files"]],
        "pinned_pdfs": [{"file": e["filename"], **e["pinned_comparison"],
                         "page1_year_mentions": e.get("pdf", {}).get("page1_year_mentions")}
                        for e in entries["forms"] if e.get("pinned_comparison")],
    }
    manifest = {
        "generated_by": "tools/coned_tools_fetch.py",
        "summary": summary,
        "page": {"url": PAGE_URL, "fetched_at": page_at, "bytes": len(raw), "sha256": sha256_bytes(raw),
                 "sha256_note": "page HTML embeds per-request tokens; its hash is a fetch receipt, not a pin",
                 "http": page_meta, "section_notices": notes,
                 "n_spreadsheet_links": len(sheets), "spreadsheet_links_by_section": dict(by_section),
                 "spreadsheet_links_by_url_folder": dict(Counter(t["url_folder"] for t in sheets)),
                 "forms_missing_from_page": missing_forms},
        "files": entries["files"], "forms": entries["forms"],
        "no_longer_on_page": [pinned[lp] for lp in gone],
        "problems": problems,
    }
    man_path.write_text(json.dumps(manifest, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(sheets)} spreadsheets, {len(forms)} forms -> {rel(man_path)}; problems: {len(problems)}")
    for p in problems:
        print("  !", p)
    return 1 if problems else 0


# ---------------------------------------------------------------- pairing (step 4)
LIST_SHEET_RE = re.compile(r"(?i)pick|lookup|list|measure|incentive|rate|database|table")


def norm(s):
    return " ".join(re.sub(r"(?i)\b(v(ersion)?\.?\s*\d+(\.\d+)*|20\d\d|rev\w*)\b", " ", s).lower().split())


def wb_profile(path):
    """Content fingerprint: normalised string cells (all sheets and list/lookup sheets only),
    sheet names in order, and the title banner of the first visible sheet."""
    import openpyxl
    wb = openpyxl.load_workbook(path, data_only=True, read_only=False)
    names, strs, lists, raw, first_vis, banner = list(wb.sheetnames), set(), set(), {}, None, []
    for n in wb.sheetnames:
        ws = wb[n]
        vis = getattr(ws, "sheet_state", "visible") == "visible"
        if not hasattr(ws, "iter_rows"):
            continue
        take_banner = first_vis is None and vis
        if take_banner:
            first_vis = n
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.strip() and len(c.value) < 400:
                    k = norm(c.value)
                    strs.add(k)
                    if not LOG_SHEET_RE.search(n):  # samples never quote change-log/comment notes
                        raw.setdefault(k, " ".join(c.value.split())[:120])
                    if LIST_SHEET_RE.search(n):
                        lists.add(k)
                    if take_banner and len(banner) < 2 and c.row <= 6:
                        banner.append(" ".join(c.value.split())[:120])
    wb.close()
    return {"sheets": {norm(n) for n in names}, "sheet_order": names, "strings": strs, "list_strings": lists,
            "raw": raw, "first_visible": first_vis, "banner": banner}


def jacc(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def run_pairs(args):
    out = Path(args.out).resolve()
    man = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))
    wbs = [e for e in man["files"] if e["local_path"].lower().endswith((".xlsx", ".xlsm"))]
    for e in wbs:  # pair only pinned bytes
        got = sha256_file(ROOT / e["local_path"])
        if got != e["sha256"]:
            raise RuntimeError(f"{e['local_path']}: sha256 {got} != MANIFEST pin {e['sha256']}")
    new = [e for e in wbs if e["url_folder"] == "2027"]
    old = [e for e in wbs if e["url_folder"] != "2027"]
    prof = {e["filename"]: wb_profile(ROOT / e["local_path"]) for e in wbs}
    score = {}
    for o in old:
        for n in new:
            po, pn = prof[o["filename"]], prof[n["filename"]]
            score[(o["filename"], n["filename"])] = (jacc(po["strings"], pn["strings"]), jacc(po["sheets"], pn["sheets"]))
    # greedy one-to-one on string-set Jaccard; accept only if clearly above the runner-up
    pairs, used_o, used_n = [], set(), set()
    for (o, n), (sj, shj) in sorted(score.items(), key=lambda kv: -kv[1][0]):
        if o in used_o or n in used_n:
            continue
        alt_o = max([v[0] for (oo, nn), v in score.items() if oo == o and nn != n] or [0.0])
        alt_n = max([v[0] for (oo, nn), v in score.items() if nn == n and oo != o] or [0.0])
        if sj < args.min_jaccard or sj < 1.5 * max(alt_o, alt_n):
            continue
        used_o.add(o)
        used_n.add(n)
        eo = next(e for e in old if e["filename"] == o)
        en = next(e for e in new if e["filename"] == n)
        po, pn = prof[o], prof[n]
        only_o = [x for x in po["sheet_order"] if x not in pn["sheet_order"]]
        only_n = [x for x in pn["sheet_order"] if x not in po["sheet_order"]]
        shared_o = [x for x in po["sheet_order"] if x in pn["sheet_order"]]
        shared_n = [x for x in pn["sheet_order"] if x in po["sheet_order"]]
        lj = jacc(po["list_strings"], pn["list_strings"]) if (po["list_strings"] or pn["list_strings"]) else None
        s_only_o, s_only_n = po["strings"] - pn["strings"], pn["strings"] - po["strings"]
        vc = lambda e: {k: e.get("version_check", {}).get(k) for k in ("page_label_version", "declared_tool_version",
                                                                        "declared_cell", "declared_date", "verdict")}
        pairs.append({
            "calc": re.sub(r"\s+version\s+[\d.]+$", "", en["page_label"] or n),
            "v26": eo["local_path"], "v27": en["local_path"],
            "basis": (f"string-cell Jaccard {sj:.3f} (best competing score for either file {max(alt_o, alt_n):.3f}); "
                      f"title banner {po['banner']} vs {pn['banner']}; "
                      f"sheet names {len(set(shared_o))} shared of {len(po['sheet_order'])}/{len(pn['sheet_order'])}"
                      f"{' in the same order' if shared_o == shared_n else ' (order differs)'}"
                      + (f", only in old {only_o}" if only_o else "")
                      + (f", only in 2027 {only_n}" if only_n else "")
                      + (f"; list/lookup-sheet strings Jaccard {lj:.3f}" if lj is not None else "; no list/lookup sheets")),
            "v26_sha256": eo["sha256"], "v27_sha256": en["sha256"],
            "page_sections": [eo["page_section"], en["page_section"]],
            "page_labels": [eo["page_label"], en["page_label"]],
            "versions": {"v26": vc(eo), "v27": vc(en)},
            "program_year_in_text": [sorted(x["workbook"].get("version_summary", {}).get("program_year_in_text", {}))
                                     for x in (eo, en)],
            "string_jaccard": round(sj, 4), "runner_up_string_jaccard": round(max(alt_o, alt_n), 4),
            "sheet_name_jaccard": round(shj, 4), "list_sheet_string_jaccard": None if lj is None else round(lj, 4),
            "n_strings": [len(po["strings"]), len(pn["strings"])],
            "n_strings_only_in": {"v26": len(s_only_o), "v27": len(s_only_n)},
            "sample_strings_only_in": {"v26": sorted(po["raw"][k] for k in s_only_o if k in po["raw"])[:8],
                                       "v27": sorted(pn["raw"][k] for k in s_only_n if k in pn["raw"])[:8],
                                       "note": "up to 8, alphabetical; change-log/comment sheets excluded"}})

    def unique_content(e):
        """This old workbook's strings that no other old workbook has: share found in each 2027 workbook."""
        others = set().union(*(prof[x["filename"]]["strings"] for x in old if x is not e))
        uniq = prof[e["filename"]]["strings"] - others
        shares = {n["local_path"]: round(len(uniq & prof[n["filename"]]["strings"]) / len(uniq), 4)
                  for n in new} if uniq else {}
        return {"n_strings_unique_among_old": len(uniq),
                "max_share_of_those_in_any_2027_workbook": max(shares.values(), default=None),
                "2027_workbooks_with_nonzero_share": {k: v for k, v in sorted(shares.items(), key=lambda kv: -kv[1]) if v > 0}}
    unpaired = ([{"file": e["local_path"], "side": "old", "page_section": e["page_section"],
                  "page_label": e["page_label"], "sha256": e["sha256"], "title_banner": prof[e["filename"]]["banner"],
                  "best_2027_string_jaccard": max(((n["local_path"], round(score[(e["filename"], n["filename"])][0], 4))
                                                   for n in new), key=lambda x: x[1], default=None),
                  **unique_content(e)}
                 for e in old if e["filename"] not in used_o] +
                [{"file": e["local_path"], "side": "2027", "page_section": e["page_section"],
                  "page_label": e["page_label"], "sha256": e["sha256"], "title_banner": prof[e["filename"]]["banner"],
                  "best_old_string_jaccard": max(((o["local_path"], round(score[(o["filename"], e["filename"])][0], 4))
                                                  for o in old), key=lambda x: x[1], default=None)}
                 for e in new if e["filename"] not in used_n])
    res = {"generated_by": "tools/coned_tools_fetch.py --pairs",
           "generated_at": now_iso(),
           "method": ("strings = every non-empty string cell (cached values, <400 chars) normalised by lowercasing "
                      "and stripping version/year/rev tokens; one-to-one greedy match on string-set Jaccard, "
                      f"accepted when >= {args.min_jaccard} and >= 1.5x the best competing score for either file. "
                      "Title banner (first two strings in rows 1-6 of the first visible sheet), sheet names and "
                      "strings of list/lookup/incentive/database/table sheets are reported as corroboration. Filenames are not "
                      "used for matching. v26 = workbook outside the /2027/ URL folder (page sections '2026 Tools' "
                      "and 'Technical Guidelines'); v27 = workbook in /2027/ (page section '2027 Tools'). Every "
                      "workbook's sha256 was checked against MANIFEST.json before profiling."),
           "pairs": sorted(pairs, key=lambda p: p["calc"]), "unpaired": unpaired,
           "unpaired_note": ("no counterpart among the workbooks linked from the page on the fetch date; this does "
                             "not mean a measure was deleted from PY2027")}
    (out / "pairs.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(pairs)} pairs, {len(unpaired)} unpaired -> {rel(out / 'pairs.json')}")
    for p in res["pairs"]:
        print(f"  {p['string_jaccard']:.3f}/{p['runner_up_string_jaccard']:.3f} list {p['list_sheet_string_jaccard']}"
              f"  {p['v26'].split('/')[-1]}  <->  {p['v27'].split('/')[-1]}")
    for u in unpaired:
        print("  unpaired", u["side"], u["file"].split("/")[-1], u.get("max_share_of_those_in_any_2027_workbook"))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(ROOT / "build" / "audit" / "coned_tools"))
    ap.add_argument("--refresh", action="store_true")
    ap.add_argument("--accept-drift", action="store_true")
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--pairs", action="store_true")
    ap.add_argument("--min-jaccard", type=float, default=0.3)
    a = ap.parse_args()
    try:
        sys.exit(run_pairs(a) if a.pairs else run(a))
    except Exception as ex:
        print("FAILED:", repr(ex), file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()

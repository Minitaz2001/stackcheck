"""Fetch every source in tools/sources_manifest.json into handoff/v0.1/sources/raw,
hash it, extract per-page text into sources/text, and write handoff/v0.1/sources.lock.json.

Re-running keeps existing files (and their retrieval timestamps) unless --refresh.
Effective/expiration dates are filled by hand in tools/source_dates.json and merged here.
"""
import hashlib, json, re, subprocess, sys, time, urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HAND = ROOT / "handoff" / "v0.1"
RAW, TXT = HAND / "sources" / "raw", HAND / "sources" / "text"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36"
EXT = {"pdf": ".pdf", "nyserda_portal": ".pdf", "xlsx": ".xlsx", "html": ".html", "json": ".json", "manual_text": ".txt"}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read(), r.headers.get("Content-Type", ""), r.geturl()


def fetch(entry):
    url = entry["url"]
    data, ctype, final = get(url)
    if entry["kind"] == "nyserda_portal":  # Salesforce wrapper page -> servlet download
        m = re.search(rb"servlet\.FileDownload\?file=([A-Za-z0-9]+)", data)
        if not m:
            raise RuntimeError("no FileDownload link in portal page")
        final = "https://portal.nyserda.ny.gov/servlet/servlet.FileDownload?file=" + m.group(1).decode()
        data, ctype, _ = get(final)
    if entry["kind"] in ("pdf", "nyserda_portal") and not data.startswith(b"%PDF"):
        raise RuntimeError(f"not a PDF (content-type {ctype}, {len(data)} bytes)")
    return data, ctype, final


def html_to_text(raw):
    s = raw.decode("utf-8", "replace")
    s = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    import html
    s = html.unescape(s)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", s)).strip()


def extract_text(entry, path):
    """Write one text file per page: text/<doc_id>/p0001.txt. HTML/JSON = single page 1."""
    out = TXT / entry["doc_id"]
    out.mkdir(parents=True, exist_ok=True)
    if path.suffix == ".pdf":
        from pypdf import PdfReader
        r = PdfReader(str(path))
        for i, pg in enumerate(r.pages, 1):
            try:
                t = subprocess.run(["pdftotext", "-enc", "UTF-8", "-layout", "-f", str(i), "-l", str(i), str(path), "-"],
                                   capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
            except Exception:
                t = ""
            if not t.strip():
                t = pg.extract_text() or ""
            (out / f"p{i:04d}.txt").write_text(t, encoding="utf-8")
            # reading-order extraction too: tables come out row-by-row here, scrambled in -layout
            try:
                raw = subprocess.run(["pdftotext", "-enc", "UTF-8", "-raw", "-f", str(i), "-l", str(i), str(path), "-"],
                                     capture_output=True, timeout=60).stdout.decode("utf-8", "replace")
            except Exception:
                raw = ""
            (out / f"p{i:04d}.raw.txt").write_text(raw, encoding="utf-8")
        return len(r.pages)
    if path.suffix == ".xlsx":  # dump the prose sheet (data dictionary) as page 1 so it can be cited
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True)
        lines = []
        for ws in wb.worksheets:
            if ws.title.lower().startswith("data_dictionary"):
                for row in ws.iter_rows(values_only=True):
                    cells = [str(c) for c in row if c is not None]
                    if cells:
                        lines.append(" | ".join(cells))
        (out / "p0001.txt").write_text("\n".join(lines), encoding="utf-8")
        return 1
    if path.suffix == ".html":
        (out / "p0001.txt").write_text(html_to_text(path.read_bytes()), encoding="utf-8")
        return 1
    if path.suffix == ".txt":
        (out / "p0001.txt").write_text(path.read_text(encoding="utf-8"), encoding="utf-8")
        return 1
    if path.suffix == ".json":
        (out / "p0001.txt").write_text(path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        return 1
    return 0  # xlsx: data, not prose


def main():
    refresh = "--refresh" in sys.argv
    manifest = json.loads((ROOT / "tools" / "sources_manifest.json").read_text())
    dates_p = ROOT / "tools" / "source_dates.json"
    dates = json.loads(dates_p.read_text()) if dates_p.exists() else {}
    lock_p = HAND / "sources.lock.json"
    old = {d["doc_id"]: d for d in json.loads(lock_p.read_text())["documents"]} if lock_p.exists() else {}
    RAW.mkdir(parents=True, exist_ok=True)
    docs, failures = [], []
    for e in manifest:
        path = RAW / (e["doc_id"] + EXT[e["kind"]])
        rec = dict(old.get(e["doc_id"], {}))
        try:
            if e["kind"] == "manual_text" and not path.exists():
                raise RuntimeError("manual capture missing: " + str(path))
            if e["kind"] != "manual_text" and (refresh or not path.exists()):
                data, ctype, final = fetch(e)
                path.write_bytes(data)
                rec.update(retrieved_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                           content_type=ctype, resolved_url=final)
                time.sleep(0.5)
            if "retrieved_at" not in rec:  # fetched out-of-band (slow retry loop): use file mtime
                rec["retrieved_at"] = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
                rec["resolved_url"] = e["url"]
            data = path.read_bytes()
            pages = extract_text(e, path)
            rec.update(doc_id=e["doc_id"], program=e["program"], title=e["title"], url=e["url"], kind=e["kind"],
                       partial=e.get("partial", False), note=e.get("note"),
                       local_path=str(path.relative_to(HAND)).replace("\\", "/"),
                       sha256=hashlib.sha256(data).hexdigest(), bytes=len(data), pages=pages)
            rec.update(dates.get(e["doc_id"], {}))
            rec.setdefault("effective_date", None)
            rec.setdefault("expiration_date", None)
            docs.append(rec)
            print(f"ok   {e['doc_id']:32s} {len(data):>9d} B  {pages:>3d} pp")
        except Exception as ex:
            failures.append({"doc_id": e["doc_id"], "url": e["url"], "error": str(ex)})
            print(f"FAIL {e['doc_id']:32s} {ex}")
    lock = {"version": "0.1", "program_year": 2026,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "documents": docs, "failures": failures}
    lock_p.write_text(json.dumps(lock, indent=2), encoding="utf-8")
    print(f"\n{len(docs)} ok, {len(failures)} failed -> {lock_p}")


if __name__ == "__main__":
    main()

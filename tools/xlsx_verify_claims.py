"""Verify tools/coned_v27_claims.py against the raw ConEd workbooks.

Independent of the decompiler: opens each .xlsx with openpyxl (formulas, not
cached values), checks every claim, and checks each file's SHA-256 against
build/audit/coned_tools/MANIFEST.json. Also emits the preview YAML.

  python -I tools/xlsx_verify_claims.py            # verify, exit 1 on any miss
  python -I tools/xlsx_verify_claims.py --yaml     # also write coned_rates_v27_preview.yaml
"""
import argparse, hashlib, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from coned_v27_claims import CLAIMS  # noqa: E402

FILES = os.path.join(ROOT, "build", "audit", "coned_tools", "files")
MANIFEST = os.path.join(ROOT, "build", "audit", "coned_tools", "MANIFEST.json")
YAML_OUT = os.path.join(ROOT, "build", "audit", "coned_rates_v27_preview.yaml")


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def cell_text(c):
    v = c.value
    if v is None:
        return None, None
    if isinstance(v, str) and v.startswith("="):
        return v, None
    t = type(v).__name__
    if t in ("ArrayFormula",):
        return "{" + str(v.text) + "}", None
    if t == "DataTableFormula":
        return "=TABLE()", None
    return None, v


def check(claim, wb):
    if claim["sheet"] not in wb.sheetnames:
        return False, f"sheet {claim['sheet']!r} missing"
    f, v = cell_text(wb[claim["sheet"]][claim["cell"]])
    k = claim["kind"]
    if k == "formula":
        if f is None:
            return False, f"no formula (value {v!r})"
        miss = [s for s in claim["contains"] if s not in f.replace(" ", "") and s not in f]
        return (not miss), (f"missing {miss} in {f[:160]}" if miss else f[:160])
    if f is not None:
        return False, f"expected constant, found formula {f[:120]}"
    want = claim.get("value")
    if hasattr(v, "date") and callable(v.date) and isinstance(want, str):
        v = v.date().isoformat()
    if k == "noformula" and want is None:
        return True, repr(v)
    if isinstance(want, (int, float)) and isinstance(v, (int, float)):
        ok = abs(float(v) - float(want)) <= 1e-9 * max(1.0, abs(float(want)))
    else:
        ok = v == want
    return ok, repr(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--yaml", action="store_true")
    a = ap.parse_args()
    import warnings
    warnings.filterwarnings("ignore", module="openpyxl")
    import openpyxl
    man = json.load(open(MANIFEST, encoding="utf-8"))
    pinned = {r["filename"]: r["sha256"] for r in man["files"]}
    books, shas, bad_sha = {}, {}, []
    for fn in sorted({c["file"] for c in CLAIMS}):
        p = os.path.join(FILES, fn)
        shas[fn] = sha(p)
        if pinned.get(fn) != shas[fn]:
            bad_sha.append(fn)
        books[fn] = openpyxl.load_workbook(p, data_only=False)
    results = []
    for c in CLAIMS:
        ok, got = check(c, books[c["file"]])
        results.append((c, ok, got))
    n_ok = sum(ok for _, ok, _ in results)
    for c, ok, got in results:
        if not ok:
            print(f"FAIL {c['id']}: {c['file']} {c['sheet']}!{c['cell']} -> {got}")
    print(f"claims: {n_ok}/{len(results)} verified; files: {len(shas)} hashed, {len(bad_sha)} sha mismatch {bad_sha}")
    if a.yaml:
        write_yaml(results, shas, man)
    sys.exit(0 if n_ok == len(results) and not bad_sha else 1)


def write_yaml(results, shas, man):
    import yaml
    urls = {r["filename"]: r.get("url") for r in man["files"]}
    entries = []
    for c, ok, got in results:
        if c["side"] != "v27":
            continue
        e = {"id": c["id"][:-4] if c["id"].endswith(".v27") else c["id"], "category": c["category"],
             "label": c["label"], "file": c["file"], "sha256": shas[c["file"]],
             "cell": f"{c['sheet']}!{c['cell']}", "verified": bool(ok)}
        if c["kind"] == "formula":
            e["formula_contains"] = c["contains"]
        else:
            e["value"] = c.get("value")
        twin = next((x for x, _, _ in results if x["id"] == e["id"] + ".v26"), None)
        if twin is not None:
            e["v26"] = {"file": twin["file"], "sha256": shas[twin["file"]], "cell": f"{twin['sheet']}!{twin['cell']}", "value": twin.get("value")}
        if c.get("unit"):
            e["unit"] = c["unit"]
        if c.get("note"):
            e["note"] = c["note"]
        entries.append(e)
    doc = {
        "status": "PREVIEW_UNPINNED_UNTIL_DEC15",
        "warning": ("Read from ConEd's posted PY2027 calculators, not from a program manual. The PY2027 manual is not live "
                    "(program-manual.pdf is byte-identical to the v0.3 PY2026 v1.1 pin). The tools-page notice says rates take effect "
                    "with the manual scheduled for 2026-12-15 and remain subject to change. Never load this into handoff/ rules."),
        "source_page_fetched": man.get("page", {}).get("fetched_at") if isinstance(man.get("page"), dict) else None,
        "generator": "tools/xlsx_verify_claims.py --yaml (claims: tools/coned_v27_claims.py)",
        "summary": {
            "ci_energy_rates": "electric 0.35->0.45 $/kWh, gas 5->8 $/therm, steam 80->100 $/Mlb across BAS, DCV, energy valve, guest EMS, chiller; elevator 0.30->0.45; envelope 0.85->1.10 / 25->32.5 / 150->250",
            "ci_absolute_cap": "1,000,000 -> 2,500,000 per project in every C&I calculator that carries an absolute cap",
            "mf": "every v27 workbook that carries MF rows marks them as 2026 rates carried forward; MF absolute cap stays 1,000,000",
        },
        "entries": entries,
    }
    with open(YAML_OUT, "w", encoding="utf-8") as f:
        f.write("# PREVIEW_UNPINNED_UNTIL_DEC15 -- generated, do not edit by hand\n")
        yaml.safe_dump(doc, f, sort_keys=False, allow_unicode=True, width=140)
    print("wrote", os.path.relpath(YAML_OUT, ROOT), len(entries), "entries")


if __name__ == "__main__":
    main()

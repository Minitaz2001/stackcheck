"""Blind bundle for re-encoding the ConEd multifamily rules (Track 3.2a). Precedent: make_bundle.py (12-08 C&I run).

Usage (from build/):  ../.venv/Scripts/python blind/make_bundle_mf.py [--out DIR] [--force]

Writes ONLY these files into the bundle (default: the scratch dir named in DEFAULT_OUT):
  sources/<doc>/pNNNN.txt   cleaned layout text of the pinned MF manual and October fact sheet (never .raw.txt)
  sources/<doc>.pdf         the pinned PDFs (sha256 checked against handoff/v0.3/sources.lock.json)
  rule_dsl.md               handoff v0.3 DSL contract, the multifamily rate-field list redacted
  rule.schema.json, events.yaml, coned_ci.yaml (syntax example)   verbatim
  building_state.json       verbatim except the descriptions under private.multifamily, rewritten to neutral
                            definitions (names, types, enums and structure checked unchanged)
  coned_rates.yaml          the non-MF rows only (format example; every mf_* row and the MF comment block dropped)
  rule_skeletons_mf.yaml    per MF rule: rule_id, program, kind, and the named output keys the engine or other rules read
  lint.py                   form checks for the blind agent's files (imports the engine's parser by absolute path)
  TASK.md                   = blind/PROMPT_MF.txt
  LEAKS.md                  what in the bundle can still steer a reader (written to be safe for the blind reader)
Then it scans every bundle file for strings of the existing encoding (rule text, expressions, params, MF rate ids
and fields, ambiguity ids, the removed descriptions) and fails if any is found.

Never included: coned_mf.yaml, the mf_* rate rows, ambiguity_log.md, HANDOFF.md, golden vectors, the v0.3 vector
tools, opt.py, dossier.py, labels.py, intake.py, tests, audit reports, THEOREMS files.
"""
import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

import yaml

BUILD = Path(__file__).resolve().parents[1]
REPO = BUILD.parent
H = REPO / "handoff" / "v0.3"
PROMPT = BUILD / "blind" / "PROMPT_MF.txt"
VENV_PY = REPO / ".venv" / "Scripts" / "python.exe"
DEFAULT_OUT = Path("C:/Users/minit/AppData/Local/Temp/claude/s/056234050686/scratchpad/blind_mf/bundle")
DOCS = ("coned_mf_manual_2026", "coned_mf_factsheet_2026")
PAGE_TXT = re.compile(r"^p\d{4}\.txt$")  # cleaned text only; p0001.raw.txt does not match

# rule_dsl.md §2 names the v0.3 multifamily rate fields; the type rule (usd_* / points_* are numbers) stays.
DSL_LEAK = ("(v0.3: `usd_mr`, `usd_aff`, `points_ameep`,\n  `points_ameepe`, `points_hte_only` join v0.1's "
            "`usd_per_unit`)")
DSL_REDACTED = "(v0.1: `usd_per_unit`; [later field list redacted for this exercise])"

# building_state.json, private.multifamily: neutral definitions. Page pointers, clock lengths, payout facts and
# counting conventions are removed; what each leaf measures stays. KEEP = leave the original description.
KEEP = object()
MF_NEUTRAL = {
    "": "multifamily program facts (owner answers). Every leaf null = UNKNOWN.",
    "min_units_per_building": "residential dwelling units in the smallest participating building",
    "affordable_proxy_documented": "an affordable-housing proxy document is on file for the building (e.g. a regulatory agreement)",
    "hdfc_coop": KEEP,
    "rent_roll_share_units_le_80ami": "share (0-1) of units whose household income, as estimated from the rent roll, is at or below 80% of area median income",
    "heating_fuel": KEEP,
    "applying_program": KEEP,
    "dwelling_units_in_project": "dwelling units in the project's building(s)",
    "measures": "multifamily measures in the project scope",
    "measures[].rate_id": "id of a multifamily rate record (mf_*)",
    "measures[].quantity": "quantity, in the unit of the measure's rate record",
    "measures[].cost_usd": KEEP,
    "ameep_pathway": "AMEEP energy-efficiency pathway the project follows",
    "ee_approach": "energy-efficiency project type",
    "steam_distribution": "the building uses steam space-heating distribution",
    "electrification_scope": KEEP,
    "be_approach": "building-electrification project type",
    "ameepe_pathway": "AMEEP-E pathway the project follows",
    "attic_insulation_present": KEEP,
    "attic_insulation_installed": KEEP,
    "attic_insulation_sqft": "attic insulation area, sq ft",
    "fossil_measures_included": "the scope includes any fossil-fuel measure",
    "common_area_only": "the electrification serves common areas only",
    "received_redi_or_ira_funding": "the building received REDI or IRA funding",
}

EXPECTED_TOP = ["TASK.md", "LEAKS.md", "lint.py", "rule_dsl.md", "rule.schema.json", "building_state.json",
                "events.yaml", "coned_ci.yaml", "coned_rates.yaml", "rule_skeletons_mf.yaml"]
ID_ALLOWED_IN = {"rule_skeletons_mf.yaml"}  # the only bundle file that may name MF rule ids


def sha256(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def strip_desc(x):
    if isinstance(x, dict):
        return {k: strip_desc(v) for k, v in x.items() if k != "description"}
    if isinstance(x, list):
        return [strip_desc(v) for v in x]
    return x


def neutral_schema():
    orig = json.loads((H / "schema" / "building_state.json").read_text(encoding="utf-8"))
    new = json.loads(json.dumps(orig))
    mf = new["properties"]["private"]["properties"]["multifamily"]
    leaves = set(mf["properties"]) | {f"measures[].{k}" for k in mf["properties"]["measures"]["items"]["properties"]}
    want = {k for k in MF_NEUTRAL if k}
    assert leaves == want, f"multifamily leaves moved: {sorted(leaves ^ want)}"
    removed = []
    for key, text in MF_NEUTRAL.items():
        if key == "":
            node = mf
        elif key.startswith("measures[]."):
            node = mf["properties"]["measures"]["items"]["properties"][key.split(".", 1)[1]]
        else:
            node = mf["properties"][key]
        if text is KEEP:
            continue
        if node.get("description"):
            removed.append(node["description"])
        node["description"] = text
    assert strip_desc(orig) == strip_desc(new), "schema structure changed (only descriptions may differ)"
    return json.dumps(new, indent=2, ensure_ascii=False) + "\n", removed


def non_mf_rates():
    src = (H / "rules" / "coned_rates.yaml").read_text(encoding="utf-8")
    lines = src.splitlines(keepends=True)
    cut = next(i for i, ln in enumerate(lines) if ln.startswith("  # --- v0.3"))
    tail = lines[cut:]
    assert all(ln.strip() == "" or ln.startswith("  #") or ln.startswith("  mf_") for ln in tail), \
        "unexpected non-MF content after the MF block in coned_rates.yaml"
    comment_block = [ln.strip() for ln in tail if ln.startswith("  #")]
    keep = lines[:cut]
    while keep and keep[-1].strip() == "":
        keep.pop()
    out = "".join(keep)
    if not out.endswith("\n"):
        out += "\n"
    full = yaml.safe_load(src)["rates"]
    kept = yaml.safe_load(out)["rates"]
    assert set(kept) == {k for k in full if not k.startswith("mf_")}, "non-MF row set differs"
    assert all(kept[k] == full[k] for k in kept), "a non-MF row changed"
    mf_fields = set().union(*[set(v) for k, v in full.items() if k.startswith("mf_")]) - \
        set().union(*[set(v) for v in kept.values()])
    return out, sorted(k for k in full if k.startswith("mf_")), sorted(mf_fields), comment_block


def skeleton(mf):
    """rule_id, program, kind and the named outputs read elsewhere. A key counts as read when another rule names
    outputs.<id>.<key> in a v0.3 rules file, or the engine (build/stackcheck/*.py) names the key."""
    rules_text = {f.name: f.read_text(encoding="utf-8") for f in sorted((H / "rules").glob("*.yaml"))}
    engine_text = {f.name: f.read_text(encoding="utf-8") for f in sorted((BUILD / "stackcheck").glob("*.py"))}
    out, evidence = [], []
    for r in mf["rules"]:
        rid = r["rule_id"]
        keys = []
        for k in (r.get("outputs") or {}):
            hits = [n for n, t in rules_text.items() if re.search(rf"outputs\.{re.escape(rid)}\.{re.escape(k)}\b", t)]
            hits += [n for n, t in engine_text.items() if re.search(rf"\b{re.escape(k)}\b", t)]
            if hits:
                keys.append(k)
                evidence.append(f"{rid}.{k}: read in {', '.join(sorted(set(hits)))}")
            else:
                evidence.append(f"{rid}.{k}: not read anywhere (left out)")
        out.append({"rule_id": rid, "program": r["program"], "kind": r["kind"], "output_keys": keys})
    head = (
        "# Multifamily rule skeleton: the rules to write in out/coned_mf.yaml.\n"
        "# For each rule: rule_id, program and kind (fixed), and output_keys: the named outputs that the engine or other\n"
        "# rules read from that rule. Define exactly these keys in the rule's `outputs:` block; you may add more.\n"
        "# Every rule also exposes `fires`; payout rules also expose `payout`. A stack total, in a file you do not have,\n"
        "# adds outputs.<id>.payout of every payout rule below behind is_true(outputs.<id>.fires), in each of the\n"
        "# three modes.\n"
    )
    body = yaml.safe_dump({"program": "CONED_MF", "rules": out}, sort_keys=False, allow_unicode=True, width=200,
                          default_flow_style=None)
    return head + body, evidence


def leak_tokens(mf, removed_desc, mf_rate_ids, mf_fields, comment_block):
    """strings of the existing encoding that must not appear in any bundle file (except rule ids in the skeleton)."""
    long_text = []  # free text and expressions; exact substring, >= 16 chars
    for r in mf["rules"]:
        long_text += [r.get("title") or "", r.get("notes") or "", r.get("missing_input_prompt") or ""]
        long_text += list(r.get("preconditions") or []) + list(r.get("exceptions") or [])
        long_text += [str(v) for v in (r.get("let") or {}).values()]
        long_text += [r.get("payout_formula") or ""]
        for c in r.get("caps") or []:
            long_text += [c.get("expr") or "", c.get("basis") or ""]
        long_text += [str(v) for v in (r.get("outputs") or {}).values()]
        for fld in ("upside_assumptions", "floor_assumptions"):
            for u in (r.get(fld) or {}).values():
                long_text += [str(u.get("with") or ""), str(u.get("basis") or "")]
        for c in r.get("conflicts") or []:
            long_text.append(c.get("resolution") or "")
    long_text.append(mf.get("description") or "")
    long_text += removed_desc + [DSL_LEAK] + [c for c in comment_block if len(c) >= 16]
    long_text = sorted({t.strip() for t in long_text if len(t.strip()) >= 16})
    words = set(mf.get("params") or {}) | set(mf_rate_ids) | set(mf_fields) | {"mf_points"}
    amb = {a for r in mf["rules"] for a in (r.get("ambiguity_refs") or [])}
    ids = {r["rule_id"] for r in mf["rules"]}
    return long_text, sorted(words), sorted(amb | {"A-MF-"}), sorted(ids)


def scan(out_dir, long_text, words, amb, ids):
    # a needle that is itself program-document text (a title or quote copied verbatim from a pinned source page) is
    # what the blind reader is given anyway: it can't leak the encoding, so it is not scanned for
    corpus = " ".join(re.sub(r"\s+", " ", f.read_text(encoding="utf-8")) for f in (out_dir / "sources").rglob("p*.txt"))
    long_text = [s for s in long_text if re.sub(r"\s+", " ", s) not in corpus]
    bad = []
    for f in sorted(out_dir.rglob("*")):
        if not f.is_file() or f.suffix == ".pdf":
            continue
        rel = f.relative_to(out_dir).as_posix()
        t = f.read_text(encoding="utf-8")
        flat = re.sub(r"\s+", " ", t)
        for s in long_text:
            if s in t or re.sub(r"\s+", " ", s) in flat:
                bad.append(f"{rel}: contains existing-encoding text {s[:70]!r}")
        for w in words:
            if re.search(rf"(?<![A-Za-z0-9_]){re.escape(w)}(?![A-Za-z0-9_])", t):
                bad.append(f"{rel}: contains existing-encoding name {w!r}")
        for a in amb:
            if a in t:
                bad.append(f"{rel}: contains ambiguity id {a!r}")
        if rel not in ID_ALLOWED_IN:
            for i in ids:
                if i in t:
                    bad.append(f"{rel}: names rule id {i}")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--force", action="store_true", help="rebuild even if the bundle already holds a blind run in out/")
    a = ap.parse_args()
    OUT = Path(a.out)
    if (OUT / "out").exists() and any((OUT / "out").iterdir()) and not a.force:
        sys.exit(f"{OUT / 'out'} holds a blind run; move it away or pass --force (rebuilding deletes it)")
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    lock = {d["doc_id"]: d for d in json.loads((H / "sources.lock.json").read_text(encoding="utf-8"))["documents"]}

    # sources: cleaned text + pinned PDFs
    for doc in DOCS:
        dst = OUT / "sources" / doc
        dst.mkdir(parents=True)
        pages = sorted(f for f in (H / "sources" / "text" / doc).iterdir() if PAGE_TXT.match(f.name))
        assert len(pages) == lock[doc]["pages"], f"{doc}: {len(pages)} text pages vs {lock[doc]['pages']} in the lock"
        for f in pages:
            shutil.copy(f, dst / f.name)
        pdf = H / lock[doc]["local_path"]
        if pdf.exists():
            assert sha256(pdf) == lock[doc]["sha256"], f"{doc}: PDF sha256 differs from sources.lock.json"
            shutil.copy(pdf, OUT / "sources" / f"{doc}.pdf")

    # DSL contract, redacted
    dsl = (H / "schema" / "rule_dsl.md").read_text(encoding="utf-8")
    assert dsl.count(DSL_LEAK) == 1, "rule_dsl.md MF field list moved"
    dsl = dsl.replace(DSL_LEAK, DSL_REDACTED)
    for w in ("multifamily", "AMEEP", "MFEEP", "usd_mr", "usd_aff", "points_ameep", "points_hte", "mf_"):
        assert w.lower() not in dsl.lower(), f"rule_dsl.md still mentions {w}"
    (OUT / "rule_dsl.md").write_text(dsl, encoding="utf-8")

    for f in ("rule.schema.json", "events.yaml"):
        shutil.copy(H / "schema" / f, OUT / f)
    schema_text, removed_desc = neutral_schema()
    (OUT / "building_state.json").write_text(schema_text, encoding="utf-8")
    shutil.copy(H / "rules" / "coned_ci.yaml", OUT / "coned_ci.yaml")
    rates_text, mf_rate_ids, mf_fields, comment_block = non_mf_rates()
    (OUT / "coned_rates.yaml").write_text(rates_text, encoding="utf-8")

    mf = yaml.safe_load((H / "rules" / "coned_mf.yaml").read_text(encoding="utf-8"))
    skel_text, evidence = skeleton(mf)
    (OUT / "rule_skeletons_mf.yaml").write_text(skel_text, encoding="utf-8")

    lint = LINT_PY.replace("@@ENGINE@@", REPO.as_posix())
    compile(lint, "lint.py", "exec")
    (OUT / "lint.py").write_text(lint, encoding="utf-8")

    task = PROMPT.read_text(encoding="utf-8")
    assert VENV_PY.exists() and VENV_PY.as_posix() in task, "PROMPT_MF.txt must name the venv python that runs lint.py"
    (OUT / "TASK.md").write_text(task, encoding="utf-8")
    (OUT / "LEAKS.md").write_text(LEAKS_MD, encoding="utf-8")

    # manifest: exactly the allowed files
    files = sorted(f.relative_to(OUT).as_posix() for f in OUT.rglob("*") if f.is_file())
    expected = set(EXPECTED_TOP)
    for doc in DOCS:
        expected |= {f"sources/{doc}/p{i:04d}.txt" for i in range(1, lock[doc]["pages"] + 1)}
        if (H / lock[doc]["local_path"]).exists():
            expected.add(f"sources/{doc}.pdf")
    assert set(files) == expected, f"bundle file set differs: {sorted(set(files) ^ expected)}"

    bad = scan(OUT, *leak_tokens(mf, removed_desc, mf_rate_ids, mf_fields, comment_block))
    if bad:
        print("LEAK SCAN FAILED:")
        for b in bad:
            print("  -", b)
        sys.exit(1)

    print(f"bundle: {OUT.as_posix()}  ({len(files)} files, leak scan clean)")
    print("skeleton output keys:")
    for e in evidence:
        print("  ", e)
    for f in files:
        if not f.startswith("sources/") or f.endswith(".pdf"):
            p = OUT / f
            print(f"  {f:<45} {p.stat().st_size:>9}  {sha256(p)[:12]}")
    for doc in DOCS:
        print(f"  sources/{doc}/  {len(list((OUT / 'sources' / doc).glob('p*.txt')))} pages (.txt)")


LEAKS_MD = """# What in this bundle can still steer a reader

This bundle is meant to let a reader encode the Con Edison multifamily rules from the manual and the fact sheet
without seeing an existing encoding of them. It cannot be fully blind. These are the channels through which an
existing design still reaches the reader. Agreement with another encoding on any of these points is weak evidence of
independence; disagreement on them is still informative.

1. The decomposition is fixed. `rule_skeletons_mf.yaml` gives every rule id with its program and kind. The ids
   carry mnemonics (eligibility tiers, a trap, an info note, a time limit, installation clocks, payout lines with
   letter suffixes), and the count of each kind tells the reader how many gates, clocks and payout lines to look
   for. A blind encoding under this skeleton tests the reading of each clause under a given split, not the split.
2. Named output keys. Where the skeleton lists output keys for a rule, their names outline what that rule computes.
3. The input vocabulary is fixed. The leaf names, types and enums under `private.multifamily` in
   `building_state.json`, and the other leaves the schema offers, are inputs an existing encoding reads or could
   read. Each leaf presumes a condition worth asking about, and some names carry a threshold, a unit of count or a
   reading in themselves (an income share named with its cut-off, enum values such as a dual-fuel heating option,
   separate approach leaves for efficiency and electrification, separate attic leaves, a smallest-building unit count
   beside a project unit count, per-measure cost on measure items, flags for prior funding, common areas and fossil
   measures). Leaf descriptions under `private.multifamily` were rewritten as neutral definitions: page pointers and
   statements about how a leaf is used were removed, a few definitions were kept. Names, types, enums and structure
   are unchanged (the bundle script checks that the schema without descriptions equals the original without
   descriptions). A condition the documents state but the schema has no leaf for also steers: it bounds what can be
   encoded.
4. `events.yaml` has one multifamily-specific event, and its description says what that event starts. No other
   multifamily milestone has an event, which bounds the timing rules that can be expressed.
5. `rule_dsl.md` is the handoff contract with one list of rate field names removed (the place is marked). The
   remaining sentence still says numeric rate fields are named `usd_*` or `points_*`, so it tells the reader that
   points can live in rate records. The deadline forms (§2), the PENDING conventions (§3a) and the floor assumptions
   (§5b) were written while sibling programs were encoded; every encoding in this repository follows them, so they
   are a shared prior.
6. `coned_ci.yaml` is a complete encoding of a sibling program by the same author, in the same house style: how an
   unpublished reduction after a deadline is expressed, how caps rest on cost bases, how deadlines, FATAL edges and
   per-measure sums are written. Similarities in those idioms are expected and say little.
7. `coned_rates.yaml` (commercial rows) shows a record layout with a routing field read inside `sum_over`; a reader
   may copy that pattern for multifamily records.
8. `TASK.md` asks for points as rate records, says that a stack total sums the payout rules behind
   `is_true(fires)` in three modes, and says records are matched across encodings by their citations.
9. `lint.py` names the path of the engine checkout, because it imports the parser, the interpreter and the
   expression linter from there. A reader who leaves the bundle could open other files there; the task forbids it,
   and `out/FILES_OPENED.md` is the reader's own record. The lint checks form, not content: it requires no particular
   edge, threshold, param, field or condition, and its synthetic smoke states are random draws from the schema, not
   test vectors. Its messages name only the reader's own files and the schemas and records in this bundle.
10. Source selection. The bundle has the manual and the October fact sheet only, as cleaned layout text plus the
    PDFs. A reading that needs another document cannot be made from here; that is a difference in inputs, not a leak.
"""


LINT_PY = r'''"""Lint for the blind multifamily encoding.

Run (from anywhere):
    "@@ENGINE@@/.venv/Scripts/python.exe" -I lint.py [--rules F] [--rates F] [--ambiguities F]
                                                     [--states N] [--seed S] [--no-smoke]

Reads out/coned_mf.yaml, out/coned_rates_mf.yaml and out/AMBIGUITIES.md next to this file unless told otherwise.
Checks form only, never content. Errors must be fixed; warnings must be read; a clean run means well-formed, not
correct. The DSL parser, the interpreter and the expression linter are imported from the engine checkout in ENGINE;
findings name only your files and the schemas and records in this directory.
"""
import sys

sys.dont_write_bytecode = True  # never leave caches in the engine checkout

import argparse  # noqa: E402
import importlib.util  # noqa: E402
import json  # noqa: E402
import random  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from collections import Counter  # noqa: E402
from datetime import date, timedelta  # noqa: E402
from decimal import Decimal, InvalidOperation  # noqa: E402
from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
ENGINE = Path("@@ENGINE@@")
sys.path.insert(0, str(ENGINE / "build"))

import yaml  # noqa: E402
from jsonschema import Draft202012Validator  # noqa: E402
from stackcheck import dsl as D  # noqa: E402

_spec = importlib.util.spec_from_file_location("_g8_dsl_lint", ENGINE / "handoff" / "v0.3" / "dsl_lint.py")
G8 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G8)

DOCS = ("coned_mf_manual_2026", "coned_mf_factsheet_2026")
PROGRAM = "CONED_MF"
MODES = ("FLOOR", "CONSERVATIVE", "UPSIDE")
REQ_RATE = ("measure", "unit", "rate_text", "citation")
LEAF_KINDS = ("money", "decimal", "date", "tri")


class Report:
    def __init__(self):
        self.errors, self.warnings, self.info = [], [], []

    def e(self, m):
        self.errors.append(m)

    def w(self, m):
        self.warnings.append(m)

    def i(self, m):
        self.info.append(m)


# ---------------------------------------------------------------- sources and citations

def norm(s):
    """the normalisation the handoff citation gate uses: lower case, runs of other characters -> one space"""
    return re.sub(r"[^a-z0-9$%.]+", " ", s.lower().replace("\u2019", "'")).replace(" .", " ").strip()


_PAGES = {}


def n_pages(doc):
    return len([f for f in (HERE / "sources" / doc).glob("p*.txt")])


def page_text(doc, page):
    if (doc, page) not in _PAGES:
        f = HERE / "sources" / doc / f"p{page:04d}.txt"
        _PAGES[(doc, page)] = norm(f.read_text(encoding="utf-8")) if f.exists() else ""
    return _PAGES[(doc, page)]


def page_ok(c):
    return (isinstance(c, dict) and c.get("doc_id") in DOCS and isinstance(c.get("page"), int)
            and not isinstance(c.get("page"), bool) and 1 <= c["page"] <= n_pages(c["doc_id"]))


def check_citation(c, where, R):
    if not isinstance(c, dict):
        R.e(f"{where}: a citation is a mapping with doc_id, page, section, quote")
        return
    if c.get("doc_id") not in DOCS:
        R.e(f"{where}: doc_id {c.get('doc_id')!r} is not one of {list(DOCS)}")
        return
    if not page_ok(c):
        R.e(f"{where}: page {c.get('page')!r} outside 1..{n_pages(c['doc_id'])} for {c['doc_id']}")
        return
    if not c.get("section"):
        R.e(f"{where}: missing section")
    q = norm(str(c.get("quote") or ""))
    if len(q) < 12:
        R.e(f"{where}: quote missing or shorter than 12 characters")
        return
    if q not in page_text(c["doc_id"], c["page"]):
        R.e(f"{where}: quote not found on {c['doc_id']} p{c['page']}: {str(c.get('quote'))[:90]!r}")


# ---------------------------------------------------------------- schema helpers

class Leaves:
    def __init__(self, schema):
        self.s, self.defs = schema, schema.get("$defs", {})

    def _deref(self, node):
        kind = None
        while isinstance(node, dict) and "$ref" in node:
            kind = node["$ref"].rsplit("/", 1)[-1]
            node = self.defs[kind]
        return node, kind

    def find(self, segs, base=None):
        """(resolved node, $ref kind) at segs below base (default: the root), or (None, None)"""
        node, kind = self._deref(base if base is not None else self.s)
        for sg in segs:
            props = node.get("properties") if isinstance(node, dict) else None
            if props and sg in props:
                node, kind = self._deref(props[sg])
            elif isinstance(node, dict) and isinstance(node.get("additionalProperties"), dict):
                node, kind = self._deref(node["additionalProperties"])
            else:
                return None, None
        return node, kind


def leaf_class(node, kind):
    """'string-enum' | 'string' | 'number' | 'bool' | 'date' | 'list' | None"""
    if node is None:
        return None
    if kind in ("money", "decimal"):
        return "number"
    if kind == "date":
        return "date"
    if kind == "tri":
        return "bool"
    if "enum" in node:
        return "string-enum"
    t = node.get("type")
    ts = set(t if isinstance(t, list) else [t])
    if "array" in ts:
        return "list"
    if ts & {"integer", "number"}:
        return "number"
    if "boolean" in ts:
        return "bool"
    if "string" in ts:
        return "string"
    return None


def lit_class(n):
    if isinstance(n, D.Lit):
        v = n.value
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, str):
            return "string"
        return "number"
    if isinstance(n, D.DateLit):
        return "date"
    return None


# ---------------------------------------------------------------- expressions

def expression_jobs(r):
    lets = list((r.get("let") or {}).keys())
    jobs = []
    for i, x in enumerate(r.get("preconditions") or []):
        jobs.append((f"preconditions[{i}]", x, lets))
    for i, x in enumerate(r.get("exceptions") or []):
        jobs.append((f"exceptions[{i}]", x, lets))
    for j, (k, x) in enumerate((r.get("let") or {}).items()):
        jobs.append((f"let.{k}", x, lets[:j]))  # a let sees only earlier lets
    if r.get("payout_formula"):
        jobs.append(("payout_formula", r["payout_formula"], lets))
    for i, c in enumerate(r.get("caps") or []):
        if isinstance(c, dict):
            jobs.append((f"caps[{i}]", c.get("expr"), lets))
    for k, x in (r.get("outputs") or {}).items():
        jobs.append((f"outputs.{k}", x, lets))
    for fld, tag in (("upside_assumptions", "upside"), ("floor_assumptions", "floor")):
        for k, u in (r.get(fld) or {}).items():
            if isinstance(u, dict):
                jobs.append((f"{tag}.{k}.replace", u.get("replace"), lets))
                jobs.append((f"{tag}.{k}.with", u.get("with"), lets))
    return jobs


class TypeWalk:
    """static checks on the parsed tree: string literals against enums, literal kinds against leaf kinds,
    rate fields by name, and the rule_dsl.md §2 cautions on known() and coalesce()."""

    def __init__(self, leaves, rates, R):
        self.L, self.rates, self.R = leaves, rates, R

    def path_class(self, segs, loops):
        if segs[0] in loops:
            base = loops[segs[0]]
            if base is None or len(segs) == 1:
                return None, None
            node, kind = self.L.find(list(segs[1:]), base)
        elif segs[0] in ("public", "private"):
            node, kind = self.L.find(list(segs))
        else:
            return None, None
        return leaf_class(node, kind), node

    def rate_class(self, field):
        if field is None:
            return None
        return "number" if field.startswith(("usd_", "points_")) else "string"

    def side(self, n, loops):
        if isinstance(n, D.Path):
            cls, node = self.path_class(n.segs, loops)
            return cls, node, ".".join(n.segs)
        if isinstance(n, D.Rate):
            return self.rate_class(n.field), None, f"rate(...).{n.field}"
        return None, None, None

    def compare(self, a, b, op, loops, where):
        for x, y in ((a, b), (b, a)):
            lc = lit_class(y)
            if lc is None:
                continue
            cls, node, name = self.side(x, loops)
            if cls is None:
                continue
            if lc == "string" and cls == "string-enum":
                en = [v for v in node["enum"] if v is not None]
                if y.value not in en:
                    self.R.e(f"{where}: '{y.value}' is not a value of {name} (enum {en})")
            elif lc == "string" and cls == "string" and isinstance(x, D.Rate) and op in ("==", "!="):
                vals = sorted({str(rec.get(x.field)) for rec in self.rates.values()
                               if isinstance(rec, dict) and x.field in rec})
                if vals and y.value not in vals:
                    self.R.w(f"{where}: no multifamily rate record has {x.field} == '{y.value}' (values: {vals})")
            elif lc == "string" and cls in ("number", "bool", "date"):
                self.R.e(f"{where}: compares {name} ({cls}) with the string '{y.value}'")
            elif lc == "number" and cls in ("string", "string-enum", "bool", "date"):
                self.R.e(f"{where}: compares {name} ({cls}) with a number")
            elif lc == "bool" and cls in ("string", "string-enum", "number", "date"):
                self.R.e(f"{where}: compares {name} ({cls}) with true/false")
            elif lc == "date" and cls in ("string", "string-enum", "number", "bool"):
                self.R.e(f"{where}: compares {name} ({cls}) with a date")

    def walk(self, n, loops, where, top):
        if isinstance(n, D.SumOver):
            lst, _ = self.L.find(list(n.list_path.segs)) if n.list_path.segs[0] in ("public", "private") else (None, None)
            item = lst.get("items") if isinstance(lst, dict) else None
            self.walk(n.body, {**loops, n.var: item}, where, top)
            return
        if isinstance(n, D.Cmp):
            self.compare(n.left, n.right, n.op, loops, where)
        if isinstance(n, D.In) and isinstance(n.container, D.ListLit):
            cls, node, name = self.side(n.item, loops)
            for it in n.container.items:
                if isinstance(it, D.Lit) and isinstance(it.value, str) and cls == "string-enum":
                    en = [v for v in node["enum"] if v is not None]
                    if it.value not in en:
                        self.R.e(f"{where}: '{it.value}' is not a value of {name} (enum {en})")
        if isinstance(n, D.Known) and top in ("preconditions", "exceptions"):
            self.R.w(f"{where}: known() in a {top[:-1]}: rule_dsl.md §2 forbids it as an eligibility test (a missing "
                     "input then makes the rule FALSE instead of PENDING); fine only as a relevance gate")
        if isinstance(n, D.Call) and n.name == "coalesce":
            fb = n.args[1]
            if isinstance(fb, (D.Lit, D.NullLit, D.DateLit)):
                self.R.w(f"{where}: coalesce() with a literal fallback: rule_dsl.md §2 allows coalesce only between "
                         "data sources (literal defaults live in upside/floor assumptions)")
            if isinstance(fb, D.Path) and fb.segs == ("as_of",):
                self.R.w(f"{where}: coalesce(..., as_of): rule_dsl.md §2 says a deadline never reads an unreported "
                         "event as 'not yet, today'")
        for slot in getattr(type(n), "__slots__", ()):
            v = getattr(n, slot, None)
            for c in (v if isinstance(v, tuple) else (v,)):
                if isinstance(c, D.Node):
                    self.walk(c, loops, where, top)


# ---------------------------------------------------------------- the files

def load_yaml(p, R, what):
    if not p.exists():
        R.e(f"{what}: {p} does not exist")
        return None
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8"))
    except yaml.YAMLError as ex:
        R.e(f"{what}: YAML parse error: {ex}")
        return None


def check_rates(doc, base, R):
    rates = (doc or {}).get("rates") if isinstance(doc, dict) else None
    if not isinstance(rates, dict) or not rates:
        R.e("coned_rates_mf.yaml: needs a non-empty top-level `rates:` mapping")
        return {}
    numeric_like = re.compile(r"-?\d+(\.\d+)?")
    for rid, rec in rates.items():
        where = f"coned_rates_mf.yaml:{rid}"
        if not re.fullmatch(r"mf_[a-z0-9_]+", str(rid)):
            R.e(f"{where}: ids must match mf_[a-z0-9_]+")
        if rid in base:
            R.e(f"{where}: id collides with a commercial record in coned_rates.yaml")
        if not isinstance(rec, dict):
            R.e(f"{where}: a record is a mapping")
            continue
        for k in REQ_RATE:
            if k not in rec:
                R.e(f"{where}: missing field {k}")
        numeric = [k for k in rec if str(k).startswith(("usd_", "points_"))]
        if not numeric:
            R.w(f"{where}: no usd_* or points_* field, so rules can read no number from it")
        for k in numeric:
            v = rec[k]
            try:
                if v is None or isinstance(v, bool):
                    raise InvalidOperation
                Decimal(str(v))
            except InvalidOperation:
                R.e(f"{where}.{k}: {v!r} is not a decimal (fields named usd_* or points_* are numbers)")
                continue
            if not isinstance(v, str):
                R.w(f"{where}.{k}: write numbers as quoted decimal strings, e.g. \"0.25\"")
        for k, v in rec.items():
            if k in numeric or k in ("citation", "rate_text", "measure"):
                continue
            if (isinstance(v, (int, float)) and not isinstance(v, bool)) or (isinstance(v, str) and numeric_like.fullmatch(v)):
                R.w(f"{where}.{k}: {v!r} looks numeric but the field is not named usd_* or points_*, so rules read it "
                    "as a string")
        c = rec.get("citation")
        check_citation(c, f"{where}.citation", R)
        if "rate_text" in rec and page_ok(c) and norm(str(rec["rate_text"])) not in page_text(c["doc_id"], c["page"]):
            R.e(f"{where}: rate_text {str(rec['rate_text'])[:80]!r} not found on {c['doc_id']} p{c['page']}")
    return rates


def check_rules(doc, path, rates_all, mf_rates, skel, schema, events, amb_ids, R):
    if not isinstance(doc, dict):
        R.e("coned_mf.yaml: the top level must be a mapping")
        return
    v = Draft202012Validator(json.loads((HERE / "rule.schema.json").read_text(encoding="utf-8")))
    for err in v.iter_errors(doc):
        R.e(f"coned_mf.yaml: schema /{'/'.join(map(str, err.path))}: {err.message[:200]}")
    if doc.get("program") != PROGRAM:
        R.e(f"coned_mf.yaml: top-level program must be {PROGRAM}")
    rules = [r for r in (doc.get("rules") or []) if isinstance(r, dict)]
    by_id = {}
    for r in rules:
        rid = r.get("rule_id")
        if rid in by_id:
            R.e(f"{rid}: duplicate rule_id")
        by_id[rid] = r
        if r.get("program") != PROGRAM:
            R.e(f"{rid}: program must be {PROGRAM}")

    # skeleton coverage
    sk = {s["rule_id"]: s for s in skel["rules"]}
    for sid, s in sk.items():
        r = by_id.get(sid)
        if r is None:
            R.e(f"{sid}: missing (listed in rule_skeletons_mf.yaml)")
            continue
        if r.get("kind") != s["kind"]:
            R.e(f"{sid}: kind is {r.get('kind')!r}, the skeleton says {s['kind']!r}")
        outs = r.get("outputs") or {}
        for k in s.get("output_keys") or []:
            if k not in outs:
                R.e(f"{sid}: outputs must define {k!r} (output_keys in the skeleton)")
    for rid, r in by_id.items():
        if rid not in sk:
            R.w(f"{rid}: not in the skeleton" + ("; as a payout rule it is not summed by the stack total"
                                                  if r.get("kind") == "payout" else ""))

    # params
    params = doc.get("params") or {}
    pcs = doc.get("param_citations") or {}
    if not isinstance(params, dict):
        R.e("params must be a mapping")
        params = {}
    if not isinstance(pcs, dict):
        R.e("param_citations must be a mapping")
        pcs = {}
    for k, val in params.items():
        for sub, x in (val.items() if isinstance(val, dict) else [(None, val)]):
            name = k if sub is None else f"{k}.{sub}"
            if isinstance(x, (dict, list)):
                R.e(f"params.{name}: params nest at most one level and hold decimals")
                continue
            try:
                if x is None or isinstance(x, bool):
                    raise InvalidOperation
                Decimal(str(x))
            except InvalidOperation:
                R.e(f"params.{name}: {x!r} is not a decimal")
                continue
            if not isinstance(x, str):
                R.w(f"params.{name}: write decimals as quoted strings, e.g. \"0.50\"")
        if k not in pcs:
            R.e(f"params.{k}: no entry in param_citations (every param needs a verbatim citation)")
    for k, cs in pcs.items():
        if k not in params:
            R.w(f"param_citations.{k}: no such param")
        for i, c in enumerate(cs if isinstance(cs, list) else [cs]):
            check_citation(c, f"param_citations.{k}[{i}]", R)

    # per rule: citations, flags, windows, payout shape
    for rid, r in by_id.items():
        cits = r.get("citation") or []
        for i, c in enumerate(cits):
            check_citation(c, f"{rid}.citation[{i}]", R)
        for i, c in enumerate(r.get("conflicts") or []):
            check_citation(c, f"{rid}.conflicts[{i}]", R)
            if isinstance(c, dict) and not c.get("resolution"):
                R.w(f"{rid}.conflicts[{i}]: no resolution text")
        for i, c in enumerate(r.get("caps") or []):
            ref = c.get("citation_ref") if isinstance(c, dict) else None
            if not (isinstance(ref, int) and not isinstance(ref, bool) and 0 <= ref < len(cits)):
                R.e(f"{rid}.caps[{i}]: citation_ref {ref!r} must index this rule's citation list")
        refs = r.get("ambiguity_refs") or []
        if r.get("determinism_flag") == "HUMAN_REVIEW_REQUIRED" and not refs:
            R.e(f"{rid}: HUMAN_REVIEW_REQUIRED needs ambiguity_refs")
        for a in refs:
            if amb_ids is None:
                R.e(f"{rid}: ambiguity_refs given but out/AMBIGUITIES.md is missing")
                break
            if a not in amb_ids:
                R.e(f"{rid}: ambiguity id {a} has no '### {a}' heading in AMBIGUITIES.md")
        if not r.get("missing_input_prompt"):
            R.w(f"{rid}: no missing_input_prompt")
        kind = r.get("kind")
        if kind in ("payout", "penalty") and not r.get("payout_formula"):
            R.e(f"{rid}: a {kind} rule needs a payout_formula")
        if kind not in ("payout", "penalty") and r.get("payout_formula"):
            R.w(f"{rid}: payout_formula on a {kind} rule (rule_dsl.md §5: payout/penalty kinds only)")
        ew = r.get("effective_window")
        if isinstance(ew, dict):
            if ew.get("end") is not None:
                R.e(f"{rid}: effective_window.end must be null (rule_dsl.md §3a: deadlines are event preconditions)")
            st = ew.get("start")
            if st is not None and not isinstance(st, date):
                try:
                    date.fromisoformat(str(st))
                except ValueError:
                    R.e(f"{rid}: effective_window.start {st!r} is not an ISO date")

    # edges
    graph = {}
    for rid, r in by_id.items():
        for i, e in enumerate(r.get("chronological_prerequisites") or []):
            if not isinstance(e, dict):
                continue
            for k in ("before", "after"):
                if e.get(k) not in events:
                    R.e(f"{rid}.chronological_prerequisites[{i}]: unknown event {e.get(k)!r} (see events.yaml)")
            graph.setdefault(e.get("before"), set()).add(e.get("after"))
    seen, stack = set(), set()

    def cyc(u):
        if u in stack:
            return True
        if u in seen:
            return False
        seen.add(u)
        stack.add(u)
        if any(cyc(x) for x in graph.get(u, ())):
            return True
        stack.discard(u)
        return False

    if any(cyc(u) for u in list(graph)):
        R.e("chronological_prerequisites: the event graph has a cycle")

    # expressions
    leaves = Leaves(schema)
    rate_fields = set().union(*[set(x) for x in rates_all.values() if isinstance(x, dict)]) if rates_all else set()
    ctx = G8.Ctx(schema, rate_fields, set(), {rid: set((r.get("outputs") or {}).keys()) for rid, r in by_id.items()})
    ctx.events = set(events)
    tw = TypeWalk(leaves, mf_rates, R)
    n = 0
    for rid, r in by_id.items():
        for where, x, lets in expression_jobs(r):
            loc = f"{rid}.{where}"
            if x is None:
                R.e(f"{loc}: empty expression")
                continue
            x = str(x)
            n += 1
            if re.search(r"[=!]=\s*null\b|\bnull\s*[=!]=", x):
                R.e(f"{loc}: comparison with null is always UNKNOWN (rule_dsl.md §2); use known() or is_true()/is_false()")
            errs = []
            G8.lint_expr(x, loc, ctx, params, lets, errs)
            for m in errs:
                R.e(m)
            for lit in re.findall(r"rate\('([A-Za-z0-9_]+)'\)", x):
                if lit not in rates_all:
                    R.e(f"{loc}: unknown rate id {lit}")
            try:
                tree = D.parse(x)
            except Exception as ex:  # the engine's parser is the authority on the grammar
                R.e(f"{loc}: the engine parser rejects it: {ex}")
                continue
            tw.walk(tree, {}, loc, where.split("[")[0].split(".")[0])
    R.i(f"{len(by_id)} rules, {n} expressions, {len(params)} params")
    return by_id


# ---------------------------------------------------------------- smoke run on synthetic states

INTS = [0, 1, 2, 3, 4, 5, 6, 9, 10, 19, 20, 24, 25, 26, 40, 41, 80, 99, 100, 101, 130, 249, 250, 499, 500, 501,
        1900, 1950, 1978, 1979, 1980, 2010]
DECIMALS = ["0", "0.1", "0.2", "0.25", "0.3", "0.5", "0.85", "1", "5", "50", "80", "100", "130", "500", "1000",
            "2500", "25000", "100000"]
MONEY = ["0", "1000", "5000.50", "25000", "100000", "250000", "1000000", "3000000"]
QTY = ["0", "1", "10", "100", "1000", "10000", "100000"]
OMIT = object()


def rand_date(rng, lo=date(2025, 6, 1), days=6 * 365):
    return (lo + timedelta(days=rng.randrange(days))).isoformat()


def gen_state(schema, events, mf_ids, rng, p_null):
    defs = schema.get("$defs", {})

    def g(node, path):
        kind = node["$ref"].rsplit("/", 1)[-1] if "$ref" in node else None
        if kind == "provenance":
            return OMIT
        if kind in LEAF_KINDS:
            if rng.random() < p_null:
                return None
            return {"money": lambda: rng.choice(MONEY), "decimal": lambda: rng.choice(DECIMALS),
                    "date": lambda: rand_date(rng), "tri": lambda: rng.random() < 0.5}[kind]()
        n = defs.get(kind, node) if kind else node
        if "const" in n:
            return n["const"]
        if path == "as_of":
            return rand_date(rng, date(2025, 10, 1), 5 * 365)
        if "enum" in n:
            vals = [v for v in n["enum"] if v is not None]
            return None if (None in n["enum"] and rng.random() < p_null) else rng.choice(vals)
        t = n.get("type")
        ts = set(t if isinstance(t, list) else [t])
        if "object" in ts:
            if path == "private.events":
                return {ev: (None if rng.random() < p_null else rand_date(rng)) for ev in events}
            out = {}
            for k, sub in (n.get("properties") or {}).items():
                val = g(sub, f"{path}.{k}" if path else k)
                if val is not OMIT:
                    out[k] = val
            return out
        if "array" in ts:
            if path == "private.multifamily.measures" and mf_ids:
                if rng.random() < p_null / 2:
                    return None
                return [{"rate_id": rng.choice(mf_ids),
                         "quantity": None if rng.random() < p_null / 2 else rng.choice(QTY),
                         "cost_usd": None if rng.random() < p_null / 2 else rng.choice(MONEY)}
                        for _ in range(rng.randrange(0, 7))]
            return None if "null" in ts else OMIT
        if ts & {"integer", "number"}:
            return None if ("null" in ts and rng.random() < p_null) else rng.choice(INTS)
        if "boolean" in ts:
            return None if ("null" in ts and rng.random() < p_null) else rng.random() < 0.5
        if "string" in ts:
            if path == "public.bbl":
                return "1000010001"
            return None if "null" in ts else OMIT
        return OMIT

    return g(schema, "")


def smoke(rules_path, rates_all, mf_ids, schema, events, skel, n, seed, fail_path, R):
    from stackcheck.solve import Solver
    tmp = Path(tempfile.mkdtemp(prefix="blind_mf_lint_"))
    try:
        (tmp / "schema").mkdir()
        (tmp / "rules").mkdir()
        shutil.copy(HERE / "building_state.json", tmp / "schema" / "building_state.json")
        shutil.copy(HERE / "events.yaml", tmp / "schema" / "events.yaml")
        (tmp / "rules" / "coned_rates.yaml").write_text(
            yaml.safe_dump({"rates": rates_all}, sort_keys=False, allow_unicode=True), encoding="utf-8")
        (tmp / "rules" / "ll97_factors.yaml").write_text("periods: {}\n", encoding="utf-8")
        shutil.copy(rules_path, tmp / "rules" / "coned_mf.yaml")
        try:
            S = Solver(tmp)
        except Exception as ex:
            R.e(f"smoke: the interpreter cannot load your files: {type(ex).__name__}: {ex}")
            return
        pay = [s["rule_id"] for s in skel["rules"] if s["kind"] == "payout" and s["rule_id"] in S.rules]
        rng = random.Random(seed)
        states = [{"schema_version": "0.1", "as_of": "2026-06-01", "public": {"bbl": "1000010001"}, "private": {}},
                  gen_state(schema, events, mf_ids, rng, 0.0)]
        states += [gen_state(schema, events, mf_ids, rng, 0.25) for _ in range(n)]
        val = Draft202012Validator(schema)
        invalid = sum(1 for st in states if next(val.iter_errors(st), None) is not None)
        if invalid:
            R.w(f"smoke: {invalid} synthetic states do not validate against building_state.json (a lint defect, "
                "not yours; results still reported)")
        fails, t2, hist = {}, [], {rid: Counter() for rid in S.rules}
        for k, st in enumerate(states):
            try:
                typed = S.typed_state(st)
                res = {m: S._run(typed, m) for m in MODES}
            except Exception as ex:
                fails.setdefault(f"{type(ex).__name__}: {ex}", []).append(k)
                continue
            for rid, s in res["CONSERVATIVE"]["rules"].items():
                hist[rid][s] += 1
            tot = {m: sum((res[m]["payouts"].get(r, Decimal(0)) for r in pay), Decimal(0)) for m in MODES}
            if not tot["FLOOR"] <= tot["CONSERVATIVE"] <= tot["UPSIDE"]:
                t2.append((k, {m: str(v) for m, v in tot.items()}))
        for msg, ks in sorted(fails.items(), key=lambda kv: -len(kv[1]))[:20]:
            R.e(f"smoke: {len(ks)} of {len(states)} states raise {msg[:300]} (first: state {ks[0]})")
        if t2:
            R.w(f"smoke: floor <= planning <= upside fails on the sum of the skeleton's payout rules in {len(t2)} "
                f"states (rule_dsl.md §3a, T2); first: state {t2[0][0]} {t2[0][1]}")
        ok = len(states) - sum(len(v) for v in fails.values())
        for rid in S.order:
            h = hist[rid]
            R.i(f"smoke {rid}: TRUE {h['TRUE']}  FALSE {h['FALSE']}  PENDING {h['PENDING']}  (planning, {ok} states)")
            if ok and h["TRUE"] == 0:
                R.w(f"smoke: {rid} is never TRUE on {ok} random states; may be legitimate, worth a look at its "
                    "literals and thresholds")
        if fails or t2:
            dump = {"errors": {m: states[ks[0]] for m, ks in fails.items()},
                    "order_violations": [{"state": states[k], "totals": tt} for k, tt in t2[:5]]}
            fail_path.parent.mkdir(parents=True, exist_ok=True)
            fail_path.write_text(json.dumps(dump, indent=1, default=str), encoding="utf-8")
            R.i(f"smoke: failing states written to {fail_path}")
        elif fail_path.exists():
            fail_path.unlink()
        R.i(f"smoke: {len(states)} synthetic states x 3 modes, seed {seed}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description="form checks for the blind multifamily encoding")
    ap.add_argument("--rules", default=str(HERE / "out" / "coned_mf.yaml"))
    ap.add_argument("--rates", default=str(HERE / "out" / "coned_rates_mf.yaml"))
    ap.add_argument("--ambiguities", default=str(HERE / "out" / "AMBIGUITIES.md"))
    ap.add_argument("--states", type=int, default=300, help="random synthetic states for the smoke run")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--no-smoke", action="store_true")
    a = ap.parse_args()
    R = Report()
    schema = json.loads((HERE / "building_state.json").read_text(encoding="utf-8"))
    events = list(yaml.safe_load((HERE / "events.yaml").read_text(encoding="utf-8"))["events"])
    skel = yaml.safe_load((HERE / "rule_skeletons_mf.yaml").read_text(encoding="utf-8"))
    base = yaml.safe_load((HERE / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
    rules_path, rates_path, amb_path = Path(a.rules), Path(a.rates), Path(a.ambiguities)

    amb_ids = None
    if amb_path.exists():
        amb_ids = set(re.findall(r"^###\s+(A-[A-Za-z0-9_-]+)", amb_path.read_text(encoding="utf-8"), re.M))
        if not amb_ids:
            R.w(f"{amb_path.name}: no '### A-...' headings")
    else:
        R.w(f"{amb_path} does not exist yet")
    if not (rules_path.parent / "FILES_OPENED.md").exists():
        R.w(f"{(rules_path.parent / 'FILES_OPENED.md')} does not exist yet")

    mf_rates = check_rates(load_yaml(rates_path, R, "coned_rates_mf.yaml"), base, R)
    rates_all = {**base, **mf_rates}
    doc = load_yaml(rules_path, R, "coned_mf.yaml")
    by_id = check_rules(doc, rules_path, rates_all, mf_rates, skel, schema, events, amb_ids, R) if doc is not None else None
    if by_id is not None and not a.no_smoke:
        if R.errors:
            R.i("smoke: skipped until the static errors are fixed")
        else:
            smoke(rules_path, rates_all, sorted(mf_rates), schema, events, skel, a.states, a.seed,
                  rules_path.parent / "lint_smoke_failures.json", R)

    for m in R.info:
        print("  info   ", m)
    for m in R.warnings:
        print("  WARN   ", m)
    for m in R.errors:
        print("  ERROR  ", m)
    print(f"{len(R.errors)} errors, {len(R.warnings)} warnings")
    sys.exit(1 if R.errors else 0)


if __name__ == "__main__":
    main()
'''


if __name__ == "__main__":
    main()

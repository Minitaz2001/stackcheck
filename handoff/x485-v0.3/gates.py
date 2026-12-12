"""Human-gate automation for handoff v0.3. Run:  python gates.py   (exit 0 = all gates pass)

G1 schema      every rules/*.yaml rule validates against schema/rule.schema.json; rule_ids unique
G2 citations   every citation/param_citation/conflict: doc_id in sources.lock.json, sha256 of the raw file
               matches the lock, page exists, and the quote occurs on that page (normalized match against the
               -layout or -raw extraction)
G3 tables      every ll97_factors.yaml row and coned_rates.yaml row is found on its cited page
G4 chronology  each program's point-of-no-return is encoded as a FATAL edge; all event ids exist; DAG is acyclic
G5 ambiguity   every HUMAN_REVIEW_REQUIRED rule and every policy cites ambiguity ids that exist in ambiguity_log.md
G6 references  outputs.<rule_id>.* references point at existing rules
G7 vectors     golden_bbls.json vectors reference existing fixtures and schema-valid building states
"""
import hashlib, json, re, sys
from pathlib import Path
import yaml
from jsonschema import Draft202012Validator

H = Path(__file__).resolve().parent
LOCK = json.loads((H / "sources.lock.json").read_text(encoding="utf-8"))
DOCS = {d["doc_id"]: d for d in LOCK["documents"]}
RESULTS = {}


def norm(s):
    return re.sub(r"[^a-z0-9$%.]+", " ", s.lower().replace("’", "'")).replace(" .", " ").strip()


def page_text(doc_id, page):
    base = H / "sources" / "text" / doc_id
    out = []
    for suffix in (".txt", ".raw.txt"):
        f = base / f"p{page:04d}{suffix}"
        if f.exists():
            out.append(norm(f.read_text(encoding="utf-8")))
    return out


def check_citation(c, where, errs):
    d = DOCS.get(c.get("doc_id"))
    if not d:
        errs.append(f"{where}: doc_id {c.get('doc_id')!r} not in sources.lock.json"); return
    if not isinstance(c.get("page"), int) or c["page"] < 1 or c["page"] > max(d.get("pages") or 1, 1):
        errs.append(f"{where}: page {c.get('page')} outside 1..{d.get('pages')} for {d['doc_id']}"); return
    if not c.get("section"):
        errs.append(f"{where}: missing section")
    q = norm(c.get("quote", ""))
    if len(q) < 12:
        errs.append(f"{where}: quote too short"); return
    texts = page_text(d["doc_id"], c["page"])
    if not any(q in t for t in texts):
        errs.append(f"{where}: quote not found on {d['doc_id']} p{c['page']}: {c.get('quote')[:90]!r}")


def g0_hashes():
    errs = []
    for d in LOCK["documents"]:
        f = H / d["local_path"]
        if not f.exists():
            errs.append(f"{d['doc_id']}: raw file missing"); continue
        if hashlib.sha256(f.read_bytes()).hexdigest() != d["sha256"]:
            errs.append(f"{d['doc_id']}: sha256 mismatch vs lock")
    if LOCK.get("failures"):
        errs.append(f"lock has fetch failures: {[x['doc_id'] for x in LOCK['failures']]}")
    return errs


def load_rules():
    files = {}
    for f in sorted((H / "rules").glob("*.yaml")):
        files[f.name] = yaml.safe_load(f.read_text(encoding="utf-8"))
    return files


def g1_schema(files):
    errs, ids = [], {}
    v = Draft202012Validator(json.loads((H / "schema" / "rule.schema.json").read_text(encoding="utf-8")))
    for name, doc in files.items():
        if name in ("ll97_factors.yaml", "coned_rates.yaml", "policy.yaml"):
            continue
        for e in v.iter_errors(doc):
            errs.append(f"{name}: {'/'.join(map(str, e.path))}: {e.message[:160]}")
        for r in doc.get("rules", []):
            if r.get("rule_id") in ids:
                errs.append(f"{name}: duplicate rule_id {r['rule_id']} (also in {ids[r['rule_id']]})")
            ids[r.get("rule_id")] = name
            for i, c in enumerate(r.get("caps") or []):
                if not 0 <= c.get("citation_ref", -1) < len(r.get("citation") or []):
                    errs.append(f"{r['rule_id']}.caps[{i}]: citation_ref {c.get('citation_ref')} out of range")
    return errs, ids


def g2_citations(files):
    errs, n = [], 0
    for name, doc in files.items():
        if name == "ll97_factors.yaml":
            continue
        for k, cs in (doc.get("param_citations") or {}).items():
            for i, c in enumerate(cs if isinstance(cs, list) else [cs]):
                check_citation(c, f"{name}:params.{k}[{i}]", errs); n += 1
        for r in doc.get("rules", []):
            for i, c in enumerate(r.get("citation", [])):
                check_citation(c, f"{name}:{r['rule_id']}.citation[{i}]", errs); n += 1
            for i, c in enumerate(r.get("conflicts", []) or []):
                check_citation(c, f"{name}:{r['rule_id']}.conflicts[{i}]", errs); n += 1
            if not r.get("citation"):
                errs.append(f"{name}:{r['rule_id']}: UNCITED rule")
        for rid, rec in (doc.get("rates") or {}).items():
            check_citation(rec["citation"], f"{name}:rates.{rid}", errs); n += 1
    return errs, n


def g3_tables(files):
    errs, n = [], 0
    fac = files.get("ll97_factors.yaml") or {}
    for period, t in (fac.get("periods") or {}).items():
        for name, row in t["rows"].items():
            n += 1
            texts = page_text(fac["doc_id"], row["page"])
            # full 'name value' must appear contiguously (norm() folds line wraps into spaces)
            if not any(norm(name) + " " + norm(row["factor_tco2e_per_sf"]) in tx for tx in texts):
                errs.append(f"ll97_factors {period}/{name}: not found on p{row['page']}")
    rates = files.get("coned_rates.yaml") or {}
    for rid, rec in (rates.get("rates") or {}).items():
        n += 1
        texts = page_text(rec["citation"]["doc_id"], rec["citation"]["page"])
        if not any(norm(rec["rate_text"]) in tx for tx in texts):
            errs.append(f"coned_rates {rid}: rate_text {rec['rate_text']!r} not on cited page")
    return errs, n


REQUIRED_PNR = [  # (program, before, after, max relation) — each program's point of no return
    ("FLEXTECH", "flextech_application_complete", "flextech_study_work_start"),
    ("CONED_CI", "coned_piol_signed", "equipment_install_start"),
    ("CONED_CI", "coned_pre_inspection_complete", "equipment_install_start"),
    ("CONED_CI", "coned_ntp_issued", "equipment_install_start"),
    ("ICAP", "icap_preliminary_filed", "dob_first_permit_issued"),
    ("CONED_MF", "mf_ntp_issued", "equipment_install_start"),
]


def g4_chronology(files):
    errs = []
    events = yaml.safe_load((H / "schema" / "events.yaml").read_text(encoding="utf-8"))["events"]
    edges = []
    for name, doc in files.items():
        for r in doc.get("rules", []) or []:
            for e in r.get("chronological_prerequisites", []):
                for k in ("before", "after"):
                    if e[k] not in events:
                        errs.append(f"{r['rule_id']}: unknown event {e[k]!r}")
                edges.append((r["program"], e["before"], e["after"], e["severity"], r["rule_id"]))
    for prog, b, a in REQUIRED_PNR:
        if not any(p == prog and eb == b and ea == a and sev == "FATAL" for p, eb, ea, sev, _ in edges):
            errs.append(f"missing FATAL point-of-no-return edge for {prog}: {b} -> {a}")
    # cycle check on the union graph
    g = {}
    for _, b, a, _, _ in edges:
        g.setdefault(b, set()).add(a)
    seen, stack = set(), set()

    def dfs(u):
        if u in stack:
            return True
        if u in seen:
            return False
        seen.add(u); stack.add(u)
        if any(dfs(v) for v in g.get(u, ())):
            return True
        stack.discard(u)
        return False
    if any(dfs(u) for u in list(g)):
        errs.append("chronological graph has a cycle")
    return errs, len(edges)


def g5_ambiguity(files):
    errs = []
    log = (H / "ambiguity_log.md").read_text(encoding="utf-8") if (H / "ambiguity_log.md").exists() else ""
    ids = set(re.findall(r"^###\s+(A-[A-Z0-9-]+)", log, re.M))
    for name, doc in files.items():
        for r in doc.get("rules", []) or []:
            refs = r.get("ambiguity_refs") or []
            if r.get("determinism_flag") == "HUMAN_REVIEW_REQUIRED" and not refs:
                errs.append(f"{r['rule_id']}: HUMAN_REVIEW_REQUIRED without ambiguity_refs")
            for a in refs:
                if a not in ids:
                    errs.append(f"{r.get('rule_id')}: ambiguity id {a} not in ambiguity_log.md")
        for p in (doc.get("policies") or []) if name == "policy.yaml" else []:
            if not p.get("basis") or any(b not in ids for b in p["basis"]):
                errs.append(f"policy {p.get('policy_id')}: basis ids missing from ambiguity_log.md: {p.get('basis')}")
    return errs, len(ids)


def g6_refs(files, ids):
    errs = []
    blob = yaml.safe_dump(files)
    for ref in set(re.findall(r"outputs\.((?:LL97|FT|CE|ICAP|STK|MF|ANNY)-[A-Z0-9]+-[0-9]{3})", blob)):
        if ref not in ids:
            errs.append(f"reference to unknown rule outputs.{ref}")
    return errs


def g7_vectors():
    """vectors exist, validate, and are reproducible: public re-derived from the fixture by the reference enrichment,
    expect re-derived by the independent oracle. Any drift (fixture, enrichment, oracle or hand edit) fails."""
    errs = []
    p = H / "test_vectors" / "golden_bbls.json"
    if not p.exists():
        return ["test_vectors/golden_bbls.json missing"], 0
    vec = json.loads(p.read_text(encoding="utf-8"))
    sv = Draft202012Validator(json.loads((H / "schema" / "building_state.json").read_text(encoding="utf-8")))
    sys.path.insert(0, str(H.parents[1] / "tools"))
    import build_vectors as bv
    import derive_expected_x485 as oracle
    kinds = {}
    for v in vec["vectors"]:
        vid = v["id"]
        kinds[v["kind"]] = kinds.get(v["kind"], 0) + 1
        bs = v.get("building_state")
        if not bs or not v.get("expect"):
            errs.append(f"{vid}: missing building_state or expect")
            continue
        for e in sv.iter_errors(bs):
            errs.append(f"{vid}: building_state/{'/'.join(map(str, e.path))}: {e.message[:140]}")
        if v.get("fixture"):
            fx = H / "test_vectors" / v["fixture"]
            if not fx.exists():
                errs.append(f"{vid}: fixture {v['fixture']} missing")
            else:
                ref = bv.enrich_public(json.loads(fx.read_text(encoding="utf-8")), None, v["fixture"])
                got = dict(bs["public"]); got.pop("zones", None); ref.pop("zones", None)
                if json.dumps(ref, sort_keys=True) != json.dumps(got, sort_keys=True):
                    keys = [k for k in ref if json.dumps(ref[k], sort_keys=True) != json.dumps(got.get(k), sort_keys=True)]
                    errs.append(f"{vid}: building_state.public differs from reference enrichment of the fixture in {keys}")
        exp = oracle.jsonable(oracle.expected(bs))
        if json.dumps(exp["missing_inputs"]) != json.dumps(v["expect"].get("missing_inputs")):
            errs.append(f"{vid}: expect.missing_inputs: stored != oracle")
        for k in ("rules", "floor_rules", "outputs", "payouts", "edges", "totals"):
            a, b = exp[k], v["expect"].get(k, {})
            for key in sorted(set(a) | set(b)):
                if json.dumps(a.get(key)) != json.dumps(b.get(key)):
                    errs.append(f"{vid}: expect.{k}.{key}: stored {b.get(key)!r} != oracle {a.get(key)!r}")
    for need in ("real_public", "real_owner", "boundary", "expiry", "mf_boundary", "mf_payout", "x485_boundary"):
        if not kinds.get(need):
            errs.append(f"no vectors of kind {need}")
    return errs, len(vec["vectors"])


def main():
    files = load_rules()
    report = {}
    report["G0_lock_hashes"] = g0_hashes()
    e1, ids = g1_schema(files); report["G1_schema"] = e1
    e2, n2 = g2_citations(files); report["G2_citations"] = e2
    e3, n3 = g3_tables(files); report["G3_tables"] = e3
    e4, n4 = g4_chronology(files); report["G4_chronology"] = e4
    e5, n5 = g5_ambiguity(files); report["G5_ambiguity"] = e5
    report["G6_references"] = g6_refs(files, ids)
    from dsl_lint import g8_dsl
    e8, n8 = g8_dsl(files); report["G8_dsl"] = e8
    e7, n7 = g7_vectors(); report["G7_vectors"] = e7
    counts = {"rules": len(ids), "citations_checked": n2, "table_rows_checked": n3, "dag_edges": n4,
              "ambiguity_entries": n5, "golden_vectors": n7, "dsl_expressions": n8}
    ok = all(not v for v in report.values())
    (H / "gates_report.json").write_text(json.dumps({"pass": ok, "counts": counts, "errors": report}, indent=1), encoding="utf-8")
    for k, v in report.items():
        print(f"{'PASS' if not v else 'FAIL'}  {k}  ({len(v)} errors)")
        for x in v[:25]:
            print("      -", x)
    print("counts:", counts)
    print("ALL GATES PASS" if ok else "GATES FAILED")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()

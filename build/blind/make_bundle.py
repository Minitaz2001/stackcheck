import sys, shutil, yaml, json, re
from pathlib import Path
H = Path(sys.argv[1]); OUT = Path(sys.argv[2])
if OUT.exists(): shutil.rmtree(OUT)
(OUT/"sources").mkdir(parents=True)
for doc in ["coned_ci_manual_2026","coned_ci_factsheet_2026","coned_ci_application","coned_neighborhood_summary","coned_ee_page"]:
    src = H/"sources"/"text"/doc; dst = OUT/"sources"/doc; dst.mkdir()
    for f in sorted(src.glob("p*.raw.txt")): shutil.copy(f, dst/f.name)
dsl = (H/"schema"/"rule_dsl.md").read_text(encoding="utf-8")
# redact the one sentence that states ConEd rule structure
leak = "So CE-NWS-001's precondition and cap read CE-PAY-001's upside outcome and payout, and STK-TOT-001\nreads the upside payouts it sums."
assert leak in dsl, "leak sentence moved"
dsl = dsl.replace(leak, "[example redacted for this exercise]")
(OUT/"rule_dsl.md").write_text(dsl, encoding="utf-8")
for f in ["building_state.json","events.yaml","rule.schema.json"]: shutil.copy(H/"schema"/f, OUT/f)
shutil.copy(H/"rules"/"coned_rates.yaml", OUT/"coned_rates.yaml")
d = yaml.safe_load((H/"rules"/"coned_ci.yaml").read_text(encoding="utf-8"))
skel = []
for r in d["rules"]:
    skel.append({"rule_id": r["rule_id"], "program": r["program"], "kind": r["kind"],
                 "citation": r["citation"], "required_output_keys": list((r.get("outputs") or {}).keys())})
(OUT/"rule_skeletons.yaml").write_text(yaml.safe_dump({"rules": skel}, sort_keys=False, allow_unicode=True, width=200), encoding="utf-8")
print("ok", sum(1 for _ in OUT.rglob("*") if _.is_file()), "files")

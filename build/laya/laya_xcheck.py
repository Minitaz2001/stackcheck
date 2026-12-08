"""Blind second opinion from Laya (CPU, 0 MiB VRAM) on three hand-made stackcheck taxonomies."""
import os, json, time, pathlib, sys
os.environ["CUDA_VISIBLE_DEVICES"] = ""
import laya
Q = {
 "T5a": {"type": "choice", "instructions": "Why can this rule's outcome flip when an unknown input is filled in?", "criteria": {
    "known_gate": "it tests known(x): FALSE while x is unknown, TRUE once x is supplied",
    "proxy": "it uses coalesce(private value, public proxy): better private data replaces a public estimate",
    "warning": "it uses not is_true(...) or not is_false(...) of another rule: a warning shown while still possible",
    "deadline_default": "it uses coalesce(event date, as_of): an unreported event date defaults to today"}},
 "blind": {"type": "choice", "instructions": "Which difference in reading best explains where the two encodings first diverge?", "criteria": {
    "operational_gate": "per-measure check that replaced equipment was operational (payout rules PAYE/PAYG differ in amount)",
    "prior_incentive": "a prior-incentive exclusion (CE-EXCL-002) fires in one encoding and not the other",
    "deadline": "a timing/deadline rule (CE-TIME-001, CE-NWS-004) differs",
    "scope_share": "mixed-use scope share (CE-ELIG-002 PENDING in one, decided in the other; payout PENDING vs paid)",
    "nws": "the NWS bonus rules (CE-NWS-001/002) differ while the base payout agrees",
    "unclear": "none of these explains it"}},
 "mutation": {"type": "choice", "instructions": "Why did this mutant most likely survive?", "criteria": {
    "gap": "no test vector exercises the input combination the mutation changes",
    "upstream": "the same condition is already enforced by another rule this rule reads (outputs.X.fires)",
    "redundant": "the condition is implied by this rule's other conditions",
    "equivalent": "the mutated rule computes the same result on every input",
    "dead": "the changed parameter, window or branch is never reachable",
    "dispute": "the change only touches results already under a recorded dispute or known defect",
    "other": "an encoding quirk or something else"}},
}
COARSE = {"gap": "gap", "DAG-equivalent (unproven)": "upstream", "redundant (unproven)": "redundant",
          "equivalent (unproven)": "equivalent", "dead parameter": "dead", "shadowed by a dispute": "dispute",
          "masked by D9": "dispute", "defect (D9)": "dispute", "encoding oddity": "other", "valid_state only": "other"}
items = json.load(open("laya_items.json"))
snap = sorted(pathlib.Path(r"D:\hf_cache\hub\models--convaiinnovations--laya\snapshots").iterdir())[-1] / "typed-decisions"
A = laya.load(str(snap), device="cpu")
out = []
t0 = time.time()
try:
    for it in items:
        r = A.system_one(it["state"], {"q": Q[it["set"]]})
        a = r["answers"]["q"]
        mine = COARSE.get(it["mine"], it["mine"]) if it["set"] == "mutation" else it["mine"]
        out.append({**{k: it[k] for k in ("set", "id")}, "mine": mine, "laya": a["choice"],
                    "p": a["probabilities"][a["choice"]], "probs": a["probabilities"], "truncated": r["usage"]["truncated"]})
finally:
    del A  # CPU only; process exit releases everything
json.dump(out, open("laya_xcheck.json", "w"), indent=1)
print("items", len(out), "seconds", round(time.time() - t0, 1), "truncated", sum(o["truncated"] for o in out))

# Laya second opinion (2026-12-08)

`laya_xcheck.py` runs `laya-typed-decisions` (CPU, 0 MiB VRAM; the multiplex-reader venv has `laya` 0.5.12, the
checkpoint is at `D:\hf_cache\hub\models--convaiinnovations--laya\snapshots\*\typed-decisions`) as a blind
classifier over three hand-made taxonomies. Inputs are in `laya_items.json`, results in `laya_xcheck.json`.

| set | items | agree with mine | what the disagreements were |
|---|---|---|---|
| T5a labels | 20 | 14 | Laya was wrong on all 6, by the rule text. The labels are syntactic, now checked by `test_t5a_label_matches_rule_text` |
| mutation survivors | 78 | 16 | near-uniform (mean p 0.24 over 7 classes), 52 "upstream"; none at p ≥ 0.5. Needs vectors and the DAG, which a 600-character state cannot carry |
| blind witnesses | 12 | n/a | got the prior-incentive witnesses where CE-EXCL-002 is in the trace; defaulted to "nws" otherwise |

Verdict: not useful for these. Kept as a record and as a harness for fuzzy calls that fit in the state.

"""r9 stress vectors (build/tests/vectors_v03_r9.json, oracle-derived) hold on frozen v0.3: every undisputed vector
matches the solver on the P3 comparison, and every disputed one differs only on the keys it names."""
import json
from pathlib import Path

import pytest

from stackcheck.mutate import mismatches
from stackcheck.solve import Solver

ROOT = Path(__file__).resolve().parents[2]
VEC = json.loads((Path(__file__).with_name("vectors_v03_r9.json")).read_text(encoding="utf-8"))["vectors"]


@pytest.fixture(scope="module")
def S():
    return Solver(ROOT / "handoff" / "v0.3")


def test_suite_shape():
    assert len(VEC) >= 360 and len({v["id"] for v in VEC}) == len(VEC)
    assert all(v["kind"] == "r9_stress" for v in VEC)
    rep = [i for i, v in enumerate(VEC) if "repetition" in v["tags"]]
    assert rep == list(range(len(VEC) - len(rep), len(VEC)))  # repetition devices run last


def test_every_rate_row_has_a_quantity_vector():
    import yaml
    rates = yaml.safe_load((ROOT / "handoff" / "v0.3" / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
    used = set()
    for v in VEC:
        p = v["building_state"]["private"]
        for m in ((p.get("project") or {}).get("measures") or []) + ((p.get("multifamily") or {}).get("measures") or []):
            if m.get("quantity") is not None or rates[m["rate_id"]].get("commodity") == "mf_points":
                used.add(m["rate_id"])
    assert set(rates) <= used


@pytest.mark.parametrize("v", VEC, ids=[v["id"] for v in VEC])
def test_vector(S, v):
    got = mismatches(v, S.solve(v["building_state"]))
    want = {tuple(k) for k in v.get("dispute") or []}
    assert got == want

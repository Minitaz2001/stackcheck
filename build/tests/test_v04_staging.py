"""v0.4 staging applied to intake.py / z3enc.py (backward-compatible with v0.1-v0.3): D14 mirrored onto the
multifamily measures, and the domain tier's year_built / num_buildings facts. Spec: build/audit/V04_STAGING_SPEC.md."""
import copy
import json
from pathlib import Path

import pytest
import z3

from stackcheck import intake
from stackcheck.z3enc import Encoder

ROOT = Path(__file__).resolve().parents[2]
V03 = ROOT / "handoff" / "v0.3"
GOLD = {h: json.loads((ROOT / "handoff" / h / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
        for h in ("v0.1", "v0.2", "v0.3")}
P19 = next(v for v in GOLD["v0.3"] if v["id"] == "MF-P19")["building_state"]


def _mf(costs, tpc, ci=None):
    bs = copy.deepcopy(P19)
    bs["private"]["multifamily"]["measures"] = [{"rate_id": r, "quantity": None, "cost_usd": c} for r, c in costs]
    bs["private"]["project"]["total_project_cost_usd"] = tpc
    if ci is not None:
        bs["private"]["project"]["measures"] = ci
    return bs


def test_mf_d14_fires():
    f = intake.check(_mf([("mf_window", "300000"), ("mf_wall_cavity", "300000")], "500000"))
    assert [x["code"] for x in f] == ["MEASURE_COST_EXCEEDS_PROJECT_COST"]
    assert "private.multifamily.measures[1].cost_usd" in f[0]["paths"]


def test_mf_d14_quiet_when_costs_fit_or_unknown():
    assert intake.check(_mf([("mf_window", "200000"), ("mf_wall_cavity", "300000")], "500000")) == []
    assert intake.check(_mf([("mf_window", "900000")], None)) == []
    assert intake.check(_mf([("mf_window", None)], "1")) == []


def test_mf_d14_counts_ci_measures_too():
    ci = [{"measure_id": "a", "rate_id": "custom_gas", "quantity": "10", "cost_usd": "400000", "peak_kw_saved": None,
           "replaces": "operational"}]
    f = intake.check(_mf([("mf_window", "200000")], "500000", ci=ci))
    assert [x["code"] for x in f] == ["MEASURE_COST_EXCEEDS_PROJECT_COST"]


@pytest.mark.parametrize("h", ["v0.1", "v0.2", "v0.3"])
def test_no_golden_vector_trips_the_new_intake_check(h):
    for v in GOLD[h]:
        new = [x for x in intake.check(v["building_state"]) if "private.multifamily.measures" in " ".join(x["paths"])]
        assert not new, v["id"]


@pytest.fixture(scope="module")
def enc():
    e = Encoder(V03)
    e.model()
    return e


def _sat_with(enc, extra):
    s = z3.Solver()
    s.add(*enc.valid_state("domain"))
    s.add(*extra)
    return s.check()


def test_domain_rejects_pre_1600_year_built(enc):
    yb = enc.leaves["public.pluto.year_built"]
    assert _sat_with(enc, [yb[2], yb[1] == 1500]) == z3.unsat
    assert _sat_with(enc, [yb[2], yb[1] == 1600]) == z3.sat


def test_domain_units_imply_a_building(enc):
    ur, nb = enc.leaves["public.pluto.units_res"], enc.leaves["public.pluto.num_buildings"]
    assert _sat_with(enc, [ur[2], ur[1] == 10, nb[2], nb[1] == 0]) == z3.unsat
    assert _sat_with(enc, [ur[2], ur[1] == 0, nb[2], nb[1] == 0]) == z3.sat


def test_golden_v03_states_satisfy_the_tightened_domain_and_intake(enc):
    cs = z3.And(*enc.valid_state("domain"), enc.intake_valid())
    bad = []
    for v in GOLD["v0.3"]:
        try:
            sub = enc.concretize(v["building_state"])
        except Exception:  # noqa: BLE001  (list longer than the encoder's K: not encodable, skip)
            continue
        r = z3.simplify(z3.substitute(cs, *sub.items()))
        if not z3.is_true(r):
            bad.append(v["id"])
    assert not bad


# r9 discrepancy 4c: a multifamily filing with fewer than five dwelling units in the project
def _du(du, nb=3, program="AMEEP"):
    bs = copy.deepcopy(P19)
    bs["public"]["pluto"]["num_buildings"] = nb
    bs["private"]["multifamily"].update(dwelling_units_in_project=du, applying_program=program)
    return bs


def _codes(bs):
    return [f["code"] for f in intake.check(bs)]


@pytest.mark.parametrize("du", [0, 4])
def test_mf_under_five_units_fires_on_a_multi_building_lot(du):
    assert "MF_PROJECT_UNDER_FIVE_UNITS" in _codes(_du(du))


def test_mf_under_five_units_quiet_at_five_unknown_or_not_filing():
    assert "MF_PROJECT_UNDER_FIVE_UNITS" not in _codes(_du(5))
    assert "MF_PROJECT_UNDER_FIVE_UNITS" not in _codes(_du(None))
    bs = _du(0, program=None)
    bs["private"]["multifamily"]["measures"] = []
    assert "MF_PROJECT_UNDER_FIVE_UNITS" not in _codes(bs)


def test_mf_under_five_units_not_double_reported_with_pluto_conflict():
    bs = _du(3, nb=1)
    bs["public"]["pluto"]["units_res"] = 20
    c = _codes(bs)
    assert "UNIT_COUNT_CONFLICTS_WITH_PLUTO" in c and "MF_PROJECT_UNDER_FIVE_UNITS" not in c


def test_mf_under_five_units_trips_exactly_the_r9_unit_boundary_vectors():
    gold = [v for h in GOLD.values() for v in h]
    assert not [v["id"] for v in gold if "MF_PROJECT_UNDER_FIVE_UNITS" in _codes(v["building_state"])]
    r9 = json.loads((ROOT / "build" / "tests" / "vectors_v03_r9.json").read_text(encoding="utf-8"))["vectors"]
    hit = {v["id"] for v in r9 if "MF_PROJECT_UNDER_FIVE_UNITS" in _codes(v["building_state"])}
    assert hit == {"R9-PAYC-du0", "R9-PAYE-du0", "R9-K4-elig-units4", "R9-K4-mfeepe-du4"}

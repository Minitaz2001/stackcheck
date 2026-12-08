"""Gate D14 (2026-12-08): the intake flags measure costs above total project cost; it never changes an outcome."""
from stackcheck.intake import check


def _bs(tpc, costs):
    return {"private": {"project": {"total_project_cost_usd": tpc,
                                    "measures": [{"measure_id": f"m{i}", "cost_usd": c} for i, c in enumerate(costs)]}}}


def test_consistent_costs_pass():
    assert check(_bs("100000", ["60000", "40000"])) == []


def test_d14_witness_flagged():
    f = check(_bs("999999", ["2000000", "2000009"]))
    assert [x["code"] for x in f] == ["MEASURE_COST_EXCEEDS_PROJECT_COST"]
    assert "private.project.measures[1].cost_usd" in f[0]["paths"]


def test_unknowns_are_not_flagged():
    assert check(_bs(None, ["5"])) == [] and check(_bs("1", [None])) == []
    assert check({"private": {"project": {}}}) == []


def test_unknown_measure_cost_is_skipped_not_guessed():
    assert check(_bs("100", ["60", None, "50"]))[0]["paths"][-1] == "private.project.measures[2].cost_usd"


def test_golden_vectors_are_consistent(vectors=None):
    import json, pathlib
    doc = json.loads((pathlib.Path(__file__).resolve().parents[2] / "handoff/v0.1/test_vectors/golden_bbls.json").read_text(encoding="utf-8"))
    bad = [v["id"] for v in doc["vectors"] if check(v["building_state"])]
    assert bad == [], bad


def _ev(comp, inst):
    return {"private": {"events": {"coned_completion_submitted": comp, "equipment_install_complete": inst}}}


def test_completion_before_install_flagged():
    f = check(_ev("2026-10-01", "2026-10-20"))
    assert [x["code"] for x in f] == ["COMPLETION_BEFORE_INSTALL"]


def test_completion_on_or_after_install_or_undated_passes():
    assert check(_ev("2026-10-15", "2026-10-15")) == [] and check(_ev("2026-10-20", "2026-10-01")) == []
    assert check(_ev(None, "2026-10-20")) == [] and check(_ev("2026-10-01", None)) == []

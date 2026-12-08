"""P2 acceptance tests (research agent). READ-ONLY for the Building Agent."""
import copy
import json
from pathlib import Path

import pytest

from stackcheck.enrich import enrich, load_fixture

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
TV = HANDOFF / "test_vectors"
GOLDEN = json.loads((TV / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
WITH_FIXTURE = [v for v in GOLDEN if v.get("fixture")]


def test_fixture_vectors_present():
    assert len(WITH_FIXTURE) == 17
    assert len({v["fixture"] for v in WITH_FIXTURE}) == 12


@pytest.mark.parametrize("v", WITH_FIXTURE, ids=[v["id"] for v in WITH_FIXTURE])
def test_enrich_reproduces_golden_public(v):
    pub = v["building_state"]["public"]
    fx = load_fixture(TV / v["fixture"])
    got = enrich(fx, copy.deepcopy(pub["zones"]), v["fixture"])
    assert got == pub


def test_zones_copied_through_not_derived():
    v = WITH_FIXTURE[0]
    fx = load_fixture(TV / v["fixture"])
    z = {"mn_south_of_96th_centerline": None, "mn_south_of_59th_centerline": None,
         "icap_special_commercial_abatement_area": None, "coned_jamaica_network": True, "nys_disadvantaged_community": None}
    assert enrich(fx, z, v["fixture"])["zones"] == z


def test_enrich_does_not_mutate_fixture():
    v = WITH_FIXTURE[0]
    fx = load_fixture(TV / v["fixture"])
    before = copy.deepcopy(fx)
    enrich(fx, copy.deepcopy(v["building_state"]["public"]["zones"]), v["fixture"])
    assert fx == before


def test_no_float_in_output():
    def walk(x):
        if isinstance(x, float):
            raise AssertionError(f"float leaked: {x}")
        if isinstance(x, dict):
            for y in x.values():
                walk(y)
        if isinstance(x, list):
            for y in x:
                walk(y)
    for v in WITH_FIXTURE:
        walk(enrich(load_fixture(TV / v["fixture"]), v["building_state"]["public"]["zones"], v["fixture"]))


def _ll84_variant(rows_edit):
    v = next(x for x in WITH_FIXTURE if x["id"] == "R-1012750050")
    fx = load_fixture(TV / v["fixture"])
    rows_edit(fx["sources"]["ll84"]["rows"])
    return enrich(fx, v["building_state"]["public"]["zones"], v["fixture"])["ll84"]


def test_fuel_na_reads_zero_when_any_energy_numeric():
    # POL-LL84-FUEL: a single 'Not Available' fuel on an otherwise numeric row reads as "0"
    def edit(rows):
        for r in rows:
            r["fuel_oil_2_use_kbtu"] = "Not Available"
    assert _ll84_variant(edit)["fuel_oil_2_kbtu"] == "0"


def test_fully_na_row_is_unknown():
    def edit(rows):
        for r in rows:
            for k in ["electricity_use_grid_purchase_1", "natural_gas_use_kbtu", "fuel_oil_2_use_kbtu",
                      "fuel_oil_4_use_kbtu", "district_steam_use_kbtu"]:
                r[k] = "Not Available"
    ll = _ll84_variant(edit)
    assert all(ll[k] is None for k in ["elec_grid_kwh", "natural_gas_kbtu", "fuel_oil_2_kbtu", "fuel_oil_4_kbtu", "district_steam_kbtu"])


def test_kwh_column_not_kbtu():
    # POL-LL84-FUEL: electricity comes from electricity_use_grid_purchase_1 (kWh), never the kBtu column
    def edit(rows):
        for r in rows:
            r["electricity_use_grid_purchase_1"] = "1000"
            r["electricity_use_grid_purchase"] = "999999"
    assert _ll84_variant(edit)["elec_grid_kwh"] == "1000"

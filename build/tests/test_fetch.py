"""P6 Track B: `stackcheck fetch`, offline. Recorded GeoSearch + PLUTO + LL84 + CBL responses for 295 Madison replay
through the same code path the live call takes, and must reproduce golden vector O4's `public` block exactly."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from stackcheck import dossier as D
from stackcheck import fetch as F
from stackcheck import cli

FX = Path(__file__).parent / "fixtures" / "fetch"
HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
RAW = json.loads((FX / "295madison.fetch.json").read_text(encoding="utf-8"))
GEO = json.loads((FX / "295madison.geosearch.json").read_text(encoding="utf-8"))
_doc = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))
O4 = next(v for v in _doc["vectors"] if v["id"].startswith("O4"))["building_state"]


def replay(calls=None):
    def get(url, params):
        if calls is not None:
            calls.append((url, dict(params)))
        if url == F.GEOSEARCH:
            return GEO, F.GEOSEARCH + "?text=x"
        if url == F.PLUTO:
            return RAW["sources"]["pluto"]["rows"], RAW["sources"]["pluto"]["query"]
        if url == F.LL84:
            return RAW["sources"]["ll84"]["rows"], RAW["sources"]["ll84"]["query"]
        raise AssertionError(f"unexpected URL {url}")
    return get


def cbl(bbl):
    assert bbl == "1012750050"
    return RAW["sources"]["cbl26"]["rows"]


@pytest.fixture(scope="module")
def cat():
    return D.Catalogue(HANDOFF)


def _no_prov(x):
    if isinstance(x, dict):
        return {k: _no_prov(v) for k, v in x.items() if k != "provenance"}
    return x


def test_address_reproduces_golden_o4_public(cat):
    calls = []
    state, fx, rep = F.fetch("295 Madison Avenue, Manhattan", "2026-12-08", cat.template, cbl, get=replay(calls),
                             mn_zone="south59", jamaica=None)
    assert rep["bbl"] == "1012750050" and calls[0][0] == F.GEOSEARCH
    assert _no_prov(state["public"]) == _no_prov(O4["public"])
    assert state["public"]["pluto"]["provenance"]["fixture"] == "lot.fetch.json"
    assert fx["sources"]["geosearch"]["match"]["label"].startswith("295 MADISON")


def test_private_is_all_unknown_and_schema_valid(cat):
    state, _, _ = F.fetch("1012750050", "2026-12-08", cat.template, cbl, get=replay(), mn_zone="south59")
    assert cli.schema_errors(state, HANDOFF) == []

    def leaves(x):
        if isinstance(x, dict):
            for v in x.values():
                yield from leaves(v)
        elif isinstance(x, list):
            assert x == []
        else:
            yield x
    assert all(v is None for v in leaves(state["private"]))
    assert state["as_of"] == "2026-12-08"


def test_bbl_input_skips_geosearch(cat):
    calls = []
    F.fetch("1-01275-0050", "2026-12-08", cat.template, cbl, get=replay(calls))
    assert all(u != F.GEOSEARCH for u, _ in calls)


def test_enrich_is_reproducible_from_the_recorded_file(cat):
    from stackcheck.enrich import enrich
    state, fx, _ = F.fetch("1012750050", "2026-12-08", cat.template, cbl, get=replay(), mn_zone="south59")
    assert enrich(json.loads(json.dumps(fx)), state["public"]["zones"], "lot.fetch.json") == state["public"]


@pytest.mark.parametrize("text,bbl", [("1012750050", "1012750050"), ("1-01275-0050", "1012750050"),
                                      ("1/1275/50", "1012750050"), ("10017", None), ("295 Madison Ave", None),
                                      ("6012750050", None)])
def test_parse_bbl(text, bbl):
    assert F.parse_bbl(text) == bbl


def test_zones_follow_pol_zones():
    z = F.zones_for("MN")
    assert z["mn_south_of_59th_centerline"] is None and z["coned_jamaica_network"] is False
    assert F.zones_for("MN", mn_zone="59to96")["mn_south_of_96th_centerline"] is True
    assert F.zones_for("MN", mn_zone="59to96")["mn_south_of_59th_centerline"] is False
    bk = F.zones_for("BK")
    assert bk["mn_south_of_96th_centerline"] is False and bk["coned_jamaica_network"] is False
    assert bk["nys_disadvantaged_community"] is None and bk["icap_special_commercial_abatement_area"] is None
    assert F.zones_for("QN")["coned_jamaica_network"] is None
    assert F.zones_for("QN", jamaica="yes")["coned_jamaica_network"] is True
    with pytest.raises(F.FetchError):
        F.zones_for("BK", mn_zone="south59")
    with pytest.raises(F.FetchError):
        F.zones_for("MN", jamaica="yes")


def test_unknown_zones_are_warned_not_guessed(cat):
    _, _, rep = F.fetch("1012750050", "2026-12-08", cat.template, cbl, get=replay())
    assert any("mn_south_of_59th_centerline" in w for w in rep["warnings"])


def test_geosearch_miss_is_an_error(cat):
    def get(url, params):
        return {"features": []}, url
    with pytest.raises(F.FetchError, match="found nothing"):
        F.fetch("nowhere at all", "2026-12-08", cat.template, cbl, get=get)


def test_pluto_version_drift_warns(cat):
    rows = [dict(RAW["sources"]["pluto"]["rows"][0], version="27v1")]

    def get(url, params):
        return (rows, url) if url == F.PLUTO else replay()(url, params)
    _, _, rep = F.fetch("1012750050", "2026-12-08", cat.template, cbl, get=get)
    assert any("27v1" in w for w in rep["warnings"])

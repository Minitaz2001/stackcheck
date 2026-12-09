"""geo.py: offline Manhattan centerline zones and NYS DAC lookups (needs build/audit/ameepe/raw from ameepe_fetch.py)."""
from pathlib import Path

import pytest

RAW = Path(__file__).resolve().parents[1] / "audit" / "ameepe" / "raw"
pytestmark = pytest.mark.skipif(not (RAW / "centerline_59_96.geojson").exists(), reason="run build/audit/ameepe_fetch.py")


@pytest.fixture(scope="module")
def G():
    from stackcheck.geo import Geo
    return Geo(RAW)


@pytest.mark.parametrize("lon,lat,s96,s59", [
    (-74.016, 40.712, True, True),     # Battery Park City
    (-73.981, 40.760, True, True),     # 50th St & 6th Ave
    (-73.978, 40.784, True, False),    # UWS 80th St
    (-73.951, 40.783, True, False),    # 92nd St & Lexington
    (-73.947, 40.789, False, False),   # East Harlem 100th St
    (-73.945, 40.808, False, False),   # 125th St
])
def test_manhattan_zones(G, lon, lat, s96, s59):
    z = G.mn_zones(lon, lat)
    assert (z["south_of_96th"], z["south_of_59th"]) == (s96, s59)


def test_block_arithmetic(G):
    """92nd & Lex is 4 blocks (~320 m) below the 96th line; 50th & 6th is 9 blocks (~720 m) below 59th."""
    assert 250 < G.mn_zones(-73.951, 40.783)["margin_m"] < 360
    assert 650 < G.mn_zones(-73.981, 40.760)["margin_m"] < 820


def test_off_main_island_is_unknown(G):
    assert G.mn_zones(-73.950, 40.762) == {"south_of_96th": None, "south_of_59th": None, "margin_m": None}  # Roosevelt Is


def test_outside_manhattan_false_by_definition(G):
    assert G.mn_zones(-73.95, 40.68)["south_of_59th"] is False  # Brooklyn


def test_dac(G):
    assert G.dac(-73.945, 40.808)["dac"] is True    # Central Harlem
    assert G.dac(-74.016, 40.712)["dac"] is False   # Battery Park City
    assert G.dac(-73.5, 41.5)["dac"] is None        # outside NYC tracts

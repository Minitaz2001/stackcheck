"""geo.NWS: ConEd NWS network polygons, pinned by sha256 (staged for v0.4 A6 and the bqdm/newtown zone leaves)."""
import pytest

from stackcheck import geo

pytestmark = pytest.mark.skipif(not geo.NWS_CACHE.exists(), reason="build/audit/cache/coned_nws_networks.geojson missing")


@pytest.fixture(scope="module")
def N():
    return geo.NWS()


def test_pinned(N):
    assert len(N.geoms) == 12 and {p["NETWORK"] for p in N.props} >= {"Jamaica", "Crown Heights", "Maspeth", "Ridgewood"}


def test_each_polygon_resolves_to_its_own_project(N):
    """A representative point of every polygon resolves to that polygon's project (no overlaps among the 12)."""
    for g, p in zip(N.geoms, N.props):
        q = g.representative_point()
        z = N.zones(q.x, q.y)
        assert z["network"] == p["NETWORK"] and z["project"] == p["Project_Name"]


@pytest.mark.parametrize("lon,lat,key", [
    (-73.8070, 40.7020, "jamaica"),    # Jamaica Center (Jamaica Av / Sutphin Blvd)
    (-73.9442, 40.6694, "bqdm"),       # Crown Heights (Eastern Pkwy / Kingston Av)
    (-73.9126, 40.7233, "newtown"),    # Maspeth
])
def test_known_points(N, lon, lat, key):
    z = N.zones(lon, lat)
    assert z[key] is True and sum(bool(z[k]) for k in ("jamaica", "bqdm", "newtown")) == 1


def test_outside_is_false_in_coned_unknown_otherwise(N):
    z = N.zones(-73.9855, 40.7580)  # Times Square: no NWS network
    assert z["jamaica"] is False and z["network"] is None
    assert N.zones(-73.9855, 40.7580, in_coned=None)["jamaica"] is None


def test_hash_mismatch_refuses(tmp_path):
    p = tmp_path / "x.geojson"
    p.write_bytes(geo.NWS_CACHE.read_bytes() + b" ")
    with pytest.raises(ValueError):
        geo.NWS(p)

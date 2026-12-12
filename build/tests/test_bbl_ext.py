"""Track 2.4 joins: CATS fuel classes, BBL keys, DOB anon ids. Pure functions; no network, no raw data."""
import sys
from pathlib import Path

AUDIT = Path(__file__).resolve().parents[1] / "audit"
sys.path.insert(0, str(AUDIT))

import cats_join as cj  # noqa: E402
import dob_prefile as dp  # noqa: E402


def test_norm_bbl():
    assert cj.norm_bbl("BROOKLYN", "123", "45") == "3001230045"
    assert cj.norm_bbl("2", "00012", "0001") == "2000120001"
    assert cj.norm_bbl("QN", "0", "1") is None
    assert cj.bbl10("1000010001.0") == "1000010001"
    assert cj.bbl10("6000010001") is None


def test_cats_classes():
    assert cj.cats_record_class({"primaryfuel": "NO2FUEL", "secondaryfuel": "NATURALGAS"}) == "dual"
    assert cj.cats_record_class({"primaryfuel": "NO4FUEL"}) == "oil_only"
    assert cj.cats_record_class({"primaryfuel": "NATURAL GAS"}) == "gas_only"
    rows = [{"borough": "BX", "block": "1", "lot": "1", "primaryfuel": "NO2FUEL", "status": "Active", "expirationdate": "2027-01-01"},
            {"borough": "BX", "block": "1", "lot": "1", "primaryfuel": "NATURALGAS", "status": "Cancelled"}]
    assert cj.cats_by_bbl(rows, "2026-12-09")["2000010001"]["class"] == "oil"   # the cancelled gas boiler is not current


def test_fuel_reading_dual_is_not_oil():
    assert cj.fuel_reading({"cats": "dual", "ll84": {"oil_heat_central": True, "tier": "oil_only"}}) == "dual"
    assert cj.fuel_reading({"cats": None, "ll84": cj.ll84_fuel(950, 50, 0, 0)}) == "oil"
    assert cj.fuel_reading({"cats": None, "ll84": None}) == "unknown"


def test_dob_pre_permit_and_anon():
    assert dp.pre_permit({"filing_status": "Approved", "first_permit_date": None})
    assert not dp.pre_permit({"filing_status": "Permit Entire", "first_permit_date": "2026-03-01"})
    assert not dp.pre_permit({"filing_status": "Filing Withdrawn"})
    a, b = dp.anon("salt", "1000010001"), dp.anon("salt2", "1000010001")
    assert a != b and a.startswith("D") and "1000010001" not in a


def test_committed_dob_csv_has_no_bbl():
    p = AUDIT / "dob" / "dob_prefile_top100.csv"
    if not p.exists():
        return
    head = p.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert not {"bbl", "bin", "block", "lot", "address", "owner"} & set(head)

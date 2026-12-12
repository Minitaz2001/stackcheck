"""tools/xlsx_lint.py re-finds the Part B defects it is structurally able to see (B1, B2, B3, B5, B7), plus B11, and
stays silent on the two clean v27 tools (DCV, elevator). Runs on the committed decompiler JSON."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import xlsx_lint as X  # noqa: E402

PAIRS = None


def run(stem):
    import json
    global PAIRS
    if PAIRS is None:
        p = json.loads((X.TOOLS / "pairs.json").read_text(encoding="utf-8"))["pairs"]
        PAIRS = {Path(x["v27"]).stem: Path(x["v26"]).stem for x in p}
    try:
        return X.lint(stem, PAIRS.get(stem))
    except FileNotFoundError:
        pytest.skip("decompiled JSON not present")


def hits(res, check, sheet_cell_prefix):
    return [x for x in res if x["check"].startswith(check) and
            (x["cell"].startswith(sheet_cell_prefix) or x.get("last", "").startswith(sheet_cell_prefix))]


def test_b1_chiller_backtick():
    assert hits(run("chiller-calculator-v27"), "L2", "Chiller_Inputs!C48")


def test_b2_b7_ref_errors():
    r = run("electric-measure-tool-v27")
    assert hits(r, "L1", "EC Motors - HVAC Blower Fan!AA")
    assert hits(r, "L1", "Evaporator Fan Control!Y")


def test_b3_booster_date_equality_and_expired_window():
    r = run("domestic-water-booster-pump-calculator-v27")
    assert {x["check"][:2] for x in r} >= {"L3", "L4"}


def test_b11_display_case_row_cap():
    r = run("display-case-refrigeration-components-tool-v-27")
    
    assert any(x["check"].startswith("L8") and x["cell"] == "Refrigeration Components!F8" and "415" in x["detail"] for x in r)


@pytest.mark.parametrize("stem", ["dcv-calculator-v-27", "elevator-drive-system-upgrade-v27"])
def test_clean_tools_stay_clean(stem):
    assert run(stem) == []

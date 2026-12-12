"""ConEd calculator tooling: decompiler/evaluator, v27 claims, Excel-vs-v0.3 findings (Track 1, 2026-12-10)."""
import datetime
import os
import sys
import warnings

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = os.path.join(ROOT, "tools")
FILES = os.path.join(ROOT, "build", "audit", "coned_tools", "files")
sys.path.insert(0, TOOLS)
warnings.filterwarnings("ignore")

pytestmark = pytest.mark.skipif(not os.path.isdir(FILES), reason="ConEd calculators not fetched")


@pytest.fixture(scope="module")
def X():
    import xlsx_formula
    return xlsx_formula


def _ser(d):
    return (d - datetime.date(1899, 12, 30)).days


def test_bas_v26_has_no_absolute_cap(X):
    import z3
    b = X.load_book(os.path.join(FILES, "prescriptive-bas-calculator.xlsx"))
    S = "'2026 Incentive Calc'!"
    kwh, cost = z3.Reals("kwh cost")
    e = X.translate(b, S + "D39", {S + "D16": kwh, S + "D17": z3.RealVal(0), S + "D35": cost,
                                   S + "C21": z3.StringVal("Commercial & Industrial"), S + "D21": z3.StringVal("Gas")})
    s = z3.Solver()
    s.add(e > 1_000_000, cost <= 20_000_000, kwh <= 20_000_000)
    assert s.check() == z3.sat  # the calculator can show > $1M: manual p8 caps at $1M
    assert X.evaluate(b, S + "D39", {S + "D16": 5714292, S + "D17": 0, S + "D35": 2000002,
                                     S + "C21": "Commercial & Industrial", S + "D21": "Gas"}) == 1000001


def test_booster_v27_exact_date_bug(X):
    b = X.load_book(os.path.join(FILES, "domestic-water-booster-pump-calculator-v27.xlsx"))
    T = "'Booster Pump Tool'!"
    got = {d: X.evaluate(b, T + "M9", {T + "C7": _ser(d)}) for d in
           (datetime.date(2027, 1, 1), datetime.date(2027, 1, 2), datetime.date(2027, 6, 1))}
    assert [float(v) for v in got.values()] == [0.45, 0.35, 0.35]


def test_chiller_v27_total_is_a_backtick():
    import openpyxl
    wb = openpyxl.load_workbook(os.path.join(FILES, "chiller-calculator-v27.xlsx"))
    assert wb["Chiller_Inputs"]["C48"].value == "`"


def test_all_v27_claims_verify():
    import subprocess
    r = subprocess.run([sys.executable, "-I", os.path.join(TOOLS, "xlsx_verify_claims.py")], capture_output=True, text=True, timeout=600)
    assert r.returncode == 0, r.stdout[-2000:]
    assert "137/137 verified" in r.stdout

"""tools/py2027_drop_diff.py: the quote locator recovers the v0.3 pins, reads a changed value, never guesses on an
ambiguous quote, and the scratch handoff renders DRAFT-stamped samples without touching handoff/."""
import hashlib
import re
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import py2027_drop_diff as P  # noqa: E402


@pytest.fixture(scope="module")
def pinned():
    L = P.lock()
    return {n: P.norm(P.pdf_text(P.V03 / L[pin]["local_path"])) for n, (pin, _) in P.DOCS.items()}


def test_calibration_recovers_every_locatable_row(pinned):
    rows = P.rate_rows(pinned, pinned)
    assert not [r["rate_id"] for r in rows if r["status"] == "CHANGED"]
    dollar = [r for r in rows if r["status"] != "POINTS_ROW"]
    ok = [r for r in dollar if r["status"] == "UNCHANGED"]
    assert len(ok) >= len(dollar) - 1, [r["rate_id"] for r in dollar if r["status"] != "UNCHANGED"]


def _swap(text, old, new):
    assert text.count(old) >= 1
    return text.replace(old, new, 1)


def test_changed_value_is_read_and_compared_to_preview(pinned):
    t = dict(pinned)
    t["ci_factsheet"] = _swap(t["ci_factsheet"], "building automation system electric $0.35 / kwh",
                              "building automation system electric $0.45 / kwh")
    t["ci_factsheet"] = _swap(t["ci_factsheet"], "prescriptive $0.19 / kwh custom $0.35 / kwh",
                              "prescriptive $0.19 / kwh custom $0.40 / kwh")
    by = {r["rate_id"]: r for r in P.rate_rows(t, pinned)}
    assert by["bas_electric"]["status"] == "CHANGED" and by["bas_electric"]["found"] == ["0.45"]
    assert by["bas_electric"]["vs_preview"] == "matches preview"
    assert by["vfd_custom"]["found"] == ["0.40"] and by["vfd_prescriptive"]["status"] == "UNCHANGED"
    assert by["bas_gas"]["status"] == "UNCHANGED"


def test_two_column_mf_row_and_na_column(pinned):
    t = dict(pinned)
    q = "furnace replacement n/a $4 per therm"
    assert q in t["mf_factsheet"]
    t["mf_factsheet"] = t["mf_factsheet"].replace(q, "furnace replacement $2 per therm $5 per therm")
    r = {x["rate_id"]: x for x in P.rate_rows(t, pinned)}["mf_furnace"]
    assert r["status"] == "CHANGED" and r["found"] == ["2", "5"]


def test_ambiguous_quote_is_not_guessed(pinned):
    r = {x["rate_id"]: x for x in P.rate_rows(pinned, pinned)}["mf_secondary_oil_wx"]
    assert r["status"] == "NOT_LOCATED"


def test_missing_label_reports_not_located(pinned):
    t = dict(pinned)
    t["ci_factsheet"] = t["ci_factsheet"].replace("air compressor", "compressed air system")
    r = {x["rate_id"]: x for x in P.rate_rows(t, pinned)}["air_compressor"]
    assert r["status"] == "NOT_LOCATED"


def test_manual_diff_cap_and_tokens():
    old = "Total incentives are capped at $1,000,000 for all projects, per account per year. Building Automation System Electric $0.35 / kWh, due December 15, 2026."
    new = "Total incentives are capped at $2,500,000 for all projects, per project. Building Automation System Electric $0.45 / kWh, due January 1, 2027."
    d = P.manual_diff(old, new)
    assert d["cap_old"] == [("1000000", "account per year")] and d["cap_new"] == [("2500000", "project")]
    assert d["dates_added"] == ["January 1, 2027"] and d["dates_removed"] == ["December 15, 2026"]
    assert d["tokens_changed"] and d["tokens_changed"][0]["new"].startswith("$0.45")


def _tree_hash(p: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            h.update(str(f.relative_to(p)).encode()); h.update(f.read_bytes())
    return h.hexdigest()


def test_scratch_handoff_renders_draft_and_leaves_handoff_alone(tmp_path):
    before = _tree_hash(P.V03)
    rows = [{"rate_id": "bas_electric", "doc": "ci_factsheet", "status": "CHANGED", "found": ["0.45"], "unit": "kwh"}]
    h = P.scratch_handoff(rows, Decimal("2500000"), tmp_path / "h")
    import yaml
    assert yaml.safe_load((h / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]["bas_electric"]["usd_per_unit"] == "0.45"
    assert yaml.safe_load((h / "rules" / "coned_ci.yaml").read_text(encoding="utf-8"))["params"]["cap_per_account_year_usd"] == "2500000"
    out = tmp_path / "out"
    done = P.render(h, "test label", out)
    assert len(done) == 3
    for v in ("O3", "O4", "MF-P14"):
        assert "**DRAFT — test label**" in (out / f"{v}.md").read_text(encoding="utf-8")
    assert _tree_hash(P.V03) == before


def test_bug_checks_on_12_10_copies():
    import json
    man = json.loads((P.TOOLS / "MANIFEST.json").read_text(encoding="utf-8"))
    files = {e["filename"]: ROOT / e["local_path"] for e in man["files"] if e.get("kind") == "workbook"}
    res = {b["bug"]: b["status"] for b in P.bug_checks(files)}
    assert res == {k: "STILL_PRESENT" for k in ("B1", "B2", "B3", "B4", "B5", "B6", "B7", "B11", "B12", "B13",
                                                "B14", "B15a", "B15b")}
    tiers = {b["bug"]: b["tier"] for b in P.bug_checks(files)}
    assert {k for k, v in tiers.items() if v == "inactive"} == {"B2", "B4", "B7", "B12", "B13"}


def test_cap_sentence_found_in_pinned_manual():
    t = P.pdf_text(P.V03 / "sources" / "raw" / "coned_ci_manual_2026.pdf")
    assert P.manual_diff(t, t)["cap_old"] == [("1000000", "account per year")]

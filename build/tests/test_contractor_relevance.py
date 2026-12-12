"""Contractor sheet copy review (2026-12-10): asks, conditions, checklist steps and traps stay inside the programs on
the building; same-day ICAP filing reads as done (statute 'on or before' governs), a real early FlexTech start still warns; no internal tokens; no glued footnotes."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from stackcheck import dossier as D
from stackcheck.solve import Solver

ROOT = Path(__file__).resolve().parents[2]
V03 = ROOT / "handoff" / "v0.3"
GOLDEN = json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
EX = {v: json.loads((ROOT / "build" / "examples" / f"{v}.json").read_text(encoding="utf-8")) for v in ("O3", "O4", "MF-P14")}


@pytest.fixture(scope="module")
def solver():
    return Solver(V03)


@pytest.fixture(scope="module")
def cat():
    return D.Catalogue(V03)


def sheet(state, solver, cat):
    a = D.analyse(state, solver, cat)
    return a, {s["h"]: s for s in D.contractor_sections(a, cat.describe)}


def rows(sec, col):
    return [r[col] for r in (sec or {}).get("table", {}).get("rows", [])]


def test_multifamily_sheet_has_no_ci_bleed(solver, cat):
    a, S = sheet(EX["MF-P14"], solver, cat)
    assert D.active_programs(a) == {"MF"}
    asks = " ".join(rows(S.get("What we need from you"), 1))
    assert "CE-" not in asks and "FT-" not in asks and "ICAP-" not in asks
    conds = " ".join(S["Conditions on these numbers"]["p"])
    assert "Small and Medium Business" not in conds and "ConEd bills" not in conds and "FlexTech" not in conds
    steps = rows(S["Do-Not-Forfeit Sequence Checklist"], 4)
    assert steps and all(r.startswith("MF-") for r in steps)
    assert all(t.startswith("MF-") for t in rows(S["Traps on this building"], 1))


@pytest.mark.parametrize("v", ["O3", "O4"])
def test_commercial_sheets_ask_nothing_multifamily(solver, cat, v):
    a, S = sheet(EX[v], solver, cat)
    assert "MF" not in D.active_programs(a) and "ICAP" in D.active_programs(a)
    asks = S["What we need from you"]["table"]["rows"]
    assert not any("MF-" in r[1] or "multifamily" in r[0].lower() or "prescriptive or custom" in r[0] for r in asks)
    assert any("ICAP-SEQ-001" in r for r in rows(S["Do-Not-Forfeit Sequence Checklist"], 4))


def test_same_day_icap_is_done_on_contractor_sheet(solver, cat):
    a, S = sheet(EX["O3"], solver, cat)
    ck = S["Do-Not-Forfeit Sequence Checklist"]["table"]["rows"]
    permit = next(r for r in ck if r[1].strip("*") == "First DOB permit issued")
    assert permit[3] == "planned 2026-04-01"
    note = S["What a wrong order costs"]["p"][0]
    assert "DOF's page" not in note
    # the FlexTech study really started 10 days before its PO: that one still warns
    ft = next(r for r in ck if r[1].strip("*") == "FlexTech study work starts")
    assert ft[3].startswith("planned 2026-03-10, owner's risk †")
    # the audit view keeps the secondary-source edge
    assert any(e["rule"] == "ICAP-SEQ-001" and e["relation"] == "<" and e["status"] == "VIOLATED" for e in a["edges"])
    assert any(s["violated"] == "RISK" and s["event"] == "dob_first_permit_issued" for s in D.checklist(a))


def test_copy_fixes(solver, cat):
    for v, st in EX.items():
        _, S = sheet(st, solver, cat)
        md = D.to_markdown(list(S.values()))
        assert "$0 locked" not in md and "stackcheck explain" not in md
        assert not re.search(r"\((?:A-[A-Z0-9-]+|D\d+)\)", md), v
        assert not re.search(r"\$\d{1,3}(?:,\d{3})+\d", md), v  # no footnote digits glued to a dollar figure
    # the FlexTech cap quote carries glued footnote markers in the pinned PDF text; the fallback citation strips them
    assert D.defoot("up to $500,00010 or up to 20% Annual Energy Expenditure7, whichever is less") ==         "up to $500,000 or up to 20% Annual Energy Expenditure, whichever is less"


def test_filter_never_drops_a_paying_program(solver, cat):
    """Over every golden vector: a program with Expected or Upside dollars keeps its asks and checklist steps."""
    for v in GOLDEN:
        a = D.analyse(v["building_state"], solver, cat)
        act = D.active_programs(a)
        for l in a["lines"]:
            if any(l["status"][m] == "TRUE" and l["usd"][m] > 0 for m in ("planning", "upside")):
                assert D.program(l["rule"]) in act, (v["id"], l["rule"])
        S = {s["h"]: s for s in D.contractor_sections(a, cat.describe)}
        kept = rows(S.get("What we need from you"), 2)  # missing is sorted by dollars, so paying asks lead
        paying = [D.money(e["usd"]) for e in a["missing"] if e["usd"] > 0]
        assert kept[:len(paying)] == paying[:len(kept)], v["id"]


def test_mf_sheet_incentive_and_source_tables_carry_only_mf(solver, cat):
    _, S = sheet(EX["MF-P14"], solver, cat)
    inc = " ".join(r[0] for r in S["Incentives"]["table"]["rows"])
    src = " ".join(r[0] for r in S["Sources"]["table"]["rows"])
    for rid in ("CE-PAY-001", "CE-NWS-001", "FT-PAY-001"):
        assert rid not in inc and rid not in src
    assert "MF-PAYP-001" in inc and "STK-TOT-001" in inc

"""P5.5 on v0.3: the contractor bid sheet and the audit dossier over all 230 v0.3 vectors (multifamily dollars,
MF-TRAP-001 forfeited dollars, the multifamily NTP in the sequence, plain-English multifamily prompts)."""
from __future__ import annotations

import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from stackcheck import dossier as D
from stackcheck.solve import Solver

V03 = Path(__file__).resolve().parents[2] / "handoff" / "v0.3"
GOLDEN = json.loads((V03 / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))["vectors"]
BY = {v["id"]: v for v in GOLDEN}
RID = re.compile(r"(?<![A-Z0-9-])(?:CE|FT|ICAP|LL97|STK|MF)-[A-Z]+-\d{3}(?![0-9])")
DOTTED = re.compile(r"(?:private|public)\.[a-z_]+\.[a-z_\[\]0-9.]+")
EXEMPT_ROWS = ("Gross project cost",)
AUDIT_SKIP = ("stackcheck dossier", "intake: fix before relying on any number", "before you rely on this",
              "what to find out next")


@pytest.fixture(scope="module")
def solver():
    return Solver(V03)


@pytest.fixture(scope="module")
def cat():
    return D.Catalogue(V03)


@pytest.fixture(scope="module")
def analyses(solver, cat):
    return {v["id"]: D.analyse(v["building_state"], solver, cat) for v in GOLDEN}


def test_230(analyses):
    assert len(analyses) == 230


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_t4_contractor(analyses, cat, solver, vid):
    """HANDOFF T4, contractor surface: every table row names a rule_id with at least one citation."""
    for s in D.contractor_sections(analyses[vid], cat.describe):
        for row in (s.get("table") or {}).get("rows", []):
            text = " ".join(map(str, row))
            if text.startswith(EXEMPT_ROWS):
                continue
            ids = RID.findall(text)
            assert ids, (vid, s["h"], row)
            for rid in ids:
                assert solver.rules[rid].get("citation"), (vid, rid)


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_t4_audit(analyses, solver, vid):
    """HANDOFF T4, audit dossier: every verdict row names a cited rule_id."""
    for s in D.sections(analyses[vid]):
        if s["h"] in AUDIT_SKIP:
            continue
        for row in (s.get("table") or {}).get("rows", []):
            if s["h"] == "the stack" and str(row[0]).startswith("**"):
                continue
            ids = RID.findall(" ".join(map(str, row)))
            assert ids, (vid, s["h"], row)
            for rid in ids:
                assert solver.rules[rid].get("citation"), (vid, rid)


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_contractor_total_is_the_engines(analyses, cat, vid):
    a = analyses[vid]
    inc = next(s for s in D.contractor_sections(a, cat.describe) if s["h"] == "Incentives")
    assert inc["table"]["rows"][-1][1:] == [f"**{D.money(a['totals'][m])}**" for m, _ in D.MODES]
    # the shown lines add up to the total in every mode (hidden multifamily lines are FALSE everywhere: $0)
    for m, _ in D.MODES:
        assert sum((l["usd"][m] for l in a["lines"]), Decimal(0)) == a["totals"][m], (vid, m)


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_contractor_no_dotted_paths(analyses, cat, vid):
    for s in D.contractor_sections(analyses[vid], cat.describe):
        if s["h"] in ("What we need from you", "Do-Not-Forfeit Sequence Checklist", "Conditions on these numbers"):
            blob = " ".join(" ".join(map(str, r)) for r in (s.get("table") or {}).get("rows", [])) + " ".join(s.get("p", []))
            assert not DOTTED.search(blob), (vid, s["h"], DOTTED.search(blob).group())


def _md(analyses, cat, vid):
    return D.to_markdown(D.contractor_sections(analyses[vid], cat.describe))


def test_trap_forfeit_on_the_sheet(analyses, cat):
    md = _md(analyses, cat, "MF-P14")
    assert "Modeled difference of $6,000" in md and "$34,000 under AMEEP vs $28,000 under MFEEP (MF-TRAP-001)" in md


def test_no_forfeit_line_when_filed_right(analyses, cat):
    assert "Modeled difference of $" not in _md(analyses, cat, "MF-P15")  # same scope filed under AMEEP


def test_mf_line_and_net_cost(analyses, cat):
    md = _md(analyses, cat, "MF-P01")
    assert "ConEd AMEEP-E electrification (MF-PAYE-001) | $576,000 | $576,000 | $576,000" in md
    assert "Net owner cost range (CE-PAY-001 + CE-NWS-001 + MF-PAYE-001)" in md  # only the lines this building can use
    assert "$324,000" in md  # 900,000 - 576,000


def test_inapplicable_mf_lines_hidden(analyses, cat):
    md = _md(analyses, cat, "MF-P01")
    assert "MF-PAYC-001)" not in md.split("## Incentives")[1].split("##")[0]


def test_open_edge_pre_start_callout_names_multifamily_ntp(analyses, cat):
    md = _md(analyses, cat, "MF-P11")
    assert "the floor is $0 until the install start is dated" in md and "$576,000" in md


def test_multifamily_ntp_in_checklist(analyses, cat):
    md = _md(analyses, cat, "MF-P01")
    assert "ConEd multifamily Notice to Proceed" in md


def test_plain_prompts_for_multifamily_asks(analyses, cat):
    """every multifamily ask gets a hand-written label (never a dotted path), at any depth of the list"""
    from stackcheck import labels as L
    a = analyses["MF-P26"]
    mf = [e["path"] for e in a["missing"] if e["path"].startswith(("private.multifamily.", "private.events.mf_"))]
    assert mf
    for p in mf:
        assert p in L.FIELDS or p.startswith(("private.events.", "private.multifamily.measures[")), p
        assert not DOTTED.search(L.label(p)), p
    md = D.to_markdown(D.contractor_sections(a, cat.describe, top=60))
    assert "Efficiency job type: prescriptive or custom?" in md


def test_late_completion_advice(analyses, cat):
    assert "2026-10-30 multifamily deadline" in _md(analyses, cat, "MF-P18")

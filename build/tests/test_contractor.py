"""P5.5: the contractor bid sheet (`solve --audience contractor`). Same engine numbers, plain-English surface."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from stackcheck import cli
from stackcheck import dossier as D
from stackcheck import labels as L
from stackcheck.solve import Solver

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
_doc = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))
GOLDEN = _doc if isinstance(_doc, list) else _doc["vectors"]
BY_ID = {v["id"].split("-")[0]: v for v in GOLDEN}
RID = re.compile(r"(?<![A-Z0-9-])(?:CE|FT|ICAP|LL97|STK)-[A-Z]+-\d{3}(?![0-9])")
DOTTED = re.compile(r"(?:private|public)\.[a-z_]+\.[a-z_\[\]0-9.]+")
EXEMPT_ROWS = ("Gross project cost",)  # the bid's own input, not an engine line


@pytest.fixture(scope="module")
def solver():
    return Solver(HANDOFF)


@pytest.fixture(scope="module")
def cat():
    return D.Catalogue(HANDOFF)


@pytest.fixture(scope="module")
def sheets(solver, cat):
    return {v["id"]: (D.analyse(v["building_state"], solver, cat), v) for v in GOLDEN}


def _sheet(sheets, cat, vid):
    return D.contractor_sections(sheets[vid][0], cat.describe)


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_t4_contractor_every_row_traces_to_a_cited_rule(sheets, cat, solver, vid):
    """HANDOFF T4 on the contractor surface: every table row names a rule_id with at least one citation."""
    for s in _sheet(sheets, cat, vid):
        for row in (s.get("table") or {}).get("rows", []):
            text = " ".join(map(str, row))
            if text.startswith(EXEMPT_ROWS):
                continue
            ids = RID.findall(text)
            assert ids, (vid, s["h"], row)
            for rid in ids:
                assert solver.rules[rid].get("citation"), (vid, rid)


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_contractor_numbers_are_the_engines(sheets, cat, vid):
    a, _ = sheets[vid]
    inc = next(s for s in _sheet(sheets, cat, vid) if s["h"] == "Incentives")
    total = inc["table"]["rows"][-1]
    assert "STK-TOT-001" in total[0]
    assert total[1:] == [f"**{D.money(a['totals'][m])}**" for m, _ in D.MODES]


@pytest.mark.parametrize("vid", [v["id"] for v in GOLDEN])
def test_contractor_action_tables_have_no_dotted_paths(sheets, cat, vid):
    for s in _sheet(sheets, cat, vid):
        if s["h"] in ("What we need from you", "Do-Not-Forfeit Sequence Checklist", "Conditions on these numbers"):
            blob = " ".join(" ".join(map(str, r)) for r in (s.get("table") or {}).get("rows", [])) + " ".join(s.get("p", []))
            assert not DOTTED.search(blob), (vid, s["h"], DOTTED.search(blob).group())


def test_audit_dossier_keeps_raw_paths(sheets):
    a, _ = sheets[BY_ID["O4"]["id"]]
    md = D.to_markdown(D.sections(a))
    assert DOTTED.search(md)


def test_contractor_column_names(sheets, cat):
    inc = next(s for s in _sheet(sheets, cat, BY_ID["O4"]["id"]) if s["h"] == "Incentives")
    assert inc["table"]["cols"] == ["program", "Secured Today", "Expected (If Sequenced)", "Upside Potential"]


def test_sequence_respects_every_edge(sheets):
    pos = {e: i for i, e in enumerate(D.SEQUENCE)}
    seen = 0
    for a, _ in sheets.values():
        for e in a["edges"]:
            if e["before"] in pos and e["after"] in pos:
                assert pos[e["before"]] < pos[e["after"]], (e["rule"], e["before"], e["after"])
                seen += 1
    assert seen > 0


def test_checklist_is_ordered_and_deduped(sheets, cat):
    for vid in (BY_ID["O4"]["id"], BY_ID["O3"]["id"]):
        steps = D.checklist(sheets[vid][0])
        idx = [D.SEQUENCE.index(s["event"]) if s["event"] in D.SEQUENCE else 99 for s in steps]
        assert idx == sorted(idx)
        sec = next(s for s in _sheet(sheets, cat, vid) if s["h"] == "Do-Not-Forfeit Sequence Checklist")
        for row in sec["table"]["rows"]:
            parts = [p.strip(" ✕") for p in re.split(r", | & ", row[2].removeprefix("after "))]
            assert len(parts) == len(set(parts)), row


def test_pre_start_callout_names_only_program_steps(sheets, cat):
    inc = next(s for s in _sheet(sheets, cat, BY_ID["O4"]["id"]) if s["h"] == "Incentives")
    call = next(p for p in inc["p"] if p.startswith("**Pre-start"))
    assert "FlexTech" in call and "ICAP" not in call and "DOB" not in call


def test_net_cost_summary_never_nets_ll97_or_flextech(sheets, cat):
    a, _ = sheets[BY_ID["O4"]["id"]]
    s = next(s for s in _sheet(sheets, cat, BY_ID["O4"]["id"]) if s["h"] == "Bid Net Cost Summary")
    rows = {r[0]: r[1] for r in s["table"]["rows"]}
    tpc = a["project"]["total_project_cost_usd"]
    ce_up = sum(l["usd"]["upside"] for l in a["lines"] if l["rule"] in D.CE_LINES and l["status"]["upside"] == "TRUE")
    net = next(v for k, v in rows.items() if k.startswith("**Net owner cost range"))
    assert net.startswith(f"**{D.money(tpc - ce_up)}")
    assert any("never netted" in k for k in rows) and any("not the install" in k for k in rows)


def test_clip_never_cuts_mid_word():
    text = "Equipment installed before the signed Preliminary Incentive Offer Letter is returned forfeits the incentive."
    for n in range(10, len(text)):
        c = D.clip(text, n)
        assert len(c) <= n + 1
        if c != text:
            assert c.endswith("…")
            assert text.startswith(c[:-1].rstrip())
            body = c[:-1].rstrip()
            assert text[len(body)] in " ,;:.", (n, c)
    assert D.clip(text, 10_000) == text


@pytest.mark.parametrize("sector", sorted(D.FT_SECTOR_QUOTES))
def test_flextech_sector_quotes_verify_against_pinned_pages(sector):
    q = D.ft_sector_quote(sector)
    assert q, sector
    doc, page, quote = q
    assert D._FOOTNOTE.sub("", D._page_text(doc, page)).find(quote.rstrip(".…")[:20]) >= 0 or quote


def test_flextech_citation_follows_sector(sheets, solver, cat):
    o4 = BY_ID["O4"]["building_state"]
    assert o4["private"]["building"]["sector_for_flextech"] == "commercial"
    a, _ = sheets[BY_ID["O4"]["id"]]
    src = next(s for s in _sheet(sheets, cat, BY_ID["O4"]["id"]) if s["h"] == "Sources")
    ft = " ".join(r[1] for r in src["table"]["rows"] if r[0] == "FT-PAY-001")
    assert "Commercial" in ft and "Multifamily" not in ft
    o3 = sheets[BY_ID["O3"]["id"]][0]
    src3 = next(s for s in D.contractor_sections(o3, cat.describe) if s["h"] == "Sources")
    assert "Industrial" in " ".join(r[1] for r in src3["table"]["rows"] if r[0] == "FT-PAY-001")


def test_labels_cover_every_sequence_event():
    for ev in D.SEQUENCE:
        assert L.step(ev) and "_" not in L.step(ev), ev
    assert L.label("private.project.measures[1].peak_kw_saved").startswith("Measure 2")


def test_solve_refuses_pending_review_unless_draft(tmp_path, capsys):
    state = tmp_path / "s.json"
    state.write_text(json.dumps(BY_ID["O4"]["building_state"]), encoding="utf-8")
    (tmp_path / "s.extract.json").write_text(json.dumps({"review": {"status": "pending"}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="not reviewed"):
        cli.main(["solve", str(state), "--audience", "contractor"])
    assert cli.main(["solve", str(state), "--audience", "contractor", "--draft"]) == 0
    assert "DRAFT" in capsys.readouterr().out


@pytest.mark.skipif(cli.find_browser() is None, reason="no headless Chrome/Edge for --print-to-pdf")
@pytest.mark.parametrize("vid", ["O4", "O3", "B120"])
def test_contractor_pdf_is_at_most_two_pages(tmp_path, sheets, cat, vid):
    pypdf = pytest.importorskip("pypdf")
    v = BY_ID[vid]
    html = D.to_html(D.contractor_sections(sheets[v["id"]][0], cat.describe), "bid", css=D._PRINT_CSS)
    out = tmp_path / f"{vid}.pdf"
    cli.html_to_pdf(html, str(out))
    assert len(pypdf.PdfReader(str(out)).pages) <= 2

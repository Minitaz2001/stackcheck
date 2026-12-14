"""The tool layer (stackcheck CLI + dossier): every number it prints is the solver's, pinned to the golden vectors."""
from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import pytest

from stackcheck import cli
from stackcheck import dossier as D
from stackcheck.solve import Solver

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
_doc = json.loads((HANDOFF / "test_vectors" / "golden_bbls.json").read_text(encoding="utf-8"))
GOLDEN = _doc if isinstance(_doc, list) else _doc["vectors"]
BY_ID = {v["id"].split("-")[0]: v for v in GOLDEN}


@pytest.fixture(scope="module")
def solver():
    return Solver(HANDOFF)


@pytest.fixture(scope="module")
def cat():
    return D.Catalogue(HANDOFF)


@pytest.mark.parametrize("v", GOLDEN, ids=[v["id"] for v in GOLDEN])
def test_dossier_totals_match_golden(v, solver, cat):
    a = D.analyse(v["building_state"], solver, cat)
    want = v["expect"]["totals"]
    assert a["totals"]["floor"] == Decimal(want["floor"])
    assert a["totals"]["planning"] == Decimal(want["conservative"])
    assert a["totals"]["upside"] == Decimal(want["upside"])
    for line in a["lines"]:  # T2 per line, as printed
        assert line["usd"]["floor"] <= line["usd"]["planning"] <= line["usd"]["upside"], line
    assert sum(l["usd"]["floor"] for l in a["lines"]) == a["totals"]["floor"]
    D.to_markdown(D.sections(a))
    D.to_html(D.sections(a))
    json.dumps(D.jsonable(a))


def test_missing_inputs_ranked_by_gap(solver, cat):
    a = D.analyse(BY_ID["B123"]["building_state"], solver, cat)
    top = a["missing"][0]
    assert top["path"] == "private.events.coned_ntp_issued"
    assert top["usd"] == Decimal(35000) and top["holds"] == ["CE-PAY-001"] and top["modes"] == ["floor"]
    assert any(w["rule"] == "CE-PAY-001" and w["name"] == "open_fatal_edge" for w in a["why"])


def test_whatif_floor_only_rises(solver, cat):
    base = BY_ID["B123"]["building_state"]
    a0 = D.analyse(base, solver, cat)
    good = D.analyse(cli.apply_sets(base, ["private.events.coned_ntp_issued=2026-03-10"]), solver, cat)
    bad = D.analyse(cli.apply_sets(base, ["private.events.coned_ntp_issued=2026-03-20"]), solver, cat)
    assert (a0["totals"]["floor"], good["totals"]["floor"], bad["totals"]["floor"]) == (0, 35000, 0)
    assert bad["totals"]["planning"] == 0  # NTP after install forfeits C&I: planning falls, the floor had nothing to lose
    d = D.diff(a0, good)
    assert d["totals"] == {"floor": (Decimal(0), Decimal(35000))}


def test_explain_every_rule_every_mode(solver):
    state = BY_ID["F115"]["building_state"]
    for rid in solver.rules:
        for mode in ("FLOOR", "CONSERVATIVE", "UPSIDE"):
            t = solver.trace(state, rid, mode)
            assert t["status"] in ("TRUE", "FALSE", "PENDING")
            assert not any(str(x["value"]).startswith("<error") for x in t["preconditions"] + t["lets"]), (rid, mode)
            D.to_markdown(D.explain_sections(t))


def test_trace_agrees_with_solve(solver):
    for vid in ("B123", "F115", "B122", "B125"):
        state = BY_ID[vid]["building_state"]
        res = solver.solve(state)
        for rid in ("CE-PAY-001", "CE-NWS-001", "FT-PAY-001"):
            assert solver.trace(state, rid, "FLOOR")["status"] == res["floor"]["rules"][rid]
            assert solver.trace(state, rid, "CONSERVATIVE")["status"] == res["rules"][rid]
            assert solver.trace(state, rid, "UPSIDE")["status"] == res["upside"]["rules"][rid]


def test_bid_floor_excludes_future_events_and_cost_range_includes_floor(tmp_path, capsys):
    state = tmp_path / "lot.json"
    state.write_text(json.dumps(BY_ID["O3"]["building_state"]), encoding="utf-8")
    for audience, expected in [("audit", "24000"), ("contractor", "0")]:
        cli.main(["solve", str(state), "--audience", audience, "-f", "json"])
        data = json.loads(capsys.readouterr().out)
        assert Decimal(data["totals"]["floor"]) == Decimal(expected)
        assert Decimal(data["totals"]["planning"]) == Decimal("128000")
    cli.main(["solve", str(state), "--audience", "contractor"])
    md = capsys.readouterr().out
    assert "$194,000 – $298,000" in md and "planned 2026-03-10" in md


def test_contractor_mf_demo_requires_date_matched_rates(capsys):
    state = str(HANDOFF.parents[1] / "build/examples/MF-P14.json")
    with pytest.raises(SystemExit, match="October 2026"):
        cli.main(["solve", state, "--audience", "contractor", "-f", "json"])
    cli.main(["solve", state, "--audience", "contractor", "-f", "json", "--draft"])
    data = json.loads(capsys.readouterr().out)
    assert data["draft"] and data["handoff"] == "v0.3"


def test_template_is_schema_valid_once_bbl_is_set(cat):
    t = cat.template("2026-12-08")
    errs = cli.schema_errors(t, HANDOFF)
    assert errs == ["public.bbl: '' does not match '^[1-5][0-9]{9}$'"]
    t["public"]["bbl"] = "1000010001"
    assert cli.schema_errors(t, HANDOFF) == []


def test_set_path_and_values():
    s = {"private": {"project": {"measures": []}}}
    s = cli.apply_sets(s, ["private.project.measures[1].replaces=operational", "private.building.gut_renovation=true",
                           "private.study.study_cost_usd=\"50000\"", "private.events.x=null"])
    assert s["private"]["project"]["measures"] == [{}, {"replaces": "operational"}]
    assert s["private"]["building"]["gut_renovation"] is True
    assert s["private"]["study"]["study_cost_usd"] == "50000"
    assert s["private"]["events"]["x"] is None


def test_cli_commands_run(tmp_path, capsys):
    p = tmp_path / "s.json"
    p.write_text(json.dumps(BY_ID["B122"]["building_state"]), encoding="utf-8")
    assert cli.main(["solve", str(p)]) == 0
    assert "incentive stack" in capsys.readouterr().out
    assert cli.main(["solve", str(p), "-f", "json", "-o", str(tmp_path / "d.json")]) == 0
    assert Decimal(json.loads((tmp_path / "d.json").read_text(encoding="utf-8"))["totals"]["floor"]) == Decimal(35000)
    assert cli.main(["explain", str(p), "CE-NWS-001", "--mode", "floor"]) == 0
    assert cli.main(["whatif", str(p), "--set", "private.coned_account.gas_service_class=SC-14"]) == 0
    assert cli.main(["diff", str(p), str(p)]) == 0
    assert "no change" in capsys.readouterr().out
    assert cli.main(["check", str(p)]) == 0
    assert cli.main(["rules", "--program", "CE"]) == 0


def test_t9fuzz_sample_finds_no_floor_decrease():
    from stackcheck import t9fuzz
    t9fuzz._init(str(HANDOFF))
    rows = [t9fuzz._job(seed) for seed in range(400)]
    kinds = {k for _s, k, _o, _d in rows}
    assert kinds == {"sequence", "forget", "forget+", "random"}
    bad = [(s, k, o, d) for s, k, o, d in rows if o in ("violation", "error")]
    assert not bad, bad[:1]
    assert sum(o == "rose" for _s, _k, o, _d in rows) > 10  # the sample does exercise floors that move


def test_t4_every_dossier_line_traces_to_a_cited_rule(solver, cat):
    """HANDOFF T4: every verdict line in the dossier names a rule_id that carries at least one citation."""
    import re
    rid_re = re.compile(r"\b(?:CE|FT|ICAP|LL97|STK)-[A-Z]+-\d{3}\b")
    for vid in ("O4", "O3", "B123", "F115", "R"):
        v = BY_ID.get(vid) or next(x for x in GOLDEN if x["id"].startswith("R-"))
        for s in D.sections(D.analyse(v["building_state"], solver, cat)):
            if s["h"] in ("stackcheck dossier", "intake: fix before relying on any number", "before you rely on this",
                          "what to find out next"):
                continue
            for row in (s.get("table") or {}).get("rows", []):
                ids = rid_re.findall(" ".join(map(str, row)))
                if s["h"] == "the stack" and row[0].startswith("**"):
                    continue  # the total row: STK-TOT-001 by construction
                assert ids, (s["h"], row)
                for rid in ids:
                    assert solver.rules[rid].get("citation"), rid


def test_verification_uses_report_contents():
    assert cli.verification_issues({"vector_mismatches": {"O3": ["amount"]}, "random_mismatches": 2}) == 3
    rows = [{"status": "PROVED"}, {"status": "UNKNOWN"}, {"status": "COUNTEREXAMPLE"},
            {"status": "COUNTEREXAMPLE", "detail": "documented limitation"}]
    assert cli.verification_issues({"results": rows}) == 2

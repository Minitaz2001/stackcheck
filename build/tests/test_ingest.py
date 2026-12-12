"""P6 Track C: `stackcheck ingest`, offline, on SYNTHETIC bill/quote PDFs (tests/fixtures/ingest/make_fixtures.py).
The contract under test: only candidate private.* fields, each with a page and a verbatim quote that verify; never an
incentive; a pending review blocks the contractor render."""
from __future__ import annotations

import ast
import json
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

from stackcheck import cli
from stackcheck import ingest as I

FX = Path(__file__).parent / "fixtures"
HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
BASE = json.loads((FX / "fetch" / "295madison.json").read_text(encoding="utf-8"))
BILL = I.pdf_pages(FX / "ingest" / "synthetic_bill.pdf")
QUOTE = I.pdf_pages(FX / "ingest" / "synthetic_quote.pdf")


@pytest.fixture(scope="module")
def run():
    return I.ingest(BASE, BILL, QUOTE)


def test_fixtures_are_marked_synthetic():
    for pages in (BILL, QUOTE):
        assert all("SYNTHETIC TEST FIXTURE" in p for p in pages)


def test_bill_fields(run):
    draft, _ = run
    acct = draft["private"]["coned_account"]
    assert acct["account_class"] == "commercial"
    assert acct["rolling12_avg_peak_kw"] == str(Decimal(2780) / 12)  # mean of the 12 synthetic readings, 2780 / 12
    assert acct["gas_service_class"] == "SC-2"
    assert acct["directly_metered"] is None  # not an ingest field, even though the bill says "direct metered"


def test_quote_fields(run):
    draft, side = run
    pj = draft["private"]["project"]
    assert pj["total_project_cost_usd"] == "178550"
    got = [(m["measure_id"], m["rate_id"], m.get("quantity"), m["cost_usd"], m.get("replaces")) for m in pj["measures"]]
    assert got == [("Q1", "boiler_oar", "6200", "14800", "nothing"),
                   ("Q2", "vfd_prescriptive", "182000", "46500", "operational"),
                   ("Q3", "pipe_insul_le2in", "1150", "17250", "nothing"),
                   ("Q4", "elec_dhw", "410", "88000", "failed")]
    assert [u["quote"].startswith("5 General conditions") for u in side["unmapped"]] == [True]


def test_every_written_field_reverifies_from_the_sidecar(run):
    draft, side = run
    docs = {"bill": BILL, "quote": QUOTE}
    for f in side["fields"]:
        if f["page"] is None:
            continue
        c = I.Candidate(f["path"], f["value"], f["confidence"], f["doc"], f["page"], f["quote"], evidence=f["evidence"])
        assert I.verify(c, docs) is None, f
        assert I._get(draft, f["path"]) == f["value"]
        assert I._allowed(f["path"])


def test_only_allowed_paths_change(run):
    draft, _ = run

    def flat(x, p=""):
        if isinstance(x, dict):
            for k, v in x.items():
                yield from flat(v, f"{p}.{k}" if p else k)
        elif isinstance(x, list) and x and isinstance(x[0], dict):
            for i, v in enumerate(x):
                yield from flat(v, f"{p}[{i}]")
        else:
            yield p, x
    before, after = dict(flat(BASE)), dict(flat(draft))
    changed = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    assert changed and all(I._allowed(p) or p == "private.project.measures" for p in changed), changed
    assert draft["public"] == BASE["public"]


def test_ingest_never_imports_the_solver():
    tree = ast.parse(Path(I.__file__).read_text(encoding="utf-8"))
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module} | \
           {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and ("solve" in m or "z3" in m or "dossier" in m) for m in mods), mods


def test_rate_units_match_the_rate_table():
    rates = yaml.safe_load((HANDOFF / "rules" / "coned_rates.yaml").read_text(encoding="utf-8"))["rates"]
    assert I.RATE_UNIT == {k: v["unit"] for k, v in rates.items()}


def test_fabricated_quote_or_value_is_dropped():
    docs = {"bill": BILL}
    fake = I.Candidate("private.coned_account.gas_service_class", "SC-14", 0.9, "bill", 1,
                       "Gas Service Classification: SC 14")
    assert "not found verbatim" in I.verify(fake, docs)
    wrong = I.Candidate("private.coned_account.gas_service_class", "SC-14", 0.9, "bill", 1,
                        "Gas Service Classification: SC 2 - General Firm Service", evidence=["SC 14"])
    assert "not in the quote" in I.verify(wrong, docs)
    off = I.Candidate("private.project.total_project_cost_usd", "178550", 0.9, "bill", 9, "x")
    assert "no page" in I.verify(off, {"bill": BILL})


def test_llm_proposals_go_through_the_same_checks():
    reply = json.dumps([
        {"path": "private.project.total_project_cost_usd", "value": 178550, "page": 1, "quote": "Total project cost: $178,550"},
        {"path": "private.project.total_project_cost_usd", "value": 190000, "page": 1, "quote": "Total project cost: $190,000"},
        {"path": "private.events.coned_ntp_issued", "value": "2026-12-01", "page": 1, "quote": "Date: December 1, 2026"},
        {"path": "private.project.measures[0].measure_id", "value": "Q1", "page": 1, "quote": "1 Boiler outside air reset controls"},
        {"path": "private.project.measures[0].rate_id", "value": "boiler_oar", "page": 1, "quote": "Boiler outside air reset controls"},
    ])
    draft, side = I.ingest(BASE, None, QUOTE, "llm", ask=lambda prompt: "here you go:\n" + reply)
    assert draft["private"]["project"]["total_project_cost_usd"] == "178550"
    assert draft["private"]["project"]["measures"] == [{"measure_id": "Q1", "rate_id": "boiler_oar"}]
    reasons = {d["path"]: d["reason"] for d in side["dropped"]}
    assert "not a field ingest may write" in reasons["private.events.coned_ntp_issued"]
    assert any("verbatim" in d["reason"] for d in side["dropped"] if d["value"] in (190000, "190000"))
    assert all(f["confidence"] <= 0.5 for f in side["fields"])


def test_conflicting_values_write_neither():
    page = "Gas Service Classification: SC 2\nGas Service Classification: SC 14"
    draft, side = I.ingest(BASE, [page], None)
    assert draft["private"]["coned_account"]["gas_service_class"] is None
    assert sum("conflicts" in d["reason"] for d in side["dropped"]) == 2


def test_peak_needs_exactly_twelve_months():
    page = "\n".join(f"{m} 2026 {200 + i} kW" for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov"]))
    draft, side = I.ingest(BASE, [page], None)
    assert draft["private"]["coned_account"]["rolling12_avg_peak_kw"] is None
    assert any("exactly 12" in d["reason"] for d in side["dropped"])


def test_duplicate_months_and_numeric_substrings_do_not_support_an_input():
    page = "\n".join("Jan 2026 130 kW" for _ in range(12))
    draft, side = I.ingest(BASE, [page], None)
    assert draft["private"]["coned_account"]["rolling12_avg_peak_kw"] is None
    assert any("consecutive" in d["reason"] for d in side["dropped"])
    assert not I._contains("Total price $21,000", "1000")


def test_small_peak_excess_survives_the_strict_100_kw_gate():
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    page = "\n".join(f"{m} 2026 {'100.01' if i == 0 else '100'} kW" for i, m in enumerate(months))
    draft, _ = I.ingest(BASE, [page], None)
    assert Decimal(draft["private"]["coned_account"]["rolling12_avg_peak_kw"]) > 100


def test_quantity_only_in_the_rates_unit():
    page = "1 Variable frequency drives on 3 fans, replacing fully operational starters, 40 HP total $30,000"
    draft, side = I.ingest(BASE, None, [page])
    m = draft["private"]["project"]["measures"][0]
    assert m["rate_id"] == "vfd_prescriptive" and "quantity" not in m
    assert any("no quantity in kWh" in d["reason"] for d in side["dropped"])


def test_fuel_family_needs_a_unit():
    draft, side = I.ingest(BASE, None, ["1 Building automation system upgrade $50,000",
                                        "1 Building automation system upgrade, est. 20,000 therms/yr $50,000"])
    assert [m["rate_id"] for m in draft["private"]["project"]["measures"]] == ["bas_gas"]
    assert any("picks the fuel" in u["reason"] for u in side["unmapped"])


def test_intake_findings_surface_in_the_check(tmp_path):
    q = tmp_path / "q.txt"
    pages = ["1 Variable frequency drives replacing fully operational starters est. savings 9,000 kWh/yr $60,000\n"
             "Total project cost: $50,000"]
    draft, side = I.ingest(BASE, None, pages)
    from stackcheck.intake import check
    assert any(f["code"] == "MEASURE_COST_EXCEEDS_PROJECT_COST" for f in check(draft))


def _write(tmp_path, draft, side):
    st = tmp_path / "draft.json"
    st.write_text(json.dumps(draft), encoding="utf-8")
    I.sidecar_path(st).write_text(json.dumps(side), encoding="utf-8")
    return st


def test_cli_ingest_writes_draft_sidecar_and_review_gate(tmp_path, capsys):
    out = tmp_path / "draft_lot.json"
    assert cli.main(["ingest", str(FX / "fetch" / "295madison.json"), "--bill", str(FX / "ingest" / "synthetic_bill.pdf"),
                     "--quote", str(FX / "ingest" / "synthetic_quote.pdf"), "-o", str(out)]) == 0
    text = capsys.readouterr().out
    assert "rolling12_avg_peak_kw" in text and "231.666" in text and "check: schema valid" in text
    side = json.loads(I.sidecar_path(out).read_text(encoding="utf-8"))
    assert side["review"]["status"] == "pending" and side["documents"]["bill"]["pages"] == 2
    assert cli.review_status(str(out)) == "pending"
    with pytest.raises(SystemExit, match="not reviewed"):
        cli.main(["solve", str(out), "--audience", "contractor"])
    assert cli.main(["solve", str(out)]) == 0  # the audit dossier is never gated
    assert cli.main(["review", str(out), "--approve"]) == 0
    assert cli.review_status(str(out)) == "approved"
    assert cli.main(["solve", str(out), "--audience", "contractor"]) == 0
    with pytest.raises(SystemExit, match="overrides"):
        cli.main(["solve", str(out), "--audience", "contractor", "--set", 'private.study.study_cost_usd="1000"', "-f", "json"])
    d = json.loads(out.read_text(encoding="utf-8"))
    d["private"]["coned_account"]["account_class"] = "industrial"
    out.write_text(json.dumps(d), encoding="utf-8")
    assert cli.review_status(str(out)) == "pending"  # approval is bound to the reviewed bytes


def test_llm_session_requires_endpoint_or_spawn():
    with pytest.raises(RuntimeError, match="no LLM endpoint"):
        with I.llm_session("http://127.0.0.1:9/v1"):
            pass


@pytest.mark.skipif(shutil.which("taskkill") is None, reason="Windows process-tree teardown")
def test_llm_session_tears_down_what_it_spawned(tmp_path):
    bat = tmp_path / "fake_server.bat"
    bat.write_text("@ping -n 60 127.0.0.1 >nul\n", encoding="utf-8")
    s = I.llm_session("http://127.0.0.1:9/v1", spawn=True, launcher=str(bat), wait_s=2)
    with pytest.raises(RuntimeError, match="did not come up"):
        with s:
            pass
    assert s.proc is None
    out = subprocess.run(["wmic", "process", "where", f"CommandLine like '%{bat.name}%' and not CommandLine like '%wmic%'",
                          "get", "ProcessId"], capture_output=True, text=True).stdout if shutil.which("wmic") else ""
    assert not [x for x in out.split() if x.isdigit()]

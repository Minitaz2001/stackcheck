"""A let that reads itself or a later let is refused when the rules load (stackcheck.solve.ForwardLetError), so the
silent-UNKNOWN footgun found while staging v0.4 (S1's nws_area, S3b's hte_size) can't reach a rule file again."""
import shutil
import sys
from pathlib import Path

import pytest
import yaml

from stackcheck import dsl
from stackcheck.solve import ForwardLetError, Solver, check_let_order

ROOT = Path(__file__).resolve().parents[2]
V03 = ROOT / "handoff" / "v0.3"


def lets(**kw):
    return [(k, dsl.parse(v)) for k, v in kw.items()]


@pytest.mark.parametrize("h", ["v0.1", "v0.2", "v0.3"])
def test_frozen_handoffs_load(h):
    Solver(ROOT / "handoff" / h)


def test_staged_v04_loads(tmp_path):
    sys.path.insert(0, str(ROOT / "build" / "v04_staging"))
    import apply
    Solver(apply.build(tmp_path / "v04"))


def test_forward_let_refused():
    with pytest.raises(ForwardLetError, match="`a` reads `b`, a let defined after it"):
        check_let_order("X-1", lets(a="b + 1", b="2"), {})


def test_self_reference_refused():
    with pytest.raises(ForwardLetError, match="itself"):
        check_let_order("X-1", lets(a="a + 1"), {})


def test_backward_and_loop_vars_fine():
    check_let_order("X-1", lets(b="2", a="b + 1", s="sum_over(private.project.measures, b, b.cost_usd)"), {})
    # a sum_over loop variable named like a later let is the loop variable, not the let
    check_let_order("X-1", lets(s="sum_over(private.project.measures, m, m.cost_usd)", m="1"), {})


def test_forward_read_through_a_replacement_refused():
    repl = {"cap": [("floor", dsl.parse("min(cap, later)"))]}
    with pytest.raises(ForwardLetError, match="through the floor assumption for `cap`"):
        check_let_order("X-1", lets(cap="1", total="cap * 2", later="3"), repl)
    # a replacement naming its own let reads the real let: fine
    check_let_order("X-1", lets(cap="1", total="cap * 2"), {"cap": [("floor", dsl.parse("min(cap, 5)"))]})


def _copy_with(tmp_path, edit):
    h = tmp_path / "h"
    shutil.copytree(V03, h, ignore=shutil.ignore_patterns("__pycache__"))
    p = h / "rules" / "coned_mf.yaml"
    d = yaml.safe_load(p.read_text(encoding="utf-8"))
    edit(next(r for r in d["rules"] if r["rule_id"] == "MF-PAYC-001"))
    p.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=10_000), encoding="utf-8")
    return h


def test_the_s3b_slip_is_caught_at_load(tmp_path):
    def slip(r):  # hte_size defined after pts, which reads it: the staging mistake that zeroed MF-P20's planning
        r["let"]["pts"] = r["let"]["pts"].replace(
            "(private.multifamily.dwelling_units_in_project >= 25 or public.pluto.res_area >= 25000)", "hte_size")
        r["let"]["hte_size"] = "private.multifamily.dwelling_units_in_project >= 25"
    with pytest.raises(ForwardLetError, match="MF-PAYC-001: let `pts` reads `hte_size`"):
        Solver(_copy_with(tmp_path, slip))

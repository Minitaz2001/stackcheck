"""P1 acceptance tests, written by the research agent before the build. READ-ONLY for the Building Agent.

Each case cites the rule_dsl.md clause it checks. A disagreement goes to build/DISAGREEMENTS.md, never into this file.
"""
import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

import pytest
import yaml

from stackcheck.dsl import DSLSyntaxError, DSLTypeError, MapEnv, UNKNOWN, evaluate, parse

HANDOFF = Path(__file__).resolve().parents[2] / "handoff" / "v0.1"
U = UNKNOWN


class Exploding(MapEnv):
    """Raises if any path under `boom` is read: proves laziness."""

    def lookup(self, path):
        if path[0] == "boom":
            raise AssertionError(f"lazy violation: read {'.'.join(path)}")
        return super().lookup(path)


def ev(text, root=None, env=None, **kw):
    env = env or MapEnv(root or {}, **kw)
    return evaluate(parse(text), env)


def env_tf():
    return MapEnv({"t": True, "f": False, "u": None})


# ---------- §1 values ----------

def test_unknown_singleton_and_not_truthy():
    assert repr(U) == "UNKNOWN"
    with pytest.raises(TypeError):
        bool(U)


def test_decimal_literals_are_exact():
    assert ev("0.1 + 0.2 == 0.3") is True
    v = ev("0.1 + 0.2")
    assert isinstance(v, D) and v == D("0.3")
    assert ev("25000") == D(25000) and isinstance(ev("25000"), D)


def test_literals():
    assert ev("true") is True and ev("false") is False and ev("null") is U
    assert ev("'commercial'") == "commercial"
    assert ev("date('2026-10-15')") == date(2026, 10, 15)


# ---------- §3 Kleene truth tables ----------

VALS = {"t": True, "f": False, "u": U}
AND = {("t", "t"): True, ("t", "f"): False, ("t", "u"): U, ("f", "t"): False, ("f", "f"): False, ("f", "u"): False,
       ("u", "t"): U, ("u", "f"): False, ("u", "u"): U}
OR = {("t", "t"): True, ("t", "f"): True, ("t", "u"): True, ("f", "t"): True, ("f", "f"): False, ("f", "u"): U,
      ("u", "t"): True, ("u", "f"): U, ("u", "u"): U}


@pytest.mark.parametrize("a,b", list(AND))
def test_and_table(a, b):
    assert ev(f"{a} and {b}", env=env_tf()) is AND[(a, b)]


@pytest.mark.parametrize("a,b", list(OR))
def test_or_table(a, b):
    assert ev(f"{a} or {b}", env=env_tf()) is OR[(a, b)]


@pytest.mark.parametrize("a,exp", [("t", False), ("f", True), ("u", U)])
def test_not_table(a, exp):
    assert ev(f"not {a}", env=env_tf()) is exp


def test_comparisons_with_unknown_are_unknown():
    for e in ["null == null", "null != null", "x == null", "x != null", "x < 3", "3 >= x", "x == x"]:
        assert ev(e, {"x": None}) is U, e
    assert ev("x != null", {"x": D(1)}) is U  # null is UNKNOWN, not a value to compare with


def test_arithmetic_with_unknown_and_div_zero():
    assert ev("x + 1", {"x": None}) is U
    assert ev("-x", {"x": None}) is U
    assert ev("x / 0", {"x": D(5)}) is U
    assert ev("10 / 4") == D("2.5")
    assert ev("2 + 3 * 4") == D(14) and ev("(2 + 3) * 4") == D(20)
    assert ev("10 - 4 - 3") == D(3)
    assert ev("- -1") == D(1)


def test_min_max():
    assert ev("min(3, 1, 2)") == D(1) and ev("max(3, 1, 2)") == D(3)
    assert ev("min(x, 1)", {"x": None}) is U
    assert ev("max(0, x - 5)", {"x": D(2)}) == D(0)


def test_not_binds_looser_than_comparison():
    assert ev("not 1 == 2") is True
    assert ev("not x == 2", {"x": None}) is U


# ---------- two-valued helpers ----------

@pytest.mark.parametrize("a,t,f", [("t", True, False), ("f", False, True), ("u", False, False)])
def test_is_true_is_false(a, t, f):
    assert ev(f"is_true({a})", env=env_tf()) is t
    assert ev(f"is_false({a})", env=env_tf()) is f


def test_known():
    assert ev("known(x)", {"x": None}) is False
    assert ev("known(x)", {"x": D(0)}) is True
    assert ev("known(x)", {"x": False}) is True
    assert ev("known(a.b)", {}) is False


def test_coalesce_falls_back_and_is_lazy():
    assert ev("coalesce(a, b)", {"a": None, "b": D(7)}) == D(7)
    assert ev("coalesce(a, b)", {"a": D(3), "b": None}) == D(3)
    assert ev("coalesce(a, b)", {"a": None, "b": None}) is U
    e = Exploding({"a": D(1)})
    assert ev("coalesce(a, boom.x)", env=e) == D(1)


# ---------- laziness and read order (§2 if, §3a read order) ----------

def test_if_selects_and_is_lazy():
    e = Exploding({"t": True, "f": False, "u": None})
    assert ev("if(t, 1, boom.x)", env=e) == D(1)
    assert ev("if(f, boom.x, 2)", env=e) == D(2)
    assert ev("if(u, boom.x, boom.y)", env=e) is U


def test_and_or_short_circuit_left_to_right():
    e = Exploding({"t": True, "f": False})
    assert ev("f and boom.x", env=e) is False
    assert ev("t or boom.x", env=e) is True


def test_unknown_reads_respect_laziness():
    e = MapEnv({"f": False, "u": None, "v": None})
    assert ev("f and u", env=e) is False
    assert e.unknown_reads == []
    e = MapEnv({"t": True, "u": None, "v": None})
    assert ev("if(t, u, v)", env=e) is U
    assert e.unknown_reads == ["u"]
    e = MapEnv({"public": {"cbl": {"dof_gsf": None}}})
    assert ev("public.cbl.dof_gsf > 25000", env=e) is U
    assert e.unknown_reads == ["public.cbl.dof_gsf"]


def test_if_condition_must_be_boolean():
    with pytest.raises(DSLTypeError):
        ev("if(1, 2, 3)")
    with pytest.raises(DSLTypeError):
        ev("1 and true")


def test_if_returning_null_is_unknown():
    # the CE-PAY-001 time gate idiom
    assert ev("if(is_true(x), true, null)", {"x": None}) is U
    assert ev("if(is_true(x), true, null)", {"x": True}) is True


# ---------- membership ----------

def test_in():
    assert ev("'MN' in ['MN', 'BK']") is True
    assert ev("'QN' in ['MN', 'BK']") is False
    assert ev("x in []", {"x": D(1)}) is False
    assert ev("x in ['a']", {"x": None}) is U
    assert ev("0 in public.cbl.compliance_pathways", {"public": {"cbl": {"compliance_pathways": [D(0), D(1)]}}}) is True
    assert ev("2 in public.cbl.compliance_pathways", {"public": {"cbl": {"compliance_pathways": [D(1)]}}}) is False
    assert ev("1 in public.cbl.compliance_pathways", {"public": {"cbl": {"compliance_pathways": None}}}) is U


# ---------- paths, outputs, params, rate, factor ----------

def test_paths_and_hyphenated_outputs():
    root = {"outputs": {"CE-PAY-001": {"payout": D(100), "fires": True}, "LL97-PATH-001": {"article_320": True}},
            "params": {"coef_2024_2029": {"elec_kwh": D("0.000288962")}}, "as_of": date(2026, 12, 8)}
    assert ev("outputs.CE-PAY-001.payout - 1", root) == D(99)
    assert ev("outputs.CE-PAY-001.payout-1", root) == D(99)
    assert ev("outputs.CE-PAY-001.fires == true", root) is True
    assert ev("outputs.LL97-PATH-001.article_320", root) is True
    assert ev("params.coef_2024_2029.elec_kwh * 1000", root) == D("0.288962")
    assert ev("as_of <= date('2026-12-31')", root) is True


def test_rate_field_and_factor():
    rates = {"led": {"usd_per_unit": D("0.10"), "commodity": "electric", "nws": "prescriptive"}}
    factors = {"2030_2034": {"Office": D("0.00453")}}
    root = {"m": {"rate_id": "led"}}
    assert ev("rate('led').usd_per_unit * 1000", root, rates=rates) == D("100.00")
    assert ev("rate(m.rate_id).commodity in ['electric', 'steam']", root, rates=rates) is True
    assert ev("rate('nope').usd_per_unit", rates=rates) is U
    assert ev("factor('2030_2034', 'Office')", factors=factors) == D("0.00453")
    assert ev("factor('2030_2034', 'Igloo')", factors=factors) is U


# ---------- sum_over ----------

def test_sum_over():
    rates = {"a": {"usd_per_unit": D(2), "commodity": "electric"}, "g": {"usd_per_unit": D(1), "commodity": "gas"}}
    ms = [{"rate_id": "a", "quantity": D(10), "cost_usd": D(15)}, {"rate_id": "g", "quantity": None, "cost_usd": D(5)}]
    root = {"private": {"project": {"measures": ms}}}
    expr = "sum_over(private.project.measures, m, if(rate(m.rate_id).commodity == 'electric', min(rate(m.rate_id).usd_per_unit * m.quantity, m.cost_usd), 0))"
    e = MapEnv(root, rates=rates)
    assert evaluate(parse(expr), e) == D(15)
    assert e.unknown_reads == []  # the gas measure's unknown quantity sits in the unselected branch
    assert ev("sum_over(private.project.measures, m, m.quantity)", root, rates=rates) is U
    assert ev("sum_over(xs, m, m.q)", {"xs": []}) == D(0)
    assert ev("sum_over(xs, m, m.q)", {"xs": None}) is U


def test_loop_variable_unknown_read_is_recorded_by_element_path():
    # rule_dsl §3a (2026-12-08): a leaf read through a sum_over variable is named by its element
    e = MapEnv({"xs": [{"q": None}]})
    assert evaluate(parse("sum_over(xs, m, m.q)"), e) is U
    assert e.unknown_reads == ["xs[0].q"]


# ---------- dates ----------

def test_dates():
    root = {"a": date(2026, 4, 10), "b": date(2026, 5, 1), "n": None}
    assert ev("days_between(a, b)", root) == D(21)
    assert ev("add_days(a, 30)", root) == date(2026, 5, 10)
    assert ev("a < b", root) is True and ev("a < a", root) is False and ev("a <= a", root) is True
    assert ev("days_between(a, n)", root) is U
    assert ev("coalesce(n, a) <= date('2026-10-15')", root) is True


# ---------- grammar rejections (§2: anything else is a parse error) ----------

@pytest.mark.parametrize("bad", [
    "2 ** 3", "a if b else c", "x[0]", "1 < x < 3", "foo(1)", "lambda: 1", "x not in ['a']",
    "'unterminated", "min(1,", "import os", "x = 1", "__import__('os')", "1 +", "",
])
def test_rejects_outside_grammar(bad):
    with pytest.raises(DSLSyntaxError):
        parse(bad)


# ---------- every expression in rules/ parses (count pinned to the G8 gate) ----------

def rule_expressions():
    out = []
    for f in sorted((HANDOFF / "rules").glob("*.yaml")):
        doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        for r in doc.get("rules") or []:
            rid = r["rule_id"]
            out += [(f"{rid}.pre[{i}]", x) for i, x in enumerate(r.get("preconditions") or [])]
            out += [(f"{rid}.exc[{i}]", x) for i, x in enumerate(r.get("exceptions") or [])]
            out += [(f"{rid}.let.{k}", x) for k, x in (r.get("let") or {}).items()]
            if r.get("payout_formula"):
                out.append((f"{rid}.payout", r["payout_formula"]))
            out += [(f"{rid}.caps[{i}]", c["expr"]) for i, c in enumerate(r.get("caps") or [])]
            out += [(f"{rid}.out.{k}", str(x)) for k, x in (r.get("outputs") or {}).items()]
            for k, u in (r.get("upside_assumptions") or {}).items():
                out += [(f"{rid}.up.{k}.replace", u["replace"]), (f"{rid}.up.{k}.with", str(u["with"]))]
            for k, u in (r.get("floor_assumptions") or {}).items():
                out += [(f"{rid}.floor.{k}.replace", u["replace"]), (f"{rid}.floor.{k}.with", str(u["with"]))]
    return out


def test_expression_count_matches_gate():
    report = json.loads((HANDOFF / "gates_report.json").read_text(encoding="utf-8"))
    assert len(rule_expressions()) == report["counts"]["dsl_expressions"]


@pytest.mark.parametrize("where,text", rule_expressions(), ids=[w for w, _ in rule_expressions()])
def test_every_rule_expression_parses(where, text):
    parse(text)

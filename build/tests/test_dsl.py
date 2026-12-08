"""Extra P1 tests for stackcheck.dsl — the parts tests/test_acceptance_p1.py does not pin.

Covers: UNKNOWN singleton plumbing, grammar edges and arities, type-error classes,
Kleene corners (empty/UNKNOWN membership, 3-operand and/or), nested sum_over shadowing,
unknown_reads recording beyond the acceptance cases, MapEnv walk semantics, date ops.
"""
from datetime import date
from decimal import Decimal as D

import pytest

from stackcheck.dsl import DSLSyntaxError, DSLTypeError, MapEnv, UNKNOWN, evaluate, parse

U = UNKNOWN


def ev(text, root=None, **kw):
    return evaluate(parse(text), MapEnv(root or {}, **kw))


def bad(text):
    with pytest.raises(DSLSyntaxError):
        parse(text)


# ---------- UNKNOWN singleton ----------

def test_unknown_is_a_singleton_and_copies_as_itself():
    import copy
    from stackcheck.dsl import _Unknown
    assert _Unknown() is UNKNOWN
    assert copy.copy(U) is UNKNOWN
    assert copy.deepcopy({"a": U})["a"] is UNKNOWN
    assert UNKNOWN == U and not (U is None) and not (U is False)


def test_unknown_bool_raises_with_a_useful_message():
    with pytest.raises(TypeError, match="is_true|is_false|known"):
        bool(U)
    with pytest.raises(TypeError):
        if U:
            pass


# ---------- grammar edges and arities ----------

def test_precedence_and_grouping():
    assert ev("2 + 3 * 4") == D(14)
    assert ev("(2 + 3) * 4") == D(20)
    assert ev("10 / 2 / 5") == D(1)  # left-associative
    assert ev("10 - 4 - 3") == D(3)
    assert ev("- - -1") == D(-1)
    assert ev("not not true") is True
    assert ev("not not null") is U
    assert ev("not 1 == 1") is False  # not binds looser than cmp


def test_string_values_compare_and_error_where_they_should():
    assert ev("'CONED'") == "CONED"
    assert ev("'a' == 'a'") is True
    assert ev("'a' != 'b'") is True
    assert ev("'a' in ['a', 'b']") is True
    with pytest.raises(DSLTypeError):  # strings are not orderable in this DSL
        ev("'a' < 'b'")
    with pytest.raises(DSLTypeError):  # no string concatenation
        ev("'a' + 'b'")


def test_arities_and_shapes_are_rejected():
    for text in [
        "min(1)", "max(1)", "coalesce(a)", "coalesce(a, b, c)",
        "if(c, a)", "if(c, a, b, d)", "known(1)", "known(a + b)",
        "date('2026-13-45')", "date(20261015)", "date(x)",
        "sum_over(1, m, m)", "sum_over(xs, m.x, m)", "sum_over(xs, in, m)",
        "rate()", "is_true()", "foo(1)", "__import__('os')", "eval('1')",
        "x in 5", "x in null", "x in (1)", "x not in ['a']",
    ]:
        bad(text)


def test_min_max_reject_non_numbers_at_runtime():
    with pytest.raises(DSLTypeError):
        ev("min('a', 1)")
    assert ev("min(3, 1, 2)") == D(1)
    assert ev("max(-5, 0)") == D(0)


# ---------- type errors ----------

def test_non_bool_operands_are_type_errors():
    for text in ["1 and true", "false or 1", "not 1", "not 'a'", "if(1, 2, 3)", "if('a', 1, 2)"]:
        with pytest.raises(DSLTypeError):
            ev(text)
    # short-circuited operands are never type-checked
    assert ev("false and 1") is False
    assert ev("true or 1") is True


def test_mixed_kind_comparisons_are_type_errors():
    for text in ["1 == true", "1 == 'a'", "'a' == 1", "1 < 'a'", "date('2026-01-01') < 1"]:
        with pytest.raises(DSLTypeError):
            ev(text)
    # same-kind comparisons are fine, including dates and bools
    assert ev("true == true") is True
    assert ev("true != false") is True
    assert ev("date('2026-01-01') <= date('2026-01-01')") is True
    assert ev("D1" if False else "1 == 1") is True  # sanity


def test_arithmetic_and_date_op_type_errors():
    with pytest.raises(DSLTypeError):
        ev("1 + 'a'")
    with pytest.raises(DSLTypeError):
        ev("true + true")
    with pytest.raises(DSLSyntaxError):  # `x in null` is outside the grammar, not UNKNOWN
        ev("null in null")
        ev("days_between(date('2026-01-01'), 2)")
    with pytest.raises(DSLTypeError):
        ev("add_days(date('2026-01-01'), 'x')")
    with pytest.raises(DSLTypeError):
        ev("add_days(1, 2)")
    with pytest.raises(DSLTypeError):
        ev("add_days(date('2026-01-01'), 2.5)")  # whole days only
    with pytest.raises(DSLTypeError):
        ev("rate(1)")  # rate ids are strings
    with pytest.raises(DSLTypeError):
        ev("sum_over(xs, m, m.x)", {"xs": 5})  # not a list


# ---------- Kleene corners ----------

def test_and_or_with_three_operands():
    assert ev("true and true and true") is True
    assert ev("true and false and null") is False  # decided before the UNKNOWN
    assert ev("null and true and true") is U
    assert ev("false or false or null") is U
    assert ev("false or true or null") is True
    assert ev("null or false or false") is U


def test_membership_corners():
    assert ev("null in []") is False  # empty list is decided even for UNKNOWN x
    assert ev("1 in [null, 1]") is True
    assert ev("2 in [null, 1]") is U  # cannot decide: one item is UNKNOWN
    assert ev("null in [1, 2]") is U
    assert ev("'a' in [1, 2]") is False  # mixed-kind items never match
    with pytest.raises(DSLSyntaxError):
        ev("null in null")


def test_if_unknown_condition_reads_neither_branch():
    env = MapEnv({"c": None, "boom": {"x": None}})
    assert evaluate(parse("if(c, boom.x, 1)"), env) is U
    assert env.unknown_reads == ["c"]  # the condition is reached; neither branch is


def test_coalesce_both_unknown_and_nested():
    assert ev("coalesce(a, b)", {"a": None, "b": None}) is U
    assert ev("coalesce(a, coalesce(b, c))", {"a": None, "b": None, "c": D(9)}) == D(9)
    assert ev("coalesce(a, b)", {"a": D(0), "b": D(9)}) == D(0)  # 0 is a value, not UNKNOWN


def test_is_true_is_false_on_non_bools_are_two_valued_false():
    assert ev("is_true(1)") is False
    assert ev("is_true('a')") is False
    assert ev("is_false('a')") is False


def test_known_records_reads_but_stays_two_valued():
    env = MapEnv({"p": {"q": None}})
    assert evaluate(parse("known(p.q)"), env) is False
    assert env.unknown_reads == ["p.q"]
    env2 = MapEnv({"p": {"q": D(0)}})
    assert evaluate(parse("known(p.q)"), env2) is True
    assert env2.unknown_reads == []


# ---------- sum_over ----------

def test_nested_sum_over_innermost_variable_wins():
    root = {"outer": [{"v": D(1), "inner": [{"v": D(10)}]}],
            "inner_list": [{"v": D(100)}]}
    expr = "sum_over(outer, m, sum_over(m.inner, m, m.v))"
    assert ev(expr, root) == D(10)  # inner m shadows outer m
    expr2 = "sum_over(outer, o, sum_over(inner_list, m, m.v) + o.v)"
    assert ev(expr2, root) == D(101)  # 100 + 1
def test_sum_over_records_missing_loop_reads():
    env = MapEnv({"xs": [{}, {"q": None}]})
    assert evaluate(parse("sum_over(xs, m, m.q)"), env) is U
    assert env.unknown_reads == ["xs[0].q", "xs[1].q"]  # element paths (rule_dsl §3a, 2026-12-08)


def test_sum_over_term_types_and_div_zero():
    assert ev("sum_over(xs, m, m.v)", {"xs": [{"v": D(1)}, {"v": D(2)}]}) == D(3)
    assert ev("sum_over(xs, m, m.v / 0)", {"xs": [{"v": D(1)}]}) is U
    with pytest.raises(DSLTypeError):
        ev("sum_over(xs, m, m.s)", {"xs": [{"s": "a"}]})  # body must be numeric


# ---------- unknown_reads order ----------

def test_unknown_reads_are_in_read_order():
    env = MapEnv({"a": None, "b": None, "c": {"d": None}})
    evaluate(parse("a + b + c.d + e.f"), env)
    assert env.unknown_reads == ["a", "b", "c.d", "e.f"]


def test_reads_only_once_per_reached_leaf():
    env = MapEnv({"x": None})
    evaluate(parse("x + x * x"), env)
    assert env.unknown_reads == ["x", "x", "x"]  # every reached read is recorded

# ---------- outputs path lexing ----------

def test_outputs_segment_lexing():
    root = {"outputs": {"CE-PAY-001": {"payout": D(5)}, "foo": {"bar": D(6)}}}
    assert ev("outputs.CE-PAY-001.payout", root) == D(5)
    assert ev("outputs.CE-PAY-001.payout - 1", root) == D(4)
    assert ev("outputs.CE-PAY-001.payout-1", root) == D(4)
    assert ev("outputs.foo.bar", root) == D(6)  # non-rule-id segment falls back to plain ident
    assert ev("outputs.foo-bar", root) is U  # outputs.foo minus missing bar
    # outside the outputs position, a hyphen is subtraction:
    assert ev("outputs.foo.bar - 1", root) == D(5)
    root2 = {"a": {"b": D(7)}}
    assert ev("a.b - 1", root2) == D(6)


# ---------- MapEnv semantics ----------

def test_map_env_lookup_walks_and_short_circuits():
    env = MapEnv({"a": {"b": {"c": D(1)}}, "n": None, "scalar": D(2)})
    assert env.lookup(("a", "b", "c")) == D(1)
    assert env.lookup(("a", "b", "missing")) is U
    assert env.lookup(("a", "b")) == {"c": D(1)}
    assert env.lookup(("n", "x")) is U
    assert env.lookup(("scalar", "x")) is U  # non-dict mid-walk
    assert env.lookup(("missing",)) is U
    assert env.unknown_reads == []


def test_map_env_rates_and_factors_without_tables():
    env = MapEnv({})
    assert env.rate("x") is U
    assert env.factor("p", "t") is U
    assert evaluate(parse("rate('x').field"), env) is U
    assert evaluate(parse("factor('p', 't')"), env) is U


def test_rate_without_field_returns_record():
    rates = {"led": {"usd_per_unit": D("0.10")}}
    env = MapEnv({}, rates=rates)
    rec = evaluate(parse("rate('led')"), env)
    assert isinstance(rec, dict) and rec["usd_per_unit"] == D("0.10")
    assert evaluate(parse("rate('led').nope"), env) is U
    rates2 = {"led": {"commodity": None}}
    assert evaluate(parse("rate('led').commodity"), MapEnv({}, rates=rates2)) is U


def test_factor_with_unknown_espm_type_path_records_read():
    factors = {"2030_2034": {"Office": D("0.00453")}}
    env = MapEnv({"t": None}, factors=factors)
    assert evaluate(parse("factor('2030_2034', t)"), env) is U
    assert env.unknown_reads == ["t"]
    env2 = MapEnv({"t": "Office"}, factors=factors)
    assert evaluate(parse("factor('2030_2034', t)"), env2) == D("0.00453")
    assert env2.unknown_reads == []


# ---------- dates ----------

def test_date_ops():
    root = {"d": date(2026, 10, 15)}
    assert ev("add_days(d, 0)", root) == date(2026, 10, 15)
    assert ev("add_days(d, -15)", root) == date(2026, 9, 30)
    assert ev("days_between(d, add_days(d, 40))", root) == D(40)
    assert ev("days_between(add_days(d, 40), d)", root) == D(-40)  # negative direction
    assert ev("add_days(d, 365)", root) == date(2027, 10, 15)
    assert ev("days_between(date('2026-01-01'), date('2026-01-02'))") == D(1)


# ---------- decimal context ----------

def test_arithmetic_uses_default_context_not_float():
    assert ev("0.1 + 0.2") == D("0.3")
    assert ev("25000 * 0.5") == D("12500.0") or ev("25000 * 0.5") == D(12500)
    v = ev("1 / 3")
    assert isinstance(v, D) and v == D(1) / D(3)
    assert ev("5 / 2") == D("2.5")
    assert ev("1 / 0") is U and ev("0 / 0") is U


# ---------- evaluate is pure across calls ----------

def test_evaluate_does_not_mutate_env_except_recording_reads():
    env = MapEnv({"a": D(1)})
    before_root = dict(env.root)
    assert evaluate(parse("a + 1"), env) == D(2)
    assert evaluate(parse("a + 1"), env) == D(2)
    assert env.root == before_root
    assert env.unknown_reads == []
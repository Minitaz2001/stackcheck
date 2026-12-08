"""Held-out P1 checks (research agent). Not shown to the Building Agent before the run."""
from datetime import date
from decimal import Decimal as D

import pytest

from stackcheck.dsl import MapEnv, UNKNOWN as U, evaluate, parse, DSLSyntaxError


def ev(text, root=None, **kw):
    return evaluate(parse(text), MapEnv(root or {}, **kw))


def test_unknown_read_is_recorded_even_when_later_operand_decides():
    e = MapEnv({"u": None, "f": False})
    assert evaluate(parse("u and f"), e) is False
    assert e.unknown_reads == ["u"]  # reached left to right before f decided it


def test_mixed_precedence():
    assert ev("1 + 2 < 4 and 3 > 2") is True
    assert ev("not (t and u) or f", {"t": True, "u": None, "f": False}) is U
    assert ev("2 * -3 + 1") == D(-5)


def test_whitespace_and_newlines_from_folded_yaml():
    assert ev("a and\n  b", {"a": True, "b": True}) is True
    assert ev("  min( 1 ,2 )  ") == D(1)


def test_negative_days_and_string_unknown():
    assert ev("days_between(b, a)", {"a": date(2026, 1, 1), "b": date(2026, 1, 11)}) == D(-10)
    assert ev("s == 'gas'", {"s": None}) is U
    assert ev("s != 'gas'", {"s": "electric"}) is True


def test_nested_if_in_arithmetic_lazy_unknown():
    e = MapEnv({"r": D(0), "share": None})
    assert evaluate(parse("10 * if(r > 0, share, 1)"), e) == D(10)
    assert e.unknown_reads == []


def test_real_rule_shapes():
    root = {"public": {"cbl": {"dof_gsf": None}, "pluto": {"gsf_total": D(60000), "num_buildings": None}}}
    expr = "if(coalesce(public.cbl.dof_gsf, public.pluto.gsf_total) <= 25000, false, if(coalesce(public.cbl.dof_gsf, public.pluto.gsf_total) > 50000, true, if(public.pluto.num_buildings == 1, true, null)))"
    assert ev(expr, root) is True
    root["public"]["pluto"]["gsf_total"] = D(40000)
    assert ev(expr, root) is U


@pytest.mark.parametrize("bad", ["a..b", "1 2", "(1", "min()", "known(1)", "date(x)", "rate('a').", "outputs.ce-pay-001.fires"])
def test_more_rejections(bad):
    with pytest.raises(DSLSyntaxError):
        parse(bad)

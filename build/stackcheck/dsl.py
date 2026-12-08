"""Parser and three-valued (Kleene) evaluator for the rule DSL.

Implements `handoff/v0.1/schema/rule_dsl.md` v0.1 exactly:
  §1 values, §2 grammar (recursive-descent, no eval/exec/ast),
  §3 Kleene semantics, §3a read order / laziness / typed leaves.

Public API (pinned): parse, evaluate, UNKNOWN, DSLSyntaxError, DSLTypeError, MapEnv.
Standard library only.
"""
from __future__ import annotations

import decimal
import re
from datetime import date, timedelta

__all__ = ["parse", "evaluate", "UNKNOWN", "DSLSyntaxError", "DSLTypeError", "MapEnv"]


# ---------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------

class _Unknown:
    """The third truth value. Singleton; bool() is refused so three-valued
    logic can never degrade silently into two-valued logic."""

    __slots__ = ()
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    def __repr__(self):
        return "UNKNOWN"

    __str__ = __repr__

    def __bool__(self):
        raise TypeError(
            "UNKNOWN is three-valued: test with `is UNKNOWN`, is_true()/is_false()/known()"
        )

    def __copy__(self):
        return UNKNOWN

    def __deepcopy__(self, memo):
        return UNKNOWN

    def __reduce__(self):
        return (_get_unknown, ())


def _get_unknown():
    return UNKNOWN


UNKNOWN = _Unknown()


class DSLSyntaxError(Exception):
    """Text is outside the §2 grammar (or violates a parse-time literal rule)."""


class DSLTypeError(Exception):
    """Well-formed expression, misused types (e.g. non-bool operand of and/or/not/if)."""


# ---------------------------------------------------------------------------
# AST (closed set of node types; produced only by parse())
# ---------------------------------------------------------------------------

class Node:
    __slots__ = ()


class Lit(Node):
    """Decimal | bool | str literal."""
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value


class NullLit(Node):
    """`null` — the UNKNOWN literal."""
    __slots__ = ()


class DateLit(Node):
    """`date('YYYY-MM-DD')`, validated at parse time."""
    __slots__ = ("value",)

    def __init__(self, value: date):
        self.value = value


class Path(Node):
    """Dotted path; segments may include one hyphenated rule-id segment
    (only directly after `outputs`)."""
    __slots__ = ("segs",)

    def __init__(self, segs: tuple):
        self.segs = segs


class ListLit(Node):
    """List literal; only on the right of `in`."""
    __slots__ = ("items",)

    def __init__(self, items: tuple):
        self.items = items


class Neg(Node):
    __slots__ = ("operand",)

    def __init__(self, operand):
        self.operand = operand


class Not(Node):
    __slots__ = ("operand",)

    def __init__(self, operand):
        self.operand = operand


class And(Node):
    __slots__ = ("parts",)

    def __init__(self, parts: tuple):
        self.parts = parts


class Or(Node):
    __slots__ = ("parts",)

    def __init__(self, parts: tuple):
        self.parts = parts


class BinOp(Node):
    """`+ - * /`"""
    __slots__ = ("op", "left", "right")

    def __init__(self, op, left, right):
        self.op = op
        self.left = left
        self.right = right


class Cmp(Node):
    """`< <= > >= == !=`"""
    __slots__ = ("op", "left", "right")

    def __init__(self, op, left, right):
        self.op = op
        self.left = left
        self.right = right


class In(Node):
    """`x in (list | path)`"""
    __slots__ = ("item", "container")

    def __init__(self, item, container):
        self.item = item
        self.container = container


class Call(Node):
    """Generic 1..n expression call: min/max/is_true/is_false/coalesce/if/
    days_between/add_days."""
    __slots__ = ("name", "args")

    def __init__(self, name, args: tuple):
        self.name = name
        self.args = args


class Known(Node):
    __slots__ = ("path",)

    def __init__(self, path: Path):
        self.path = path


class Rate(Node):
    """`rate(expr)` optionally followed by `.field`."""
    __slots__ = ("arg", "field")

    def __init__(self, arg, field):
        self.arg = arg
        self.field = field


class Factor(Node):
    """`factor(period_literal, espm_type_expr)`"""
    __slots__ = ("period", "espm_type")

    def __init__(self, period: str, espm_type):
        self.period = period
        self.espm_type = espm_type


class SumOver(Node):
    """`sum_over(list_path, var, body)`"""
    __slots__ = ("list_path", "var", "body")

    def __init__(self, list_path: Path, var: str, body):
        self.list_path = list_path
        self.var = var
        self.body = body


# ---------------------------------------------------------------------------
# tokenizer
# ---------------------------------------------------------------------------

# A rule-id segment is only lexed with hyphens directly after `outputs.`;
# the pattern itself is the §2 one: [A-Z][A-Z0-9]*(-[A-Z0-9]+)+
_RID_RE = re.compile(r"[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+")
_ISO_DATE_RE = re.compile(r"\d{4}-\d\d-\d\d")
_CMP_OPS = ("<", "<=", ">", ">=", "==", "!=")
_WORDS = ("and", "or", "not", "in", "true", "false", "null")
_CALL_ARITY = {  # name -> (min, max) args; date/factor/sum_over/known are shape-checked separately
    "min": (2, 9), "max": (2, 9), "is_true": (1, 1), "is_false": (1, 1),
    "coalesce": (2, 2), "if": (3, 3), "days_between": (2, 2), "add_days": (2, 2),
    "rate": (1, 1), "known": (1, 1), "factor": (2, 2), "sum_over": (3, 3), "date": (1, 1),
}


def _is_ident_start(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_"


def _is_ident_char(c: str) -> bool:
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or ("0" <= c <= "9") or c == "_"


def _is_digit(c: str) -> bool:
    return "0" <= c <= "9"


def tokenize(text: str):
    """-> list of (kind, value); kind in {"num", "str", "ident", "op"}."""
    toks = []
    i, n = 0, len(text)
    prev = prev2 = None  # last two (kind, value) tokens, for the outputs rule-id rule

    def emit(kind, value):
        nonlocal prev, prev2
        toks.append((kind, value))
        prev2, prev = prev, (kind, value)

    while i < n:
        c = text[i]
        if c.isspace():
            i += 1
            continue
        if _is_digit(c):
            j = i + 1
            while j < n and _is_digit(text[j]):
                j += 1
            if j + 1 < n and text[j] == "." and _is_digit(text[j + 1]):
                j += 2
                while j < n and _is_digit(text[j]):
                    j += 1
            emit("num", text[i:j])
            i = j
            continue
        if _is_ident_start(c):
            # hyphenated rule-id segment, only directly after `outputs.`
            if prev == ("op", ".") and prev2 == ("ident", "outputs"):
                m = _RID_RE.match(text, i)
                if m:
                    emit("ident", m.group())
                    i = m.end()
                    continue
            j = i + 1
            while j < n and _is_ident_char(text[j]):
                j += 1
            emit("ident", text[i:j])
            i = j
            continue
        if c == "'":
            j = text.find("'", i + 1)
            if j < 0:
                raise DSLSyntaxError(f"unterminated string literal at offset {i}: {text!r}")
            emit("str", text[i + 1:j])
            i = j + 1
            continue
        two = text[i:i + 2]
        if two in ("<=", ">=", "==", "!="):
            emit("op", two)
            i += 2
            continue
        if c == "=" or c == "!":  # bare = or ! outside == / !=
            raise DSLSyntaxError(f"unexpected character {c!r} at offset {i}: {text!r}")
        if c in "<>+*/-().,[]":
            emit("op", c)
            i += 1
            continue
        raise DSLSyntaxError(f"unexpected character {c!r} at offset {i}: {text!r}")
    return toks


# ---------------------------------------------------------------------------
# parser (§2 grammar, recursive descent)
# ---------------------------------------------------------------------------

class _Parser:
    def __init__(self, toks):
        self.toks = toks
        self.i = 0

    # -- token helpers
    def peek(self, k=0):
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else (None, None)

    def next(self):
        tok = self.peek()
        if tok[0] is None:
            raise DSLSyntaxError("unexpected end of expression")
        self.i += 1
        return tok

    def accept_op(self, *ops):
        if self.peek()[0] == "op" and self.peek()[1] in ops:
            tok = self.next()
            return tok[1]
        return None

    def accept_word(self, *words):
        if self.peek()[0] == "ident" and self.peek()[1] in words:
            return self.next()[1]
        return None

    def expect_op(self, op):
        tok = self.peek()
        if tok != ("op", op):
            raise DSLSyntaxError(f"expected {op!r}, got {tok[1]!r} at offset {self.i}")
        self.i += 1

    # -- grammar levels
    def parse(self):
        node = self.or_expr()
        if self.peek()[0] is not None:
            raise DSLSyntaxError(f"unexpected trailing token {self.peek()[1]!r}")
        return node

    def or_expr(self):
        parts = [self.and_expr()]
        while self.accept_word("or"):
            parts.append(self.and_expr())
        return parts[0] if len(parts) == 1 else Or(tuple(parts))

    def and_expr(self):
        parts = [self.not_expr()]
        while self.accept_word("and"):
            parts.append(self.not_expr())
        return parts[0] if len(parts) == 1 else And(tuple(parts))

    def not_expr(self):
        if self.accept_word("not"):
            return Not(self.not_expr())
        return self.cmp_expr()

    def cmp_expr(self):
        left = self.sum_expr()
        op = self.peek()
        if op[0] == "op" and op[1] in _CMP_OPS:
            self.next()
            return Cmp(op[1], left, self.sum_expr())
        if op[0] == "ident" and op[1] == "in":
            self.next()
            tok = self.peek()
            if tok == ("op", "["):
                container = self.list_lit()
            elif tok[0] == "ident" and tok[1] not in _WORDS:
                self.next()
                container = self.path_from(tok[1])
            else:
                raise DSLSyntaxError(f"`in` expects a list or a path, got {tok[1]!r}")
            return In(left, container)
        return left

    def list_lit(self):
        self.expect_op("[")
        items = []
        if self.accept_op("]"):
            return ListLit(tuple(items))
        items.append(self.or_expr())
        while self.accept_op(","):
            items.append(self.or_expr())
        self.expect_op("]")
        return ListLit(tuple(items))

    def sum_expr(self):
        left = self.term()
        while True:
            op = self.accept_op("+", "-")
            if op is None:
                return left
            left = BinOp(op, left, self.term())

    def term(self):
        left = self.unary()
        while True:
            op = self.accept_op("*", "/")
            if op is None:
                return left
            left = BinOp(op, left, self.unary())

    def unary(self):
        if self.accept_op("-"):
            return Neg(self.unary())
        return self.atom()

    def atom(self):
        tok = self.peek()
        kind, value = tok
        if kind == "num":
            self.next()
            return Lit(decimal.Decimal(value))
        if kind == "str":
            self.next()
            return Lit(value)
        if kind == "ident":
            self.next()
            if value == "true":
                return Lit(True)
            if value == "false":
                return Lit(False)
            if value == "null":
                return NullLit()
            if value in ("and", "or", "not", "in"):
                raise DSLSyntaxError(f"keyword {value!r} cannot start an expression")
            if self.peek() == ("op", "("):
                return self.call(value)
            return self.path_from(value)
        if kind == "op" and value == "(":
            self.next()
            inner = self.or_expr()
            self.expect_op(")")
            return inner
        raise DSLSyntaxError(f"unexpected token {value!r} at offset {self.i}")

    def path_from(self, first: str):
        segs = [first]
        while self.peek() == ("op", "."):
            save = self.i
            self.next()
            tok = self.peek()
            if tok[0] == "ident" and tok[1] not in _WORDS:
                segs.append(tok[1])
                self.next()
            else:
                self.i = save
                break
        return Path(tuple(segs))

    # -- calls
    def call(self, name: str):
        if name not in _CALL_ARITY:
            raise DSLSyntaxError(f"unknown function {name}()")
        lo, hi = _CALL_ARITY[name]
        self.next()  # '('
        args = []
        if not self.accept_op(")"):
            args.append(self.or_expr())
            while self.accept_op(","):
                args.append(self.or_expr())
            self.expect_op(")")
        if not lo <= len(args) <= hi:
            raise DSLSyntaxError(
                f"{name}() takes {lo if lo == hi else str(lo) + '..' + str(hi)} args, got {len(args)}"
            )
        if name == "known":
            if not isinstance(args[0], Path):
                raise DSLSyntaxError("known() takes a path")
            return Known(args[0])
        if name == "date":
            arg = args[0]
            if not (isinstance(arg, Lit) and isinstance(arg.value, str)
                    and _ISO_DATE_RE.fullmatch(arg.value)):
                raise DSLSyntaxError("date() takes an ISO date literal, e.g. date('2026-10-15')")
            try:
                return DateLit(date.fromisoformat(arg.value))
            except ValueError as exc:
                raise DSLSyntaxError(f"invalid date literal {arg.value!r}: {exc}") from exc
        if name == "factor":
            period = args[0]
            if not (isinstance(period, Lit) and isinstance(period.value, str)):
                raise DSLSyntaxError("factor() takes a period string literal as first argument")
            return Factor(period.value, args[1])
        if name == "sum_over":
            list_path, var, body = args
            if not isinstance(list_path, Path):
                raise DSLSyntaxError("sum_over() first argument must be a path")
            if not (isinstance(var, Path) and len(var.segs) == 1 and var.segs[0] not in _WORDS):
                raise DSLSyntaxError("sum_over() loop variable must be a bare name")
            return SumOver(list_path, var.segs[0], body)
        if name == "rate":
            field = None
            if self.peek() == ("op", "."):
                save = self.i
                self.next()
                tok = self.peek()
                if tok[0] == "ident" and tok[1] not in _WORDS:
                    field = tok[1]
                    self.next()
                else:
                    self.i = save
            return Rate(args[0], field)
        return Call(name, tuple(args))


def parse(text):
    """Parse a §2 DSL expression. Raises DSLSyntaxError outside the grammar."""
    return _Parser(tokenize(text)).parse()


# ---------------------------------------------------------------------------
# evaluator
# ---------------------------------------------------------------------------

def evaluate(node, env):
    """Kleene evaluation. Returns Decimal | bool | str | date | list | dict | UNKNOWN.
    Arithmetic runs under an explicit decimal context (precision 28, ROUND_HALF_EVEN)."""
    with decimal.localcontext(decimal.Context()):
        return _ev(node, env, [])


def _ev(node, env, loops):
    """loops: list of (var, element, element_path), innermost last; element_path names the element as
    `<list path>[<index>]` so UNKNOWN reads inside sum_over report the BuildingState leaf they came from."""
    t = type(node)
    if t is Lit:
        return node.value
    if t is NullLit:
        return UNKNOWN
    if t is DateLit:
        return node.value
    if t is Path:
        return _read_path(node.segs, env, loops)
    if t is Neg:
        v = _ev(node.operand, env, loops)
        if v is UNKNOWN:
            return UNKNOWN
        if type(v) is not decimal.Decimal:
            raise DSLTypeError(f"unary '-' expects a number, got {_kind(v)}")
        return -v
    if t is Not:
        v = _bool(_ev(node.operand, env, loops))
        return v if v is UNKNOWN else not v
    if t is And:
        saw_unknown = False
        for part in node.parts:
            v = _bool(_ev(part, env, loops))
            if v is UNKNOWN:
                saw_unknown = True
            elif v is False:
                return False  # short-circuit: right operand never read
        return UNKNOWN if saw_unknown else True
    if t is Or:
        saw_unknown = False
        for part in node.parts:
            v = _bool(_ev(part, env, loops))
            if v is UNKNOWN:
                saw_unknown = True
            elif v is True:
                return True
        return UNKNOWN if saw_unknown else False
    if t is BinOp:
        a = _ev(node.left, env, loops)
        b = _ev(node.right, env, loops)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        if type(a) is not decimal.Decimal or type(b) is not decimal.Decimal:
            raise DSLTypeError(f"arithmetic expects numbers, got {_kind(a)} and {_kind(b)}")
        op = node.op
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        return UNKNOWN if b == 0 else a / b  # division by zero -> UNKNOWN (§3a)
    if t is Cmp:
        a = _ev(node.left, env, loops)
        b = _ev(node.right, env, loops)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        return _cmp(node.op, a, b)
    if t is In:
        x = _ev(node.item, env, loops)
        container = node.container
        if type(container) is ListLit:
            values = [_ev(item, env, loops) for item in container.items]
        else:
            values = _read_path(container.segs, env, loops)
        if values is UNKNOWN:
            return UNKNOWN
        if not isinstance(values, list):
            raise DSLTypeError(f"`in` expects a list, got {_kind(values)}")
        if not values:
            return False  # x in [] is FALSE, even for UNKNOWN x
        if x is UNKNOWN:
            return UNKNOWN
        has_unknown = False
        for it in values:
            if it is UNKNOWN or it is None:  # a null list item is UNKNOWN (§3a), never a value that matches nothing (D10)
                has_unknown = True
            elif type(it) is type(x) and it == x:
                return True
        return UNKNOWN if has_unknown else False
    if t is Known:
        return _read_path(node.path.segs, env, loops) is not UNKNOWN
    if t is Call:
        return _call(node.name, node.args, env, loops)
    if t is Rate:
        v = _ev(node.arg, env, loops)
        if v is UNKNOWN:
            return UNKNOWN
        if type(v) is not str:
            raise DSLTypeError(f"rate() expects a rate id string, got {_kind(v)}")
        rec = env.rate(v)
        if rec is UNKNOWN or node.field is None:
            return rec
        if not isinstance(rec, dict):
            return UNKNOWN
        val = rec.get(node.field)
        return UNKNOWN if val is None else val
    if t is Factor:
        v = _ev(node.espm_type, env, loops)
        if v is UNKNOWN:
            return UNKNOWN
        if type(v) is not str:
            raise DSLTypeError(f"factor() expects an ESPM type string, got {_kind(v)}")
        val = env.factor(node.period, v)
        return UNKNOWN if val is None else val
    if t is SumOver:
        lst = _read_path(node.list_path.segs, env, loops)
        if lst is UNKNOWN:
            return UNKNOWN
        if not isinstance(lst, list):
            raise DSLTypeError(f"sum_over() expects a list, got {_kind(lst)}")
        total = decimal.Decimal(0)
        saw_unknown = False
        list_name = _loop_path(node.list_path.segs, loops)
        for i, elem in enumerate(lst):
            loops.append((node.var, elem, f"{list_name}[{i}]"))
            try:
                term = _ev(node.body, env, loops)
            finally:
                loops.pop()
            if term is UNKNOWN:
                saw_unknown = True
            elif type(term) is decimal.Decimal:
                total += term
            else:
                raise DSLTypeError(f"sum_over() body must be a number, got {_kind(term)}")
        return UNKNOWN if saw_unknown else total
    raise TypeError(f"not an AST node: {t.__name__}")


def _call(name, args, env, loops):
    if name == "min" or name == "max":
        vals = [_ev(a, env, loops) for a in args]
        if any(v is UNKNOWN for v in vals):
            return UNKNOWN
        if any(type(v) is not decimal.Decimal for v in vals):
            raise DSLTypeError(f"{name}() expects numbers, got {_kind(vals[0])}")
        return (min if name == "min" else max)(vals)
    if name == "is_true":
        return _ev(args[0], env, loops) is True
    if name == "is_false":
        return _ev(args[0], env, loops) is False
    if name == "coalesce":
        a = _ev(args[0], env, loops)
        return a if a is not UNKNOWN else _ev(args[1], env, loops)  # lazy: b only if a UNKNOWN
    if name == "if":
        c = _bool(_ev(args[0], env, loops))
        if c is UNKNOWN:
            return UNKNOWN  # neither branch is read
        return _ev(args[1] if c else args[2], env, loops)
    if name == "days_between":
        a = _ev(args[0], env, loops)
        b = _ev(args[1], env, loops)
        if a is UNKNOWN or b is UNKNOWN:
            return UNKNOWN
        if type(a) is not date or type(b) is not date:
            raise DSLTypeError(f"days_between() expects dates, got {_kind(a)} and {_kind(b)}")
        return decimal.Decimal((b - a).days)
    if name == "add_days":
        d = _ev(args[0], env, loops)
        n = _ev(args[1], env, loops)
        if d is UNKNOWN or n is UNKNOWN:
            return UNKNOWN
        if type(d) is not date:
            raise DSLTypeError(f"add_days() expects a date, got {_kind(d)}")
        if type(n) is not decimal.Decimal:
            raise DSLTypeError(f"add_days() expects a number of days, got {_kind(n)}")
        if n != n.to_integral_value():
            raise DSLTypeError(f"add_days() needs whole days, got {n}")
        return d + timedelta(days=int(n))
    raise DSLTypeError(f"unknown function {name}()")


def _read_path(segs, env, loops):
    """Loop variables first (innermost first), then env.lookup. Every read that
    yields UNKNOWN appends the dotted path to env.unknown_reads, in read order."""
    dotted = ".".join(segs)
    for name, elem, elem_path in reversed(loops):
        if name != segs[0]:
            continue
        val = elem if len(segs) == 1 else _walk(elem, segs[1:])
        if val is UNKNOWN:
            env.unknown_reads.append(".".join([elem_path, *segs[1:]]))
        return val
    val = env.lookup(tuple(segs))
    if val is UNKNOWN:
        env.unknown_reads.append(dotted)
    return val


def _loop_path(segs, loops):
    """Dotted name of a list path, resolving a leading loop variable to its element path."""
    for name, _elem, elem_path in reversed(loops):
        if name == segs[0]:
            return ".".join([elem_path, *segs[1:]])
    return ".".join(segs)


def _walk(elem, rest):
    """Walk `rest` through nested dicts; missing key, None value or non-dict -> UNKNOWN."""
    cur = elem
    for sg in rest:
        if isinstance(cur, dict) and sg in cur:
            cur = cur[sg]
        else:
            return UNKNOWN
    return UNKNOWN if cur is None else cur


def _bool(v):
    """Operand of and/or/not/if condition: bool or UNKNOWN, nothing else."""
    if v is UNKNOWN or v is True or v is False:
        return v
    raise DSLTypeError(f"expected a boolean, got {_kind(v)}")


def _cmp(op, a, b):
    """Neither side is UNKNOWN. Mixed or unordered kinds are a type error."""
    ta, tb = type(a), type(b)
    if op == "==" or op == "!=":
        if ta is not tb:
            raise DSLTypeError(f"cannot compare {_kind(a)} with {_kind(b)}")
        eq = a == b
        return eq if op == "==" else not eq
    if ta is decimal.Decimal and tb is decimal.Decimal:
        pass  # ordered
    elif ta is date and tb is date:
        pass  # ordered
    else:
        raise DSLTypeError(f"cannot order {_kind(a)} with {_kind(b)}")
    if op == "<":
        return a < b
    if op == "<=":
        return a <= b
    if op == ">":
        return a > b
    return a >= b


def _kind(v):
    if v is UNKNOWN:
        return "UNKNOWN"
    if isinstance(v, bool):
        return "bool"
    if isinstance(v, decimal.Decimal):
        return "number"
    if isinstance(v, str):
        return "string"
    if isinstance(v, date):
        return "date"
    if isinstance(v, list):
        return "list"
    if isinstance(v, dict):
        return "record"
    return type(v).__name__


# ---------------------------------------------------------------------------
# reference environment
# ---------------------------------------------------------------------------

class MapEnv:
    """Reference environment over plain dicts. P3 provides its own environment
    with the same three methods plus `unknown_reads`."""

    def __init__(self, root: dict, rates: dict | None = None, factors: dict | None = None):
        self.root = root
        self.rates = rates
        self.factors = factors
        self.unknown_reads: list[str] = []

    def lookup(self, path: tuple[str, ...]):
        """Walk nested dicts; missing key or None -> UNKNOWN."""
        cur = self.root
        for seg in path:
            if isinstance(cur, dict) and seg in cur:
                cur = cur[seg]
            else:
                return UNKNOWN
        return UNKNOWN if cur is None else cur

    def rate(self, rate_id: str):
        """rates[rate_id] — a dict of typed fields — or UNKNOWN."""
        if self.rates is None:
            return UNKNOWN
        rec = self.rates.get(rate_id)
        return UNKNOWN if rec is None else rec

    def factor(self, period: str, espm_type: str):
        """factors[period][espm_type] or UNKNOWN."""
        if self.factors is None:
            return UNKNOWN
        table = self.factors.get(period)
        if not isinstance(table, dict):
            return UNKNOWN
        val = table.get(espm_type)
        return UNKNOWN if val is None else val
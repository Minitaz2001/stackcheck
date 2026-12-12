"""Excel formula parser, exact evaluator and Z3 translator for decompiled workbooks.

Three layers, one module:

* parse(text) turns a formula string into an AST of plain tuples, built on
  openpyxl.formula.tokenizer.Tokenizer.  ast_json(ast) gives a JSON-safe form.
* load_book(path) reads a workbook twice (formulas and the data_only cached
  values) into a Book.  Session(book, overrides) evaluates cells with exact
  arithmetic: numbers are fractions.Fraction while every step is rational and
  become float only after an irrational step (SQRT of a non-square, LN, PI,
  fractional powers).  Booleans, strings, ranges, arrays and Excel errors
  (XLError) are first-class values.
* translate(book, cell, inputs) symbolically evaluates a cell with chosen input
  cells bound to z3 variables.  Every non-input cell is folded to a constant by
  the concrete evaluator, so the result is a z3 expression over the inputs only.
  translate_full returns the guarded-case form (value, ok, error code).

Workbook files are untrusted data: this module only parses them (openpyxl and
xml.etree on zip members); it never executes anything they contain.
"""
from __future__ import annotations

import datetime as _dt
import math
import re
import sys
import threading
import zipfile
from decimal import Decimal, ROUND_HALF_UP, ROUND_DOWN, ROUND_UP, localcontext
from fractions import Fraction
from xml.etree import ElementTree as ET

from openpyxl.formula.tokenizer import Token, Tokenizer

__all__ = [
    "XLError", "BLANK", "Ref", "Arr", "Unsupported", "parse", "ast_json",
    "ast_functions", "load_book", "Book", "Session", "evaluate", "translate",
    "translate_full", "ZVal", "Sym", "precedents", "inputs_of", "check_book",
    "split_ref", "fmt_ref", "FUNCTIONS", "values_agree", "Z3_SUPPORT", "UNMODELLED",
    "z3_crosscheck", "input_domain", "same_value", "text_to_serial",
]

# ---------------------------------------------------------------------------
# values
# ---------------------------------------------------------------------------

ERROR_CODES = ("#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A",
               "#GETTING_DATA", "#SPILL!", "#CALC!", "#CIRC!")
ERROR_NUM = {c: i + 1 for i, c in enumerate(ERROR_CODES)}


class XLError:
    """An Excel error value (#N/A, #DIV/0!, ...).  Compared by code."""
    __slots__ = ("code",)

    def __init__(self, code):
        self.code = code

    def __eq__(self, other):
        return isinstance(other, XLError) and other.code == self.code

    def __hash__(self):
        return hash(("XLError", self.code))

    def __repr__(self):
        return self.code


NA = XLError("#N/A")
VALUE = XLError("#VALUE!")
REF = XLError("#REF!")
DIV0 = XLError("#DIV/0!")
NUM = XLError("#NUM!")
NAME = XLError("#NAME?")
NULL = XLError("#NULL!")
CIRC = XLError("#CIRC!")
CALC = XLError("#CALC!")


class _Blank:
    """The value of an empty cell (distinct from the empty string)."""
    __slots__ = ()

    def __repr__(self):
        return "BLANK"

    def __bool__(self):
        return False


BLANK = _Blank()


class Ref:
    """A rectangular reference: sheet title plus 1-based inclusive bounds."""
    __slots__ = ("sheet", "r1", "c1", "r2", "c2")

    def __init__(self, sheet, r1, c1, r2, c2):
        self.sheet, self.r1, self.c1, self.r2, self.c2 = sheet, r1, c1, r2, c2

    @property
    def nrows(self):
        return self.r2 - self.r1 + 1

    @property
    def ncols(self):
        return self.c2 - self.c1 + 1

    def key(self):
        return (self.sheet, self.r1, self.c1, self.r2, self.c2)

    def __eq__(self, other):
        return isinstance(other, Ref) and self.key() == other.key()

    def __hash__(self):
        return hash(self.key())

    def __repr__(self):
        return "Ref(%s)" % fmt_ref(self.sheet, self.r1, self.c1, self.r2, self.c2)


class Arr:
    """A 2-D array value (list of rows)."""
    __slots__ = ("rows",)

    def __init__(self, rows):
        self.rows = rows

    @property
    def nrows(self):
        return len(self.rows)

    @property
    def ncols(self):
        return len(self.rows[0]) if self.rows else 0

    def flat(self):
        for row in self.rows:
            yield from row

    def __repr__(self):
        return "Arr(%r)" % (self.rows,)


class Unsupported(Exception):
    """Raised when a formula uses something this module does not implement."""


class _Multi:
    """A union reference (A1:A2,B1:B2); only used as an argument to aggregates."""
    __slots__ = ("refs",)

    def __init__(self, refs):
        self.refs = refs


NUMT = (Fraction, float)
F0 = Fraction(0)
F1 = Fraction(1)

# ---------------------------------------------------------------------------
# addresses
# ---------------------------------------------------------------------------

MAX_ROW = 1048576
MAX_COL = 16384


def col2num(s):
    n = 0
    for ch in s.upper():
        n = n * 26 + ord(ch) - 64
    return n


def num2col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def quote_sheet(sheet):
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", sheet) and not re.fullmatch(r"[A-Za-z]{1,3}\d+", sheet):
        return sheet
    return "'" + sheet.replace("'", "''") + "'"


def fmt_ref(sheet, r1, c1, r2=None, c2=None):
    a = "%s%d" % (num2col(c1), r1)
    if r2 is not None and (r2 != r1 or c2 != c1):
        a += ":%s%d" % (num2col(c2), r2)
    return "%s!%s" % (quote_sheet(sheet), a) if sheet is not None else a


_CELL_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?(\d+)$")


def split_ref(text, default_sheet=None):
    """'Sheet!A1' or "'My Sheet'!A1:B2" -> (sheet, r1, c1, r2, c2)."""
    sheet, addr = default_sheet, text
    i = _bang_index(text)
    if i >= 0:
        sheet = _unquote(text[:i])
        addr = text[i + 1:]
    parts = addr.split(":")
    m1 = _CELL_RE.match(parts[0])
    if not m1:
        raise ValueError("not a cell reference: %r" % text)
    r1, c1 = int(m1.group(2)), col2num(m1.group(1))
    if len(parts) == 2:
        m2 = _CELL_RE.match(parts[1])
        if not m2:
            raise ValueError("not a cell reference: %r" % text)
        r2, c2 = int(m2.group(2)), col2num(m2.group(1))
    else:
        r2, c2 = r1, c1
    return sheet, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2)


def _bang_index(text):
    """Index of the '!' separating a sheet prefix, ignoring quotes/brackets."""
    q = False
    depth = 0
    last = -1
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "'" and depth == 0:
            if q and i + 1 < len(text) and text[i + 1] == "'":
                i += 2
                continue
            q = not q
        elif not q:
            if ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
            elif ch == "!" and depth == 0:
                last = i
                break
        i += 1
    return last


def _unquote(s):
    if len(s) >= 2 and s[0] == "'" and s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------
# AST nodes (tuples):
#   ("num", Fraction, text)     ("str", s)      ("bool", b)     ("err", code)
#   ("ref", sheet|None, ext|None, r1, c1, r2, c2, (ar1, ac1, ar2, ac2), text)
#        r1/r2 None => whole columns; c1/c2 None => whole rows
#   ("name", name, sheet|None)  ("sref", table|None, spec, text)
#   ("fn", NAME, [args])        ("op", op, a, b)   ("neg", a) ("pos", a) ("pct", a)
#   ("arr", [[node...]...])     ("miss",)          ("union", [nodes])

_BIN_PREC = {":": 90, " ": 85, "^": 70, "*": 60, "/": 60, "+": 50, "-": 50, "&": 40,
             "=": 30, "<>": 30, "<": 30, ">": 30, "<=": 30, ">=": 30}
_PREFIX_PREC = 80
_POSTFIX_PREC = 75


class ParseError(Exception):
    pass


_parse_cache = {}


def parse(text):
    """Parse a formula ('=...') into an AST tuple.  Results are cached by text."""
    ast = _parse_cache.get(text)
    if ast is None:
        ast = _Parser(text).parse()
        if len(_parse_cache) < 400000:
            _parse_cache[text] = ast
    return ast


class _Parser:
    def __init__(self, text):
        if not text.startswith("="):
            text = "=" + text
        self.text = text
        toks = Tokenizer(text).items
        out = []
        for i, t in enumerate(toks):
            if t.type == Token.WSPACE:
                # whitespace between two reference-ish tokens is the intersection operator
                prev = out[-1] if out else None
                nxt = toks[i + 1] if i + 1 < len(toks) else None
                if (prev is not None and nxt is not None and _refish_end(prev) and _refish_start(nxt)):
                    out.append(Token(" ", Token.OP_IN))
                continue
            if t.type == Token.FUNC and t.subtype == Token.OPEN and ":" in t.value:
                # 'A1:INDEX(' -> operand A1, operator ':', function INDEX(
                k = t.value.rfind(":")
                out.append(Token(t.value[:k], Token.OPERAND, Token.RANGE))
                out.append(Token(":", Token.OP_IN))
                out.append(Token(t.value[k + 1:], Token.FUNC, Token.OPEN))
                continue
            if t.type == Token.OPERAND and t.subtype == Token.RANGE and t.value.startswith(":") and out:
                out.append(Token(":", Token.OP_IN))
                out.append(Token(t.value[1:], Token.OPERAND, Token.RANGE))
                continue
            out.append(t)
        self.toks = out
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else None

    def next(self):
        t = self.peek()
        self.i += 1
        return t

    def parse(self):
        if not self.toks:
            return ("miss",)
        node = self.expr(0)
        if self.i != len(self.toks):
            raise ParseError("trailing tokens in %r at %d" % (self.text, self.i))
        return node

    def expr(self, min_prec):
        left = self.prefix()
        while True:
            t = self.peek()
            if t is None:
                break
            if t.type == Token.OP_POST:
                if _POSTFIX_PREC < min_prec:
                    break
                self.next()
                left = ("pct", left)
                continue
            if t.type == Token.OP_IN:
                op = t.value
                if op == ",":  # union inside parentheses
                    break
                prec = _BIN_PREC.get(op)
                if prec is None:
                    raise ParseError("unknown operator %r" % op)
                if prec < min_prec:
                    break
                self.next()
                right = self.expr(prec + 1)  # all Excel binary operators are left-associative
                left = ("op", op, left, right)
                continue
            break
        return left

    def prefix(self):
        t = self.next()
        if t is None:
            raise ParseError("unexpected end in %r" % self.text)
        if t.type == Token.OP_PRE:
            operand = self.expr(_PREFIX_PREC)
            return ("neg", operand) if t.value == "-" else ("pos", operand)
        if t.type == Token.OPERAND:
            return self.operand(t)
        if t.type == Token.FUNC and t.subtype == Token.OPEN:
            return self.func(t.value[:-1])
        if t.type == Token.PAREN and t.subtype == Token.OPEN:
            items = [self.expr(0)]
            while True:
                n = self.next()
                if n is None:
                    raise ParseError("unclosed paren in %r" % self.text)
                if n.type == Token.PAREN and n.subtype == Token.CLOSE:
                    break
                if n.type in (Token.OP_IN, Token.SEP) and n.value == ",":
                    items.append(self.expr(0))
                    continue
                raise ParseError("bad token %r in parens of %r" % (n.value, self.text))
            return items[0] if len(items) == 1 else ("union", items)
        if t.type == Token.ARRAY and t.subtype == Token.OPEN:
            return self.array()
        raise ParseError("unexpected token %r (%s) in %r" % (t.value, t.type, self.text))

    def func(self, name):
        uname = name.upper()
        for pre in ("_XLFN._XLWS.", "_XLFN.", "_XLWS."):
            if uname.startswith(pre):
                uname = uname[len(pre):]
        args = []
        t = self.peek()
        if t is not None and t.type == Token.FUNC and t.subtype == Token.CLOSE:
            self.next()
            return ("fn", uname, args)
        while True:
            t = self.peek()
            if t is not None and ((t.type == Token.SEP and t.subtype == Token.ARG) or
                                  (t.type == Token.FUNC and t.subtype == Token.CLOSE)):
                args.append(("miss",))
            else:
                args.append(self.expr(0))
            t = self.next()
            if t is None:
                raise ParseError("unclosed function %s in %r" % (name, self.text))
            if t.type == Token.FUNC and t.subtype == Token.CLOSE:
                break
            if t.type == Token.SEP and t.subtype == Token.ARG:
                continue
            raise ParseError("bad token %r in args of %s in %r" % (t.value, name, self.text))
        return ("fn", uname, args)

    def array(self):
        rows = [[]]
        while True:
            t = self.next()
            if t is None:
                raise ParseError("unclosed array in %r" % self.text)
            if t.type == Token.ARRAY and t.subtype == Token.CLOSE:
                break
            if t.type == Token.SEP:
                if t.subtype == Token.ROW:
                    rows.append([])
                continue
            if t.type == Token.OP_PRE:
                nt = self.next()
                node = self.operand(nt)
                rows[-1].append(("neg", node) if t.value == "-" else node)
                continue
            if t.type == Token.OPERAND:
                rows[-1].append(self.operand(t))
                continue
            raise ParseError("bad token in array constant of %r" % self.text)
        return ("arr", rows)

    def operand(self, t):
        v = t.value
        st = t.subtype
        if st == Token.NUMBER:
            return ("num", Fraction(v), v)
        if st == Token.TEXT:
            return ("str", v[1:-1].replace('""', '"'))
        if st == Token.LOGICAL:
            return ("bool", v.upper() == "TRUE")
        if st == Token.ERROR:
            return ("err", v.upper())
        return parse_reference(v)


def _refish_end(t):
    return ((t.type == Token.OPERAND and t.subtype == Token.RANGE) or
            (t.type in (Token.FUNC, Token.PAREN) and t.subtype == Token.CLOSE))


def _refish_start(t):
    return ((t.type == Token.OPERAND and t.subtype == Token.RANGE) or
            (t.type in (Token.FUNC, Token.PAREN) and t.subtype == Token.OPEN))


_AREA_RE = re.compile(r"^(\$?)([A-Za-z]{1,3})(\$?)(\d+)(?::(\$?)([A-Za-z]{1,3})(\$?)(\d+))?$")
_COLS_RE = re.compile(r"^(\$?)([A-Za-z]{1,3}):(\$?)([A-Za-z]{1,3})$")
_ROWS_RE = re.compile(r"^(\$?)(\d+):(\$?)(\d+)$")


def parse_reference(v):
    """Parse a RANGE operand into a ref / name / structured-ref / error node."""
    text = v
    sheet = None
    ext = None
    i = _bang_index(v)
    if i >= 0:
        sheet = _unquote(v[:i])
        v = v[i + 1:]
        m = re.match(r"^\[(\d+)\](.*)$", sheet)
        if m:
            ext, sheet = int(m.group(1)), m.group(2)
        if ":" in v and _bang_index(v) >= 0:
            # Sheet1!A1:Sheet1!B2
            a, b = v.split(":", 1)
            j = _bang_index(b)
            if j >= 0 and _unquote(b[:j]) == sheet:
                v = a + ":" + b[j + 1:]
    if v.upper() == "#REF!":
        return ("err", "#REF!")
    m = _AREA_RE.match(v)
    if m:
        c1, r1 = col2num(m.group(2)), int(m.group(4))
        if m.group(6):
            c2, r2 = col2num(m.group(6)), int(m.group(8))
            flags = (bool(m.group(3)), bool(m.group(1)), bool(m.group(7)), bool(m.group(5)))
        else:
            c2, r2 = c1, r1
            flags = (bool(m.group(3)), bool(m.group(1))) * 2
        if c1 <= MAX_COL and c2 <= MAX_COL and r1 <= MAX_ROW and r2 <= MAX_ROW:
            return ("ref", sheet, ext, min(r1, r2), min(c1, c2), max(r1, r2), max(c1, c2), flags, text)
    m = _COLS_RE.match(v)
    if m:
        c1, c2 = col2num(m.group(2)), col2num(m.group(4))
        if c1 <= MAX_COL and c2 <= MAX_COL:
            return ("ref", sheet, ext, None, min(c1, c2), None, max(c1, c2),
                    (True, bool(m.group(1)), True, bool(m.group(3))), text)
    m = _ROWS_RE.match(v)
    if m:
        r1, r2 = int(m.group(2)), int(m.group(4))
        return ("ref", sheet, ext, min(r1, r2), None, max(r1, r2), None,
                (bool(m.group(1)), True, bool(m.group(3)), True), text)
    k = v.find("[")
    if k >= 0:
        table = v[:k] or None
        return ("sref", table, parse_sref_spec(v[k:]), text)
    if ext is not None:
        return ("name", v, sheet, ext)
    return ("name", v, sheet)


def _sref_unescape(s):
    out = []
    i = 0
    while i < len(s):
        if s[i] == "'" and i + 1 < len(s):
            out.append(s[i + 1])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def _sref_split_items(inner):
    """Split '[a],[b]:[c]' into ['[a]', '[b]:[c]'] honouring ' escapes."""
    items, depth, cur, i = [], 0, [], 0
    while i < len(inner):
        ch = inner[i]
        if ch == "'" and i + 1 < len(inner):
            cur.append(inner[i:i + 2])
            i += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
        if ch == "," and depth == 0:
            items.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
        i += 1
    if cur:
        items.append("".join(cur).strip())
    return items


def _sref_bracket_parts(item):
    """'[a]:[b]' -> ['a','b'] (escaped text kept raw); '[a]' -> ['a']."""
    parts, i = [], 0
    while i < len(item):
        if item[i] == "[":
            j = i + 1
            buf = []
            while j < len(item):
                if item[j] == "'" and j + 1 < len(item):
                    buf.append(item[j:j + 2])
                    j += 2
                    continue
                if item[j] == "]":
                    break
                buf.append(item[j])
                j += 1
            parts.append("".join(buf))
            i = j + 1
        else:
            i += 1
    return parts


def parse_sref_spec(spec):
    """'[[#This Row],[Col]]' -> {'areas': set, 'cols': (first, last) or None}."""
    assert spec.startswith("[") and spec.endswith("]"), spec
    inner = spec[1:-1]
    areas = set()
    cols = None
    if not inner.strip():
        return {"areas": [], "cols": None}  # Table[] = the data body
    if inner.startswith("@"):
        areas.add("#this row")
        rest = inner[1:].strip()
        if rest.startswith("["):
            parts = _sref_bracket_parts(rest)
        else:
            parts = [rest] if rest else []
        if parts:
            cols = (_sref_unescape(parts[0]), _sref_unescape(parts[-1]))
        return {"areas": sorted(areas), "cols": cols}
    if not inner.startswith("["):
        name = _sref_unescape(inner)
        if inner.startswith("#"):
            areas.add(name.lower())
        else:
            cols = (name, name)
        return {"areas": sorted(areas), "cols": cols}
    for item in _sref_split_items(inner):
        raw = _sref_bracket_parts(item)
        parts = [_sref_unescape(p) for p in raw]
        if not parts:
            continue
        if raw[0].startswith("#"):  # special item; an escaped "'#" is a column name
            areas.add(parts[0].lower())
        elif raw[0].startswith("@"):
            areas.add("#this row")
            cols = (parts[0][1:], parts[-1].lstrip("@"))
        else:
            cols = (parts[0], parts[-1])
    return {"areas": sorted(areas), "cols": cols}


def ast_json(node):
    """JSON-safe nested lists for an AST."""
    k = node[0]
    if k == "num":
        return ["num", node[2]]
    if k in ("str", "bool", "err"):
        return [k, node[1]]
    if k == "ref":
        return ["ref", node[8]]
    if k == "name":
        return ["name", node[1]] + ([node[2]] if node[2] else [])
    if k == "sref":
        return ["sref", node[3]]
    if k == "fn":
        return ["fn", node[1]] + [ast_json(a) for a in node[2]]
    if k == "op":
        return ["op", node[1], ast_json(node[2]), ast_json(node[3])]
    if k in ("neg", "pos", "pct"):
        return [k, ast_json(node[1])]
    if k == "arr":
        return ["arr", [[ast_json(x) for x in row] for row in node[1]]]
    if k == "union":
        return ["union"] + [ast_json(x) for x in node[1]]
    return [k]


def ast_functions(node, acc=None):
    """Set of function names used in an AST."""
    if acc is None:
        acc = set()
    k = node[0]
    if k == "fn":
        acc.add(node[1])
        for a in node[2]:
            ast_functions(a, acc)
    elif k == "op":
        ast_functions(node[2], acc)
        ast_functions(node[3], acc)
    elif k in ("neg", "pos", "pct"):
        ast_functions(node[1], acc)
    elif k == "arr":
        for row in node[1]:
            for x in row:
                ast_functions(x, acc)
    elif k == "union":
        for x in node[1]:
            ast_functions(x, acc)
    return acc


# ---------------------------------------------------------------------------
# workbook loading
# ---------------------------------------------------------------------------

class Formula:
    __slots__ = ("text", "ast", "array_ref", "is_array", "error")

    def __init__(self, text, ast, array_ref=None, is_array=False, error=None):
        self.text, self.ast, self.array_ref, self.is_array, self.error = text, ast, array_ref, is_array, error

    def __repr__(self):
        return "Formula(%r)" % self.text


class Table:
    __slots__ = ("name", "sheet", "r1", "c1", "r2", "c2", "header_rows", "totals_rows", "columns", "colidx")

    def __init__(self, name, sheet, ref, header_rows, totals_rows, columns):
        self.name, self.sheet = name, sheet
        _, self.r1, self.c1, self.r2, self.c2 = split_ref(ref, sheet)
        self.header_rows = header_rows
        self.totals_rows = totals_rows
        self.columns = columns
        self.colidx = {c.lower(): i for i, c in enumerate(columns)}


class SheetData:
    def __init__(self, title, index):
        self.title = title
        self.index = index
        self.cells = {}          # (r, c) -> constant value or Formula
        self.array_members = {}  # (r, c) -> (anchor_r, anchor_c) for non-anchor cells of array ranges
        self.max_row = 0
        self.max_col = 0
        self.hidden_rows = set()
        self.state = "visible"
        self.styles = {}         # (r, c) -> (locked, fill, number_format, style_name)
        self.dims = None
        self.protection = {}
        self.merged = []
        self.validations = []
        self.hidden_cols = set()


def _excel_serial(v, epoch):
    """datetime/date/time/timedelta -> exact Fraction serial."""
    if isinstance(v, _dt.datetime):
        base = _dt.datetime(1899, 12, 30) if epoch.year == 1899 else _dt.datetime(1904, 1, 1)
        d = v - base
        days = Fraction(d.days) + Fraction(d.seconds, 86400) + Fraction(d.microseconds, 86400000000)
        if epoch.year == 1899 and v < _dt.datetime(1900, 3, 1):
            days -= 1
        return days
    if isinstance(v, _dt.date):
        return _excel_serial(_dt.datetime(v.year, v.month, v.day), epoch)
    if isinstance(v, _dt.time):
        return Fraction(v.hour * 3600 + v.minute * 60 + v.second, 86400) + Fraction(v.microsecond, 86400000000)
    if isinstance(v, _dt.timedelta):
        return Fraction(v.days) + Fraction(v.seconds, 86400) + Fraction(v.microseconds, 86400000000)
    raise TypeError(v)


def conv_value(v, data_type, epoch):
    """openpyxl cell value -> evaluator value (None stays None)."""
    if v is None:
        return None
    t = type(v)
    if t is bool:
        return v
    if t is int:
        return Fraction(v)
    if t is float:
        if math.isfinite(v):
            return Fraction(repr(v))
        return NUM
    if t is str:
        if data_type == "e":
            return XLError(v.upper() if v.upper() in ERROR_NUM else v)
        return v
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time, _dt.timedelta)):
        return _excel_serial(v, epoch)
    return str(v)


def _fill_str(fill):
    try:
        if fill is None or fill.fill_type in (None, "none"):
            return None
        c = fill.fgColor if fill.fill_type == "solid" else (fill.fgColor or fill.start_color)
        if c is None:
            return None
        if c.type == "rgb" and isinstance(c.rgb, str):
            return c.rgb.upper()
        if c.type == "theme":
            return "theme:%d%s" % (c.theme, (":%+.3f" % c.tint) if c.tint else "")
        if c.type == "indexed":
            return "indexed:%d" % c.indexed
    except Exception:
        return None
    return None


NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
NS_X14 = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/main"
NS_XM = "http://schemas.microsoft.com/office/excel/2006/main"
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


def _sheet_paths(zf):
    """sheet title -> zip member path, from workbook.xml + rels."""
    wb = ET.fromstring(zf.read("xl/workbook.xml"))
    rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
    rmap = {}
    for r in rels:
        tgt = r.get("Target")
        if tgt.startswith("/"):
            tgt = tgt[1:]
        elif not tgt.startswith("xl/"):
            tgt = "xl/" + tgt
        rmap[r.get("Id")] = tgt
    out = {}
    sheets = wb.find("{%s}sheets" % NS_MAIN)
    for s in sheets:
        out[s.get("name")] = rmap.get(s.get("{%s}id" % NS_R))
    return out


def read_validations(path):
    """Data validations per sheet, both the classic and the x14 (extLst) kind.

    Returns {sheet: [{"type", "operator", "formula1", "formula2", "sqref", "source",
    "allow_blank"}]}.  openpyxl drops the x14 kind, which is where cross-sheet
    list sources usually live, so the sheet XML is streamed with iterparse.
    """
    out = {}
    tag_classic = "{%s}dataValidation" % NS_MAIN
    tag_x14 = "{%s}dataValidation" % NS_X14
    with zipfile.ZipFile(path) as zf:
        for title, member in _sheet_paths(zf).items():
            if not member:
                continue
            try:
                fh = zf.open(member)
            except KeyError:
                continue
            dvs = []
            with fh:
                for _evt, el in ET.iterparse(fh, events=("end",)):
                    tag = el.tag
                    if tag == tag_classic:
                        f1 = el.find("{%s}formula1" % NS_MAIN)
                        f2 = el.find("{%s}formula2" % NS_MAIN)
                        dvs.append({"type": el.get("type", "any"), "operator": el.get("operator"),
                                    "formula1": f1.text if f1 is not None else None,
                                    "formula2": f2.text if f2 is not None else None,
                                    "sqref": el.get("sqref", ""), "source": "classic",
                                    "allow_blank": el.get("allowBlank") in ("1", "true")})
                        el.clear()
                    elif tag == tag_x14:
                        def fx(name):
                            e = el.find("{%s}%s/{%s}f" % (NS_X14, name, NS_XM))
                            return e.text if e is not None else None
                        sq = el.find("{%s}sqref" % NS_XM)
                        dvs.append({"type": el.get("type", "any"), "operator": el.get("operator"),
                                    "formula1": fx("formula1"), "formula2": fx("formula2"),
                                    "sqref": sq.text if sq is not None else "", "source": "x14",
                                    "allow_blank": el.get("allowBlank") in ("1", "true")})
                        el.clear()
                    elif tag == "{%s}row" % NS_MAIN:
                        el.clear()  # sheetData rows are not needed here; keep memory flat
            if dvs:
                out[title] = dvs
    return out


def sqref_ranges(sqref):
    """'A1 B2:C3' -> [(r1, c1, r2, c2), ...]."""
    out = []
    for part in (sqref or "").split():
        try:
            _, r1, c1, r2, c2 = split_ref(part)
            out.append((r1, c1, r2, c2))
        except ValueError:
            m = _COLS_RE.match(part)
            if m:
                out.append((1, col2num(m.group(2)), MAX_ROW, col2num(m.group(4))))
    return out


class Book:
    """In-memory workbook: constants, parsed formulas, cached values, metadata."""

    def __init__(self):
        self.path = None
        self.sheets = {}          # title -> SheetData
        self.sheet_order = []
        self._lower = {}          # lower title -> title
        self.cache = {}           # (sheet, r, c) -> cached value (evaluator form)
        self.cache_raw_type = {}  # (sheet, r, c) -> openpyxl data_type of cached value
        self.names = {}           # lower name -> (text, ast)
        self.local_names = {}     # sheet -> {lower name: (text, ast)}
        self.tables = {}          # lower name -> Table
        self.tables_by_sheet = {}
        self.ext = {}             # (ext_idx, lower sheet) -> {(r, c): value}
        self.ext_books = {}       # ext_idx -> target
        self.ext_sheet_names = {} # ext_idx -> [sheet names]
        self.epoch = _dt.datetime(1899, 12, 30)
        self.properties = {}
        self.calc = {}
        self.parse_errors = []

    def sheet_title(self, name):
        if name in self.sheets:
            return name
        t = self._lower.get(name.lower())
        if t is None:
            raise KeyError("no sheet %r" % name)
        return t

    def cell_key(self, ref):
        """'Sheet!A1' -> (sheet, r, c)."""
        sheet, r1, c1, _, _ = split_ref(ref) if isinstance(ref, str) else ref
        return (self.sheet_title(sheet), r1, c1)

    def raw(self, sheet, r, c):
        return self.sheets[sheet].cells.get((r, c))

    def is_formula(self, sheet, r, c):
        return isinstance(self.sheets[sheet].cells.get((r, c)), Formula) or (r, c) in self.sheets[sheet].array_members

    def formula_cells(self):
        for title in self.sheet_order:
            sd = self.sheets[title]
            for (r, c), v in sd.cells.items():
                if isinstance(v, Formula):
                    yield title, r, c
            for (r, c) in sd.array_members:
                yield title, r, c

    def cached(self, ref):
        return self.cache.get(self.cell_key(ref))

    def find_table_at(self, sheet, r, c):
        for t in self.tables_by_sheet.get(sheet, ()):
            if t.r1 <= r <= t.r2 and t.c1 <= c <= t.c2:
                return t
        return None


def load_book(path, styles=True):
    """Load a workbook into a Book (two openpyxl passes: formulas and cached values)."""
    import warnings
    import openpyxl
    from openpyxl.worksheet.formula import ArrayFormula, DataTableFormula

    book = Book()
    book.path = str(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wb = openpyxl.load_workbook(path, data_only=False)
    book.epoch = wb.epoch
    p = wb.properties
    book.properties = {k: (str(getattr(p, k)) if getattr(p, k, None) is not None else None)
                       for k in ("title", "subject", "creator", "lastModifiedBy", "created", "modified",
                                 "category", "keywords", "description", "version", "revision")}
    try:
        cp = wb.calculation
        book.calc = {"calcMode": cp.calcMode, "fullCalcOnLoad": cp.fullCalcOnLoad, "iterate": cp.iterate,
                     "iterateCount": cp.iterateCount, "iterateDelta": cp.iterateDelta, "calcId": cp.calcId}
    except Exception:
        book.calc = {}
    for idx, ws in enumerate(wb.worksheets):
        sd = SheetData(ws.title, idx)
        book.sheets[ws.title] = sd
        book.sheet_order.append(ws.title)
        book._lower[ws.title.lower()] = ws.title
        sd.state = ws.sheet_state
        sd.dims = ws.dimensions
        pr = ws.protection
        sd.protection = {"sheet": bool(pr.sheet), "password_set": bool(pr.password),
                         "selectLockedCells": bool(pr.selectLockedCells),
                         "selectUnlockedCells": bool(pr.selectUnlockedCells),
                         "formatCells": bool(pr.formatCells), "insertRows": bool(pr.insertRows)}
        sd.merged = [str(m) for m in ws.merged_cells.ranges]
        for r, dim in ws.row_dimensions.items():
            if dim.hidden:
                sd.hidden_rows.add(r)
        for k, dim in ws.column_dimensions.items():
            if dim.hidden:
                try:
                    lo, hi = dim.min or col2num(k), dim.max or col2num(k)
                    sd.hidden_cols.update(range(lo, hi + 1))
                except Exception:
                    pass
        for name, dn in ws.defined_names.items():
            book.local_names.setdefault(ws.title, {})[name.lower()] = [dn.attr_text, None, name]
        for tname, tbl in dict.items(ws.tables):  # TableList.items() yields (name, ref) only
            try:
                cols = [c.name for c in tbl.tableColumns]
                t = Table(tbl.displayName or tname, ws.title, tbl.ref,
                          tbl.headerRowCount if tbl.headerRowCount is not None else 1,
                          tbl.totalsRowCount or 0, cols)
                book.tables[t.name.lower()] = t
                book.tables_by_sheet.setdefault(ws.title, []).append(t)
            except Exception as e:  # pragma: no cover
                book.parse_errors.append(("table", ws.title, tname, repr(e)))
        for (r, c), cell in ws._cells.items():
            v = cell.value
            if styles:
                try:
                    st = (bool(cell.protection.locked), _fill_str(cell.fill), cell.number_format,
                          cell.style if cell.style != "Normal" else None)
                except Exception:
                    st = (True, None, "General", None)
                if st != (True, None, "General", None):
                    sd.styles[(r, c)] = st
            if v is None:
                continue
            if r > sd.max_row:
                sd.max_row = r
            if c > sd.max_col:
                sd.max_col = c
            if isinstance(v, ArrayFormula):
                text = v.text
                try:
                    _, ar1, ac1, ar2, ac2 = split_ref(v.ref)
                except Exception:
                    ar1, ac1, ar2, ac2 = r, c, r, c
                sd.cells[(r, c)] = _mk_formula(book, ws.title, r, c, text, (ar1, ac1, ar2, ac2), True)
                for rr in range(ar1, ar2 + 1):
                    for cc in range(ac1, ac2 + 1):
                        if (rr, cc) != (r, c):
                            sd.array_members[(rr, cc)] = (r, c)
            elif isinstance(v, DataTableFormula):
                sd.cells[(r, c)] = Formula("{TABLE}", ("fn", "TABLE", []), None, False, "data table")
            elif isinstance(v, str) and cell.data_type == "f":
                sd.cells[(r, c)] = _mk_formula(book, ws.title, r, c, v, None, False)
            else:
                sd.cells[(r, c)] = conv_value(v, cell.data_type, book.epoch)
        # array member cells hold cached spill values in the formula load; they are formula outputs
        for k in sd.array_members:
            if k in sd.cells and not isinstance(sd.cells[k], Formula):
                del sd.cells[k]
    for name, dn in wb.defined_names.items():
        if dn.localSheetId is not None:
            try:
                book.local_names.setdefault(wb.worksheets[dn.localSheetId].title, {})[name.lower()] = [dn.attr_text, None, name]
                continue
            except IndexError:
                pass
        book.names[name.lower()] = [dn.attr_text, None, name]
    for i, link in enumerate(getattr(wb, "_external_links", []) or [], start=1):
        try:
            eb = link.externalBook
            book.ext_books[i] = getattr(getattr(link, "file_link", None), "Target", None)
            names = [x if isinstance(x, str) else x.val for x in (eb.sheetNames.sheetName if eb.sheetNames else [])]
            book.ext_sheet_names[i] = names
            if eb.sheetDataSet is not None:
                for sdset in eb.sheetDataSet.sheetData:
                    sname = names[sdset.sheetId].lower() if sdset.sheetId < len(names) else str(sdset.sheetId)
                    store = book.ext.setdefault((i, sname), {})
                    for row in sdset.row or []:
                        for cell in row.cell or []:
                            _, rr, cc, _, _ = split_ref(cell.r)
                            val = cell.v
                            if val is None:
                                continue
                            if cell.t == "e":
                                store[(rr, cc)] = XLError(val)
                            elif cell.t == "str" or cell.t == "s":
                                store[(rr, cc)] = val
                            elif cell.t == "b":
                                store[(rr, cc)] = val in ("1", "true", True)
                            else:
                                try:
                                    store[(rr, cc)] = Fraction(val)
                                except Exception:
                                    store[(rr, cc)] = val
        except Exception as e:
            book.parse_errors.append(("extlink", i, repr(e)))
    del wb
    # cached values
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wbv = openpyxl.load_workbook(path, data_only=True, read_only=True)
    for ws in wbv.worksheets:
        title = ws.title
        sd = book.sheets[title]
        for row in ws.iter_rows():
            for cell in row:
                v = getattr(cell, "value", None)
                if v is None:
                    continue
                r, c = cell.row, cell.column
                if isinstance(sd.cells.get((r, c)), Formula) or (r, c) in sd.array_members:
                    book.cache[(title, r, c)] = conv_value(v, cell.data_type, book.epoch)
    wbv.close()
    try:
        vals = read_validations(path)
        for title, dvs in vals.items():
            if title in book.sheets:
                book.sheets[title].validations = dvs
    except Exception as e:
        book.parse_errors.append(("validations", repr(e)))
    return book


def _mk_formula(book, sheet, r, c, text, array_ref, is_array):
    try:
        ast = parse(text)
        return Formula(text, ast, array_ref, is_array)
    except Exception as e:
        book.parse_errors.append((sheet, fmt_ref(None, r, c), text[:200], repr(e)))
        return Formula(text, None, array_ref, is_array, "parse error: %r" % (e,))


# ---------------------------------------------------------------------------
# coercions
# ---------------------------------------------------------------------------

_NUM_TEXT_RE = re.compile(r"^\s*[-+]?(\d+(\.\d*)?|\.\d+)([eE][-+]?\d+)?\s*$")


def text_to_num(s):
    """Excel's text -> number coercion for arithmetic.  Returns None if not numeric."""
    t = s.strip()
    if not t:
        return None
    pct = False
    if t.endswith("%"):
        pct, t = True, t[:-1].strip()
    t2 = t.replace(",", "") if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+(\.\d*)?", t) else t
    neg = False
    if t2.startswith("(") and t2.endswith(")"):
        neg, t2 = True, t2[1:-1]
    if t2.startswith("$"):
        t2 = t2[1:]
    if _NUM_TEXT_RE.match(t2):
        v = Fraction(t2.strip())
        if neg:
            v = -v
        return v / 100 if pct else v
    if not pct and not neg:
        return text_to_serial(t)
    return None


_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                          "sep", "oct", "nov", "dec"))}
_TIME_RE = re.compile(r"^(\d{1,2})(?::(\d{1,2}))?(?::(\d{1,2}(?:\.\d+)?))?\s*([ap]m?)?$", re.I)
_DATE_NUM_RE = re.compile(r"^(\d{1,4})[/-](\d{1,2})[/-](\d{1,4})$")
_DATE_DMY_RE = re.compile(r"^(\d{1,2})[- ]([a-z]{3,9})[- ,]+(\d{2,4})$", re.I)
_DATE_MDY_RE = re.compile(r"^([a-z]{3,9})[- ](\d{1,2}),?[- ]+(\d{2,4})$", re.I)
_DATE_MY_RE = re.compile(r"^([a-z]{3,9})[- ](\d{4})$", re.I)


def _year2(y, ndigits):
    if ndigits <= 2:
        return 2000 + y if y < 30 else 1900 + y
    return y


def _date_serial(y, m, d):
    """Excel 1900-system serial of a calendar date (with the 1900 leap-year bug), or None."""
    try:
        dt = _dt.date(y, m, d)
    except ValueError:
        if (y, m, d) == (1900, 2, 29):
            return Fraction(60)
        return None
    if y < 1900 or y > 9999:
        return None
    n = (dt - _dt.date(1899, 12, 30)).days
    if dt < _dt.date(1900, 3, 1):
        n -= 1
    return Fraction(n)


def _month_no(s):
    s = s.lower()
    if len(s) >= 3 and s[:3] in _MONTHS:
        full = ("january", "february", "march", "april", "may", "june", "july", "august",
                "september", "october", "november", "december")[_MONTHS[s[:3]] - 1]
        if full.startswith(s) or s == "sept":
            return _MONTHS[s[:3]]
    return None


def _time_frac(t):
    m = _TIME_RE.match(t.strip())
    if not m or (m.group(2) is None and m.group(4) is None):
        return None
    h = int(m.group(1))
    mi = int(m.group(2) or 0)
    sec = Fraction(m.group(3)) if m.group(3) else F0
    ap = (m.group(4) or "").lower()
    if ap:
        if not 1 <= h <= 12:
            return None
        h = h % 12 + (12 if ap.startswith("p") else 0)
    if mi > 59 or sec >= 60:
        return None
    return (Fraction(h * 3600 + mi * 60) + sec) / 86400


def _date_part(d):
    m = _DATE_NUM_RE.match(d)
    if m:
        a, b, c = m.group(1), m.group(2), m.group(3)
        if len(a) == 4:          # yyyy/m/d
            return _date_serial(int(a), int(b), int(c))
        if len(c) in (1, 2, 4):  # m/d/yy(yy), en-US order
            return _date_serial(_year2(int(c), len(c)), int(a), int(b))
        return None
    m = _DATE_DMY_RE.match(d)
    if m:
        mo = _month_no(m.group(2))
        return None if mo is None else _date_serial(_year2(int(m.group(3)), len(m.group(3))), mo, int(m.group(1)))
    m = _DATE_MDY_RE.match(d)
    if m:
        mo = _month_no(m.group(1))
        return None if mo is None else _date_serial(_year2(int(m.group(3)), len(m.group(3))), mo, int(m.group(2)))
    m = _DATE_MY_RE.match(d)
    if m:
        mo = _month_no(m.group(1))
        return None if mo is None else _date_serial(int(m.group(2)), mo, 1)
    return None


def text_to_serial(t):
    """en-US date/time text -> Excel serial (Fraction), as Excel coerces it in arithmetic; else None.

    Accepts m/d/yyyy, m/d/yy, yyyy-m-d, d-Mon-yyyy, Mon d, yyyy, Mon yyyy, each optionally
    followed by a time, and a bare time (h:mm[:ss][ AM/PM], h AM).  Dates without a year
    (which Excel completes with the current year) are not converted.
    """
    t = t.strip()
    if not t or len(t) > 40:
        return None
    tf = _time_frac(t)
    if tf is not None:
        return tf
    d = _date_part(t)
    if d is not None:
        return d
    # date followed by a time
    for k in range(len(t) - 1, 0, -1):
        if t[k] == " ":
            d = _date_part(t[:k].strip())
            if d is not None:
                tf = _time_frac(t[k + 1:])
                if tf is not None:
                    return d + tf
    return None


def to_num(v):
    """Coerce a scalar to a number for arithmetic; returns number or XLError."""
    t = type(v)
    if t is Fraction or t is float:
        return v
    if t is bool:
        return F1 if v else F0
    if v is BLANK:
        return F0
    if t is str:
        n = text_to_num(v)
        return VALUE if n is None else n
    if t is XLError:
        return v
    return VALUE


def to_bool(v):
    t = type(v)
    if t is bool:
        return v
    if t is Fraction or t is float:
        return v != 0
    if v is BLANK:
        return False
    if t is str:
        u = v.strip().upper()
        if u == "TRUE":
            return True
        if u == "FALSE":
            return False
        return VALUE
    if t is XLError:
        return v
    return VALUE


def _dec(x, prec=40):
    """Decimal view of a number: floats via repr (Excel-like), Fractions exactly to prec digits."""
    if type(x) is float:
        return Decimal(repr(x))
    with localcontext() as ctx:
        ctx.prec = prec
        return Decimal(x.numerator) / Decimal(x.denominator)


def num_to_text(x):
    """Excel's number -> text conversion (General format, up to 15 significant digits)."""
    if x == 0:
        return "0"
    with localcontext() as ctx:
        ctx.prec = 15
        d = +_dec(x)
    if d == 0:
        return "0"
    ad = abs(d)
    if Decimal("1e-10") <= ad < Decimal("1e15"):
        s = format(d, "f")
        if "." in s:
            s = s.rstrip("0").rstrip(".")
        return s
    s = format(d, "E")
    mant, exp = s.split("E")
    if "." in mant:
        mant = mant.rstrip("0").rstrip(".")
    e = int(exp)
    return "%sE%s%02d" % (mant, "+" if e >= 0 else "-", abs(e))


def to_text(v):
    t = type(v)
    if t is str:
        return v
    if t is Fraction or t is float:
        return num_to_text(v)
    if t is bool:
        return "TRUE" if v else "FALSE"
    if v is BLANK:
        return ""
    if t is XLError:
        return v
    return VALUE


def _round15(x):
    with localcontext() as ctx:
        ctx.prec = 15
        return +_dec(x)


def compare(a, b):
    """Excel comparison: returns -1/0/1 or XLError.  Types order number < text < logical."""
    ta, tb = type(a), type(b)
    if ta is XLError:
        return a
    if tb is XLError:
        return b
    if a is BLANK:
        a = F0 if tb in NUMT else ("" if tb is str else (False if tb is bool else F0))
        ta = type(a)
    if b is BLANK:
        b = F0 if ta in NUMT else ("" if ta is str else (False if ta is bool else F0))
        tb = type(b)
    ra = 0 if ta in NUMT else (1 if ta is str else 2)
    rb = 0 if tb in NUMT else (1 if tb is str else 2)
    if ra != rb:
        return -1 if ra < rb else 1
    if ra == 0:
        if (ta is float or tb is float) and a != b:
            da, db = _round15(a), _round15(b)
            return 0 if da == db else (-1 if da < db else 1)
        return 0 if a == b else (-1 if a < b else 1)
    if ra == 1:
        la, lb = a.lower(), b.lower()
        return 0 if la == lb else (-1 if la < lb else 1)
    return 0 if a == b else (-1 if a < b else 1)


# ---------------------------------------------------------------------------
# evaluation
# ---------------------------------------------------------------------------

class Ctx:
    __slots__ = ("s", "sheet", "row", "col", "arr", "env")

    def __init__(self, s, sheet, row, col, arr, env=None):
        self.s, self.sheet, self.row, self.col, self.arr, self.env = s, sheet, row, col, arr, env

    def with_arr(self, arr):
        if arr == self.arr:
            return self
        return Ctx(self.s, self.sheet, self.row, self.col, arr, self.env)


_MISSING = object()


class Session:
    """One evaluation pass.  overrides: {'Sheet!A1': value} replace cell contents.

    Values in overrides may be Python numbers/str/bool (converted), BLANK, XLError,
    or Sym (symbolic, used by translate()).  Cell results are memoised per session.
    """

    def __init__(self, book, overrides=None, today=None, volatile_cache=False, use_cache_for=None):
        self.book = book
        self.memo = {t: {} for t in book.sheets}
        self.overrides = {}
        for k, v in (overrides or {}).items():
            sheet, r, c = book.cell_key(k) if isinstance(k, str) else k
            self.overrides[(sheet, r, c)] = _py_to_value(v)
        self.today = today
        self.volatile_cache = volatile_cache   # TODAY/NOW cells return their cached value
        self.use_cache_for = use_cache_for     # callable(sheet, r, c) -> bool: read cache instead of evaluating
        self.in_progress = set()
        self.circular = set()
        self.unsupported = {}                  # cell -> message
        self.vectors = {}                      # range key -> flat list of values
        self.match_index = {}
        self.order = []                        # completion order of evaluated formula cells
        self.notes = set()                     # translator notes (unmodelled regions)

    # -- cell access ---------------------------------------------------
    def get(self, sheet, r, c):
        memo = self.memo[sheet]
        v = memo.get((r, c), _MISSING)
        if v is not _MISSING:
            return v
        key = (sheet, r, c)
        if key in self.overrides:
            v = self.overrides[key]
            memo[(r, c)] = v
            return v
        sd = self.book.sheets[sheet]
        raw = sd.cells.get((r, c))
        if raw is None:
            anc = sd.array_members.get((r, c))
            if anc is None:
                return BLANK
            if self.use_cache_for is not None and self.use_cache_for(sheet, r, c):
                v = _cache_value(self.book, key)
            else:
                arr = self.array_result(sheet, anc[0], anc[1])
                v = _array_member(arr, r - anc[0], c - anc[1], sd.cells[anc].array_ref)
            memo[(r, c)] = v
            self.order.append(key)
            return v
        if type(raw) is not Formula:
            return raw
        if self.use_cache_for is not None and self.use_cache_for(sheet, r, c):
            v = _cache_value(self.book, key)
            memo[(r, c)] = v
            return v
        if raw.array_ref is not None and (raw.array_ref[0] != raw.array_ref[2] or raw.array_ref[1] != raw.array_ref[3]):
            arr = self.array_result(sheet, r, c)
            v = _array_member(arr, 0, 0, raw.array_ref)
        else:
            v = self.eval_formula(sheet, r, c, raw)
            if type(v) is Arr:
                v = v.rows[0][0] if v.rows and v.rows[0] else VALUE
            if v is BLANK:
                v = F0
        memo[(r, c)] = v
        self.order.append(key)
        return v

    def array_result(self, sheet, r, c):
        key = ("__arr__", r, c)
        memo = self.memo[sheet]
        v = memo.get(key, _MISSING)
        if v is not _MISSING:
            return v
        raw = self.book.sheets[sheet].cells[(r, c)]
        v = self.eval_formula(sheet, r, c, raw)
        if type(v) is not Arr:
            v = Arr([[v]])
        v = Arr([[F0 if x is BLANK else x for x in row] for row in v.rows])
        memo[key] = v
        return v

    def eval_formula(self, sheet, r, c, f):
        key = (sheet, r, c)
        if f.ast is None:
            self.unsupported[key] = f.error or "no ast"
            raise Unsupported(f.error or "no ast")
        if key in self.in_progress:
            self.circular.add(key)
            return CIRC
        if self.volatile_cache and _is_volatile(f.ast):
            cv = self.book.cache.get(key)
            if cv is not None:
                return cv
        self.in_progress.add(key)
        try:
            ctx = Ctx(self, sheet, r, c, f.is_array)
            v = ev(f.ast, ctx)
            if type(v) is Ref:
                v = deref_final(v, ctx)
            elif type(v) is _Multi:
                v = VALUE
            return v
        finally:
            self.in_progress.discard(key)

    def value(self, ref):
        sheet, r, c = self.book.cell_key(ref)
        return run_deep(self.get, sheet, r, c)

    # -- ranges --------------------------------------------------------
    def ref_bounds(self, ref):
        sd = self.book.sheets[ref.sheet]
        r2 = min(ref.r2, max(sd.max_row, ref.r1))
        c2 = min(ref.c2, max(sd.max_col, ref.c1))
        return ref.r1, ref.c1, r2, c2

    def ref_rows(self, ref):
        """List of rows (lists) of values in the reference (bounded to the used range)."""
        r1, c1, r2, c2 = self.ref_bounds(ref)
        get = self.get
        sh = ref.sheet
        return [[get(sh, r, c) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]

    def ref_flat(self, ref):
        k = ref.key()
        v = self.vectors.get(k)
        if v is None:
            r1, c1, r2, c2 = self.ref_bounds(ref)
            get = self.get
            sh = ref.sheet
            v = [get(sh, r, c) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)]
            if not any(type(x) is Sym for x in v):
                self.vectors[k] = v
        return v

    def to_arr(self, ref):
        """Materialise a reference as an Arr with its full declared shape."""
        rows = self.ref_rows(ref)
        nr, nc = ref.nrows, ref.ncols
        if nr > len(rows) or (rows and nc > len(rows[0])):
            if nr * nc > 5_000_000:
                raise Unsupported("array too large")
            full = []
            for i in range(nr):
                src = rows[i] if i < len(rows) else []
                full.append([src[j] if j < len(src) else BLANK for j in range(nc)])
            rows = full
        return Arr(rows)


def _cache_value(book, key):
    v = book.cache.get(key)
    if v is None:
        return BLANK if key not in book.cache else v
    return v


def _array_member(arr, i, j, aref):
    nr, nc = arr.nrows, arr.ncols
    if nr == 1 and nc == 1:
        return arr.rows[0][0]
    ii = 0 if nr == 1 else i
    jj = 0 if nc == 1 else j
    if ii >= nr or jj >= nc:
        return NA
    return arr.rows[ii][jj]


def _py_to_value(v):
    if isinstance(v, bool) or v is BLANK or isinstance(v, (XLError, Sym, Fraction, str)):
        return v
    if isinstance(v, int):
        return Fraction(v)
    if isinstance(v, float):
        return Fraction(repr(v)) if math.isfinite(v) else NUM
    if isinstance(v, Decimal):
        return Fraction(v)
    if v is None:
        return BLANK
    return v


_VOLATILE = {"TODAY", "NOW", "RAND", "RANDBETWEEN", "INDIRECT"}


def _is_volatile(ast):
    return bool(ast_functions(ast) & {"TODAY", "NOW", "RAND", "RANDBETWEEN"})


_deep_lock = threading.Lock()


def run_deep(fn, *args, **kw):
    """Run fn in a thread with a large stack (deep dependency chains recurse)."""
    if getattr(threading.current_thread(), "_xlsx_deep", False):
        return fn(*args, **kw)
    res = {}

    def target():
        threading.current_thread()._xlsx_deep = True
        try:
            res["v"] = fn(*args, **kw)
        except BaseException as e:  # noqa
            res["e"] = e

    with _deep_lock:
        old = threading.stack_size()
        try:
            threading.stack_size(512 * 1024 * 1024)
        except (ValueError, RuntimeError):
            threading.stack_size(64 * 1024 * 1024)
        oldlim = sys.getrecursionlimit()
        sys.setrecursionlimit(max(oldlim, 400000))
        try:
            t = threading.Thread(target=target)
            t.start()
        finally:
            threading.stack_size(old)
    t.join()
    if "e" in res:
        raise res["e"]
    return res["v"]


# ---- reference helpers ------------------------------------------------------

def implicit_intersect(ref, ctx):
    if ref.r1 == ref.r2 and ref.c1 == ref.c2:
        return ctx.s.get(ref.sheet, ref.r1, ref.c1)
    if ref.c1 == ref.c2 and ref.r1 <= ctx.row <= ref.r2:
        return ctx.s.get(ref.sheet, ctx.row, ref.c1)
    if ref.r1 == ref.r2 and ref.c1 <= ctx.col <= ref.c2:
        return ctx.s.get(ref.sheet, ref.r1, ctx.col)
    return VALUE


def deref_final(ref, ctx):
    if ctx.arr:
        if ref.r1 == ref.r2 and ref.c1 == ref.c2:
            return ctx.s.get(ref.sheet, ref.r1, ref.c1)
        return ctx.s.to_arr(ref)
    return implicit_intersect(ref, ctx)


def sval(v, ctx):
    """Value for a scalar (liftable) position: refs intersect or become arrays."""
    if type(v) is Ref:
        if v.r1 == v.r2 and v.c1 == v.c2:
            return ctx.s.get(v.sheet, v.r1, v.c1)
        if ctx.arr:
            return ctx.s.to_arr(v)
        return implicit_intersect(v, ctx)
    if type(v) is _Multi:
        return VALUE
    return v


def sym_branch(node, ctx):
    """Value of a branch picked by a symbolic condition (IF/IFS/CHOOSE/SWITCH/IFERROR).

    A multi-cell range branch outside array context is ambiguous symbolically: the
    concrete result is a reference whose use (implicit intersection or a range argument
    of SUM, MATCH, ...) depends on the caller, so it is refused rather than guessed.
    """
    v = ev(node, ctx)
    if type(v) is Ref and not ctx.arr and not (v.r1 == v.r2 and v.c1 == v.c2):
        raise Unsupported("symbolic choice between multi-cell ranges")
    return sval(v, ctx)


def as_arr(v, ctx):
    """Value for an array position (always an Arr)."""
    if type(v) is Ref:
        return ctx.s.to_arr(v)
    if type(v) is Arr:
        return v
    if type(v) is _Multi:
        raise Unsupported("union reference as array")
    return Arr([[v]])


def _elem(a, i, j):
    nr = len(a.rows)
    nc = len(a.rows[0]) if nr else 0
    ii = 0 if nr == 1 else i
    jj = 0 if nc == 1 else j
    if ii >= nr or jj >= nc:
        return NA
    return a.rows[ii][jj]


def lift(fn, args):
    """Apply a scalar function elementwise over any Arr arguments (Excel broadcasting)."""
    arrs = [a for a in args if type(a) is Arr]
    if not arrs:
        return fn(*args)
    R = max(a.nrows for a in arrs)
    C = max(a.ncols for a in arrs)
    out = []
    for i in range(R):
        row = []
        for j in range(C):
            row.append(fn(*[_elem(a, i, j) if type(a) is Arr else a for a in args]))
        out.append(row)
    return Arr(out)


def iter_vals(v, ctx):
    """Yield (value, direct) for aggregate arguments; refs and arrays are not direct."""
    t = type(v)
    if t is Ref:
        for x in ctx.s.ref_flat(v):
            yield x, False
    elif t is Arr:
        for x in v.flat():
            yield x, False
    elif t is _Multi:
        for r in v.refs:
            for x in ctx.s.ref_flat(r):
                yield x, False
    else:
        yield v, True


# ---- AST evaluation ----------------------------------------------------------

def ev(node, ctx):
    k = node[0]
    f = _EV.get(k)
    if f is None:
        raise Unsupported("node %s" % k)
    return f(node, ctx)


def _ev_num(node, ctx):
    return node[1]


def _ev_lit(node, ctx):
    return node[1]


def _ev_err(node, ctx):
    return XLError(node[1])


def _ev_miss(node, ctx):
    return BLANK


def _ev_ref(node, ctx):
    _, sheet, ext, r1, c1, r2, c2, flags, text = node
    book = ctx.s.book
    if ext is not None:
        store = book.ext.get((ext, (sheet or "").lower()))
        if store is None:
            return REF
        if r1 is None or c1 is None:
            raise Unsupported("whole-row/column external reference")
        rows = [[store.get((r, c), BLANK) for c in range(c1, c2 + 1)] for r in range(r1, r2 + 1)]
        return rows[0][0] if len(rows) == 1 and len(rows[0]) == 1 else Arr(rows)
    if sheet is None:
        sheet = ctx.sheet
    else:
        try:
            sheet = book.sheet_title(sheet)
        except KeyError:
            return REF
    if r1 is None:
        sd = book.sheets[sheet]
        r1, r2 = 1, max(sd.max_row, 1)
    if c1 is None:
        sd = book.sheets[sheet]
        c1, c2 = 1, max(sd.max_col, 1)
    return Ref(sheet, r1, c1, r2, c2)


def _parse_name_text(text):
    t = text.strip()
    if not t.startswith("="):
        t = "=" + t
    return parse(t)


def resolve_name(book, name, sheet, ext=None):
    """(text, ast) of a defined name visible from sheet, or None."""
    if ext is not None:
        return None
    ln = name.lower()
    loc = book.local_names.get(sheet)
    ent = None
    if loc is not None:
        ent = loc.get(ln)
    if ent is None:
        ent = book.names.get(ln)
    if ent is None:
        return None
    if ent[1] is None:
        try:
            ent[1] = _parse_name_text(ent[0])
        except Exception as e:
            ent[1] = ("err", "#NAME?")
    return ent


def _ev_name(node, ctx):
    name = node[1]
    if ctx.env is not None:
        ln = name.lower()
        if ln in ctx.env:
            return ctx.env[ln]
    book = ctx.s.book
    scope_sheet = ctx.sheet
    if len(node) > 2 and node[2]:
        try:
            scope_sheet = book.sheet_title(node[2])
        except KeyError:
            return REF
    ent = resolve_name(book, name, scope_sheet, node[3] if len(node) > 3 else None)
    if ent is None:
        t = book.tables.get(name.lower())
        if t is not None:
            return _sref_resolve(book, t, {"areas": [], "cols": None}, ctx)
        if name.upper() in ("TRUE", "FALSE"):
            return name.upper() == "TRUE"
        return NAME
    return ev(ent[1], ctx)


def _sref_resolve(book, t, spec, ctx):
    areas = set(spec["areas"]) or {"#data"}
    hr, tr = t.header_rows, t.totals_rows
    data_r1 = t.r1 + hr
    data_r2 = t.r2 - tr
    if "#all" in areas:
        r1, r2 = t.r1, t.r2
    elif "#this row" in areas:
        if not (data_r1 <= ctx.row <= data_r2):
            return VALUE
        r1 = r2 = ctx.row
    else:
        rows = []
        if "#headers" in areas:
            if hr == 0:
                return REF
            rows += [t.r1, t.r1 + hr - 1]
        if "#data" in areas:
            rows += [data_r1, data_r2]
        if "#totals" in areas:
            if tr == 0:
                return REF
            rows += [t.r2 - tr + 1, t.r2]
        if not rows:
            rows = [data_r1, data_r2]
        r1, r2 = min(rows), max(rows)
    if spec["cols"] is None:
        c1, c2 = t.c1, t.c2
    else:
        a, b = spec["cols"]
        ia = t.colidx.get(a.lower())
        ib = t.colidx.get(b.lower())
        if ia is None or ib is None:
            return REF
        c1, c2 = t.c1 + min(ia, ib), t.c1 + max(ia, ib)
    if r2 < r1:
        return REF
    return Ref(t.sheet, r1, c1, r2, c2)


def _ev_sref(node, ctx):
    book = ctx.s.book
    tname = node[1]
    if tname is None:
        t = book.find_table_at(ctx.sheet, ctx.row, ctx.col)
    else:
        t = book.tables.get(tname.lower())
    if t is None:
        return REF
    return _sref_resolve(book, t, node[2], ctx)


def _ev_arr(node, ctx):
    rows = []
    for row in node[1]:
        rows.append([sval(ev(x, ctx), ctx) for x in row])
    return Arr(rows)


def _ev_union(node, ctx):
    refs = []
    for x in node[1]:
        v = ev(x, ctx)
        if type(v) is not Ref:
            return VALUE
        refs.append(v)
    return _Multi(refs)


def _ev_neg(node, ctx):
    v = sval(ev(node[1], ctx), ctx)
    return lift(_neg, [v])


def _neg(v):
    if type(v) is Sym:
        return sym_arith("-", Sym.const(F0), v)
    n = to_num(v)
    return n if type(n) is XLError else -n


def _ev_pos(node, ctx):
    return ev(node[1], ctx)


def _ev_pct(node, ctx):
    v = sval(ev(node[1], ctx), ctx)
    return lift(lambda x: arith("/", x, Fraction(100)), [v])


def arith(op, a, b):
    if type(a) is Sym or type(b) is Sym:
        return sym_arith(op, a, b)
    x = to_num(a)
    if type(x) is XLError:
        return x
    y = to_num(b)
    if type(y) is XLError:
        return y
    try:
        if op == "+":
            r = x + y
        elif op == "-":
            r = x - y
        elif op == "*":
            r = x * y
        elif op == "/":
            if y == 0:
                return DIV0
            r = x / y
        elif op == "^":
            return power(x, y)
        else:
            raise Unsupported(op)
    except OverflowError:
        return NUM
    if type(r) is float and not math.isfinite(r):
        return NUM
    return r


def power(x, y):
    if x == 0 and y == 0:
        return NUM
    if x == 0 and y < 0:
        return DIV0
    try:
        if type(y) is Fraction and y.denominator == 1 and type(x) is Fraction:
            if abs(y.numerator) > 4096:
                return float(x) ** float(y)
            return x ** y.numerator
        if x < 0:
            if type(y) is Fraction and y.denominator == 1:
                return float(x) ** int(y)
            return NUM
        if type(x) is Fraction and type(y) is Fraction and y.denominator == 2:
            s = _exact_sqrt(x)
            if s is not None and abs(y.numerator) <= 4096:
                return s ** y.numerator
        r = float(x) ** float(y)
        if not math.isfinite(r):
            return NUM
        return r
    except (OverflowError, ZeroDivisionError):
        return NUM


def _exact_sqrt(x):
    if x < 0:
        return None
    n, d = x.numerator, x.denominator
    rn, rd = math.isqrt(n), math.isqrt(d)
    if rn * rn == n and rd * rd == d:
        return Fraction(rn, rd)
    return None


def concat_op(a, b):
    if type(a) is Sym or type(b) is Sym:
        return sym_concat(a, b)
    x = to_text(a)
    if type(x) is XLError:
        return x
    y = to_text(b)
    if type(y) is XLError:
        return y
    return x + y


_CMP = {"=": lambda c: c == 0, "<>": lambda c: c != 0, "<": lambda c: c < 0, ">": lambda c: c > 0,
        "<=": lambda c: c <= 0, ">=": lambda c: c >= 0}


def cmp_op(op, a, b):
    if type(a) is Sym or type(b) is Sym:
        return sym_compare(op, a, b)
    c = compare(a, b)
    if type(c) is XLError:
        return c
    return _CMP[op](c)


def _ev_op(node, ctx):
    op = node[1]
    if op == ":":
        a = ev(node[2], ctx)
        b = ev(node[3], ctx)
        if type(a) is Sym or type(b) is Sym:
            raise Unsupported("range built from a symbolic reference")
        if type(a) is not Ref or type(b) is not Ref:
            return REF if (type(a) is XLError or type(b) is XLError) else VALUE
        if a.sheet != b.sheet:
            return REF
        return Ref(a.sheet, min(a.r1, b.r1), min(a.c1, b.c1), max(a.r2, b.r2), max(a.c2, b.c2))
    if op == " ":
        a = ev(node[2], ctx)
        b = ev(node[3], ctx)
        if type(a) is Sym or type(b) is Sym:
            raise Unsupported("intersection with a symbolic reference")
        if type(a) is not Ref or type(b) is not Ref or a.sheet != b.sheet:
            return VALUE
        r1, c1, r2, c2 = max(a.r1, b.r1), max(a.c1, b.c1), min(a.r2, b.r2), min(a.c2, b.c2)
        if r1 > r2 or c1 > c2:
            return NULL
        return Ref(a.sheet, r1, c1, r2, c2)
    a = sval(ev(node[2], ctx), ctx)
    b = sval(ev(node[3], ctx), ctx)
    if op in _CMP:
        return lift(lambda x, y: cmp_op(op, x, y), [a, b])
    if op == "&":
        return lift(concat_op, [a, b])
    return lift(lambda x, y: arith(op, x, y), [a, b])


def _ev_fn(node, ctx):
    name = node[1]
    spec = FUNCTIONS.get(name)
    if spec is None:
        raise Unsupported("function %s" % name)
    return spec(ctx, node[2])


_EV = {"num": _ev_num, "str": _ev_lit, "bool": _ev_lit, "err": _ev_err, "miss": _ev_miss,
       "ref": _ev_ref, "name": _ev_name, "sref": _ev_sref, "arr": _ev_arr, "neg": _ev_neg,
       "pos": _ev_pos, "pct": _ev_pct, "op": _ev_op, "fn": _ev_fn, "union": _ev_union}


# ---------------------------------------------------------------------------
# functions
# ---------------------------------------------------------------------------

FUNCTIONS = {}


def register(name, lazy=False):
    """lazy=True: impl(ctx, arg_nodes).  Otherwise impl(ctx, *evaluated_args)."""
    def deco(fn):
        if lazy:
            FUNCTIONS[name] = fn
        else:
            def wrapper(ctx, nodes, fn=fn):
                return fn(ctx, *[ev(n, ctx) for n in nodes])
            wrapper.__name__ = fn.__name__
            FUNCTIONS[name] = wrapper
        return fn
    return deco


def scalar_fn(name, nmin, nmax, defaults=()):
    """Liftable scalar function: impl(*scalars).  Missing optional args get defaults."""
    def deco(fn):
        def wrapper(ctx, nodes, fn=fn):
            if not (nmin <= len(nodes) <= nmax):
                return VALUE
            args = [sval(ev(n, ctx), ctx) for n in nodes]
            for i in range(len(args), nmax):
                if i - nmin < len(defaults):
                    args.append(defaults[i - nmin])
            for i, n in enumerate(nodes):
                if n[0] == "miss" and i >= nmin and i - nmin < len(defaults):
                    args[i] = defaults[i - nmin]
            return lift(fn, args)
        FUNCTIONS[name] = wrapper
        return fn
    return deco


def _first_err(*vals):
    for v in vals:
        if type(v) is XLError:
            return v
    return None


# ---- logical ---------------------------------------------------------------

@register("IF", lazy=True)
def fn_if(ctx, nodes):
    if not 1 <= len(nodes) <= 3:
        return VALUE
    c = sval(ev(nodes[0], ctx), ctx)
    if type(c) is Sym:
        return sym_if(ctx, c, nodes)
    if type(c) is Arr:
        a = sval(ev(nodes[1], ctx), ctx) if len(nodes) > 1 else True
        b = sval(ev(nodes[2], ctx), ctx) if len(nodes) > 2 else False
        if len(nodes) > 1 and nodes[1][0] == "miss":
            a = F0
        if len(nodes) > 2 and nodes[2][0] == "miss":
            b = F0

        def pick(cv, x, y):
            if type(cv) is Sym:
                return sym_if_values(cv, x, y)
            bv = to_bool(cv)
            if type(bv) is XLError:
                return bv
            return x if bv else y
        return lift(pick, [c, a, b])
    bv = to_bool(c)
    if type(bv) is XLError:
        return bv
    if bv:
        if len(nodes) < 2:
            return True
        if nodes[1][0] == "miss":
            return F0
        return ev(nodes[1], ctx)
    if len(nodes) < 3:
        return False
    if nodes[2][0] == "miss":
        return F0
    return ev(nodes[2], ctx)


@register("IFS", lazy=True)
def fn_ifs(ctx, nodes):
    if len(nodes) < 2 or len(nodes) % 2:
        return VALUE
    conds = []
    for i in range(0, len(nodes), 2):
        c = sval(ev(nodes[i], ctx), ctx)
        if type(c) is Sym or type(c) is Arr:
            conds.append((c, nodes[i + 1]))
            rest = [(None, nodes[j], nodes[j + 1]) for j in range(i + 2, len(nodes), 2)]
            return _ifs_symbolic(ctx, conds, rest)
        bv = to_bool(c)
        if type(bv) is XLError:
            return bv
        if bv:
            return ev(nodes[i + 1], ctx)
    return NA


def _ifs_symbolic(ctx, conds, rest):
    # rewrite IFS as nested IF from the first non-concrete condition on
    c, vnode = conds[-1]
    then = sym_branch(vnode, ctx) if type(c) is Sym else sval(ev(vnode, ctx), ctx)
    if rest:
        _, cn, vn = rest[0]
        sub = ("fn", "IFS", [x for r in rest for x in (r[1], r[2])])
        other = sval(ev(sub, ctx), ctx)
    else:
        other = NA
    if type(c) is Arr:
        return lift(lambda cv, x, y: (x if to_bool(cv) is True else (y if to_bool(cv) is False else to_bool(cv))) if type(cv) is not Sym else sym_if_values(cv, x, y), [c, then, other])
    return sym_if_values(c, then, other)


@register("IFERROR", lazy=True)
def fn_iferror(ctx, nodes):
    if len(nodes) != 2:
        return VALUE
    v = sval(ev(nodes[0], ctx), ctx)
    if type(v) is Arr:
        alt = None
        out = []
        for row in v.rows:
            orow = []
            for x in row:
                if type(x) is XLError:
                    if alt is None:
                        alt = sval(ev(nodes[1], ctx), ctx)
                        if alt is BLANK:
                            alt = F0
                    orow.append(alt if type(alt) is not Arr else _elem(alt, 0, 0))
                elif type(x) is Sym:
                    if alt is None:
                        alt = sval(ev(nodes[1], ctx), ctx)
                    orow.append(sym_iferror(x, alt, na_only=False))
                else:
                    orow.append(x)
            out.append(orow)
        return Arr(out)
    if type(v) is Sym:
        alt = sym_branch(nodes[1], ctx)
        return sym_iferror(v, alt, na_only=False)
    if type(v) is XLError:
        alt = ev(nodes[1], ctx)
        if alt is BLANK:
            return F0
        return alt
    if v is BLANK:
        return F0
    return v


@register("IFNA", lazy=True)
def fn_ifna(ctx, nodes):
    if len(nodes) != 2:
        return VALUE
    v = sval(ev(nodes[0], ctx), ctx)
    if type(v) is Arr:
        alt = sval(ev(nodes[1], ctx), ctx)
        return lift(lambda x, a: (sym_iferror(x, a, na_only=True) if type(x) is Sym else
                                  ((F0 if a is BLANK else a) if (type(x) is XLError and x.code == "#N/A") else x)), [v, alt])
    if type(v) is Sym:
        return sym_iferror(v, sym_branch(nodes[1], ctx), na_only=True)
    if type(v) is XLError and v.code == "#N/A":
        alt = ev(nodes[1], ctx)
        return F0 if alt is BLANK else alt
    return F0 if v is BLANK else v


@register("SWITCH", lazy=True)
def fn_switch(ctx, nodes):
    if len(nodes) < 3:
        return VALUE
    x = sval(ev(nodes[0], ctx), ctx)
    if type(x) is XLError:
        return x
    pairs = nodes[1:]
    default = None
    if len(pairs) % 2:
        default = pairs[-1]
        pairs = pairs[:-1]
    if type(x) is Sym or type(x) is Arr:
        # nested IF(x=v1, r1, IF(x=v2, r2, ... default))
        br = (lambda n: sym_branch(n, ctx)) if type(x) is Sym else (lambda n: sval(ev(n, ctx), ctx))
        tail = br(default) if default is not None else NA
        for i in range(len(pairs) - 2, -1, -2):
            v = sval(ev(pairs[i], ctx), ctx)
            r = br(pairs[i + 1])
            cond = lift(lambda a, b: cmp_op("=", a, b), [x, v])
            tail = lift(lambda cv, a, b: sym_if_values(cv, a, b) if type(cv) is Sym else
                        (cv if type(cv) is XLError else (a if cv else b)), [cond, r, tail])
        return tail
    for i in range(0, len(pairs), 2):
        v = sval(ev(pairs[i], ctx), ctx)
        if type(v) is XLError:
            return v
        if type(v) is Sym:
            raise Unsupported("SWITCH with symbolic case value")
        if compare(x, v) == 0 and type(x) == type(v) or (type(x) in NUMT and type(v) in NUMT and x == v):
            return ev(pairs[i + 1], ctx)
    if default is not None:
        return ev(default, ctx)
    return NA


@register("CHOOSE", lazy=True)
def fn_choose(ctx, nodes):
    if len(nodes) < 2:
        return VALUE
    i = sval(ev(nodes[0], ctx), ctx)
    if type(i) is Sym:
        opts = [sym_branch(n, ctx) for n in nodes[1:]]
        return sym_choose(i, opts)
    if type(i) is Arr:
        opts = [sval(ev(n, ctx), ctx) for n in nodes[1:]]

        def pick(iv, *o):
            n = to_num(iv)
            if type(n) is XLError:
                return n
            k = math.floor(n)
            if not 1 <= k <= len(o):
                return VALUE
            return o[k - 1]
        return lift(pick, [i] + opts)
    n = to_num(i)
    if type(n) is XLError:
        return n
    k = math.floor(n)
    if not 1 <= k <= len(nodes) - 1:
        return VALUE
    return ev(nodes[k], ctx)


def _logical_fold(ctx, args, is_and):
    found = False
    acc = True if is_and else False
    syms = []
    for a in args:
        if type(a) in (Ref, Arr, _Multi):
            for x, _ in iter_vals(a, ctx):
                if type(x) is XLError:
                    return x
                if type(x) is Sym:
                    syms.append(x)
                    found = True
                    continue
                if type(x) is bool or type(x) in NUMT:
                    found = True
                    b = bool(x)
                    acc = (acc and b) if is_and else (acc or b)
        else:
            if a is BLANK:
                continue
            if type(a) is Sym:
                syms.append(a)
                found = True
                continue
            b = to_bool(a)
            if type(b) is XLError:
                return b
            found = True
            acc = (acc and b) if is_and else (acc or b)
    if not found:
        return VALUE
    if syms:
        return sym_logical(acc, syms, is_and)
    return acc


@register("AND")
def fn_and(ctx, *args):
    return _logical_fold(ctx, args, True)


@register("OR")
def fn_or(ctx, *args):
    return _logical_fold(ctx, args, False)


@scalar_fn("NOT", 1, 1)
def fn_not(v):
    if type(v) is Sym:
        return sym_not(v)
    b = to_bool(v)
    return b if type(b) is XLError else (not b)


@register("TRUE")
def fn_true(ctx):
    return True


@register("FALSE")
def fn_false(ctx):
    return False


# ---- information -----------------------------------------------------------

def _is_fn(name, pred, sym_kind):
    @scalar_fn(name, 1, 1)
    def f(v):
        if type(v) is Sym:
            return sym_is(v, sym_kind)
        return pred(v)
    return f


_is_fn("ISERROR", lambda v: type(v) is XLError, "error")
_is_fn("ISERR", lambda v: type(v) is XLError and v.code != "#N/A", "err")
_is_fn("ISNA", lambda v: type(v) is XLError and v.code == "#N/A", "na")
_is_fn("ISNUMBER", lambda v: type(v) in NUMT, "num")
_is_fn("ISTEXT", lambda v: type(v) is str, "str")
_is_fn("ISNONTEXT", lambda v: type(v) is not str, "nonstr")
_is_fn("ISLOGICAL", lambda v: type(v) is bool, "bool")
_is_fn("ISBLANK", lambda v: v is BLANK, "blank")


@register("NA")
def fn_na(ctx):
    return NA


# ---- math ------------------------------------------------------------------

def _num_fn(name, f, nmin=1, nmax=1, defaults=(), sym=None):
    @scalar_fn(name, nmin, nmax, defaults)
    def g(*args):
        if any(type(a) is Sym for a in args):
            if sym is None:
                raise Unsupported("%s of a symbolic value" % name)
            return sym(*args)
        ns = [to_num(a) for a in args]
        e = _first_err(*ns)
        if e:
            return e
        try:
            return f(*ns)
        except (OverflowError, ValueError):
            return NUM
    return g


def _abs(x):
    return abs(x)


def _sqrt(x):
    if x < 0:
        return NUM
    if type(x) is Fraction:
        s = _exact_sqrt(x)
        if s is not None:
            return s
    return math.sqrt(x)


def _ln(x):
    if x <= 0:
        return NUM
    if x == 1:
        return F0
    return math.log(x)


def _exp(x):
    if x == 0:
        return F1
    return math.exp(x)


def _log10(x):
    if x <= 0:
        return NUM
    if type(x) is Fraction and x.denominator == 1:
        n = x.numerator
        k = len(str(n)) - 1
        if 10 ** k == n:
            return Fraction(k)
    return math.log10(x)


def _int(x):
    return Fraction(math.floor(x))


def _sign(x):
    return Fraction((x > 0) - (x < 0))


def _mod(a, b):
    if b == 0:
        return DIV0
    return a - b * math.floor(a / b)


def _round_dec(x, digits, mode):
    """Round half away from zero (mode ROUND_HALF_UP on |x|), up (away) or down (toward zero)."""
    d = to_num(digits)
    if type(d) is XLError:
        return d
    d = int(math.trunc(d))
    if type(x) is Fraction:
        scale = Fraction(10) ** d
        s = x * scale
        sgn = -1 if s < 0 else 1
        a = abs(s)
        if mode == "half":
            q = math.floor(a + Fraction(1, 2))
        elif mode == "up":
            q = math.ceil(a)
        else:
            q = math.floor(a)
        return Fraction(sgn * q) / scale
    dx = Decimal(repr(x))
    with localcontext() as c:
        c.prec = 60
        rounding = {"half": ROUND_HALF_UP, "up": ROUND_UP, "down": ROUND_DOWN}[mode]
        q = dx.scaleb(d).quantize(Decimal(1), rounding=rounding).scaleb(-d)
    return Fraction(q)


def _round(x, d):
    return _round_dec(x, d, "half")


def _roundup(x, d):
    return _round_dec(x, d, "up")


def _rounddown(x, d):
    return _round_dec(x, d, "down")


def _trunc(x, d=F0):
    return _round_dec(x, d, "down")


def _ceiling(x, sig=F1):
    if sig == 0:
        return F0
    if x > 0 and sig < 0:
        return NUM
    return Fraction(math.ceil(Fraction(x) / Fraction(sig))) * Fraction(sig)


def _floor(x, sig=F1):
    if sig == 0:
        return DIV0
    if x > 0 and sig < 0:
        return NUM
    return Fraction(math.floor(Fraction(x) / Fraction(sig))) * Fraction(sig)


def _pi():
    return math.pi


_num_fn("ABS", _abs, sym=lambda x: sym_abs(x))
_num_fn("SQRT", _sqrt, sym=lambda x: sym_sqrt(x))
_num_fn("LN", _ln)
_num_fn("EXP", _exp)
_num_fn("LOG10", _log10)
_num_fn("INT", _int, sym=lambda x: sym_floor(x))
_num_fn("SIGN", _sign, sym=lambda x: sym_sign(x))
_num_fn("MOD", _mod, 2, 2, sym=lambda a, b: sym_mod(a, b))
_num_fn("ROUND", _round, 2, 2, sym=lambda x, d: sym_round(x, d, "half"))
_num_fn("ROUNDUP", _roundup, 2, 2, sym=lambda x, d: sym_round(x, d, "up"))
_num_fn("ROUNDDOWN", _rounddown, 2, 2, sym=lambda x, d: sym_round(x, d, "down"))
_num_fn("TRUNC", _trunc, 1, 2, (F0,), sym=lambda x, d=F0: sym_round(x, d, "down"))
_num_fn("CEILING", _ceiling, 2, 2, sym=lambda x, sig: sym_ceil_floor(x, sig, True))
_num_fn("FLOOR", _floor, 2, 2, sym=lambda x, sig: sym_ceil_floor(x, sig, False))
_num_fn("POWER", lambda a, b: power(a, b), 2, 2, sym=lambda a, b: sym_arith("^", a, b))


@register("PI")
def fn_pi(ctx):
    return math.pi


@scalar_fn("LOG", 1, 2, (Fraction(10),))
def fn_log(x, base):
    x, base = to_num(x), to_num(base)
    e = _first_err(x, base)
    if e:
        return e
    if x <= 0 or base <= 0 or base == 1:
        return NUM
    return math.log(x) / math.log(base)


# ---- aggregates --------------------------------------------------------------

def _agg_numbers(ctx, args, direct_text=True):
    """Collect numbers per Excel aggregate rules.  Returns (list, error|None, syms)."""
    nums = []
    syms = []
    for a in args:
        for v, direct in iter_vals(a, ctx):
            t = type(v)
            if t is Fraction or t is float:
                nums.append(v)
            elif t is XLError:
                return nums, v, syms
            elif t is Sym:
                syms.append((v, direct))
            elif direct:
                if t is bool:
                    nums.append(F1 if v else F0)
                elif t is str:
                    n = text_to_num(v)
                    if n is None:
                        return nums, VALUE, syms
                    nums.append(n)
    return nums, None, syms


def _sum(nums):
    acc = F0
    for x in nums:
        acc = acc + x
    return acc


@register("SUM")
def fn_sum(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    total = _sum(nums)
    if syms:
        return sym_sum(total, syms)
    return total


@register("MIN")
def fn_min(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    if syms:
        return sym_minmax(nums, syms, is_max=False)
    return min(nums) if nums else F0


@register("MAX")
def fn_max(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    if syms:
        return sym_minmax(nums, syms, is_max=True)
    return max(nums) if nums else F0


@register("AVERAGE")
def fn_average(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    if syms:
        return sym_average(nums, syms)
    if not nums:
        return DIV0
    return _sum(nums) / len(nums)


@register("PRODUCT")
def fn_product(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    if syms:
        raise Unsupported("PRODUCT of symbolic values")
    p = F1
    for x in nums:
        p = p * x
    return p if nums else F0


@register("COUNT")
def fn_count(ctx, *args):
    n = 0
    for a in args:
        for v, direct in iter_vals(a, ctx):
            t = type(v)
            if t is Sym:
                raise Unsupported("COUNT of symbolic values")
            if t in NUMT:
                n += 1
            elif direct and (t is bool or (t is str and text_to_num(v) is not None)):
                n += 1
    return Fraction(n)


@register("COUNTA")
def fn_counta(ctx, *args):
    n = 0
    for a in args:
        for v, direct in iter_vals(a, ctx):
            if type(v) is Sym:
                raise Unsupported("COUNTA of symbolic values")
            if v is not BLANK:
                n += 1
    return Fraction(n)


@register("COUNTBLANK")
def fn_countblank(ctx, rng):
    if type(rng) is not Ref:
        return VALUE
    n = 0
    for v in ctx.s.ref_flat(rng):
        if type(v) is Sym:
            raise Unsupported("COUNTBLANK of symbolic values")
        if v is BLANK or v == "":
            n += 1
    # cells beyond the used range are blank too
    r1, c1, r2, c2 = ctx.s.ref_bounds(rng)
    n += rng.nrows * rng.ncols - (r2 - r1 + 1) * (c2 - c1 + 1)
    return Fraction(n)


@register("SUMPRODUCT", lazy=True)
def fn_sumproduct(ctx, nodes):
    actx = ctx.with_arr(True)
    arrs = []
    for n in nodes:
        v = ev(n, actx)
        if type(v) is XLError:
            return v
        arrs.append(as_arr(v, actx))
    if not arrs:
        return VALUE
    nr, nc = arrs[0].nrows, arrs[0].ncols
    for a in arrs:
        if a.nrows != nr or a.ncols != nc:
            return VALUE
    total = F0
    syms = []
    for i in range(nr):
        for j in range(nc):
            p = F1
            psym = None
            for a in arrs:
                x = a.rows[i][j]
                t = type(x)
                if t is XLError:
                    return x
                if t is Sym:
                    psym = x if psym is None else sym_arith("*", psym, x, sumproduct=True)
                    continue
                if t is Fraction or t is float:
                    p = p * x
                else:
                    p = F0
            if psym is not None:
                syms.append(sym_arith("*", psym, p, sumproduct=True))
            else:
                total = total + p
    if syms:
        return sym_sum(total, [(s, False) for s in syms])
    return total


# ---- criteria functions ------------------------------------------------------

_WILD_CACHE = {}


def _wild_regex(pat):
    r = _WILD_CACHE.get(pat)
    if r is None:
        out = []
        i = 0
        while i < len(pat):
            ch = pat[i]
            if ch == "~" and i + 1 < len(pat) and pat[i + 1] in "*?~":
                out.append(re.escape(pat[i + 1]))
                i += 2
                continue
            if ch == "*":
                out.append(".*")
            elif ch == "?":
                out.append(".")
            else:
                out.append(re.escape(ch))
            i += 1
        r = re.compile("^" + "".join(out) + "$", re.S | re.I)
        _WILD_CACHE[pat] = r
    return r


def _has_wild(s):
    return "*" in s or "?" in s


def make_criteria(crit):
    """Excel criteria (COUNTIF etc.) -> predicate(value) -> bool."""
    t = type(crit)
    if t is Sym:
        raise Unsupported("symbolic criteria")
    if t is XLError:
        return lambda v, e=crit: type(v) is XLError and v == e
    if t in NUMT:
        return lambda v, c=crit: (type(v) in NUMT and v == c) or (type(v) is str and text_to_num(v) == c)
    if t is bool:
        return lambda v, c=crit: type(v) is bool and v == c
    if crit is BLANK:
        crit = ""
    s = crit
    op = "="
    for o in ("<=", ">=", "<>", "=", "<", ">"):
        if s.startswith(o):
            op, s = o, s[len(o):]
            break
    explicit = s != crit
    if s == "":
        if op == "=":
            if explicit:
                return lambda v: v is BLANK
            return lambda v: v is BLANK or v == ""
        if op == "<>":
            return lambda v: not (v is BLANK)
        return lambda v: False
    n = text_to_num(s)
    if n is not None:
        if op == "=":
            return lambda v, c=n: type(v) in NUMT and v == c or (type(v) is str and text_to_num(v) == c)
        if op == "<>":
            return lambda v, c=n: not (type(v) in NUMT and v == c)
        cmpf = _CMP[op]
        return lambda v, c=n, f=cmpf: type(v) in NUMT and f(compare(v, c))
    u = s.upper()
    if u in ("TRUE", "FALSE"):
        b = u == "TRUE"
        if op == "=":
            return lambda v, b=b: type(v) is bool and v == b
        if op == "<>":
            return lambda v, b=b: not (type(v) is bool and v == b)
        cmpf = _CMP[op]
        return lambda v, b=b, f=cmpf: type(v) is bool and f(compare(v, b))
    if u in ERROR_NUM:
        e = XLError(u)
        if op == "=":
            return lambda v, e=e: v == e
        return lambda v, e=e: v != e
    if op in ("=", "<>"):
        if _has_wild(s):
            rx = _wild_regex(s)
            m = lambda v, rx=rx: type(v) is str and rx.match(v) is not None
        else:
            ls = s.lower()
            m = lambda v, ls=ls: type(v) is str and v.lower() == ls
        if op == "=":
            return m
        return lambda v, m=m: not m(v)
    cmpf = _CMP[op]
    return lambda v, s=s, f=cmpf: type(v) is str and f(compare(v, s))


def sym_crit(crit, v):
    """z3 Bool: symbolic cell value v satisfies the constant COUNTIF-style criterion crit."""
    z3 = _Z()
    pred = make_criteria(crit)
    acc = z3.BoolVal(False)
    for g, k, p in _lift_cases(v):
        c = _concrete(k, p)
        if c is not _MISSING:
            hit = z3.BoolVal(bool(pred(c)))
        else:
            hit = _sym_crit_case(crit, k, p)
        acc = _or(acc, _and(g, hit))
    acc = z3.simplify(acc)
    if z3.is_true(acc):
        return True
    if z3.is_false(acc):
        return False
    return acc


def _sym_crit_case(crit, k, p):
    """Criterion on one symbolic case (kind k in n|b|s with a z3 payload p)."""
    z3 = _Z()
    F, T = z3.BoolVal(False), z3.BoolVal(True)
    t = type(crit)
    if t is XLError:
        return F
    if t in NUMT:
        if k == "n":
            return p == _rv(crit)
        if k == "s":
            raise Unsupported("numeric criterion on symbolic text")
        return F
    if t is bool:
        return (p == z3.BoolVal(crit)) if k == "b" else F
    s = "" if crit is BLANK else crit
    op = "="
    for o in ("<=", ">=", "<>", "=", "<", ">"):
        if s.startswith(o):
            op, s = o, s[len(o):]
            break
    explicit = s != crit
    if s == "":
        if op == "=":
            if explicit:
                return F
            return (p == z3.StringVal("")) if k == "s" else F
        return T if op == "<>" else F
    n = text_to_num(s)
    if n is not None:
        if k == "s":
            raise Unsupported("numeric criterion on symbolic text")
        if op == "=":
            return (p == _rv(n)) if k == "n" else F
        if op == "<>":
            return (p != _rv(n)) if k == "n" else T
        if k != "n":
            return F
        q = _rv(n)
        return {"<": p < q, ">": p > q, "<=": p <= q, ">=": p >= q}[op]
    u = s.upper()
    if u in ("TRUE", "FALSE"):
        b = z3.BoolVal(u == "TRUE")
        if op == "=":
            return (p == b) if k == "b" else F
        if op == "<>":
            return (p != b) if k == "b" else T
        raise Unsupported("ordering criterion on symbolic logical")
    if u in ERROR_NUM:
        return F if op == "=" else T
    if op in ("=", "<>"):
        if k != "s":
            return F if op == "=" else T
        if _has_wild(s):
            raise Unsupported("wildcard criterion on symbolic text")
        eq = p == z3.StringVal(s)   # case-sensitive for symbolic text (documented limitation)
        return eq if op == "=" else z3.Not(eq)
    if k != "s":
        return F
    raise Unsupported("ordering criterion on symbolic text")


def _range_flat_shape(ctx, v):
    if type(v) is Ref:
        r1, c1, r2, c2 = v.r1, v.c1, v.r2, v.c2
        sd = ctx.s.book.sheets[v.sheet]
        r2b = min(r2, max(sd.max_row, r1))
        c2b = min(c2, max(sd.max_col, c1))
        vals = ctx.s.ref_flat(Ref(v.sheet, r1, c1, r2b, c2b))
        return vals, (r2 - r1 + 1, c2 - c1 + 1), (r2b - r1 + 1, c2b - c1 + 1)
    if type(v) is Arr:
        return list(v.flat()), (v.nrows, v.ncols), (v.nrows, v.ncols)
    return [v], (1, 1), (1, 1)


def _criteria_mask(ctx, rng, crit):
    vals, shape, used = _range_flat_shape(ctx, rng)
    if any(type(x) is Sym for x in vals):
        if type(crit) is Sym:
            raise Unsupported("symbolic criteria")
        pred = make_criteria(crit)
        mask = [sym_crit(crit, x) if type(x) is Sym else pred(x) for x in vals]
        extra = shape[0] * shape[1] - used[0] * used[1]
        return (mask, extra, pred(BLANK) if extra else False), shape, used
    key = None
    if type(rng) is Ref and type(crit) is not Sym:
        key = (rng.key(), type(crit).__name__, crit if type(crit) is not XLError else crit.code)
        m = ctx.s.match_index.get(("crit", key))
        if m is not None:
            return m, shape, used
    pred = make_criteria(crit)
    mask = [pred(x) for x in vals]
    # cells outside the used range are blank
    extra = shape[0] * shape[1] - used[0] * used[1]
    blank_match = pred(BLANK) if extra else False
    res = (mask, extra, blank_match)
    if key is not None:
        ctx.s.match_index[("crit", key)] = res
    return res, shape, used


def _crit_scalar(ctx, node):
    v = ev(node, ctx)
    if type(v) is Ref:
        return sval(v, ctx)
    return v


@register("COUNTIF", lazy=True)
def fn_countif(ctx, nodes):
    if len(nodes) != 2:
        return VALUE
    rng = ev(nodes[0], ctx)
    crit = _crit_scalar(ctx, nodes[1])

    def one(c):
        (mask, extra, bm), shape, used = _criteria_mask(ctx, rng, c)
        n = _mask_count(mask)
        return n + (extra if bm else 0) if type(n) is Fraction else sym_arith("+", n, Fraction(extra if bm else 0))
    if type(crit) is Arr:
        return lift(one, [crit])
    return one(crit)


def _ifs_masks(ctx, pairs):
    """pairs: [(range_value, criteria)] -> (combined mask over used cells, shape) or XLError."""
    combined = None
    shape0 = None
    for rng, crit in pairs:
        (mask, extra, bm), shape, used = _criteria_mask(ctx, rng, crit)
        full = list(mask)
        if extra:
            # expand to full shape (row-major): used block is the top-left of the shape
            full = []
            idx = 0
            for i in range(shape[0]):
                for j in range(shape[1]):
                    if i < used[0] and j < used[1]:
                        full.append(mask[i * used[1] + j])
                    else:
                        full.append(bm)
        if shape0 is None:
            shape0 = shape
        elif shape != shape0:
            return VALUE, None
        combined = full if combined is None else [_mand(a, b) for a, b in zip(combined, full)]
    return combined, shape0


def _mand(a, b):
    """AND of two mask entries (Python bools or z3 Bools)."""
    if not hasattr(a, "sexpr"):
        a = bool(a)
    if not hasattr(b, "sexpr"):
        b = bool(b)
    if a is False or b is False:
        return False
    if a is True:
        return b
    if b is True:
        return a
    return _and(a, b)


def _mask_count(mask):
    """Number of true entries: a Fraction, or a symbolic count when entries are z3 Bools."""
    n = 0
    syms = []
    for m in mask:
        if not hasattr(m, "sexpr"):
            m = bool(m)
        if m is True:
            n += 1
        elif m is not False:
            syms.append(m)
    if not syms:
        return Fraction(n)
    z3 = _Z()
    expr = z3.RealVal(n)
    for m in syms:
        expr = expr + z3.If(m, z3.RealVal(1), z3.RealVal(0))
    return _mk([(_true(), "n", expr)])


@register("COUNTIFS", lazy=True)
def fn_countifs(ctx, nodes):
    if len(nodes) < 2 or len(nodes) % 2:
        return VALUE
    rngs = [ev(nodes[i], ctx) for i in range(0, len(nodes), 2)]
    crits = [_crit_scalar(ctx, nodes[i]) for i in range(1, len(nodes), 2)]

    def one(*cs):
        m, shape = _ifs_masks(ctx, list(zip(rngs, cs)))
        if type(m) is XLError:
            return m
        return _mask_count(m)
    return lift(one, crits)


def _values_full(ctx, rng, shape):
    """Values of rng laid out to shape (rows, cols), row-major; Ref anchored at its top-left."""
    if type(rng) is Ref:
        ref = Ref(rng.sheet, rng.r1, rng.c1, rng.r1 + shape[0] - 1, rng.c1 + shape[1] - 1)
        rows = ctx.s.to_arr(ref).rows
        return [x for row in rows for x in row]
    if type(rng) is Arr:
        if (rng.nrows, rng.ncols) != shape:
            return None
        return list(rng.flat())
    return None


def _masked_cell(cond, x):
    """Cell value x where z3 Bool cond holds, else a blank (ignored by SUM/AVERAGE in ranges)."""
    out = []
    nc = _not(cond)
    for g, k, p in _lift_cases(x):
        out.append((_and(g, cond), k, p))
        out.append((_and(g, nc), "blank", None))
    return Sym(out)


def _masked_total(m, vals, avg):
    """SUMIF-style total (or AVERAGEIF mean) of vals where m holds: numbers only, first error wins.

    A symbolic sum cell (an input inside the sum range) follows SUM's in-range rule:
    only a numeric value counts, errors propagate.
    """
    nums = []
    syms = []
    for ok, x in zip(m, vals):
        if not hasattr(ok, "sexpr"):
            ok = bool(ok)
        if ok is True:
            tx = type(x)
            if tx is XLError:
                return x
            if tx in NUMT:
                nums.append(x)
            elif tx is Sym:
                syms.append((x, False))
        elif ok is not False:
            # symbolic criterion: the cell counts only where the criterion holds
            syms.append((_masked_cell(ok, x), False))
    if syms:
        return sym_average(nums, syms) if avg else sym_sum(_sum(nums), syms)
    if avg:
        return DIV0 if not nums else _sum(nums) / len(nums)
    return _sum(nums)


@register("SUMIF", lazy=True)
def fn_sumif(ctx, nodes):
    if not 2 <= len(nodes) <= 3:
        return VALUE
    rng = ev(nodes[0], ctx)
    crit = _crit_scalar(ctx, nodes[1])
    srng = ev(nodes[2], ctx) if len(nodes) == 3 and nodes[2][0] != "miss" else rng

    def one(c):
        if type(rng) is XLError:
            return rng
        if type(srng) is XLError:
            return srng
        m, shape = _ifs_masks(ctx, [(rng, c)])
        if type(m) is XLError:
            return m
        vals = _values_full(ctx, srng, shape)
        if vals is None:
            return VALUE
        return _masked_total(m, vals, False)
    if type(crit) is Arr:
        return lift(one, [crit])
    return one(crit)


def _sumifs_like(ctx, nodes, avg):
    if len(nodes) < 3 or len(nodes) % 2 == 0:
        return VALUE
    srng = ev(nodes[0], ctx)
    rngs = [ev(nodes[i], ctx) for i in range(1, len(nodes), 2)]
    crits = [_crit_scalar(ctx, nodes[i]) for i in range(2, len(nodes), 2)]

    def one(*cs):
        for x in [srng] + rngs:
            if type(x) is XLError:
                return x
        m, shape = _ifs_masks(ctx, list(zip(rngs, cs)))
        if type(m) is XLError:
            return m
        if type(srng) is Ref and (srng.nrows, srng.ncols) != shape:
            return VALUE
        vals = _values_full(ctx, srng, shape)
        if vals is None:
            return VALUE
        return _masked_total(m, vals, avg)
    return lift(one, crits)


@register("SUMIFS", lazy=True)
def fn_sumifs(ctx, nodes):
    return _sumifs_like(ctx, nodes, False)


@register("AVERAGEIFS", lazy=True)
def fn_averageifs(ctx, nodes):
    return _sumifs_like(ctx, nodes, True)


@register("AVERAGEIF", lazy=True)
def fn_averageif(ctx, nodes):
    if not 2 <= len(nodes) <= 3:
        return VALUE
    rng = ev(nodes[0], ctx)
    crit = _crit_scalar(ctx, nodes[1])
    srng = ev(nodes[2], ctx) if len(nodes) == 3 and nodes[2][0] != "miss" else rng

    def one(c):
        if type(rng) is XLError:
            return rng
        if type(srng) is XLError:
            return srng
        m, shape = _ifs_masks(ctx, [(rng, c)])
        if type(m) is XLError:
            return m
        vals = _values_full(ctx, srng, shape)
        if vals is None:
            return VALUE
        return _masked_total(m, vals, True)
    return lift(one, [crit]) if type(crit) is Arr else one(crit)


# ---- lookup ------------------------------------------------------------------

def _vector(ctx, v):
    """1-D list of values from a Ref/Arr that is a single row or column, else None."""
    if type(v) is Ref:
        if v.r1 != v.r2 and v.c1 != v.c2:
            return None
        return ctx.s.ref_flat(v), v.nrows * v.ncols
    if type(v) is Arr:
        if v.nrows != 1 and v.ncols != 1:
            return None
        return list(v.flat()), v.nrows * v.ncols
    return [v], 1


def _lookup_eq(a, b):
    """Exact-match equality used by MATCH/VLOOKUP/XLOOKUP (type-strict, case-insensitive)."""
    ta, tb = type(a), type(b)
    if ta in NUMT and tb in NUMT:
        return a == b
    if ta is str and tb is str:
        return a.lower() == b.lower()
    if ta is bool and tb is bool:
        return a == b
    return False


def _norm_key(v):
    t = type(v)
    if t in NUMT:
        return ("n", v)
    if t is str:
        return ("s", v.lower())
    if t is bool:
        return ("b", v)
    return None


def _exact_index(ctx, vals, key, wildcard, cache_key, reverse=False):
    """Position (0-based) of the first (or last) exact match, or None."""
    if type(key) is str and wildcard and _has_wild(key):
        rx = _wild_regex(key)
        rng = range(len(vals) - 1, -1, -1) if reverse else range(len(vals))
        for i in rng:
            x = vals[i]
            if type(x) is str and rx.match(x):
                return i
        return None
    nk = _norm_key(key)
    if nk is None:
        return None
    if cache_key is not None:
        idx = ctx.s.match_index.get((cache_key, reverse))
        if idx is None:
            idx = {}
            rng = range(len(vals) - 1, -1, -1) if reverse else range(len(vals))
            for i in rng:
                k = _norm_key(vals[i])
                if k is not None and k not in idx:
                    idx[k] = i
            ctx.s.match_index[(cache_key, reverse)] = idx
        return idx.get(nk)
    rng = range(len(vals) - 1, -1, -1) if reverse else range(len(vals))
    for i in rng:
        if _lookup_eq(vals[i], key):
            return i
    return None


def _same_kind(a, b):
    ta, tb = type(a), type(b)
    if ta in NUMT and tb in NUMT:
        return True
    return ta is tb and ta in (str, bool)


def _approx_index(vals, key, descending=False):
    """Excel's binary search for approximate MATCH/LOOKUP (largest <= key; or smallest >= key)."""
    lo, hi = 0, len(vals) - 1
    found = None
    while lo <= hi:
        mid = (lo + hi) // 2
        m = mid
        # skip values of another type (Excel ignores them in approximate search)
        while m >= lo and not _same_kind(vals[m], key):
            m -= 1
        if m < lo:
            lo = mid + 1
            continue
        c = compare(vals[m], key)
        if not descending:
            if c <= 0:
                found = m
                lo = mid + 1
            else:
                hi = m - 1
        else:
            if c >= 0:
                found = m
                lo = mid + 1
            else:
                hi = m - 1
    return found


@register("MATCH", lazy=True)
def fn_match(ctx, nodes):
    if not 2 <= len(nodes) <= 3:
        return VALUE
    key = sval(ev(nodes[0], ctx), ctx)
    arr = ev(nodes[1], ctx)
    if type(arr) is not Ref and type(arr) is not Arr:
        arr = sval(arr, ctx)
        if type(arr) is XLError:
            return arr
    mt = sval(ev(nodes[2], ctx), ctx) if len(nodes) == 3 and nodes[2][0] != "miss" else F1
    if len(nodes) == 3 and nodes[2][0] == "miss":
        mt = F0
    vec = _vector(ctx, arr)
    if vec is None:
        return NA
    vals, _ = vec
    ck = ("m", arr.key()) if type(arr) is Ref else None

    def one(k, m):
        if type(k) is XLError:
            return k
        m = to_num(m)
        if type(m) is XLError:
            return m
        if k is BLANK:
            k = F0
        if type(k) is Sym or any(type(x) is Sym for x in vals):
            return sym_match(k, vals, m)
        if m == 0:
            i = _exact_index(ctx, vals, k, True, ck)
        elif m > 0:
            i = _approx_index(vals, k)
        else:
            i = _approx_index(vals, k, descending=True)
        return NA if i is None else Fraction(i + 1)
    return lift(one, [key, mt])


def _index_ref(ref, r, c):
    nr, nc = ref.nrows, ref.ncols
    if nr == 1 and c is None:
        c, r = r, F1
    if c is None:
        c = F1 if nc == 1 else F0
    r, c = int(r), int(c)
    if r < 0 or c < 0:
        return VALUE
    if r > nr or c > nc:
        return REF
    if r == 0 and c == 0:
        return ref
    if r == 0:
        return Ref(ref.sheet, ref.r1, ref.c1 + c - 1, ref.r2, ref.c1 + c - 1)
    if c == 0:
        return Ref(ref.sheet, ref.r1 + r - 1, ref.c1, ref.r1 + r - 1, ref.c2)
    return Ref(ref.sheet, ref.r1 + r - 1, ref.c1 + c - 1, ref.r1 + r - 1, ref.c1 + c - 1)


def _index_arr(a, r, c):
    nr, nc = a.nrows, a.ncols
    if nr == 1 and c is None:
        c, r = r, F1
    if c is None:
        c = F1 if nc == 1 else F0
    r, c = int(r), int(c)
    if r < 0 or c < 0:
        return VALUE
    if r > nr or c > nc:
        return REF
    if r == 0 and c == 0:
        return a
    if r == 0:
        return Arr([[row[c - 1]] for row in a.rows])
    if c == 0:
        return Arr([list(a.rows[r - 1])])
    return a.rows[r - 1][c - 1]


@register("INDEX", lazy=True)
def fn_index(ctx, nodes):
    if not 1 <= len(nodes) <= 4:
        return VALUE
    a = ev(nodes[0], ctx)
    if type(a) is _Multi:
        area = sval(ev(nodes[3], ctx), ctx) if len(nodes) == 4 else F1
        k = int(to_num(area))
        if not 1 <= k <= len(a.refs):
            return REF
        a = a.refs[k - 1]
    if type(a) is XLError:
        return a
    if type(a) not in (Ref, Arr):
        a = Arr([[a]])
    r = sval(ev(nodes[1], ctx), ctx) if len(nodes) > 1 and nodes[1][0] != "miss" else F0
    c = sval(ev(nodes[2], ctx), ctx) if len(nodes) > 2 and nodes[2][0] != "miss" else None
    if len(nodes) > 2 and nodes[2][0] == "miss":
        c = F0

    def one(rv, cv):
        if type(rv) is Sym or type(cv) is Sym:
            return sym_index(ctx, a, rv, cv)
        rn = to_num(rv)
        if type(rn) is XLError:
            return rn
        cn = None
        if cv is not None:
            cn = to_num(cv)
            if type(cn) is XLError:
                return cn
        if type(a) is Ref:
            return _index_ref(a, rn, cn)
        return _index_arr(a, rn, cn)
    if type(r) is Arr or type(c) is Arr:
        res = lift(lambda x, y: sval(one(x, y), ctx), [r, c if c is not None else F0] if c is not None else [r, None])
        return res
    return one(r, c)


def _lookup_table(ctx, table):
    if type(table) is Ref:
        return table
    if type(table) is Arr:
        return table
    return None


@register("VLOOKUP", lazy=True)
def fn_vlookup(ctx, nodes):
    return _vhlookup(ctx, nodes, vertical=True)


@register("HLOOKUP", lazy=True)
def fn_hlookup(ctx, nodes):
    return _vhlookup(ctx, nodes, vertical=False)


def _vhlookup(ctx, nodes, vertical):
    if not 3 <= len(nodes) <= 4:
        return VALUE
    key = sval(ev(nodes[0], ctx), ctx)
    table = ev(nodes[1], ctx)
    if type(table) is XLError:
        return table
    table = _lookup_table(ctx, table)
    if table is None:
        return VALUE
    col = sval(ev(nodes[2], ctx), ctx)
    approx = sval(ev(nodes[3], ctx), ctx) if len(nodes) == 4 and nodes[3][0] != "miss" else True
    if len(nodes) == 4 and nodes[3][0] == "miss":
        approx = False

    def one(k, cn, ap):
        if type(k) is XLError:
            return k
        cn = to_num(cn)
        if type(cn) is XLError:
            return cn
        if type(cn) is Sym:
            raise Unsupported("symbolic column index")
        ap = to_bool(ap)
        if type(ap) is XLError:
            return ap
        cn = int(cn)
        if cn < 1:
            return VALUE
        if type(table) is Ref:
            if vertical:
                if cn > table.ncols:
                    return REF
                keys_ref = Ref(table.sheet, table.r1, table.c1, table.r2, table.c1)
                out_ref = Ref(table.sheet, table.r1, table.c1 + cn - 1, table.r2, table.c1 + cn - 1)
            else:
                if cn > table.nrows:
                    return REF
                keys_ref = Ref(table.sheet, table.r1, table.c1, table.r1, table.c2)
                out_ref = Ref(table.sheet, table.r1 + cn - 1, table.c1, table.r1 + cn - 1, table.c2)
            keys = ctx.s.ref_flat(keys_ref)
            ck = ("m", keys_ref.key())
            get_out = lambda i: ctx.s.get(out_ref.sheet, out_ref.r1 + (i if vertical else 0), out_ref.c1 + (0 if vertical else i))
            outs = None
        else:
            if vertical:
                if cn > table.ncols:
                    return REF
                keys = [row[0] for row in table.rows]
                outs = [row[cn - 1] for row in table.rows]
            else:
                if cn > table.nrows:
                    return REF
                keys = list(table.rows[0])
                outs = list(table.rows[cn - 1])
            ck = None
            get_out = lambda i: outs[i]
        if k is BLANK:
            k = F0
        if type(k) is Sym or any(type(x) is Sym for x in keys):
            if outs is None:
                outs = [get_out(i) for i in range(len(keys))]
            pos = sym_match(k, keys, F0 if not ap else F1)
            return sym_pick(pos, outs)
        if not ap:
            i = _exact_index(ctx, keys, k, True, ck)
        else:
            i = _approx_index(keys, k)
        if i is None:
            return NA
        v = get_out(i)
        return F0 if v is BLANK else v
    return lift(one, [key, col, approx])


@register("XLOOKUP", lazy=True)
def fn_xlookup(ctx, nodes):
    if not 3 <= len(nodes) <= 6:
        return VALUE
    key = sval(ev(nodes[0], ctx), ctx)
    la = ev(nodes[1], ctx)
    ra = ev(nodes[2], ctx)
    for v in (la, ra):
        if type(v) is XLError:
            return v
    nf_node = nodes[3] if len(nodes) > 3 and nodes[3][0] != "miss" else None
    mm = sval(ev(nodes[4], ctx), ctx) if len(nodes) > 4 and nodes[4][0] != "miss" else F0
    sm = sval(ev(nodes[5], ctx), ctx) if len(nodes) > 5 and nodes[5][0] != "miss" else F1
    vec = _vector(ctx, la)
    if vec is None:
        return VALUE
    keys, n = vec
    vertical = (type(la) is Ref and la.nrows > 1) or (type(la) is Arr and la.nrows > 1) or n == 1 and (
        (type(ra) is Ref and ra.ncols == 1) or (type(ra) is Arr and ra.ncols == 1))
    if type(la) is Ref and la.nrows == 1 and la.ncols == 1:
        vertical = not (type(ra) in (Ref, Arr) and ra.nrows == 1 and ra.ncols > 1)
    if type(ra) is Ref:
        if vertical and ra.nrows != (la.nrows if type(la) is Ref else n):
            return VALUE
    ck = ("m", la.key()) if type(la) is Ref else None

    def ret(i):
        if type(ra) is Ref:
            if vertical:
                return Ref(ra.sheet, ra.r1 + i, ra.c1, ra.r1 + i, ra.c2)
            return Ref(ra.sheet, ra.r1, ra.c1 + i, ra.r2, ra.c1 + i)
        if type(ra) is Arr:
            if vertical:
                row = ra.rows[i]
                return row[0] if len(row) == 1 else Arr([list(row)])
            col = [r[i] for r in ra.rows]
            return col[0] if len(col) == 1 else Arr([[x] for x in col])
        return ra

    def one(k, m, s):
        if type(k) is XLError:
            return k
        m, s = to_num(m), to_num(s)
        if type(m) is XLError:
            return m
        if type(s) is XLError:
            return s
        if k is BLANK:
            k = F0
        if type(k) is Sym or any(type(x) is Sym for x in keys):
            if m != 0 or s not in (1, -1):
                raise Unsupported("symbolic XLOOKUP with match_mode %s search_mode %s" % (m, s))
            outs = [sval(ret(i), ctx) for i in range(len(keys))]
            pos = sym_match(k, keys, F0, reverse=(s == -1))
            nf = sval(ev(nf_node, ctx), ctx) if nf_node is not None else NA
            return sym_pick(pos, outs, not_found=nf)
        i = None
        if m == 0 or m == 2:
            if s in (1, -1):
                i = _exact_index(ctx, keys, k, m == 2, ck, reverse=(s == -1))
            else:
                i = _exact_index(ctx, keys, k, m == 2, None)
        elif m in (-1, 1):
            best = None
            for j, x in enumerate(keys):
                if not _same_kind(x, k):
                    continue
                c = compare(x, k)
                if c == 0:
                    best = j
                    break
                if m == -1 and c < 0 and (best is None or compare(x, keys[best]) > 0):
                    best = j
                if m == 1 and c > 0 and (best is None or compare(x, keys[best]) < 0):
                    best = j
            i = best
        else:
            return VALUE
        if i is None:
            if nf_node is not None:
                return ev(nf_node, ctx)
            return NA
        return ret(i)
    if type(key) is Arr:
        return lift(lambda k: sval(one(k, mm, sm), ctx), [key])
    return one(key, mm, sm)


@register("LOOKUP", lazy=True)
def fn_lookup(ctx, nodes):
    if not 2 <= len(nodes) <= 3:
        return VALUE
    key = sval(ev(nodes[0], ctx), ctx)
    lv = ev(nodes[1], ctx)
    rv = ev(nodes[2], ctx) if len(nodes) == 3 else None
    vec = _vector(ctx, lv)
    if vec is None:
        return NA
    keys, _ = vec
    if type(key) is Sym:
        raise Unsupported("symbolic LOOKUP")
    i = _approx_index(keys, key)
    if i is None:
        return NA
    if rv is None:
        return keys[i]
    rvec = _vector(ctx, rv)
    if rvec is None or i >= len(rvec[0]):
        return NA
    return rvec[0][i]


@register("ROW", lazy=True)
def fn_row(ctx, nodes):
    if not nodes or nodes[0][0] == "miss":
        return Fraction(ctx.row)
    v = ev(nodes[0], ctx)
    if type(v) is not Ref:
        return VALUE
    if ctx.arr and v.r1 != v.r2:
        return Arr([[Fraction(r)] for r in range(v.r1, v.r2 + 1)])
    return Fraction(v.r1)


@register("COLUMN", lazy=True)
def fn_column(ctx, nodes):
    if not nodes or nodes[0][0] == "miss":
        return Fraction(ctx.col)
    v = ev(nodes[0], ctx)
    if type(v) is not Ref:
        return VALUE
    if ctx.arr and v.c1 != v.c2:
        return Arr([[Fraction(c) for c in range(v.c1, v.c2 + 1)]])
    return Fraction(v.c1)


@register("ROWS")
def fn_rows(ctx, v):
    if type(v) in (Ref, Arr):
        return Fraction(v.nrows)
    return F1


@register("COLUMNS")
def fn_columns(ctx, v):
    if type(v) in (Ref, Arr):
        return Fraction(v.ncols)
    return F1


@register("OFFSET", lazy=True)
def fn_offset(ctx, nodes):
    if not 3 <= len(nodes) <= 5:
        return VALUE
    base = ev(nodes[0], ctx)
    if type(base) is not Ref:
        return VALUE
    vals = []
    for n in nodes[1:]:
        if n[0] == "miss":
            vals.append(None)
            continue
        x = sval(ev(n, ctx), ctx)
        if type(x) is Sym:
            raise Unsupported("OFFSET with symbolic offset")
        if type(x) is Arr:
            raise Unsupported("OFFSET with array offset")
        x = to_num(x)
        if type(x) is XLError:
            return x
        vals.append(int(math.floor(x)) if x >= 0 else -int(math.floor(-x)) if x != int(x) else int(x))
    while len(vals) < 4:
        vals.append(None)
    dr, dc, h, w = vals
    dr = dr or 0
    dc = dc or 0
    h = base.nrows if h is None else h
    w = base.ncols if w is None else w
    if h == 0 or w == 0:
        return REF
    r1 = base.r1 + dr
    c1 = base.c1 + dc
    r2 = r1 + h - 1 if h > 0 else r1
    c2 = c1 + w - 1 if w > 0 else c1
    if h < 0:
        r1, r2 = r1 + h + 1, r1
    if w < 0:
        c1, c2 = c1 + w + 1, c1
    if r1 < 1 or c1 < 1 or r2 > MAX_ROW or c2 > MAX_COL:
        return REF
    return Ref(base.sheet, r1, c1, r2, c2)


_NAME_RE = re.compile(r"^[A-Za-z_\\][A-Za-z0-9_.\\]*$")


@register("INDIRECT", lazy=True)
def fn_indirect(ctx, nodes):
    """INDIRECT(text[, a1]): A1-style text naming a cell, range or defined name (R1C1 unsupported).

    Excel recalculates INDIRECT on every change; here the reference text is evaluated
    like any other value, so the result is exact for the given state.
    """
    if not 1 <= len(nodes) <= 2:
        return VALUE
    t = sval(ev(nodes[0], ctx), ctx)
    if len(nodes) == 2 and nodes[1][0] != "miss":
        a1 = sval(ev(nodes[1], ctx), ctx)
        if type(a1) is Sym:
            raise Unsupported("INDIRECT with symbolic style flag")
        b = to_bool(a1)
        if type(b) is XLError:
            return b
        if not b:
            raise Unsupported("INDIRECT with R1C1 references")
    if type(t) is Sym:
        raise Unsupported("INDIRECT of a symbolic value")
    if type(t) is Arr:
        raise Unsupported("INDIRECT over an array")
    if type(t) is XLError:
        return t
    if type(t) is not str:
        t = to_text(t)
        if type(t) is XLError:
            return t
    t = t.strip()
    if not t:
        return REF
    try:
        node = parse_reference(t)
    except Exception:
        return REF
    if node[0] == "ref":
        if node[2] is not None:
            return REF
        v = _ev_ref(node, ctx)
        return v
    if node[0] == "name":
        if not _NAME_RE.match(node[1]):
            return REF
        v = _ev_name(node, ctx)
        return v if type(v) in (Ref, _Multi) else REF
    if node[0] == "sref":
        v = _ev_sref(node, ctx)
        return v if type(v) is Ref else REF
    return REF


# ---- text --------------------------------------------------------------------

@register("CONCATENATE", lazy=True)
def fn_concatenate(ctx, nodes):
    args = [sval(ev(n, ctx), ctx) for n in nodes]

    def cat(*xs):
        acc = ""
        for x in xs:
            acc = concat_op(acc, x)
            if type(acc) is XLError:
                return acc
        return acc
    return lift(cat, args)


@register("CONCAT")
def fn_concat(ctx, *args):
    acc = ""
    for a in args:
        for v, _ in iter_vals(a, ctx):
            acc = concat_op(acc, v)
            if type(acc) is XLError:
                return acc
    return acc


@register("TEXTJOIN")
def fn_textjoin(ctx, delim, ignore_empty, *args):
    d = to_text(sval(delim, ctx))
    ig = to_bool(sval(ignore_empty, ctx))
    parts = []
    for a in args:
        for v, _ in iter_vals(a, ctx):
            if type(v) is XLError:
                return v
            if type(v) is Sym:
                raise Unsupported("TEXTJOIN of symbolic values")
            t = to_text(v)
            if ig and t == "":
                continue
            parts.append(t)
    return d.join(parts)


def _txt(name, f, nmin, nmax, defaults=(), sym=None):
    @scalar_fn(name, nmin, nmax, defaults)
    def g(*args):
        if any(type(a) is Sym for a in args):
            if sym is not None:
                return sym(*args)
            raise Unsupported("%s of a symbolic value" % name)
        e = _first_err(*args)
        if e:
            return e
        return f(*args)
    return g


def _left(s, n=F1):
    s = to_text(s)
    n = to_num(n)
    if type(n) is XLError:
        return n
    if n < 0:
        return VALUE
    return s[:int(n)]


def _right(s, n=F1):
    s = to_text(s)
    n = to_num(n)
    if type(n) is XLError:
        return n
    if n < 0:
        return VALUE
    n = int(n)
    return s[len(s) - n:] if n else ""


def _mid(s, start, n):
    s = to_text(s)
    start, n = to_num(start), to_num(n)
    e = _first_err(start, n)
    if e:
        return e
    if start < 1 or n < 0:
        return VALUE
    st = int(start) - 1
    return s[st:st + int(n)]


def _len(s):
    return Fraction(len(to_text(s)))


def _trim(s):
    return " ".join(to_text(s).split(" ")).strip(" ") if True else s


def _trim_excel(s):
    t = to_text(s)
    return re.sub(r" +", " ", t).strip(" ")


def _upper(s):
    return to_text(s).upper()


def _lower(s):
    return to_text(s).lower()


def _substitute(s, old, new, inst=None):
    s, old, new = to_text(s), to_text(old), to_text(new)
    if old == "":
        return s
    if inst is None or inst is BLANK:
        return s.replace(old, new)
    k = to_num(inst)
    if type(k) is XLError:
        return k
    k = int(k)
    if k < 1:
        return VALUE
    idx = -1
    for _ in range(k):
        idx = s.find(old, idx + 1)
        if idx < 0:
            return s
    return s[:idx] + new + s[idx + len(old):]


def _find(sub, s, start=F1):
    sub, s = to_text(sub), to_text(s)
    st = to_num(start)
    if type(st) is XLError:
        return st
    st = int(st)
    if st < 1 or st > len(s) + 1:
        return VALUE
    i = s.find(sub, st - 1)
    return VALUE if i < 0 else Fraction(i + 1)


def _search(sub, s, start=F1):
    sub, s = to_text(sub), to_text(s)
    st = to_num(start)
    if type(st) is XLError:
        return st
    st = int(st)
    if st < 1 or st > len(s) + 1:
        return VALUE
    if _has_wild(sub) or "~" in sub:
        pat = _wild_regex(sub).pattern[1:-1]
        m = re.compile(pat, re.S | re.I).search(s, st - 1)
        return VALUE if m is None else Fraction(m.start() + 1)
    i = s.lower().find(sub.lower(), st - 1)
    return VALUE if i < 0 else Fraction(i + 1)


def _unichar(n):
    n = to_num(n)
    if type(n) is XLError:
        return n
    n = int(n)
    if n < 1 or n > 0x10FFFF:
        return VALUE
    return chr(n)


def _value(s):
    if type(s) in NUMT:
        return s
    n = text_to_num(to_text(s))
    return VALUE if n is None else n


_txt("LEFT", _left, 1, 2, (F1,))
_txt("RIGHT", _right, 1, 2, (F1,))
_txt("MID", _mid, 3, 3)
_txt("LEN", _len, 1, 1, sym=lambda x: sym_len(x))
_txt("TRIM", _trim_excel, 1, 1)
_txt("UPPER", _upper, 1, 1)
_txt("LOWER", _lower, 1, 1)
_txt("SUBSTITUTE", _substitute, 3, 4, (None,))
_txt("FIND", _find, 2, 3, (F1,))
_txt("SEARCH", _search, 2, 3, (F1,))
_txt("UNICHAR", _unichar, 1, 1)
_txt("VALUE", _value, 1, 1)


@scalar_fn("TEXT", 2, 2)
def fn_text(v, fmt):
    if type(v) is Sym or type(fmt) is Sym:
        raise Unsupported("TEXT of a symbolic value")
    e = _first_err(v, fmt)
    if e:
        return e
    return format_text(v, to_text(fmt))


def _serial_to_date(n):
    n = math.floor(n)
    if n == 60:
        return (1900, 2, 29)
    if n < 60:
        d = _dt.date(1899, 12, 31) + _dt.timedelta(days=n)
    else:
        d = _dt.date(1899, 12, 30) + _dt.timedelta(days=n)
    return (d.year, d.month, d.day)


def format_text(v, fmt):
    """Excel TEXT() for the number and date formats found in these workbooks."""
    if type(v) is str:
        n = text_to_num(v)
        if n is None:
            return v
        v = n
    if v is BLANK:
        v = F0
    if type(v) is bool:
        return "TRUE" if v else "FALSE"
    sections = _split_fmt(fmt)
    sec = sections[0]
    if len(sections) > 1 and v < 0:
        sec = sections[1]
        v = -v
    elif len(sections) > 2 and v == 0:
        sec = sections[2]
    low = re.sub(r'"[^"]*"', "", sec).lower()
    if re.search(r"[ymdhs]", low) and not re.search(r"[0#]", low):
        return _format_date(v, sec)
    return _format_number(v, sec)


def _split_fmt(fmt):
    parts, cur, q = [], [], False
    for ch in fmt:
        if ch == '"':
            q = not q
        if ch == ";" and not q:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur))
    return parts


def _format_number(v, sec):
    lits = []
    body = []
    i = 0
    while i < len(sec):
        ch = sec[i]
        if ch == '"':
            j = sec.find('"', i + 1)
            j = len(sec) if j < 0 else j
            body.append("\x00%d\x00" % len(lits))
            lits.append(sec[i + 1:j])
            i = j + 1
            continue
        if ch == "\\" and i + 1 < len(sec):
            body.append("\x00%d\x00" % len(lits))
            lits.append(sec[i + 1])
            i += 2
            continue
        body.append(ch)
        i += 1
    s = "".join(body)
    pct = s.count("%")
    x = Fraction(v) if type(v) is Fraction else Fraction(Decimal(repr(v)))
    x = x * (100 ** pct)
    m = re.search(r"[0#?,.]+", s)
    if not m:
        return re.sub(r"\x00(\d+)\x00", lambda mm: lits[int(mm.group(1))], s)
    num = m.group(0)
    if "." in num:
        ip, dp = num.split(".", 1)
    else:
        ip, dp = num, ""
    comma = "," in ip
    ip = ip.replace(",", "")
    ndec = len(dp.replace(",", ""))
    neg = x < 0
    ax = abs(x)
    scale = Fraction(10) ** ndec
    q = math.floor(ax * scale + Fraction(1, 2))
    int_part, frac_part = divmod(q, 10 ** ndec) if ndec else (q, 0)
    istr = str(int_part)
    min_int = ip.count("0")
    if int_part == 0:
        istr = "0" * min_int if min_int else ""
    else:
        istr = istr.rjust(min_int, "0")
    if comma and istr:
        istr = "{:,}".format(int(istr)).rjust(len(istr), "0") if istr.strip("0") else istr
    fstr = ""
    if ndec:
        fstr = str(frac_part).rjust(ndec, "0")
        # trailing '#' placeholders drop zeros
        k = len(dp) - len(dp.rstrip("#"))
        if k:
            keep = ndec - k
            fs = fstr.rstrip("0")
            fstr = fs if len(fs) > keep else fstr[:keep]
        fstr = "." + fstr
    elif "." in num:
        fstr = "."
    out = s[:m.start()] + istr + fstr + s[m.end():]
    out = re.sub(r"\x00(\d+)\x00", lambda mm: lits[int(mm.group(1))], out)
    if neg and (int_part or frac_part):
        out = "-" + out
    return out


def _format_date(v, sec):
    v = Fraction(v) if type(v) is Fraction else Fraction(repr(v))
    y, mo, d = _serial_to_date(v)
    secs = round((v - math.floor(v)) * 86400)
    hh, rem = divmod(int(secs), 3600)
    mi, ss = divmod(rem, 60)
    toks = re.findall(r'"[^"]*"|yyyy|yy|mmmm|mmm|mm|m|dddd|ddd|dd|d|hh|h|ss|s|am/pm|.', sec, re.I)
    out = []
    prev_h = False
    for idx, t in enumerate(toks):
        lt = t.lower()
        if t.startswith('"'):
            out.append(t[1:-1])
        elif lt == "yyyy":
            out.append("%04d" % y)
        elif lt == "yy":
            out.append("%02d" % (y % 100))
        elif lt in ("mm", "m"):
            nxt = [x.lower() for x in toks[idx + 1:idx + 3]]
            if prev_h or "ss" in nxt or "s" in nxt or (nxt and nxt[0] == ":" and len(nxt) > 1 and nxt[1] in ("ss", "s")):
                out.append("%02d" % mi if lt == "mm" else str(mi))
            else:
                out.append("%02d" % mo if lt == "mm" else str(mo))
        elif lt == "mmm":
            out.append(_dt.date(2000, mo, 1).strftime("%b"))
        elif lt == "mmmm":
            out.append(_dt.date(2000, mo, 1).strftime("%B"))
        elif lt == "dd":
            out.append("%02d" % d)
        elif lt == "d":
            out.append(str(d))
        elif lt in ("ddd", "dddd"):
            wd = _dt.date(y, mo, d).strftime("%a" if lt == "ddd" else "%A") if mo and d and not (y == 1900 and mo == 2 and d == 29) else ""
            out.append(wd)
        elif lt == "hh":
            out.append("%02d" % hh)
        elif lt == "h":
            out.append(str(hh))
        elif lt == "ss":
            out.append("%02d" % ss)
        elif lt == "s":
            out.append(str(ss))
        elif lt == "am/pm":
            out.append("AM" if hh < 12 else "PM")
        else:
            out.append(t)
        if lt in ("hh", "h"):
            prev_h = True
        elif lt not in (":",):
            prev_h = False if lt not in ("mm", "m") else prev_h
    return "".join(out)


# ---- date --------------------------------------------------------------------

@register("TODAY")
def fn_today(ctx):
    t = ctx.s.today
    if t is None:
        t = _excel_serial(_dt.date.today(), ctx.s.book.epoch)
    return Fraction(math.floor(t))


@register("NOW")
def fn_now(ctx):
    t = ctx.s.today
    if t is None:
        return _excel_serial(_dt.datetime.now(), ctx.s.book.epoch)
    return Fraction(t)


@scalar_fn("WEEKDAY", 1, 2, (F1,))
def fn_weekday(s, t=F1):
    if type(s) is Sym or type(t) is Sym:
        raise Unsupported("WEEKDAY of a symbolic value")
    s, t = to_num(s), to_num(t)
    e = _first_err(s, t)
    if e:
        return e
    if s < 0:
        return NUM
    n = math.floor(s)
    t = int(t)
    if t == 1:
        return Fraction((n - 1) % 7 + 1)
    if t == 2:
        return Fraction((n - 2) % 7 + 1)
    if t == 3:
        return Fraction((n - 2) % 7)
    if 11 <= t <= 17:
        # 11 = Monday..Sunday (1..7), 12 = Tuesday.. etc.
        return Fraction((n - 2 - (t - 11)) % 7 + 1)
    return NUM


@scalar_fn("YEAR", 1, 1)
def fn_year(s):
    if type(s) is Sym:
        raise Unsupported("YEAR of a symbolic value")
    s = to_num(s)
    if type(s) is XLError:
        return s
    if s < 0:
        return NUM
    if s < 1:
        return Fraction(1900)
    return Fraction(_serial_to_date(s)[0])


@scalar_fn("MONTH", 1, 1)
def fn_month(s):
    s = to_num(s)
    if type(s) is XLError:
        return s
    if s < 1:
        return F1
    return Fraction(_serial_to_date(s)[1])


@scalar_fn("DAY", 1, 1)
def fn_day(s):
    s = to_num(s)
    if type(s) is XLError:
        return s
    if s < 1:
        return F0
    return Fraction(_serial_to_date(s)[2])


@scalar_fn("DATE", 3, 3)
def fn_date(y, m, d):
    if any(type(a) is Sym for a in (y, m, d)):
        raise Unsupported("DATE of a symbolic value")
    y, m, d = to_num(y), to_num(m), to_num(d)
    e = _first_err(y, m, d)
    if e:
        return e
    y, m, d = int(math.floor(y)), int(math.floor(m)), int(math.floor(d))
    if y < 1900:
        y += 1900
    y += (m - 1) // 12
    m = (m - 1) % 12 + 1
    base = _dt.date(y, m, 1)
    serial = (base - _dt.date(1899, 12, 30)).days + d - 1
    if serial < 61:
        serial -= 1 if serial < 60 else 0
    return Fraction(serial)


# ---- statistics --------------------------------------------------------------

def _paired(ctx, ys, xs):
    ya = as_arr(ys, ctx)
    xa = as_arr(xs, ctx)
    yl = list(ya.flat())
    xl = list(xa.flat())
    if len(yl) != len(xl):
        return None, NA
    pts = []
    for y, x in zip(yl, xl):
        if type(y) is XLError:
            return None, y
        if type(x) is XLError:
            return None, x
        if type(y) is Sym or type(x) is Sym:
            raise Unsupported("regression over symbolic values")
        if type(y) in NUMT and type(x) in NUMT:
            pts.append((x, y))
    return pts, None


def _slope_intercept(pts):
    n = len(pts)
    if n < 2:
        return DIV0, DIV0
    mx = sum((p[0] for p in pts), F0) / n
    my = sum((p[1] for p in pts), F0) / n
    sxx = sum(((p[0] - mx) ** 2 for p in pts), F0)
    sxy = sum(((p[0] - mx) * (p[1] - my) for p in pts), F0)
    if sxx == 0:
        return DIV0, DIV0
    b = sxy / sxx
    return b, my - b * mx


@register("SLOPE")
def fn_slope(ctx, ys, xs):
    pts, err = _paired(ctx, ys, xs)
    if err:
        return err
    return _slope_intercept(pts)[0]


@register("INTERCEPT")
def fn_intercept(ctx, ys, xs):
    pts, err = _paired(ctx, ys, xs)
    if err:
        return err
    return _slope_intercept(pts)[1]


@register("FORECAST.LINEAR")
def fn_forecast(ctx, x, ys, xs):
    x = to_num(sval(x, ctx))
    if type(x) is XLError:
        return x
    if type(x) is Sym:
        raise Unsupported("FORECAST of a symbolic value")
    pts, err = _paired(ctx, ys, xs)
    if err:
        return err
    b, a = _slope_intercept(pts)
    if type(b) is XLError:
        return b
    return a + b * x


FUNCTIONS["FORECAST"] = FUNCTIONS["FORECAST.LINEAR"]


def _numbers_of(ctx, v):
    out = []
    for x, _ in iter_vals(v, ctx):
        if type(x) is XLError:
            return None, x
        if type(x) is Sym:
            raise Unsupported("statistics over symbolic values")
        if type(x) in NUMT:
            out.append(x)
    return out, None


@register("QUARTILE.EXC")
def fn_quartile_exc(ctx, arr, q):
    nums, err = _numbers_of(ctx, arr)
    if err:
        return err
    q = to_num(sval(q, ctx))
    if type(q) is XLError:
        return q
    q = math.floor(q)
    if q <= 0 or q >= 4 or not nums:
        return NUM
    return _percentile_exc(sorted(nums), Fraction(q, 4))


def _percentile_exc(s, p):
    n = len(s)
    pos = p * (n + 1)
    if pos < 1 or pos > n:
        return NUM
    k = math.floor(pos)
    fr = pos - k
    if k >= n:
        return s[-1]
    return s[k - 1] + fr * (s[k] - s[k - 1])


@register("QUARTILE.INC")
def fn_quartile_inc(ctx, arr, q):
    nums, err = _numbers_of(ctx, arr)
    if err:
        return err
    q = to_num(sval(q, ctx))
    if type(q) is XLError:
        return q
    q = math.floor(q)
    if q < 0 or q > 4 or not nums:
        return NUM
    s = sorted(nums)
    pos = Fraction(q, 4) * (len(s) - 1)
    k = math.floor(pos)
    fr = pos - k
    if k + 1 >= len(s):
        return s[-1]
    return s[k] + fr * (s[k + 1] - s[k])


FUNCTIONS["QUARTILE"] = FUNCTIONS["QUARTILE.INC"]


@register("MEDIAN")
def fn_median(ctx, *args):
    nums, err, syms = _agg_numbers(ctx, args)
    if err:
        return err
    if syms:
        raise Unsupported("MEDIAN of symbolic values")
    if not nums:
        return NUM
    s = sorted(nums)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def _kth(ctx, arr, k, largest):
    nums, err = _numbers_of(ctx, arr)
    if err:
        return err
    k = to_num(sval(k, ctx))
    if type(k) is XLError:
        return k
    k = math.ceil(k)
    if k < 1 or k > len(nums):
        return NUM
    s = sorted(nums, reverse=largest)
    return s[k - 1]


@register("LARGE")
def fn_large(ctx, arr, k):
    return _kth(ctx, arr, k, True)


@register("SMALL")
def fn_small(ctx, arr, k):
    return _kth(ctx, arr, k, False)


def _solve_exact(A, b):
    """Gaussian elimination over Fractions/floats; returns x or None if singular."""
    n = len(A)
    M = [list(A[i]) + [b[i]] for i in range(n)]
    for col in range(n):
        piv = None
        for r in range(col, n):
            if M[r][col] != 0:
                piv = r
                break
        if piv is None:
            return None
        M[col], M[piv] = M[piv], M[col]
        pv = M[col][col]
        M[col] = [x / pv for x in M[col]]
        for r in range(n):
            if r != col and M[r][col] != 0:
                f = M[r][col]
                M[r] = [a - f * c for a, c in zip(M[r], M[col])]
    return [M[i][n] for i in range(n)]


@register("LINEST", lazy=True)
def fn_linest(ctx, nodes):
    actx = ctx.with_arr(True)
    ys = as_arr(ev(nodes[0], actx), actx)
    xs = as_arr(ev(nodes[1], actx), actx) if len(nodes) > 1 and nodes[1][0] != "miss" else None
    const = to_bool(sval(ev(nodes[2], ctx), ctx)) if len(nodes) > 2 and nodes[2][0] != "miss" else True
    stats = to_bool(sval(ev(nodes[3], ctx), ctx)) if len(nodes) > 3 and nodes[3][0] != "miss" else False
    if stats is True:
        raise Unsupported("LINEST with stats=TRUE")
    yv = list(ys.flat())
    n = len(yv)
    if xs is None:
        X = [[Fraction(i + 1)] for i in range(n)]
    elif ys.ncols == 1 and xs.nrows == n:
        X = [list(r) for r in xs.rows]
    elif ys.nrows == 1 and xs.ncols == n:
        X = [[xs.rows[k][i] for k in range(xs.nrows)] for i in range(n)]
    else:
        return REF
    for v in yv + [x for r in X for x in r]:
        if type(v) is XLError:
            return v
        if type(v) not in NUMT:
            return VALUE
    k = len(X[0])
    cols = [[row[j] for row in X] for j in range(k)]
    if const:
        cols.append([F1] * n)
    m = len(cols)
    A = [[sum((cols[i][t] * cols[j][t] for t in range(n)), F0) for j in range(m)] for i in range(m)]
    b = [sum((cols[i][t] * yv[t] for t in range(n)), F0) for i in range(m)]
    sol = _solve_exact(A, b)
    if sol is None:
        return NUM
    coefs = sol[:k][::-1] + ([sol[k]] if const else [F0])
    return Arr([coefs])


_AGG_FUNCS = {1: "AVERAGE", 2: "COUNT", 3: "COUNTA", 4: "MAX", 5: "MIN", 6: "PRODUCT",
              9: "SUM", 12: "MEDIAN", 14: "LARGE", 15: "SMALL"}


def _subtotal_cells(ctx, refs, skip_hidden, skip_errors):
    vals = []
    for ref in refs:
        if type(ref) is Arr:
            for x in ref.flat():
                if skip_errors and type(x) is XLError:
                    continue
                vals.append(x)
            continue
        if type(ref) is not Ref:
            vals.append(ref)
            continue
        sd = ctx.s.book.sheets[ref.sheet]
        r1, c1, r2, c2 = ctx.s.ref_bounds(ref)
        for r in range(r1, r2 + 1):
            if skip_hidden and r in sd.hidden_rows:
                continue
            for c in range(c1, c2 + 1):
                raw = sd.cells.get((r, c))
                if type(raw) is Formula and raw.ast is not None and ast_functions(raw.ast) & {"SUBTOTAL", "AGGREGATE"}:
                    continue
                x = ctx.s.get(ref.sheet, r, c)
                if skip_errors and type(x) is XLError:
                    continue
                vals.append(x)
    return vals


def _apply_agg(fn, vals, k=None):
    nums = []
    for x in vals:
        if type(x) is XLError:
            return x
        if type(x) is Sym:
            raise Unsupported("SUBTOTAL/AGGREGATE over symbolic values")
        if type(x) in NUMT:
            nums.append(x)
    if fn == 1:
        return DIV0 if not nums else _sum(nums) / len(nums)
    if fn == 2:
        return Fraction(len(nums))
    if fn == 3:
        return Fraction(sum(1 for x in vals if x is not BLANK))
    if fn == 4:
        return max(nums) if nums else F0
    if fn == 5:
        return min(nums) if nums else F0
    if fn == 6:
        p = F1
        for x in nums:
            p *= x
        return p
    if fn == 9:
        return _sum(nums)
    if fn == 12:
        if not nums:
            return NUM
        s = sorted(nums)
        n = len(s)
        return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    if fn in (14, 15):
        kk = math.ceil(to_num(k))
        if kk < 1 or kk > len(nums):
            return NUM
        return sorted(nums, reverse=(fn == 14))[kk - 1]
    raise Unsupported("aggregate function %d" % fn)


@register("SUBTOTAL")
def fn_subtotal(ctx, fnum, *refs):
    f = to_num(sval(fnum, ctx))
    if type(f) is XLError:
        return f
    f = int(f)
    skip_hidden = f > 100
    base = f - 100 if skip_hidden else f
    mapping = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 9: 9}
    if base not in mapping:
        raise Unsupported("SUBTOTAL %d" % f)
    return _apply_agg(mapping[base], _subtotal_cells(ctx, refs, skip_hidden, False))


@register("AGGREGATE")
def fn_aggregate(ctx, fnum, opt, *refs):
    f = int(to_num(sval(fnum, ctx)))
    o = int(to_num(sval(opt, ctx))) if opt is not BLANK else 0
    skip_hidden = o in (1, 3, 5, 7)
    skip_err = o in (2, 3, 6, 7)
    if f not in _AGG_FUNCS:
        raise Unsupported("AGGREGATE %d" % f)
    k = None
    if f in (14, 15):
        refs, k = refs[:-1], sval(refs[-1], ctx)
    return _apply_agg(f, _subtotal_cells(ctx, refs, skip_hidden, skip_err), k)


@register("UNIQUE")
def fn_unique(ctx, arr, by_col=False, exactly_once=False):
    a = as_arr(arr, ctx)
    by_col = to_bool(sval(by_col, ctx)) if by_col is not BLANK else False
    once = to_bool(sval(exactly_once, ctx)) if exactly_once is not BLANK else False
    items = a.rows if not by_col else [list(c) for c in zip(*a.rows)]
    keys = []
    counts = {}
    first = {}
    for it in items:
        if any(type(x) is Sym for x in it):
            raise Unsupported("UNIQUE of symbolic values")
        k = tuple(("s", x.lower()) if type(x) is str else ("v", F0 if x is BLANK else x) for x in it)
        if k not in counts:
            keys.append(k)
            first[k] = [F0 if x is BLANK else x for x in it]
            counts[k] = 0
        counts[k] += 1
    out = [first[k] for k in keys if not once or counts[k] == 1]
    if not out:
        return CALC
    if by_col:
        out = [list(r) for r in zip(*out)]
    return Arr(out)


@register("LET", lazy=True)
def fn_let(ctx, nodes):
    if len(nodes) < 3 or len(nodes) % 2 == 0:
        return VALUE
    env = dict(ctx.env) if ctx.env else {}
    c2 = Ctx(ctx.s, ctx.sheet, ctx.row, ctx.col, ctx.arr, env)
    for i in range(0, len(nodes) - 1, 2):
        nm = nodes[i]
        if nm[0] != "name":
            return VALUE
        key = nm[1].lower()
        env[key] = ev(nodes[i + 1], c2)
        if key.startswith("_xlpm."):
            env[key[6:]] = env[key]
    return ev(nodes[-1], c2)


# ---- engineering ---------------------------------------------------------------

_TEMP_UNITS = {"C": "C", "cel": "C", "F": "F", "fah": "F", "K": "K", "kel": "K", "Rank": "R", "Reau": "Re"}


def _to_kelvin(x, u):
    if u == "C":
        return x + Fraction(27315, 100)
    if u == "F":
        return (x - 32) * Fraction(5, 9) + Fraction(27315, 100)
    if u == "K":
        return x
    if u == "R":
        return x * Fraction(5, 9)
    if u == "Re":
        return x * Fraction(5, 4) + Fraction(27315, 100)


def _from_kelvin(k, u):
    if u == "C":
        return k - Fraction(27315, 100)
    if u == "F":
        return (k - Fraction(27315, 100)) * Fraction(9, 5) + 32
    if u == "K":
        return k
    if u == "R":
        return k * Fraction(9, 5)
    if u == "Re":
        return (k - Fraction(27315, 100)) * Fraction(4, 5)


def convert_units(x, a, b):
    ua, ub = _TEMP_UNITS.get(a), _TEMP_UNITS.get(b)
    if ua is None or ub is None:
        raise Unsupported("CONVERT units %s->%s (only temperature units are implemented)" % (a, b))
    if ua == ub:
        return x
    if ua == "C" and ub == "F":
        return x * Fraction(9, 5) + 32
    if ua == "F" and ub == "C":
        return (x - 32) * Fraction(5, 9)
    return _from_kelvin(_to_kelvin(x, ua), ub)


@scalar_fn("CONVERT", 3, 3)
def fn_convert(x, a, b):
    if type(a) is Sym or type(b) is Sym:
        raise Unsupported("CONVERT with symbolic units")
    e = _first_err(a, b)
    if e:
        return e
    if type(x) is Sym:
        return sym_affine(x, lambda v: convert_units(v, a, b))
    x = to_num(x)
    if type(x) is XLError:
        return x
    if type(x) is str:
        return VALUE
    return convert_units(x, a, b)


@register("TABLE", lazy=True)
def fn_table(ctx, nodes):
    raise Unsupported("data table {=TABLE()}")


# ---------------------------------------------------------------------------
# dependencies
# ---------------------------------------------------------------------------

def precedents(book, sheet, r, c):
    """Static precedents of a formula cell.

    Returns (refs, info): refs is a list of (sheet, r1, c1, r2, c2) with defined names,
    structured references and whole-column refs resolved (bounded to the used range);
    info has 'names' (defined names used), 'dynamic' (OFFSET/INDIRECT present: the true
    precedents are computed at run time; the base reference is still listed), 'external'
    (external workbook references, resolved to their cached values) and 'array_anchor'.
    """
    sd = book.sheets[sheet]
    raw = sd.cells.get((r, c))
    info = {"names": [], "dynamic": False, "external": [], "array_anchor": None}
    if raw is None and (r, c) in sd.array_members:
        ar, ac = sd.array_members[(r, c)]
        info["array_anchor"] = fmt_ref(sheet, ar, ac)
        return [(sheet, ar, ac, ar, ac)], info
    if type(raw) is not Formula or raw.ast is None:
        return [], info
    out = []
    seen_names = set()
    ctx = Ctx(None, sheet, r, c, raw.is_array)

    def walk(node, cur_sheet, let_names):
        k = node[0]
        if k == "ref":
            _, sh, ext, r1, c1, r2, c2, flags, text = node
            if ext is not None:
                info["external"].append(text)
                return
            if sh is None:
                sh = cur_sheet
            else:
                try:
                    sh = book.sheet_title(sh)
                except KeyError:
                    return
            sdd = book.sheets[sh]
            if r1 is None:
                r1, r2 = 1, max(sdd.max_row, 1)
            if c1 is None:
                c1, c2 = 1, max(sdd.max_col, 1)
            out.append((sh, r1, c1, r2, c2))
        elif k == "name":
            ln = node[1].lower()
            if ln in let_names or (ln.startswith("_xlpm.")):
                return
            scope = cur_sheet
            if len(node) > 2 and node[2]:
                try:
                    scope = book.sheet_title(node[2])
                except KeyError:
                    return
            ent = resolve_name(book, node[1], scope, node[3] if len(node) > 3 else None)
            if ent is None:
                t = book.tables.get(ln)
                if t is not None:
                    rr = _sref_resolve(book, t, {"areas": [], "cols": None}, ctx)
                    if type(rr) is Ref:
                        out.append(rr.key())
                elif len(node) > 3:
                    info["external"].append(node[1])
                return
            info["names"].append(ent[2])
            if (scope, ln) in seen_names:
                return
            seen_names.add((scope, ln))
            walk(ent[1], cur_sheet, let_names)
        elif k == "sref":
            tname = node[1]
            t = book.find_table_at(sheet, r, c) if tname is None else book.tables.get(tname.lower())
            if t is None:
                return
            rr = _sref_resolve(book, t, node[2], ctx)
            if type(rr) is Ref:
                out.append(rr.key())
        elif k == "fn":
            if node[1] in ("OFFSET", "INDIRECT"):
                info["dynamic"] = True
            if node[1] == "LET":
                names = set(let_names)
                args = node[2]
                for i in range(0, len(args) - 1, 2):
                    walk(args[i + 1], cur_sheet, names)
                    if args[i][0] == "name":
                        names.add(args[i][1].lower())
                walk(args[-1], cur_sheet, names)
                return
            for a in node[2]:
                walk(a, cur_sheet, let_names)
        elif k == "op":
            walk(node[2], cur_sheet, let_names)
            walk(node[3], cur_sheet, let_names)
        elif k in ("neg", "pos", "pct"):
            walk(node[1], cur_sheet, let_names)
        elif k == "arr":
            for row in node[1]:
                for x in row:
                    walk(x, cur_sheet, let_names)
        elif k == "union":
            for x in node[1]:
                walk(x, cur_sheet, let_names)

    walk(raw.ast, sheet, frozenset())
    # de-duplicate, keep order
    seen = set()
    refs = []
    for x in out:
        if x not in seen:
            seen.add(x)
            refs.append(x)
    return refs, info


# ---------------------------------------------------------------------------
# comparison against Excel's cached values
# ---------------------------------------------------------------------------

REL_TOL = 1e-9
ABS_TOL = 1e-12


def values_agree(ours, cached):
    """(agree: bool, kind) comparing an evaluator value with a cached Excel value."""
    if cached is None:
        if ours is BLANK or ours == "":
            return True, "empty"
        return False, "missing_cache"
    to, tc = type(ours), type(cached)
    if tc is XLError:
        return (to is XLError and ours.code == cached.code), "error"
    if to is XLError:
        return False, "error"
    if tc in NUMT:
        if to is bool:
            return False, "type"
        if to not in NUMT:
            if ours is BLANK and cached == 0:
                return True, "exact"
            return False, "type"
        if ours == cached:
            return True, "exact"
        a, b = Fraction(ours), Fraction(cached)
        d = abs(a - b)
        m = max(abs(a), abs(b))
        if d <= Fraction(REL_TOL) * m:
            return True, "rel_tol"
        if d <= Fraction(ABS_TOL):
            return True, "abs_tol"
        return False, "number"
    if tc is bool:
        return (to is bool and ours == cached), "bool"
    if tc is str:
        if to is str:
            return ours == cached, "str"
        if ours is BLANK and cached == "":
            return True, "str"
        return False, "type"
    return False, "type"


# ---------------------------------------------------------------------------
# inputs heuristic
# ---------------------------------------------------------------------------

INPUT_STYLE_FILLS = {"FFFFCC99"}  # Excel's built-in "Input" cell style fill


def inputs_of(book, max_range_cells=64):
    """Heuristic list of user-input cells.

    A cell is an input candidate when it is not a formula, it is referenced by at least
    one formula through a reference covering at most max_range_cells cells (so lookup
    tables read through big ranges are not inputs), and at least one of:
      * unlocked: its protection 'locked' flag is off;
      * dv: it is the target of a data validation (dropdown lists live here);
      * input_fill: its fill colour belongs to the workbook's input palette, i.e. a
        colour carried by at least 3 unlocked or validation-target cells that formulas
        reference (white and theme-0 backgrounds excluded), or Excel's built-in Input
        style fill.
    Empty cells qualify: in these templates most inputs are blank until the user types.
    Returns a list of dicts sorted by sheet order then row/column.
    """
    referenced = {}
    for sheet, r, c in book.formula_cells():
        refs, _ = precedents(book, sheet, r, c)
        for (sh, r1, c1, r2, c2) in refs:
            if (r2 - r1 + 1) * (c2 - c1 + 1) > max_range_cells:
                continue
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    k = (sh, rr, cc)
                    referenced[k] = referenced.get(k, 0) + 1
    dv_targets = {}
    for sheet, sd in book.sheets.items():
        for dv in sd.validations:
            for (r1, c1, r2, c2) in sqref_ranges(dv["sqref"]):
                r2 = min(r2, max(sd.max_row, r1) + 200)
                for rr in range(r1, r2 + 1):
                    for cc in range(c1, c2 + 1):
                        if (sheet, rr, cc) in referenced:
                            dv_targets[(sheet, rr, cc)] = dv
    palette_count = {}
    for k in referenced:
        sheet, r, c = k
        sd = book.sheets[sheet]
        if book.is_formula(sheet, r, c):
            continue
        st = sd.styles.get((r, c))
        locked = st[0] if st else True
        if (not locked) or k in dv_targets:
            fill = st[1] if st else None
            if fill and fill not in ("FFFFFFFF", "theme:0", "00000000"):
                palette_count[fill] = palette_count.get(fill, 0) + 1
    palette = {f for f, n in palette_count.items() if n >= 3} | INPUT_STYLE_FILLS
    out = []
    for k, nref in referenced.items():
        sheet, r, c = k
        sd = book.sheets[sheet]
        if book.is_formula(sheet, r, c):
            continue
        st = sd.styles.get((r, c))
        locked = st[0] if st else True
        fill = st[1] if st else None
        reasons = []
        if not locked:
            reasons.append("unlocked")
        if k in dv_targets:
            reasons.append("dv")
        if fill in palette:
            reasons.append("input_fill")
        if st and st[3] == "Input":
            reasons.append("input_style")
        if not reasons:
            continue
        v = sd.cells.get((r, c), BLANK)
        kind = ("blank" if v is BLANK else "num" if type(v) in NUMT else "bool" if type(v) is bool
                else "error" if type(v) is XLError else "str")
        ent = {"cell": fmt_ref(sheet, r, c), "sheet": sheet, "row": r, "col": c, "kind": kind,
               "value": _jsonable(v), "reasons": reasons, "referenced_by": nref, "fill": fill}
        dv = dv_targets.get(k)
        if dv is not None:
            ent["dv"] = {"type": dv["type"], "formula1": dv["formula1"],
                         "items": dv_items(book, sheet, dv)}
        out.append(ent)
    order = {t: i for i, t in enumerate(book.sheet_order)}
    out.sort(key=lambda e: (order[e["sheet"]], e["row"], e["col"]))
    return out


def dv_items(book, sheet, dv, limit=500):
    """Items of a list-type data validation: literal list or the cached values of its source range."""
    if dv.get("type") != "list" or not dv.get("formula1"):
        return None
    f = dv["formula1"].strip()
    if f.startswith('"') and f.endswith('"'):
        return [x.strip() for x in f[1:-1].split(",")]
    try:
        ast = parse("=" + f)
    except Exception:
        return None
    dynamic = bool(ast_functions(ast) & {"INDIRECT", "OFFSET"})
    try:
        s = Session(book, use_cache_for=lambda *a: True)
        ctx = Ctx(s, sheet, 1, 1, True)
        v = ev(ast, ctx)
    except Exception:
        return {"dynamic": f, "current": None} if dynamic else None
    if dynamic:
        # dependent dropdown: the list depends on other cells; report it for the stored state
        return {"dynamic": f, "current": _dv_values(s, v, limit)}
    return _dv_values(s, v, limit)


def _dv_values(s, v, limit):
    if type(v) is Ref:
        vals = [x for x in s.ref_flat(v)]
    elif type(v) is Arr:
        vals = list(v.flat())
    elif type(v) is _Multi:
        vals = [x for r in v.refs for x in s.ref_flat(r)]
    else:
        vals = [v]
    items = [_jsonable(x) for x in vals if x is not BLANK and x != "" and type(x) is not XLError]
    return items[:limit]


def _jsonable(v):
    t = type(v)
    if t is Fraction:
        if v.denominator == 1:
            return int(v)
        f = float(v)
        if Fraction(f) == v:
            return f
        return {"frac": "%d/%d" % (v.numerator, v.denominator), "approx": f}
    if t is float:
        return v
    if t is bool or t is str:
        return v
    if v is BLANK or v is None:
        return None
    if t is XLError:
        return {"error": v.code}
    if t is Arr:
        return [[_jsonable(x) for x in row] for row in v.rows]
    if t is Sym:
        return {"symbolic": True}
    return str(v)


# ---------------------------------------------------------------------------
# correctness check
# ---------------------------------------------------------------------------

def _cell_funcs(book, sheet, r, c):
    raw = book.sheets[sheet].cells.get((r, c))
    if raw is None:
        anc = book.sheets[sheet].array_members.get((r, c))
        if anc:
            raw = book.sheets[sheet].cells.get(anc)
    if type(raw) is Formula and raw.ast is not None:
        return ast_functions(raw.ast)
    return set()


def check_book(book, max_examples=40):
    """Evaluate every formula cell from constants only and compare with Excel's cache.

    Two passes.  'full' recomputes everything from constants (TODAY/NOW cells take
    their cached value so their dependants stay comparable; the volatile cell itself
    is reported).  'local' evaluates each formula with its formula precedents read
    from Excel's cache, isolating the formula itself; a full-pass miss whose local
    evaluation agrees is attributed to the precedent that first disagreed.
    """
    cells = list(book.formula_cells())
    res = {"formula_cells": len(cells), "agree": 0, "agree_by": {}, "miss": 0, "reasons": {},
           "examples": [], "unsupported": {}, "circular": [], "parse_errors": len(book.parse_errors)}

    full = Session(book, volatile_cache=True)
    full_vals = {}
    errs = {}

    def run_full():
        order = {t: i for i, t in enumerate(book.sheet_order)}
        for sheet, r, c in sorted(cells, key=lambda k: (order[k[0]], k[2], k[1])):
            try:
                full_vals[(sheet, r, c)] = full.get(sheet, r, c)
            except Unsupported as e:
                errs[(sheet, r, c)] = str(e)
            except RecursionError:
                errs[(sheet, r, c)] = "recursion"
    run_deep(run_full)

    local = Session(book, use_cache_for=lambda sh, rr, cc: True)
    local_vals = {}
    lerrs = {}

    def run_local():
        for k in cells:
            sheet, r, c = k
            sd = book.sheets[sheet]
            raw = sd.cells.get((r, c))
            try:
                if raw is None:
                    anc = sd.array_members[(r, c)]
                    arr = local.memo[sheet].get(("__arr__",) + anc)
                    if arr is None:
                        f = sd.cells[anc]
                        arr = local.eval_formula(sheet, anc[0], anc[1], f)
                        if type(arr) is not Arr:
                            arr = Arr([[arr]])
                        arr = Arr([[F0 if x is BLANK else x for x in row] for row in arr.rows])
                        local.memo[sheet][("__arr__",) + anc] = arr
                    local_vals[k] = _array_member(arr, r - anc[0], c - anc[1], f.array_ref if False else None)
                    continue
                if raw.array_ref is not None and (raw.array_ref[0] != raw.array_ref[2] or raw.array_ref[1] != raw.array_ref[3]):
                    arr = local.memo[sheet].get(("__arr__", r, c))
                    if arr is None:
                        arr = local.eval_formula(sheet, r, c, raw)
                        if type(arr) is not Arr:
                            arr = Arr([[arr]])
                        arr = Arr([[F0 if x is BLANK else x for x in row] for row in arr.rows])
                        local.memo[sheet][("__arr__", r, c)] = arr
                    local_vals[k] = _array_member(arr, 0, 0, None)
                    continue
                v = local.eval_formula(sheet, r, c, raw)
                if type(v) is Arr:
                    v = v.rows[0][0] if v.rows and v.rows[0] else VALUE
                if v is BLANK:
                    v = F0
                local_vals[k] = v
            except Unsupported as e:
                lerrs[k] = str(e)
    run_deep(run_local)

    miss_cells = {}
    for k in cells:
        sheet, r, c = k
        cached = book.cache.get(k)
        funcs = _cell_funcs(book, sheet, r, c)
        if k in errs:
            reason = "unsupported: " + errs[k]
            res["unsupported"][errs[k]] = res["unsupported"].get(errs[k], 0) + 1
            miss_cells[k] = reason
            continue
        ours = full_vals.get(k)
        ok, kind = values_agree(ours, cached)
        if ok:
            res["agree"] += 1
            res["agree_by"][kind] = res["agree_by"].get(kind, 0) + 1
            continue
        if funcs & {"TODAY", "NOW"}:
            miss_cells[k] = "volatile (TODAY/NOW): value depends on the evaluation date"
            continue
        if k in full.circular:
            miss_cells[k] = "circular reference"
            continue
        lv = local_vals.get(k)
        lok, _ = values_agree(lv, cached) if k not in lerrs else (False, None)
        if kind == "missing_cache":
            miss_cells[k] = "missing cache: Excel stored no cached value"
            continue
        if lok:
            miss_cells[k] = "propagated"
            continue
        if kind == "number" and type(ours) in NUMT and type(cached) in NUMT:
            a, b = Fraction(ours), Fraction(cached)
            rel = abs(a - b) / max(abs(a), abs(b))
            if rel < Fraction(1, 10 ** 6):
                miss_cells[k] = "float noise beyond 1e-9 relative (rel %.1e)" % float(rel)
                continue
        miss_cells[k] = "mismatch"
    # attribute propagated misses to a root cause among their precedents
    roots = {}

    def root_of(k, depth=0):
        if k in roots:
            return roots[k]
        reason = miss_cells.get(k)
        if reason != "propagated" or depth > 2000:
            roots[k] = (k, reason)
            return roots[k]
        roots[k] = (k, "propagated (cycle)")
        refs, info = precedents(book, *k)
        found = None
        for (sh, r1, c1, r2, c2) in refs:
            if (r2 - r1 + 1) * (c2 - c1 + 1) > 200000:
                continue
            for rr in range(r1, r2 + 1):
                for cc in range(c1, c2 + 1):
                    kk = (sh, rr, cc)
                    if kk in miss_cells and kk != k:
                        found = kk
                        break
                if found:
                    break
            if found:
                break
        if found is None:
            roots[k] = (k, "propagated (dynamic precedent)")
        else:
            roots[k] = root_of(found, depth + 1)
        return roots[k]

    def classify(k):
        reason = miss_cells[k]
        if reason == "propagated":
            rk, rr = run_deep(root_of, k)
            return "propagated from %s: %s" % (fmt_ref(*rk), _reason_class(rr))
        return reason

    for k, reason in miss_cells.items():
        res["miss"] += 1
        full_reason = classify(k)
        cls = _reason_class(full_reason) if not full_reason.startswith("propagated") else "propagated: " + full_reason.split(": ", 1)[-1]
        res["reasons"][cls] = res["reasons"].get(cls, 0) + 1
        if len(res["examples"]) < max_examples or (not full_reason.startswith("propagated") and len(res["examples"]) < max_examples * 3):
            sheet, r, c = k
            raw = book.sheets[sheet].cells.get((r, c))
            res["examples"].append({
                "cell": fmt_ref(sheet, r, c), "reason": full_reason,
                "formula": (raw.text[:300] if type(raw) is Formula else "(array member)"),
                "ours": _jsonable(full_vals.get(k)), "cached": _jsonable(book.cache.get(k)),
                "local": _jsonable(local_vals.get(k)) if k not in lerrs else ("unsupported: " + lerrs[k])})
    res["circular"] = [fmt_ref(*k) for k in sorted(full.circular)][:50]
    n = res["formula_cells"]
    res["agreement_pct"] = round(100.0 * res["agree"] / n, 4) if n else 100.0
    unsup = sum(v for kk, v in res["reasons"].items() if kk.startswith("unsupported"))
    sup = n - unsup
    res["supported_cells"] = sup
    res["agreement_pct_supported"] = round(100.0 * res["agree"] / sup, 4) if sup else 100.0
    res["full_values"] = full_vals
    res["miss_cells"] = miss_cells
    return res


def _reason_class(reason):
    if reason is None:
        return "unknown"
    if reason.startswith("float noise"):
        return "float noise beyond 1e-9 relative"
    if reason.startswith("unsupported"):
        return reason
    return reason


# ---------------------------------------------------------------------------
# Z3 translation (symbolic values)
# ---------------------------------------------------------------------------

_z3 = None


def _Z():
    global _z3
    if _z3 is None:
        import z3
        _z3 = z3
    return _z3


class Sym:
    """A symbolic Excel value: guarded cases [(guard, kind, payload)].

    kind 'n' payload z3 Real; 'b' z3 Bool; 's' Python str or z3 String; 'e' error code;
    'blank' None.  Guards are mutually exclusive and cover all models.
    """
    __slots__ = ("cases",)

    def __init__(self, cases):
        self.cases = cases

    @staticmethod
    def const(v):
        return Sym(_lift_cases(v))

    def __repr__(self):
        return "Sym(%r)" % (self.cases,)


def _true():
    return _Z().BoolVal(True)


def _is_true(g):
    return _Z().is_true(g)


def _is_false(g):
    return _Z().is_false(g)


def _and(a, b):
    z3 = _Z()
    if z3.is_true(a):
        return b
    if z3.is_true(b):
        return a
    if z3.is_false(a) or z3.is_false(b):
        return z3.BoolVal(False)
    return z3.And(a, b)


def _or(a, b):
    z3 = _Z()
    if z3.is_false(a):
        return b
    if z3.is_false(b):
        return a
    if z3.is_true(a) or z3.is_true(b):
        return z3.BoolVal(True)
    return z3.Or(a, b)


def _not(a):
    z3 = _Z()
    if z3.is_true(a):
        return z3.BoolVal(False)
    if z3.is_false(a):
        return z3.BoolVal(True)
    return z3.Not(a)


def _ite(c, a, b):
    z3 = _Z()
    if z3.is_true(c):
        return a
    if z3.is_false(c):
        return b
    if a.eq(b):
        return a
    return z3.If(c, a, b)


def _rv(x):
    z3 = _Z()
    if type(x) is float:
        x = Fraction(x)
    return z3.RealVal(x) if type(x) is not Fraction else z3.RealVal("%d/%d" % (x.numerator, x.denominator))


def _lift_cases(v):
    """Concrete value or Sym -> list of cases."""
    z3 = _Z()
    if type(v) is Sym:
        return v.cases
    t = _true()
    if type(v) in NUMT:
        return [(t, "n", _rv(v))]
    if type(v) is bool:
        return [(t, "b", z3.BoolVal(v))]
    if type(v) is str:
        return [(t, "s", v)]
    if type(v) is XLError:
        return [(t, "e", v.code)]
    if v is BLANK:
        return [(t, "blank", None)]
    if type(v) is Arr:
        raise Unsupported("array value inside symbolic expression")
    if type(v) is Ref:
        raise Unsupported("reference value inside symbolic expression")
    raise Unsupported("value %r" % (v,))


def _mk(cases):
    """Normalise cases: drop false guards, merge same-kind cases; collapse to concrete if possible."""
    z3 = _Z()
    merged = []
    idx = {}
    for g, k, p in cases:
        if z3.is_false(g):
            continue
        if k == "n" or k == "b" or (k == "s" and not isinstance(p, str)):
            key = (k, None)
        elif k == "s":
            key = ("s", p)
        elif k == "e":
            key = ("e", p)
        else:
            key = (k, None)
        if key in idx:
            i = idx[key]
            g0, k0, p0 = merged[i]
            if k in ("n", "b") or (k == "s" and not isinstance(p, str)):
                p0z = p0 if not isinstance(p0, str) else z3.StringVal(p0)
                pz = p if not isinstance(p, str) else z3.StringVal(p)
                merged[i] = (_or(g0, g), k, _ite(g0, p0z, pz))
            else:
                merged[i] = (_or(g0, g), k, p0)
        else:
            idx[key] = len(merged)
            merged.append((g, k, p))
    if not merged:
        return NA
    if len(merged) == 1:
        g, k, p = merged[0]
        conc = _concrete(k, p)
        if conc is not _MISSING:
            return conc
        return Sym([(_true(), k, p)])
    return Sym(merged)


def _concrete(k, p):
    z3 = _Z()
    if k == "n":
        q = z3.simplify(p) if not z3.is_rational_value(p) else p
        if z3.is_rational_value(q):
            return Fraction(q.numerator_as_long(), q.denominator_as_long())
        return _MISSING
    if k == "b":
        if z3.is_true(p):
            return True
        if z3.is_false(p):
            return False
        return _MISSING
    if k == "s" and isinstance(p, str):
        return p
    if k == "e":
        return XLError(p)
    if k == "blank":
        return BLANK
    return _MISSING


def _case_num(g, k, p):
    """Arithmetic coercion of one case -> (guard, 'n', expr) or (guard, 'e', code)."""
    z3 = _Z()
    if k == "n":
        return (g, "n", p)
    if k == "b":
        return (g, "n", z3.If(p, z3.RealVal(1), z3.RealVal(0)))
    if k == "blank":
        return (g, "n", z3.RealVal(0))
    if k == "s":
        if isinstance(p, str):
            n = text_to_num(p)
            return (g, "e", "#VALUE!") if n is None else (g, "n", _rv(n))
        raise Unsupported("symbolic string used as a number")
    return (g, "e", p)


def sym_arith(op, a, b, sumproduct=False):
    z3 = _Z()
    out = []
    for ga, ka, pa in _lift_cases(a):
        ca = _case_num(ga, ka, pa) if not sumproduct else _sp_num(ga, ka, pa)
        for gb, kb, pb in _lift_cases(b):
            g = _and(ga, gb)
            if z3.is_false(g):
                continue
            cb = _case_num(gb, kb, pb) if not sumproduct else _sp_num(gb, kb, pb)
            if ca[1] == "e":
                out.append((g, "e", ca[2]))
                continue
            if cb[1] == "e":
                out.append((g, "e", cb[2]))
                continue
            x, y = ca[2], cb[2]
            if op == "+":
                out.append((g, "n", x + y))
            elif op == "-":
                out.append((g, "n", x - y))
            elif op == "*":
                out.append((g, "n", x * y))
            elif op == "/":
                nz = _Z().simplify(y != 0)
                out.append((_and(g, nz), "n", x / y))
                out.append((_and(g, _not(nz)), "e", "#DIV/0!"))
            elif op == "^":
                if z3.is_rational_value(y):
                    q = Fraction(y.numerator_as_long(), y.denominator_as_long())
                    out.extend(_sym_pow_const(g, x, q))
                    continue
                raise Unsupported("symbolic power with a symbolic exponent")
            else:
                raise Unsupported(op)
    return _mk(out)


def _sym_pow_const(g, x, q):
    """Cases of x^q for a constant rational q, matching power(): 0^0 -> #NUM!, 0^negative ->
    #DIV/0!, negative^non-integer -> #NUM!.  Integer exponents (|q| <= 64) are products;
    other rationals with denominator <= 100 become z3 power terms (algebraic values)."""
    z3 = _Z()
    if z3.is_rational_value(x):
        xv = Fraction(x.numerator_as_long(), x.denominator_as_long())
        v = power(xv, q)
        return [(g, "e", v.code)] if type(v) is XLError else [(g, "n", _rv(v))]
    zero = z3.RealVal(0)
    if q == 0:
        nz = x != zero
        return [(_and(g, nz), "n", z3.RealVal(1)), (_and(g, _not(nz)), "e", "#NUM!")]
    if q.denominator == 1 and abs(q.numerator) <= 64:
        r = z3.RealVal(1)
        for _ in range(abs(q.numerator)):
            r = r * x
        if q > 0:
            return [(g, "n", r)]
        nz = x != zero
        return [(_and(g, nz), "n", 1 / r), (_and(g, _not(nz)), "e", "#DIV/0!")]
    if q.denominator > 100 or abs(q.numerator) > 1000:
        raise Unsupported("symbolic power with exponent %s" % q)
    pos, neg = x > zero, x < zero
    z_case = (_and(g, x == zero), "n", zero) if q > 0 else (_and(g, x == zero), "e", "#DIV/0!")
    if q.denominator == 1:  # large integer exponent: z3 power of a negative base is fine
        return [(_and(g, x != zero), "n", x ** _rv(q)), z_case]
    return [(_and(g, pos), "n", x ** _rv(q)), z_case, (_and(g, neg), "e", "#NUM!")]


def _sp_num(g, k, p):
    # SUMPRODUCT treats non-numbers as zero
    z3 = _Z()
    if k == "n":
        return (g, "n", p)
    if k == "e":
        return (g, "e", p)
    return (g, "n", z3.RealVal(0))


def _case_text(g, k, p):
    z3 = _Z()
    if k == "s":
        return (g, "s", p)
    if k == "blank":
        return (g, "s", "")
    if k == "b":
        if z3.is_true(p):
            return (g, "s", "TRUE")
        if z3.is_false(p):
            return (g, "s", "FALSE")
        return (g, "s", z3.If(p, z3.StringVal("TRUE"), z3.StringVal("FALSE")))
    if k == "n":
        c = _concrete("n", p)
        if c is not _MISSING:
            return (g, "s", num_to_text(c))
        raise Unsupported("symbolic number converted to text")
    return (g, "e", p)


def sym_concat(a, b):
    z3 = _Z()
    out = []
    for ga, ka, pa in _lift_cases(a):
        ca = _case_text(ga, ka, pa)
        for gb, kb, pb in _lift_cases(b):
            g = _and(ga, gb)
            if z3.is_false(g):
                continue
            cb = _case_text(gb, kb, pb)
            if ca[1] == "e":
                out.append((g, "e", ca[2]))
            elif cb[1] == "e":
                out.append((g, "e", cb[2]))
            elif isinstance(ca[2], str) and isinstance(cb[2], str):
                out.append((g, "s", ca[2] + cb[2]))
            else:
                x = ca[2] if not isinstance(ca[2], str) else z3.StringVal(ca[2])
                y = cb[2] if not isinstance(cb[2], str) else z3.StringVal(cb[2])
                out.append((g, "s", z3.Concat(x, y)))
    return _mk(out)


_RANK = {"n": 0, "s": 1, "b": 2}


def sym_compare(op, a, b):
    z3 = _Z()
    out = []
    for ga, ka, pa in _lift_cases(a):
        for gb, kb, pb in _lift_cases(b):
            g = _and(ga, gb)
            if z3.is_false(g):
                continue
            if ka == "e":
                out.append((g, "e", pa))
                continue
            if kb == "e":
                out.append((g, "e", pb))
                continue
            x_k, x = ka, pa
            y_k, y = kb, pb
            if x_k == "blank" and y_k == "blank":
                out.append((g, "b", z3.BoolVal(_CMP[op](0))))
                continue
            if x_k == "blank":
                x_k, x = y_k, (z3.RealVal(0) if y_k == "n" else ("" if y_k == "s" else z3.BoolVal(False)))
            if y_k == "blank":
                y_k, y = x_k, (z3.RealVal(0) if x_k == "n" else ("" if x_k == "s" else z3.BoolVal(False)))
            if x_k != y_k:
                c = -1 if _RANK[x_k] < _RANK[y_k] else 1
                out.append((g, "b", z3.BoolVal(_CMP[op](c))))
                continue
            if x_k == "n":
                if (type(x) is float or type(y) is float):
                    raise Unsupported("float compare")
                r = {"=": lambda: x == y, "<>": lambda: x != y, "<": lambda: x < y, ">": lambda: x > y,
                     "<=": lambda: x <= y, ">=": lambda: x >= y}[op]()
                out.append((g, "b", z3.simplify(r) if (z3.is_rational_value(x) and z3.is_rational_value(y)) else r))
            elif x_k == "b":
                xi = z3.If(x, z3.IntVal(1), z3.IntVal(0))
                yi = z3.If(y, z3.IntVal(1), z3.IntVal(0))
                r = {"=": xi == yi, "<>": xi != yi, "<": xi < yi, ">": xi > yi, "<=": xi <= yi, ">=": xi >= yi}[op]
                out.append((g, "b", r))
            else:
                if isinstance(x, str) and isinstance(y, str):
                    c = compare(x, y)
                    out.append((g, "b", z3.BoolVal(_CMP[op](c))))
                elif op in ("=", "<>"):
                    # case-sensitive equality for symbolic strings (documented limitation)
                    xs = x if not isinstance(x, str) else z3.StringVal(x)
                    ys = y if not isinstance(y, str) else z3.StringVal(y)
                    out.append((g, "b", (xs == ys) if op == "=" else (xs != ys)))
                else:
                    raise Unsupported("ordering comparison of symbolic strings")
    return _mk(out)


def _case_bool(g, k, p):
    z3 = _Z()
    if k == "b":
        return (g, "b", p)
    if k == "n":
        return (g, "b", p != 0)
    if k == "blank":
        return (g, "b", z3.BoolVal(False))
    if k == "s":
        if isinstance(p, str):
            u = p.strip().upper()
            if u == "TRUE":
                return (g, "b", z3.BoolVal(True))
            if u == "FALSE":
                return (g, "b", z3.BoolVal(False))
            return (g, "e", "#VALUE!")
        raise Unsupported("symbolic string used as a condition")
    return (g, "e", p)


def _cond_split(c):
    """Sym condition -> (true_guard, false_guard, error_cases)."""
    z3 = _Z()
    tg = z3.BoolVal(False)
    fg = z3.BoolVal(False)
    errs = []
    for g, k, p in _lift_cases(c):
        cg = _case_bool(g, k, p)
        if cg[1] == "e":
            errs.append(cg)
            continue
        tg = _or(tg, _and(g, cg[2]))
        fg = _or(fg, _and(g, _not(cg[2])))
    return tg, fg, errs


def sym_if_values(c, a, b):
    tg, fg, errs = _cond_split(c)
    out = list(errs)
    for g, k, p in _lift_cases(a):
        out.append((_and(tg, g), k, p))
    for g, k, p in _lift_cases(b):
        out.append((_and(fg, g), k, p))
    return _mk(out)


def sym_if(ctx, c, nodes):
    if len(nodes) > 1:
        a = F0 if nodes[1][0] == "miss" else sym_branch(nodes[1], ctx)
    else:
        a = True
    if len(nodes) > 2:
        b = F0 if nodes[2][0] == "miss" else sym_branch(nodes[2], ctx)
    else:
        b = False
    if a is BLANK:
        a = F0
    if b is BLANK:
        b = F0
    if type(a) is Arr or type(b) is Arr:
        return lift(lambda x, y: sym_if_values(c, x, y), [a, b])
    return sym_if_values(c, a, b)


def sym_iferror(v, alt, na_only):
    z3 = _Z()
    if alt is BLANK:
        alt = F0
    out = []
    for g, k, p in _lift_cases(v):
        if k == "e" and (not na_only or p == "#N/A"):
            for ga, kb, pb in _lift_cases(alt):
                out.append((_and(g, ga), kb, pb))
        elif k == "blank":
            out.append((g, "n", z3.RealVal(0)))
        else:
            out.append((g, k, p))
    return _mk(out)


def sym_not(v):
    z3 = _Z()
    out = []
    for g, k, p in _lift_cases(v):
        cg = _case_bool(g, k, p)
        if cg[1] == "e":
            out.append(cg)
        else:
            out.append((g, "b", _not(cg[2]) if z3.is_bool(cg[2]) else z3.Not(cg[2])))
    return _mk(out)


def sym_logical(acc, syms, is_and):
    z3 = _Z()
    cur = Sym.const(bool(acc))
    for s in syms:
        out = []
        for g1, k1, p1 in _lift_cases(cur):
            for g2, k2, p2 in _lift_cases(s):
                g = _and(g1, g2)
                if z3.is_false(g):
                    continue
                if k1 == "e":
                    out.append((g, "e", p1))
                    continue
                if k2 == "e":
                    out.append((g, "e", p2))
                    continue
                if k2 in ("s", "blank"):
                    # text and blanks inside ranges are ignored by AND/OR
                    out.append((g, k1, p1))
                    continue
                b2 = _case_bool(g2, k2, p2)[2]
                out.append((g, "b", z3.And(p1, b2) if is_and else z3.Or(p1, b2)))
        cur = _mk(out)
    return cur


def sym_is(v, kind):
    z3 = _Z()
    g_true = z3.BoolVal(False)
    for g, k, p in _lift_cases(v):
        hit = ((kind == "error" and k == "e") or (kind == "err" and k == "e" and p != "#N/A") or
               (kind == "na" and k == "e" and p == "#N/A") or (kind == "num" and k == "n") or
               (kind == "str" and k == "s") or (kind == "nonstr" and k != "s") or
               (kind == "bool" and k == "b") or (kind == "blank" and k == "blank"))
        if hit:
            g_true = _or(g_true, g)
    return _mk([(g_true, "b", z3.BoolVal(True)), (_not(g_true), "b", z3.BoolVal(False))])


def _num_cases(v):
    return [_case_num(g, k, p) for g, k, p in _lift_cases(v)]


def sym_abs(x):
    z3 = _Z()
    out = []
    for g, k, p in _num_cases(x):
        out.append((g, k, z3.If(p < 0, -p, p) if k == "n" else p))
    return _mk(out)


def sym_sqrt(x):
    z3 = _Z()
    out = []
    for g, k, p in _num_cases(x):
        if k != "n":
            out.append((g, k, p))
            continue
        ok = p >= 0
        out.append((_and(g, ok), "n", p ** z3.RealVal("1/2")))
        out.append((_and(g, _not(ok)), "e", "#NUM!"))
    return _mk(out)


def sym_floor(x):
    z3 = _Z()
    return _mk([(g, k, z3.ToReal(z3.ToInt(p)) if k == "n" else p) for g, k, p in _num_cases(x)])


def sym_round(x, d, mode):
    """ROUND/ROUNDUP/ROUNDDOWN with a constant digit count, exactly via ToInt (floor)."""
    z3 = _Z()
    if type(d) is Sym:
        raise Unsupported("ROUND with symbolic digits")
    dn = to_num(d)
    if type(dn) is XLError:
        return dn
    dn = int(math.trunc(dn))
    scale = _rv(Fraction(10) ** dn)
    out = []
    for g, k, p in _num_cases(x):
        if k != "n":
            out.append((g, k, p))
            continue
        s = p * scale
        if mode == "half":
            pos = z3.ToReal(z3.ToInt(s + z3.RealVal("1/2")))
            neg = -z3.ToReal(z3.ToInt(-s + z3.RealVal("1/2")))
        elif mode == "up":
            pos = -z3.ToReal(z3.ToInt(-s))
            neg = z3.ToReal(z3.ToInt(s))
        else:
            pos = z3.ToReal(z3.ToInt(s))
            neg = -z3.ToReal(z3.ToInt(-s))
        out.append((g, "n", z3.If(s >= 0, pos, neg) / scale))
    return _mk(out)


def sym_sign(x):
    z3 = _Z()
    one, zero = z3.RealVal(1), z3.RealVal(0)
    return _mk([(g, k, z3.If(p > 0, one, z3.If(p < 0, -one, zero)) if k == "n" else p)
                for g, k, p in _num_cases(x)])


def sym_mod(a, b):
    """MOD(a, b) = a - b*floor(a/b); b = 0 -> #DIV/0!."""
    z3 = _Z()
    out = []
    for ga, ka, pa in _num_cases(a):
        for gb, kb, pb in _num_cases(b):
            g = _and(ga, gb)
            if _is_false(g):
                continue
            if ka == "e":
                out.append((g, "e", pa))
                continue
            if kb == "e":
                out.append((g, "e", pb))
                continue
            nz = z3.simplify(pb != 0)
            out.append((_and(g, nz), "n", pa - pb * z3.ToReal(z3.ToInt(pa / pb))))
            out.append((_and(g, _not(nz)), "e", "#DIV/0!"))
    return _mk(out)


def sym_ceil_floor(x, sig, ceil):
    """CEILING/FLOOR with a constant significance (as _ceiling/_floor)."""
    z3 = _Z()
    if type(sig) is Sym:
        raise Unsupported("CEILING/FLOOR with symbolic significance")
    sg = to_num(sig)
    if type(sg) is XLError:
        return sg
    out = []
    for g, k, p in _num_cases(x):
        if k != "n":
            out.append((g, k, p))
            continue
        if sg == 0:
            out.append((g, "n", z3.RealVal(0)) if ceil else (g, "e", "#DIV/0!"))
            continue
        q = _rv(sg)
        val = (-z3.ToReal(z3.ToInt(-p / q)) if ceil else z3.ToReal(z3.ToInt(p / q))) * q
        if sg < 0:
            bad = p > 0
            out.append((_and(g, bad), "e", "#NUM!"))
            out.append((_and(g, _not(bad)), "n", val))
        else:
            out.append((g, "n", val))
    return _mk(out)


def sym_len(x):
    """LEN of a symbolic value: z3 Length for text; constants via the concrete LEN."""
    z3 = _Z()
    out = []
    for g, k, p in _lift_cases(x):
        c = _concrete(k, p)
        if c is not _MISSING:
            v = _len(to_text(c)) if type(c) is not XLError else c
            out.extend((_and(g, g2), k2, p2) for g2, k2, p2 in _lift_cases(v))
        elif k == "s":
            out.append((g, "n", z3.ToReal(z3.Length(p))))
        elif k == "b":
            out.append((g, "n", z3.If(p, z3.RealVal(4), z3.RealVal(5))))
        else:
            raise Unsupported("LEN of a symbolic number")
    return _mk(out)


def sym_affine(x, f):
    """Apply an exact affine map f (Fraction -> Fraction) to a symbolic number."""
    z3 = _Z()
    b = f(F0)
    a = f(F1) - b
    out = []
    for g, k, p in _num_cases(x):
        out.append((g, k, p * _rv(a) + _rv(b) if k == "n" else p))
    return _mk(out)


def sym_sum(total, syms):
    acc = total
    for s, direct in syms:
        if direct:
            acc = sym_arith("+", acc, s)
        else:
            # inside ranges only numbers count
            z3 = _Z()
            cs = []
            for g, k, p in _lift_cases(s):
                if k == "n" or k == "e":
                    cs.append((g, k, p))
                else:
                    cs.append((g, "n", z3.RealVal(0)))
            acc = sym_arith("+", acc, _mk(cs))
    return acc


def sym_minmax(nums, syms, is_max):
    z3 = _Z()
    cur = (max(nums) if is_max else min(nums)) if nums else None
    curv = Sym.const(cur) if cur is not None else None
    have = curv is not None
    for s, direct in syms:
        cs = []
        for g, k, p in _lift_cases(s):
            if k == "e":
                cs.append((g, "e", p))
            elif k == "n":
                cs.append((g, "n", p))
            elif direct:
                cs.append(_case_num(g, k, p))
            else:
                cs.append((g, "skip", None))
        if curv is None:
            out = []
            for g, k, p in cs:
                out.append((g, k, p) if k != "skip" else (g, "none", None))
            curv = Sym(out)
            continue
        out = []
        for g1, k1, p1 in curv.cases if type(curv) is Sym else _lift_cases(curv):
            for g2, k2, p2 in cs:
                g = _and(g1, g2)
                if z3.is_false(g):
                    continue
                if k1 == "e":
                    out.append((g, "e", p1))
                elif k2 == "e":
                    out.append((g, "e", p2))
                elif k2 == "skip":
                    out.append((g, k1, p1))
                elif k1 == "none":
                    out.append((g, k2, p2))
                else:
                    out.append((g, "n", z3.If(p1 >= p2, p1, p2) if is_max else z3.If(p1 <= p2, p1, p2)))
        curv = Sym(out)
    out = []
    for g, k, p in curv.cases:
        if k == "none":
            out.append((g, "n", z3.RealVal(0)))
        else:
            out.append((g, k, p))
    return _mk(out)


def sym_average(nums, syms):
    z3 = _Z()
    total = Sym.const(_sum(nums))
    count = Sym.const(Fraction(len(nums)))
    for s, direct in syms:
        cs_v, cs_c = [], []
        for g, k, p in _lift_cases(s):
            if k == "e":
                cs_v.append((g, "e", p))
                cs_c.append((g, "n", z3.RealVal(0)))
            elif k == "n" or direct:
                c = _case_num(g, k, p)
                cs_v.append(c)
                cs_c.append((g, "n", z3.RealVal(1)))
            else:
                cs_v.append((g, "n", z3.RealVal(0)))
                cs_c.append((g, "n", z3.RealVal(0)))
        total = sym_arith("+", total, _mk(cs_v))
        count = sym_arith("+", count, _mk(cs_c))
    return sym_arith("/", total, count)


def _sym_eq_case(kk, pk, v):
    """z3 Bool: symbolic key case (kk, pk) exactly matches constant v (lookup equality)."""
    z3 = _Z()
    tv = type(v)
    if kk == "n":
        return (pk == _rv(v)) if tv in NUMT else z3.BoolVal(False)
    if kk == "b":
        return (pk == z3.BoolVal(v)) if tv is bool else z3.BoolVal(False)
    if kk == "s":
        if tv is not str:
            return z3.BoolVal(False)
        if isinstance(pk, str):
            return z3.BoolVal(pk.lower() == v.lower())
        return pk == z3.StringVal(v)
    return z3.BoolVal(False)


def sym_match(key, vals, mtype, reverse=False):
    """Symbolic MATCH over concrete values (or symbolic key over a symbolic vector of cells)."""
    z3 = _Z()
    mtype = to_num(mtype) if type(mtype) is not Sym else None
    if mtype is None:
        raise Unsupported("symbolic match type")
    if any(type(x) is Sym for x in vals):
        if mtype != 0:
            raise Unsupported("approximate match over symbolic cells")
        return _sym_match_symvec(key, vals, reverse)
    out = []
    for gk, kk, pk in _lift_cases(key):
        if kk == "e":
            out.append((gk, "e", pk))
            continue
        if kk == "blank":
            kk, pk = "n", z3.RealVal(0)
        if kk == "s" and isinstance(pk, str):
            # concrete string key: evaluate concretely
            if mtype == 0:
                i = None
                if _has_wild(pk):
                    rx = _wild_regex(pk)
                    rng = range(len(vals) - 1, -1, -1) if reverse else range(len(vals))
                    for j in rng:
                        if type(vals[j]) is str and rx.match(vals[j]):
                            i = j
                            break
                else:
                    rng = range(len(vals) - 1, -1, -1) if reverse else range(len(vals))
                    for j in rng:
                        if _lookup_eq(vals[j], pk):
                            i = j
                            break
            else:
                i = _approx_index(vals, pk, descending=mtype < 0)
            out.append((gk, "e", "#N/A") if i is None else (gk, "n", z3.RealVal(i + 1)))
            continue
        if mtype == 0:
            rng = list(range(len(vals)))
            if reverse:
                rng = rng[::-1]
            pos = None
            nohit = z3.BoolVal(True)
            expr = None
            conds = []
            for j in rng:
                c = z3.simplify(_sym_eq_case(kk, pk, vals[j]))
                if z3.is_false(c):
                    continue
                conds.append((c, j))
            # first hit wins: build nested If from the back
            hit_any = z3.BoolVal(False)
            for c, j in conds:
                hit_any = _or(hit_any, c)
            for c, j in reversed(conds):
                expr = z3.RealVal(j + 1) if expr is None else z3.If(c, z3.RealVal(j + 1), expr)
            if expr is None:
                out.append((gk, "e", "#N/A"))
            else:
                out.append((_and(gk, hit_any), "n", expr))
                out.append((_and(gk, _not(hit_any)), "e", "#N/A"))
            continue
        # approximate: require the comparable values to be sorted, then largest <= key
        if kk != "n":
            raise Unsupported("symbolic approximate match on non-numbers")
        nums = [(j, v) for j, v in enumerate(vals) if type(v) in NUMT]
        seq = [v for _, v in nums]
        desc = mtype < 0
        if seq != sorted(seq, reverse=desc) or len(nums) != len([v for v in vals if v is not BLANK]):
            raise Unsupported("symbolic approximate match over unsorted or mixed-type values")
        if not nums:
            out.append((gk, "e", "#N/A"))
            continue
        expr = None
        if not desc:
            # position of the last value <= key
            for j, v in nums:
                cond = pk >= _rv(v)
                expr = z3.RealVal(j + 1) if expr is None else z3.If(cond, z3.RealVal(j + 1), expr)
            ok = pk >= _rv(nums[0][1])
        else:
            for j, v in nums:
                cond = pk <= _rv(v)
                expr = z3.RealVal(j + 1) if expr is None else z3.If(cond, z3.RealVal(j + 1), expr)
            ok = pk <= _rv(nums[0][1])
        out.append((_and(gk, ok), "n", expr))
        out.append((_and(gk, _not(ok)), "e", "#N/A"))
    return _mk(out)


def _sym_match_symvec(key, vals, reverse):
    """Exact MATCH where some vector cells are symbolic (inputs inside the lookup column)."""
    z3 = _Z()
    out = []
    for gk, kk, pk in _lift_cases(key):
        if kk == "e":
            out.append((gk, "e", pk))
            continue
        if kk == "blank":
            kk, pk = "n", z3.RealVal(0)
        if kk == "s" and isinstance(pk, str) and _has_wild(pk):
            raise Unsupported("wildcard match over symbolic cells")
        conds = []
        for j, v in enumerate(vals):
            if type(v) is Sym:
                c = z3.BoolVal(False)
                for gv, kv, pv in v.cases:
                    if kv != kk or kv in ("e", "blank"):
                        continue
                    if kk == "s":
                        if isinstance(pk, str) and isinstance(pv, str):
                            eq = z3.BoolVal(pk.lower() == pv.lower())
                        else:
                            a = z3.StringVal(pk) if isinstance(pk, str) else pk
                            b = z3.StringVal(pv) if isinstance(pv, str) else pv
                            eq = a == b   # case-sensitive for symbolic text (documented limitation)
                    else:
                        eq = pk == pv
                    c = _or(c, _and(gv, eq))
            else:
                c = _sym_eq_case(kk, pk, v)
            c = z3.simplify(c)
            if not z3.is_false(c):
                conds.append((c, j))
        if reverse:
            conds = conds[::-1]
        if not conds:
            out.append((gk, "e", "#N/A"))
            continue
        hit_any = z3.BoolVal(False)
        expr = None
        for c, j in conds:
            hit_any = _or(hit_any, c)
        for c, j in reversed(conds):
            expr = z3.RealVal(j + 1) if expr is None else z3.If(c, z3.RealVal(j + 1), expr)
        out.append((_and(gk, hit_any), "n", expr))
        out.append((_and(gk, _not(hit_any)), "e", "#N/A"))
    return _mk(out)


def sym_pick(pos, outs, not_found=None):
    """outs[pos-1] for a symbolic 1-based position (errors in pos propagate, or not_found)."""
    z3 = _Z()
    out = []
    for g, k, p in _lift_cases(pos):
        if k == "e":
            if not_found is not None and p == "#N/A":
                for g2, k2, p2 in _lift_cases(not_found):
                    out.append((_and(g, g2), k2, p2))
            else:
                out.append((g, "e", p))
            continue
        if k != "n":
            out.append((g, "e", "#VALUE!"))
            continue
        c = _concrete("n", p)
        if c is not _MISSING:
            i = int(c)
            v = outs[i - 1] if 1 <= i <= len(outs) else REF
            for g2, k2, p2 in _lift_cases(F0 if v is BLANK else v):
                out.append((_and(g, g2), k2, p2))
            continue
        for i, v in enumerate(outs):
            hit = z3.simplify(p == z3.RealVal(i + 1))
            if z3.is_false(hit):
                continue
            for g2, k2, p2 in _lift_cases(F0 if v is BLANK else v):
                out.append((_and(_and(g, hit), g2), k2, p2))
    return _mk(out)


UNMODELLED = "#UNMODELLED!"   # error kind for input regions the translator does not model


def _leaves(p, limit=4096):
    """Possible values of a z3 numeric term built from If over constants, else None."""
    z3 = _Z()
    out = set()
    stack = [p]
    while stack:
        e = stack.pop()
        if z3.is_rational_value(e):
            out.add(Fraction(e.numerator_as_long(), e.denominator_as_long()))
        elif z3.is_int_value(e):
            out.add(Fraction(e.as_long()))
        elif z3.is_app_of(e, z3.Z3_OP_ITE):
            stack.append(e.arg(1))
            stack.append(e.arg(2))
        elif z3.is_app_of(e, z3.Z3_OP_TO_REAL):
            stack.append(e.arg(0))
        else:
            return None
        if len(out) > limit:
            return None
    return out


def _sym_int_buckets(p, n):
    """Partition a symbolic index p (truncated toward zero) into buckets.

    Returns [(guard, k)] where k is -1 for negative, 0..n, or n+1 for > n.  When p is an
    If-tree of constants the buckets are exact equalities on its leaves; otherwise they
    are integer ranges of trunc(p).
    """
    z3 = _Z()
    lv = _leaves(p)
    if lv is not None:
        groups = {}
        for x in lv:
            k = int(x) if x >= 0 else -int(-x)   # truncation toward zero
            k = -1 if k < 0 else (n + 1 if k > n else k)
            groups.setdefault(k, []).append(x)
        out = []
        for k, xs in sorted(groups.items()):
            g = z3.BoolVal(False)
            for x in xs:
                g = _or(g, p == _rv(x))
            out.append((z3.simplify(g) if len(xs) > 1 else g, k))
        return out
    t = z3.If(p >= 0, z3.ToInt(p), -z3.ToInt(-p))
    out = [(t < 0, -1)]
    out += [(t == k, k) for k in range(0, n + 1)]
    out.append((t > n, n + 1))
    return out


def sym_index(ctx, a, rv, cv):
    """INDEX with a symbolic row/column: each reachable position is evaluated by the
    concrete INDEX (so #VALUE!/#REF! match it exactly).  Position 0 with a multi-cell
    area (a whole row/column reference) is not modelled: it becomes #UNMODELLED!."""
    nr, nc = (a.nrows, a.ncols)
    if nr == 1 and cv is None:
        rv, cv = F1, rv
    if cv is None:
        cv = F1 if nc == 1 else F0
    out = []
    for gr, kr, pr in _num_cases(rv):
        if kr == "e":
            out.append((gr, "e", pr))
            continue
        for gc, kc, pc in _num_cases(cv):
            g = _and(gr, gc)
            if kc == "e":
                out.append((g, "e", pc))
                continue
            rb = _sym_int_buckets(pr, nr)
            cb = _sym_int_buckets(pc, nc)
            for g1, i in rb:
                for g2, j in cb:
                    gg = _and(g, _and(g1, g2))
                    if _is_false(gg):
                        continue
                    v = _index_ref(a, Fraction(i), Fraction(j)) if type(a) is Ref else _index_arr(a, Fraction(i), Fraction(j))
                    if type(v) is Ref:
                        if v.r1 == v.r2 and v.c1 == v.c2:
                            v = ctx.s.get(v.sheet, v.r1, v.c1)
                        else:
                            ctx.s.notes.add("INDEX position 0 under a symbolic index")
                            v = XLError(UNMODELLED)
                    elif type(v) is Arr:
                        if v.nrows == 1 and v.ncols == 1:
                            v = v.rows[0][0]
                        else:
                            ctx.s.notes.add("INDEX position 0 under a symbolic index")
                            v = XLError(UNMODELLED)
                    for g3, k3, p3 in _lift_cases(F0 if v is BLANK else v):
                        out.append((_and(gg, g3), k3, p3))
    return _mk(out)


def sym_choose(i, opts):
    z3 = _Z()
    out = []
    for g, k, p in _num_cases(i):
        if k == "e":
            out.append((g, "e", p))
            continue
        ii = z3.ToInt(p)
        inb = z3.simplify(z3.And(ii >= 1, ii <= len(opts)))
        for j, v in enumerate(opts):
            hit = z3.simplify(ii == j + 1)
            if z3.is_false(hit):
                continue
            for g2, k2, p2 in _lift_cases(F0 if v is BLANK else v):
                out.append((_and(_and(g, hit), g2), k2, p2))
        out.append((_and(g, _not(inb)), "e", "#VALUE!"))
    return _mk(out)


class ZVal:
    """Result of translate_full: guarded cases plus convenience views.

    .expr   z3 expression of the primary kind ('n' Real if any numeric case, else Bool,
            else String); defined where .is_kind holds.
    .kind   'n' | 'b' | 's'
    .is_kind z3 Bool: the result is a non-error value of .kind
    .ok     z3 Bool: the result is not an Excel error
    .err    z3 Int: 0 when ok, else ERROR_NUM code of the error (1 #NULL! ... 7 #N/A)
    .cases  raw [(guard, kind, payload)]
    """

    def __init__(self, cases):
        z3 = _Z()
        self.cases = cases
        self.symbolic = True   # translate_full sets False when the value does not depend on inputs
        self.notes = []
        kinds = [k for _, k, _ in cases]
        self.kind = "n" if "n" in kinds else ("b" if "b" in kinds else ("s" if "s" in kinds else ("blank" if "blank" in kinds else "e")))
        self.ok = z3.BoolVal(False)
        err = z3.IntVal(0)
        is_kind = z3.BoolVal(False)
        expr = None
        for g, k, p in cases:
            if k != "e":
                self.ok = _or(self.ok, g)
            else:
                err = _ite(g, z3.IntVal(ERROR_NUM.get(p, 99)), err)
            if k == self.kind:
                is_kind = _or(is_kind, g)
                pz = p if not isinstance(p, str) else z3.StringVal(p)
                if k == "blank":
                    pz = z3.RealVal(0)
                expr = pz if expr is None else _ite(g, pz, expr)
        if expr is None:
            expr = z3.RealVal(0)
        self.err = err
        self.is_kind = is_kind
        self.expr = expr

    def evaluate(self, model_or_subst):
        """Concrete value under a z3 model or a list of (var, value) substitutions."""
        z3 = _Z()
        for g, k, p in self.cases:
            gv = _zeval(g, model_or_subst)
            if z3.is_true(gv):
                if k == "e":
                    return XLError(p)
                if k == "blank":
                    return BLANK
                if k == "s" and isinstance(p, str):
                    return p
                v = _zeval(p, model_or_subst)
                if k == "n":
                    if z3.is_rational_value(v):
                        return Fraction(v.numerator_as_long(), v.denominator_as_long())
                    if z3.is_algebraic_value(v):
                        return float(v.approx(20).as_decimal(20).rstrip("?"))
                    raise ValueError("non-numeric z3 value %s" % v)
                if k == "b":
                    return z3.is_true(v)
                if k == "s":
                    return v.as_string()
        raise ValueError("no case guard holds")


def _zeval(e, ms):
    z3 = _Z()
    if isinstance(ms, list):
        return z3.simplify(z3.substitute(e, *ms)) if ms else z3.simplify(e)
    return ms.eval(e, model_completion=True)


def translate_full(book, cell, inputs):
    """Symbolic value of cell with inputs {'Sheet!A1': z3 var} -> ZVal.

    Every non-input cell is evaluated concretely and inlined.  z3 Real/Int variables
    are numbers, Bool variables booleans, String variables text.  Raises Unsupported
    when the input-dependent part of the formula uses something not translatable
    (e.g. LN or TEXT of an input, OFFSET with an input-dependent offset).
    """
    z3 = _Z()
    ov = {}
    for k, var in inputs.items():
        if isinstance(var, Sym):
            ov[k] = var
            continue
        if z3.is_int(var):
            ov[k] = Sym([(_true(), "n", z3.ToReal(var))])
        elif z3.is_real(var):
            ov[k] = Sym([(_true(), "n", var)])
        elif z3.is_bool(var):
            ov[k] = Sym([(_true(), "b", var)])
        elif z3.is_string(var):
            ov[k] = Sym([(_true(), "s", var)])
        else:
            raise TypeError("unsupported z3 sort for input %s" % k)
    s = Session(book, overrides=ov)
    sheet, r, c = book.cell_key(cell)
    v = run_deep(s.get, sheet, r, c)
    if s.unsupported:
        raise Unsupported("; ".join(sorted(set(s.unsupported.values())))[:500])
    if s.circular:
        raise Unsupported("circular reference")
    if type(v) is Arr:
        raise Unsupported("array result")
    if type(v) is Ref:
        v = deref_final(v, Ctx(s, sheet, r, c, False))
    # a formula that yields an empty cell shows 0
    cases = [(g, "n", z3.RealVal(0)) if k == "blank" else (g, k, p) for g, k, p in _lift_cases(F0 if v is BLANK else v)]
    zv = ZVal(cases)
    zv.symbolic = type(v) is Sym
    zv.notes = sorted(s.notes)
    return zv


def translate(book, cell, inputs):
    """z3 expression for cell over the given inputs (see translate_full for the guarded form).

    Returns ZVal.expr: the value expression of the primary kind (Real for numeric cells).
    The returned expression is the cell's value wherever translate_full(...).is_kind
    holds; use translate_full when the cell can also be an error or another type.
    """
    return translate_full(book, cell, inputs).expr


def evaluate(book, cell, overrides=None, today=None):
    """Concrete value of cell after replacing the given input cells (fresh session)."""
    s = Session(book, overrides=overrides, today=today)
    return s.value(cell)


# ---------------------------------------------------------------------------
# which functions the translator can carry an input through
# ---------------------------------------------------------------------------

_Z3_SYM = "symbolic"
Z3_SUPPORT = {}
for _f in ("IF", "IFS", "IFERROR", "IFNA", "CHOOSE", "AND", "OR", "NOT", "TRUE", "FALSE", "NA", "PI",
           "ISERROR", "ISERR", "ISNA", "ISNUMBER", "ISTEXT", "ISNONTEXT", "ISLOGICAL", "ISBLANK",
           "ABS", "INT", "SIGN", "MOD", "TRUNC", "SUM", "MIN", "MAX", "AVERAGE", "SUMPRODUCT", "LET",
           "ROW", "COLUMN", "ROWS", "COLUMNS"):
    Z3_SUPPORT[_f] = _Z3_SYM
Z3_SUPPORT.update({
    "ROUND": "symbolic, exact via ToInt (constant digit count)",
    "ROUNDUP": "symbolic, exact via ToInt (constant digit count)",
    "ROUNDDOWN": "symbolic, exact via ToInt (constant digit count)",
    "CEILING": "symbolic, exact via ToInt (constant significance)",
    "FLOOR": "symbolic, exact via ToInt (constant significance)",
    "POWER": "symbolic for constant integer exponents 0..16",
    "SQRT": "symbolic (z3 power 1/2; nonlinear real arithmetic)",
    "SWITCH": "symbolic selector; case values must not depend on inputs",
    "SUMIF": "symbolic sum cells; criteria and criteria range must not depend on inputs",
    "SUMIFS": "symbolic sum cells; criteria and criteria ranges must not depend on inputs",
    "AVERAGEIF": "symbolic averaged cells; criteria and criteria range must not depend on inputs",
    "AVERAGEIFS": "symbolic averaged cells; criteria and criteria ranges must not depend on inputs",
    "MATCH": "symbolic key over a constant vector -> nested If (approximate match: sorted numbers only)",
    "INDEX": "symbolic row/column -> nested If over the range; position 0 on a multi-cell area -> #UNMODELLED!",
    "VLOOKUP": "symbolic key over a constant table -> nested If; column index must be constant",
    "HLOOKUP": "symbolic key over a constant table -> nested If; row index must be constant",
    "XLOOKUP": "symbolic key, exact match (match_mode 0, search_mode 1/-1) -> nested If",
    "CONCATENATE": "symbolic text (z3 String); numbers only when constant",
    "CONCAT": "symbolic text (z3 String); numbers only when constant",
    "CONVERT": "symbolic value (affine temperature maps); units constant",
    "OFFSET": "constant offsets only",
})


# ---------------------------------------------------------------------------
# translator vs evaluator property check
# ---------------------------------------------------------------------------

def input_domain(entry, rnd=None):
    """Sampling domain for an inputs_of() entry: {'sort': 'num'|'str'|'bool', 'values': [...]|None, 'orig'}.

    values None means numbers drawn at random by z3_crosscheck (the stored value, 0, 1,
    small and large integers, fractions, negatives).  List-validation inputs sample their
    dropdown items.
    """
    dv = entry.get("dv") or {}
    items = dv.get("items")
    if isinstance(items, dict):  # dependent dropdown: use the list for the stored state
        items = items.get("current")
    if not isinstance(items, list):
        items = None
    orig = entry.get("value")
    if items:
        nums = [x for x in items if isinstance(x, (int, float)) and not isinstance(x, bool)]
        strs = [x for x in items if isinstance(x, str)]
        if strs and len(strs) >= len(nums):
            return {"sort": "str", "values": sorted(set(strs))[:60], "orig": orig}
        if nums:
            return {"sort": "num", "values": sorted({Fraction(repr(x)) if isinstance(x, float) else Fraction(x)
                                                    for x in nums})[:60], "orig": orig}
    kind = entry.get("kind")
    if kind == "bool":
        return {"sort": "bool", "values": [True, False], "orig": orig}
    if kind == "str":
        return {"sort": "str", "values": [orig, ""] if orig else [""], "orig": orig}
    return {"sort": "num", "values": None, "orig": orig}


def _rand_num(rnd, orig):
    k = rnd.randrange(8)
    if k == 0 and isinstance(orig, (int, float)) and not isinstance(orig, bool):
        return Fraction(repr(orig)) if isinstance(orig, float) else Fraction(orig)
    if k <= 1:
        return Fraction(rnd.choice((0, 1)))
    if k == 2:
        return Fraction(rnd.randint(2, 100))
    if k == 3:
        return Fraction(rnd.randint(100, 200000))
    if k == 4:
        return Fraction(rnd.randint(1, 10000), rnd.choice((2, 3, 4, 7, 8, 10, 100)))
    if k == 5:
        return -Fraction(rnd.randint(1, 500), rnd.choice((1, 2, 10)))
    if k == 6:
        return Fraction(rnd.randint(0, 100), 100)
    return Fraction(rnd.randint(1, 60))


def same_value(a, b, rel=1e-9):
    """Equality used by the property check: exact for rationals, rel tolerance if a float is involved."""
    if a is BLANK:
        a = F0
    if b is BLANK:
        b = F0
    ta, tb = type(a), type(b)
    if ta in NUMT and tb in NUMT:
        if a == b:
            return True
        if ta is float or tb is float:
            fa, fb = Fraction(a), Fraction(b)
            return abs(fa - fb) <= Fraction(rel) * max(abs(fa), abs(fb)) or abs(fa - fb) <= Fraction(1, 10 ** 12)
        return False
    if ta is XLError and tb is XLError:
        return a.code == b.code
    return ta is tb and a == b


def z3_crosscheck(book, cell, domains, samples=6, seed=0):
    """Translate cell over the inputs in domains ({'Sheet!A1': input_domain(...)}) and compare
    ZVal.evaluate with evaluate() on random assignments.

    If the full translation is unsupported and some inputs are text, those are left at
    their stored values and the translation is retried with the rest.
    Returns {cell, status: checked|constant|untranslatable|no_inputs|eval_unsupported,
    samples, agree, disagree, unmodelled, examples, reason, symbolic_inputs, seconds}.
    """
    import random
    import time as _time
    z3 = _Z()
    rnd = random.Random(seed)
    t0 = _time.time()

    def mkvar(ref, d):
        if d["sort"] == "str":
            return z3.String(ref)
        if d["sort"] == "bool":
            return z3.Bool(ref)
        return z3.Real(ref)

    active = dict(domains)
    zv = None
    reason = None
    for attempt in range(2):
        if not active:
            break
        vars_ = {ref: mkvar(ref, d) for ref, d in active.items()}
        try:
            zv = translate_full(book, cell, vars_)
            break
        except Unsupported as e:
            reason = str(e)[:300]
            zv = None
            if attempt == 0 and any(d["sort"] == "str" for d in active.values()):
                active = {r: d for r, d in active.items() if d["sort"] != "str"}
                continue
            break
        except RecursionError:
            reason = "recursion"
            break
    res = {"cell": cell, "inputs": sorted(domains), "symbolic_inputs": sorted(active) if zv is not None else []}
    if zv is None:
        res.update(status="untranslatable" if active else "no_inputs", reason=reason,
                   seconds=round(_time.time() - t0, 2))
        return res
    res["cases"] = len(zv.cases)
    res["notes"] = zv.notes
    agree = dis = unm = 0
    examples = []
    done = 0
    for _ in range(samples):
        assign = {}
        for ref, d in active.items():
            vals = d["values"]
            assign[ref] = rnd.choice(vals) if vals else _rand_num(rnd, d.get("orig"))
        try:
            conc = evaluate(book, cell, overrides=assign)
        except Unsupported as e:
            res.setdefault("eval_unsupported", str(e)[:200])
            continue
        subst = []
        for ref, val in assign.items():
            d = active[ref]
            if d["sort"] == "str":
                subst.append((vars_[ref], z3.StringVal(val)))
            elif d["sort"] == "bool":
                subst.append((vars_[ref], z3.BoolVal(bool(val))))
            else:
                subst.append((vars_[ref], _rv(val)))
        symv = zv.evaluate(subst)
        done += 1
        if type(symv) is XLError and symv.code == UNMODELLED:
            unm += 1
            continue
        if same_value(conc, symv):
            agree += 1
        else:
            dis += 1
            if len(examples) < 5:
                examples.append({"assign": {k: _jsonable(v) for k, v in assign.items()},
                                 "evaluator": _jsonable(conc), "z3": _jsonable(symv)})
    if done == 0:
        status = "eval_unsupported"
    elif not zv.symbolic:
        status = "constant"
    else:
        status = "checked"
    res.update(status=status, samples=done, agree=agree, disagree=dis, unmodelled=unm,
               examples=examples, seconds=round(_time.time() - t0, 2))
    if reason and active != domains:
        res["reason_text_inputs_fixed"] = reason
    return res

"""P4 Z3 encoding of the rule IR: a symbolic twin of dsl._ev and solve._eval_rule.

Every value is Kleene-tagged. A boolean is a pair (t, f) of Z3 Bools, never both true; neither true means UNKNOWN.
A number, date or string is (v, k): v a Z3 Real / Int (days since 1970-01-01) / Int (interned string code), k the
Z3 Bool "known". A list is K slots plus a length n and a known flag; a record is a dict of field values. Nothing in
this file names a program or a rule except STK-TOT-001 (the stack total, as in solve.py).

    enc = Encoder(handoff_dir)                  # loads rules like Solver (rules dir is swappable: gate outcomes, blind file)
    m = enc.model()                             # {"FLOOR": RunTerms, "CONSERVATIVE": RunTerms, "UPSIDE": RunTerms}; leaves in enc.leaves
    enc.valid_state(tier="schema" | "domain")   # list of Z3 constraints
    enc.concretize(building_state)              # {leaf const: Z3 value} for one concrete state

Bounds (gate 2026-12-08): K=4 measures, K=6 property uses; scalar lists sized to their value domain.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import z3

from . import dsl
from .solve import STATE_ROOTS, TOTAL_RULE, Solver

EPOCH = date(1970, 1, 1)
K_DEFAULT = {"private.project.measures": 4, "public.ll84.property_uses": 6, "public.cbl.compliance_pathways": 5,
             "private.prior_incentives.applied_or_received_same_project": 5, "public.cbl.bins": 2,
             "private.multifamily.measures": 4}  # v0.3; v0.1/v0.2 never read it
EDGE = {"DEAD": 0, "OPEN": 1, "SATISFIED": 2, "VIOLATED": 3}
EDGE_NAME = {v: k for k, v in EDGE.items()}
TRUE, FALSE = z3.BoolVal(True), z3.BoolVal(False)


def days(d: date) -> int:
    return (d - EPOCH).days


class EncodingError(Exception):
    pass


# ---------------------------------------------------------------------------
# symbolic values
# ---------------------------------------------------------------------------

@dataclass
class SV:
    kind: str                      # num | date | str | bool | list | rec | rate | null
    v: object = None               # num/date/str: Z3 term
    k: object = None               # num/date/str/list/rec: Z3 Bool known
    t: object = None               # bool
    f: object = None               # bool
    items: list = field(default_factory=list)   # list: element SVs (K slots)
    n: object = None               # list: Z3 Int length
    elem: str = ""                 # list: element kind
    fields: dict = field(default_factory=dict)  # rec: name -> SV
    path: str = ""                 # rec/list: dotted path, for leaf naming
    rate_code: object = None       # rate: SV of the rate id (kind str)

    @property
    def known(self):
        if self.kind == "bool":
            return z3.Or(self.t, self.f)
        if self.kind == "null":
            return FALSE
        return self.k


NULL = SV("null")


def num(v, k=TRUE):
    return SV("num", v=v, k=k)


def boolv(t, f):
    return SV("bool", t=t, f=f)


def const_bool(b):
    return boolv(TRUE, FALSE) if b else boolv(FALSE, TRUE)


UNK_BOOL = boolv(FALSE, FALSE)


def as_kind(x: SV, kind: str) -> SV:
    """A NULL (UNKNOWN literal) taking the kind of the other branch."""
    if x.kind != "null":
        return x
    if kind == "bool":
        return UNK_BOOL
    if kind == "num":
        return num(z3.RealVal(0), FALSE)
    if kind in ("date", "str"):
        return SV(kind, v=z3.IntVal(0), k=FALSE)
    return x


def as_bool(x: SV) -> SV:
    if x.kind == "null":
        return UNK_BOOL
    if x.kind != "bool":
        raise EncodingError(f"expected a boolean, got {x.kind}")
    return x


def _real(d):
    return z3.RealVal(str(d))


# ---------------------------------------------------------------------------
# per-run results
# ---------------------------------------------------------------------------

@dataclass
class RuleTerms:
    t: object
    f: object
    payout: SV
    outputs: dict
    edges: dict          # edge key -> Z3 Int (EDGE codes)
    has_payout: bool
    caps: list = field(default_factory=list)      # cap SVs (num), same order as the rule's caps
    raw: object = None   # payout formula SV before caps
    pre_t: object = None  # outcome before edges and FATAL forcing (T5a)
    pre_f: object = None


@dataclass
class RunTerms:
    rules: dict          # rule_id -> RuleTerms
    total: object        # Z3 Real


# ---------------------------------------------------------------------------
# encoder
# ---------------------------------------------------------------------------

class Encoder:
    STAGED_V04 = True  # v0.4 staging in valid_state("domain") / intake_valid (V04_STAGING_SPEC.md §1); False = r8 domain
    def __init__(self, handoff_dir, rules_dir=None, K=None, codes=None):
        self.solver = Solver(handoff_dir) if rules_dir is None else _solver_with_rules(handoff_dir, rules_dir)
        s = self.solver
        self.schema = json.loads((Path(handoff_dir) / "schema" / "building_state.json").read_text(encoding="utf-8"))
        self.defs = self.schema.get("$defs", {})
        self.K = {**K_DEFAULT, **(K or {})}
        self.codes: dict[str, int] = codes if codes is not None else {}  # share one table to compare two encodings
        self.leaves: dict[str, tuple] = {}     # dotted leaf path -> (kind, value const, known const, extra)
        self.lists: dict[str, SV] = {}
        self._state_cache: dict[str, SV] = {}
        for rid in s.rates:
            self.code(rid)
        for rows in s.factors.values():
            for t in rows:
                self.code(t)
        self._models = None
        self.sums: list[tuple] = []  # (mode, rule id, list SV, [(live, term SV)], result SV): T9's lemma abstraction
        self._at = (None, None)

    # -- strings ------------------------------------------------------------

    def code(self, s: str) -> int:
        if s not in self.codes:
            self.codes[s] = len(self.codes) + 1
        return self.codes[s]

    # -- schema -------------------------------------------------------------

    def _resolve(self, node):
        ref = ""
        while isinstance(node, dict) and "$ref" in node:
            ref = node["$ref"].rsplit("/", 1)[-1]
            node = self.defs[ref]
        return ref, (node or {})

    def _schema_at(self, segs):
        node = self.schema
        for sg in segs:
            _, node = self._resolve(node)
            props = node.get("properties", {})
            if sg in props:
                node = props[sg]
            elif isinstance(node.get("additionalProperties"), dict):
                node = node["additionalProperties"]
            else:
                return None
        return node

    def _kind_of(self, node):
        ref, n = self._resolve(node)
        if ref in ("money", "decimal"):
            return "num", None
        if ref == "date" or n.get("format") == "date":
            return "date", None
        if ref == "tri":
            return "tri", None
        types = n.get("type")
        types = types if isinstance(types, list) else [types]
        if "array" in types:
            return "list", n.get("items", {})
        if "integer" in types or "number" in types:
            return ("int" if "integer" in types else "num"), None
        if "boolean" in types:
            return "tri", None
        if "object" in types or "properties" in n:
            return "rec", n
        if n.get("enum"):
            return "enum", [e for e in n["enum"] if e is not None]
        return "str", None

    # -- leaves -------------------------------------------------------------

    def _leaf(self, path, node):
        """Fresh SV for a schema leaf at `path` (created once)."""
        kind, extra = self._kind_of(node)
        if kind == "list":
            return self._list(path, extra)
        if kind == "rec":
            return SV("rec", k=TRUE, path=path)
        if path in self.leaves:
            return self._leaf_sv(path)
        k = z3.Bool(f"{path}?")
        if kind == "tri":
            v = z3.Bool(path)
        elif kind in ("num", "int"):
            v = z3.Real(path)
        elif kind == "date":
            v = z3.Int(path)
        else:  # str / enum
            v = z3.Int(path)
            for e in extra or []:
                self.code(e)
        self.leaves[path] = (kind, v, k, extra)
        return self._leaf_sv(path)

    def _leaf_sv(self, path):
        kind, v, k, _ = self.leaves[path]
        if kind == "tri":
            return boolv(z3.And(k, v), z3.And(k, z3.Not(v)))
        if kind in ("num", "int"):
            return num(v, k)
        if kind == "date":
            return SV("date", v=v, k=k)
        return SV("str", v=v, k=k)

    def _list(self, path, items_node):
        if path in self.lists:
            return self.lists[path]
        if path not in self.K:
            raise EncodingError(f"no bound K for list {path}")
        K = self.K[path]
        n = z3.Int(f"{path}#n")
        k = z3.Bool(f"{path}?")
        ekind, _ = self._kind_of(items_node)
        items = []
        for i in range(K):
            ep = f"{path}[{i}]"
            if ekind == "rec":
                items.append(SV("rec", k=TRUE, path=ep))
            else:
                items.append(self._leaf(ep, items_node))
        sv = SV("list", k=k, n=n, items=items, elem=ekind, path=path)
        self.lists[path] = sv
        self.leaves[f"{path}#n"] = ("len", n, k, K)
        return sv

    def state_path(self, segs):
        dotted = ".".join(segs)
        if dotted in self._state_cache:
            return self._state_cache[dotted]
        node = self._schema_at(segs)
        sv = NULL if node is None else self._leaf(dotted, node)
        self._state_cache[dotted] = sv
        return sv

    def rec_field(self, rec: SV, name: str):
        if name in rec.fields:
            return rec.fields[name]
        base = rec.path.split("[")[0]
        node = self._schema_at(tuple(base.split("."))) or {}
        _, n = self._resolve(node)
        items = n.get("items", {}) if "items" in n else n
        _, items = self._resolve(items)
        sub = items.get("properties", {}).get(name)
        sv = NULL if sub is None else self._leaf(f"{rec.path}.{name}", sub)
        rec.fields[name] = sv
        return sv

    # -- expressions --------------------------------------------------------

    def ev(self, node, env, loops):
        t = type(node)
        if t is dsl.Lit:
            v = node.value
            if isinstance(v, bool):
                return const_bool(v)
            if isinstance(v, Decimal):
                return num(_real(v))
            if isinstance(v, str):
                return SV("str", v=z3.IntVal(self.code(v)), k=TRUE)
            raise EncodingError(f"literal {v!r}")
        if t is dsl.NullLit:
            return NULL
        if t is dsl.DateLit:
            return SV("date", v=z3.IntVal(days(node.value)), k=TRUE)
        if t is dsl.Path:
            return self.read(node.segs, env, loops)
        if t is dsl.Neg:
            x = self.ev(node.operand, env, loops)
            return x if x.kind == "null" else num(-x.v, x.k)
        if t is dsl.Not:
            x = as_bool(self.ev(node.operand, env, loops))
            return boolv(x.f, x.t)
        if t is dsl.And:
            ps = [as_bool(self.ev(p, env, loops)) for p in node.parts]
            return boolv(z3.And([p.t for p in ps]), z3.Or([p.f for p in ps]))
        if t is dsl.Or:
            ps = [as_bool(self.ev(p, env, loops)) for p in node.parts]
            return boolv(z3.Or([p.t for p in ps]), z3.And([p.f for p in ps]))
        if t is dsl.BinOp:
            a, b = self.ev(node.left, env, loops), self.ev(node.right, env, loops)
            if a.kind == "null" or b.kind == "null":
                return NULL
            k = z3.And(a.k, b.k)
            if node.op == "+":
                return num(a.v + b.v, k)
            if node.op == "-":
                return num(a.v - b.v, k)
            if node.op == "*":
                return num(a.v * b.v, k)
            return num(a.v / b.v, z3.And(k, b.v != 0))  # division by zero -> UNKNOWN
        if t is dsl.Cmp:
            a, b = self.ev(node.left, env, loops), self.ev(node.right, env, loops)
            if a.kind == "null" or b.kind == "null":
                return UNK_BOOL
            if a.kind == "bool" or b.kind == "bool":
                a, b = as_bool(a), as_bool(b)
                k = z3.And(a.known, b.known)
                eq = a.t == b.t
                rel = eq if node.op == "==" else z3.Not(eq)
                if node.op not in ("==", "!="):
                    raise EncodingError("ordering on booleans")
                return boolv(z3.And(k, rel), z3.And(k, z3.Not(rel)))
            if a.kind != b.kind:
                raise EncodingError(f"compare {a.kind} with {b.kind}")
            k = z3.And(a.k, b.k)
            rel = {"==": lambda x, y: x == y, "!=": lambda x, y: x != y, "<": lambda x, y: x < y,
                   "<=": lambda x, y: x <= y, ">": lambda x, y: x > y, ">=": lambda x, y: x >= y}[node.op](a.v, b.v)
            return boolv(z3.And(k, rel), z3.And(k, z3.Not(rel)))
        if t is dsl.In:
            x = self.ev(node.item, env, loops)
            if type(node.container) is dsl.ListLit:
                vals = [self.ev(i, env, loops) for i in node.container.items]
                lst = SV("list", k=TRUE, n=z3.IntVal(len(vals)), items=vals)
            else:
                lst = self.read(node.container.segs, env, loops)
                if lst.kind == "null":
                    return UNK_BOOL
            xk = x.known if x.kind != "null" else FALSE
            hit, all_miss = [], []
            for i, it in enumerate(lst.items):
                live = z3.IntVal(i) < lst.n
                if it.kind == "null" or x.kind == "null" or it.kind != x.kind:
                    eq_known, eq = FALSE if it.kind == "null" else it.known, FALSE
                else:
                    eq_known, eq = it.k, it.v == x.v
                hit.append(z3.And(live, eq_known, eq))
                all_miss.append(z3.Implies(live, z3.And(eq_known, z3.Not(eq))))
            empty = lst.n == 0
            t_ = z3.And(lst.k, z3.Not(empty), xk, z3.Or(hit) if hit else FALSE)
            f_ = z3.And(lst.k, z3.Or(empty, z3.And(xk, z3.And(all_miss) if all_miss else TRUE)))
            return boolv(t_, f_)
        if t is dsl.Known:
            x = self.read(node.path.segs, env, loops)
            kn = x.known if x.kind not in ("list", "rec") else x.k
            return boolv(kn, z3.Not(kn))
        if t is dsl.Call:
            return self.call(node.name, node.args, env, loops)
        if t is dsl.Rate:
            x = self.ev(node.arg, env, loops)
            if x.kind == "null":
                return NULL
            if node.field is None:
                return SV("rate", rate_code=x)
            return self._rate_field(x, node.field)
        if t is dsl.Factor:
            x = self.ev(node.espm_type, env, loops)
            if x.kind == "null":
                return NULL
            rows = self.solver.factors.get(node.period) or {}
            v, k = z3.RealVal(0), FALSE
            for typ, val in rows.items():
                c = x.v == self.code(typ)
                v, k = z3.If(c, _real(val), v), z3.Or(k, c)
            return num(v, z3.And(x.k, k))
        if t is dsl.SumOver:
            lst = self.read(node.list_path.segs, env, loops)
            if lst.kind == "null":
                return NULL
            total, allk, terms = z3.RealVal(0), [], []
            for i, it in enumerate(lst.items):
                live = z3.IntVal(i) < lst.n
                term = as_kind(self.ev(node.body, env, loops + [(node.var, it)]), "num")
                if term.kind != "num":
                    raise EncodingError(f"sum_over body is {term.kind}")
                total = total + z3.If(live, term.v, z3.RealVal(0))
                allk.append(z3.Implies(live, term.k))
                terms.append((live, term))
            out = num(total, z3.And(lst.k, *allk))
            self.sums.append((*self._at, lst, terms, out))
            return out
        raise EncodingError(f"node {t.__name__}")

    def _rate_field(self, x: SV, fld: str):
        v, k = None, FALSE
        kinds = set()
        for rid, rec in self.solver.rates.items():
            val = rec.get(fld)
            if val is None:
                continue
            c = x.v == self.code(rid)
            if isinstance(val, Decimal):
                term, kinds = _real(val), kinds | {"num"}
            elif isinstance(val, str):
                term, kinds = z3.IntVal(self.code(val)), kinds | {"str"}
            else:
                raise EncodingError(f"rate field {fld}={val!r}")
            v = term if v is None else z3.If(c, term, v)
            k = z3.Or(k, c)
        if len(kinds) != 1:
            raise EncodingError(f"rate field {fld} kinds {kinds}")
        kind = kinds.pop()
        return SV(kind, v=v, k=z3.And(x.k, k))

    def call(self, name, args, env, loops):
        if name in ("min", "max"):
            vals = [self.ev(a, env, loops) for a in args]
            if any(v.kind == "null" for v in vals):
                return NULL
            acc = vals[0].v
            for v in vals[1:]:
                acc = z3.If(v.v < acc, v.v, acc) if name == "min" else z3.If(v.v > acc, v.v, acc)
            return num(acc, z3.And([v.k for v in vals]))
        if name in ("is_true", "is_false"):
            x = self.ev(args[0], env, loops)
            if x.kind != "bool":
                return const_bool(False)
            c = x.t if name == "is_true" else x.f
            return boolv(c, z3.Not(c))
        if name == "coalesce":
            a, b = self.ev(args[0], env, loops), self.ev(args[1], env, loops)
            if a.kind == "null":
                return b
            b = as_kind(b, a.kind)
            if a.kind == "bool":
                return boolv(z3.Or(a.t, z3.And(z3.Not(a.known), b.t)), z3.Or(a.f, z3.And(z3.Not(a.known), b.f)))
            return SV(a.kind, v=z3.If(a.k, a.v, b.v), k=z3.Or(a.k, b.k))
        if name == "if":
            c = as_bool(self.ev(args[0], env, loops))
            a, b = self.ev(args[1], env, loops), self.ev(args[2], env, loops)
            if a.kind == "null" and b.kind == "null":
                return NULL
            kind = a.kind if a.kind != "null" else b.kind
            a, b = as_kind(a, kind), as_kind(b, kind)
            if kind == "bool":
                return boolv(z3.Or(z3.And(c.t, a.t), z3.And(c.f, b.t)), z3.Or(z3.And(c.t, a.f), z3.And(c.f, b.f)))
            if kind in ("num", "date", "str"):
                return SV(kind, v=z3.If(c.t, a.v, b.v), k=z3.Or(z3.And(c.t, a.k), z3.And(c.f, b.k)))
            raise EncodingError(f"if() over {kind}")
        if name == "days_between":
            a, b = self.ev(args[0], env, loops), self.ev(args[1], env, loops)
            if a.kind == "null" or b.kind == "null":
                return NULL
            return num(z3.ToReal(b.v - a.v), z3.And(a.k, b.k))
        if name == "add_days":
            d, n = self.ev(args[0], env, loops), self.ev(args[1], env, loops)
            if d.kind == "null" or n.kind == "null":
                return NULL
            return SV("date", v=d.v + z3.ToInt(n.v), k=z3.And(d.k, n.k))
        raise EncodingError(f"function {name}()")

    # -- paths --------------------------------------------------------------

    def read(self, segs, env, loops):
        for name, elem in reversed(loops):
            if name == segs[0]:
                cur = elem
                for sg in segs[1:]:
                    if cur.kind != "rec":
                        return NULL
                    cur = self.rec_field(cur, sg)
                return cur
        return env.lookup(tuple(segs))

    # -- rules --------------------------------------------------------------

    def _eval_rule(self, rid, results, mode):
        self._at = (mode, rid)
        s = self.solver
        r, c = s.rules[rid], s._compiled[rid]
        env = _SymEnv(self, s.params[rid], results, s._replaces(rid, mode) or {})
        for name, node in c["let"]:
            env.lets[name] = self.ev(node, env, [])
        as_of = self.state_path(("as_of",))
        win = r.get("effective_window") or {}
        st, en = win.get("start"), win.get("end")
        conds = []
        if st is not None:
            conds.append(as_of.v >= days(st if isinstance(st, date) else date.fromisoformat(str(st))))
        if en is not None:
            conds.append(as_of.v <= days(en if isinstance(en, date) else date.fromisoformat(str(en))))
        in_w = z3.And(conds) if conds else TRUE
        pre = [as_bool(self.ev(n, env, [])) for n in c["pre"]]
        pt = z3.And([p.t for p in pre]) if pre else TRUE
        pf = z3.Or([p.f for p in pre]) if pre else FALSE
        ot, of = z3.And(in_w, pt), z3.Or(z3.Not(in_w), pf)
        if c["exc"]:
            exc = [as_bool(self.ev(n, env, [])) for n in c["exc"]]
            any_t = z3.Or([e.t for e in exc])
            any_u = z3.Or([z3.Not(e.known) for e in exc])
            ot, of = z3.And(ot, z3.Not(any_t), z3.Not(any_u)), z3.Or(of, any_t)
        amount, vals = None, []
        if c["payout"] is not None:
            vals = [as_kind(self.ev(c["payout"], env, []), "num")] + [as_kind(self.ev(n, env, []), "num") for n in c["caps"]]
            allk = z3.And([v.k for v in vals])
            ot = z3.And(ot, allk)
            acc = vals[0].v
            for v in vals[1:]:
                acc = z3.If(v.v < acc, v.v, acc)
            amount = acc
        pre_t, pre_f = ot, of
        edges, forced, held = {}, [], []
        for e in r.get("chronological_prerequisites") or []:
            key = f"{rid}:{e['before']}{e['relation']}{e['after']}:{e['severity']}"
            a = self.state_path(("private", "events", e["before"]))
            b = self.state_path(("private", "events", e["after"]))
            rel = {"<": lambda x, y: x < y, "<=": lambda x, y: x <= y, ">": lambda x, y: x > y,
                   ">=": lambda x, y: x >= y, "==": lambda x, y: x == y}[e["relation"]](a.v, b.v)
            both = z3.And(a.k, b.k)
            edges[key] = z3.If(of, EDGE["DEAD"], z3.If(z3.Not(both), EDGE["OPEN"], z3.If(rel, EDGE["SATISFIED"], EDGE["VIOLATED"])))
            if e["severity"] == "FATAL":
                forced.append(z3.And(z3.Not(of), both, z3.Not(rel)))
                if mode == "FLOOR":  # strict floor (T9): an OPEN FATAL edge keeps the rule from TRUE
                    held.append(both)
        if forced:
            fz = z3.Or(forced)
            ot, of = z3.And(ot, z3.Not(fz)), z3.Or(of, fz)
        if held:
            ot = z3.And(ot, *held)
        if c["payout"] is not None:
            payout = num(z3.If(ot, amount, z3.RealVal(0)), z3.Or(ot, of))
        else:
            payout = num(z3.RealVal(0), of)
        res = {"fires": boolv(ot, of), "payout": payout}
        outs = {}
        for key, node in c["outputs"]:
            v = self.ev(node, env, [])
            res[key] = v
            outs[key] = v
        results[rid] = res
        return RuleTerms(ot, of, payout, outs, edges, c["payout"] is not None,
                         caps=vals[1:], raw=vals[0] if vals else None, pre_t=pre_t, pre_f=pre_f)

    def run(self, mode):
        results, rules = {}, {}
        for rid in self.solver.order:
            rules[rid] = self._eval_rule(rid, results, mode)
        tot = rules.get(TOTAL_RULE)
        total = z3.If(tot.payout.k, tot.payout.v, z3.RealVal(0)) if tot else z3.RealVal(0)
        return RunTerms(rules, total)

    def model(self):
        if self._models is None:
            self._models = {m: self.run(m) for m in ("FLOOR", "CONSERVATIVE", "UPSIDE")}
        return self._models

    # -- valid_state --------------------------------------------------------

    def valid_state(self, tier="schema"):
        """Schema tier: what building_state.json says (enums, integers, list bounds, as_of known).
        Domain tier adds what the world says: money, areas and kW non-negative, shares in [0, 1], MN zone flags imply
        borough MN. Theorems state the tier they need; every proof also checks the tier is satisfiable with its antecedent."""
        self.model()
        cs = []
        for path, (kind, v, k, extra) in self.leaves.items():
            if kind == "len":
                cs += [v >= 0, v <= extra]
            elif kind == "enum":
                cs.append(z3.Implies(k, z3.Or([v == self.code(e) for e in extra])))
            elif kind == "int":
                cs.append(z3.Implies(k, z3.IsInt(v)))
            if path == "as_of":
                cs.append(k)
        for lst in self.lists.values():
            cs.append(z3.Implies(z3.Not(lst.k), lst.n == 0))
        if tier == "domain":
            for path, (kind, v, k, extra) in self.leaves.items():
                leaf = path.rsplit(".", 1)[-1]
                if kind in ("num", "int") and any(s in leaf for s in ("usd", "area", "gsf", "sf", "kw", "kbtu", "kwh", "quantity", "count", "num_buildings")):
                    cs.append(z3.Implies(k, v >= 0))
                if kind == "num" and "share" in leaf:
                    cs.append(z3.Implies(k, z3.And(v >= 0, v <= 1)))
            # v0.4 staging (2026-12-10): PLUTO facts the world fixes. A known year_built is a construction year
            # (PLUTO's 0 placeholder is not passed through as a value); a lot with residential units has a building.
            yb = self.leaves.get("public.pluto.year_built") if self.STAGED_V04 else None
            if yb is not None:
                cs.append(z3.Implies(yb[2], yb[1] >= 1600))
            ur, nb = self.leaves.get("public.pluto.units_res"), self.leaves.get("public.pluto.num_buildings")
            if ur is not None and nb is not None and self.STAGED_V04:
                cs.append(z3.Implies(z3.And(ur[2], ur[1] > 0), z3.And(nb[2], nb[1] >= 1)))
            zone = [p for p in self.leaves if p.startswith("public.zones.mn_south_of_")]
            if "public.borough" in self.leaves:
                _, bv, bk, _ = self.leaves["public.borough"]
                for p in zone:
                    _, zv, zk, _ = self.leaves[p]
                    cs.append(z3.Implies(z3.And(zk, zv), z3.And(bk, bv == self.code("MN"))))
        return cs

    def cost_consistency(self):
        """Σ known measure cost <= total_project_cost. NOT part of valid_state: nothing in the solver enforces it, so a
        theorem that needs it states it as a named antecedent (D14)."""
        self.model()
        tpc = self.leaves.get("private.project.total_project_cost_usd")
        ml = self.lists.get("private.project.measures")
        if tpc is None or ml is None:
            return TRUE
        costs = []
        for i in range(len(ml.items)):
            c = self.leaves.get(f"private.project.measures[{i}].cost_usd")
            if c is not None:
                costs.append(z3.If(z3.And(z3.IntVal(i) < ml.n, c[2]), c[1], 0))
        return z3.Implies(z3.And(tpc[2], ml.k), z3.Sum(costs) <= tpc[1]) if costs else TRUE

    def mf_cost_consistency(self):
        """v0.4 staging: Σ known C&I + multifamily measure cost <= total_project_cost when a multifamily cost is known
        (intake MEASURE_COST_EXCEEDS_PROJECT_COST, multifamily form)."""
        self.model()
        tpc = self.leaves.get("private.project.total_project_cost_usd")
        ml = self.lists.get("private.multifamily.measures")
        if tpc is None or ml is None:
            return TRUE
        mcost, anyk = [], []
        for i in range(len(ml.items)):
            c = self.leaves.get(f"private.multifamily.measures[{i}].cost_usd")
            if c is not None:
                live = z3.And(z3.IntVal(i) < ml.n, c[2])
                mcost.append(z3.If(live, c[1], 0))
                anyk.append(live)
        if not mcost:
            return TRUE
        cl = self.lists.get("private.project.measures")
        ccost = []
        if cl is not None:
            for i in range(len(cl.items)):
                c = self.leaves.get(f"private.project.measures[{i}].cost_usd")
                if c is not None:
                    ccost.append(z3.If(z3.And(cl.k, z3.IntVal(i) < cl.n, c[2]), c[1], 0))
        return z3.Implies(z3.And(tpc[2], ml.k, z3.Or(anyk)), z3.Sum(ccost + mcost) <= tpc[1])

    def date_consistency(self):
        """ConEd completion is not dated before its own install (intake COMPLETION_BEFORE_INSTALL). A named antecedent,
        like cost_consistency, never part of valid_state."""
        self.model()
        c = self.leaves.get("private.events.coned_completion_submitted")
        i = self.leaves.get("private.events.equipment_install_complete")
        if c is None or i is None:
            return TRUE
        return z3.Implies(z3.And(c[2], i[2]), i[1] <= c[1])

    def intake_valid(self):
        """Every intake check passes (stackcheck/intake.py): the antecedent the strict floor is sound under."""
        if not self.STAGED_V04:  # the r8 domain (AMBIGUITY_PRICING_MF was priced on it)
            return z3.And(self.cost_consistency(), self.date_consistency())
        return z3.And(self.cost_consistency(), self.mf_cost_consistency(), self.date_consistency())

    # -- concrete states ----------------------------------------------------

    def concretize(self, building_state):
        """{leaf const: Z3 value} for one BuildingState (typed by the solver's schema typer)."""
        self.model()
        st = self.solver.typed_state(building_state)
        sub = {}
        for path, (kind, v, k, extra) in self.leaves.items():
            if kind == "len":
                lst = _walk_dotted(st, path[:-2])
                if lst is None:
                    sub[k], sub[v] = FALSE, z3.IntVal(0)
                else:
                    if len(lst) > extra:
                        raise EncodingError(f"{path[:-2]} has {len(lst)} > K={extra}")
                    sub[k], sub[v] = TRUE, z3.IntVal(len(lst))
                continue
            val = _walk_dotted(st, path)
            if val is None:
                sub[k] = FALSE
                sub[v] = FALSE if kind == "tri" else (z3.RealVal(0) if kind in ("num", "int") else z3.IntVal(0))
                continue
            sub[k] = TRUE
            if kind == "tri":
                sub[v] = z3.BoolVal(bool(val))
            elif kind in ("num", "int"):
                sub[v] = _real(val)
            elif kind == "date":
                sub[v] = z3.IntVal(days(val))
            else:
                sub[v] = z3.IntVal(self.code(str(val)))
        return sub


class _SymEnv:
    def __init__(self, enc: Encoder, params, results, replaces):
        self.enc, self.params, self.results, self.replaces = enc, params, results, replaces
        self.lets = {}
        self._replacing = set()

    def lookup(self, path):
        dotted = ".".join(path)
        if dotted in self.replaces and dotted not in self._replacing:
            self._replacing.add(dotted)
            try:
                return self.enc.ev(self.replaces[dotted], self, [])
            finally:
                self._replacing.discard(dotted)
        head = path[0]
        if head == "params":
            cur = self.params
            for sg in path[1:]:
                if isinstance(cur, dict) and sg in cur:
                    cur = cur[sg]
                else:
                    return NULL
            if isinstance(cur, Decimal):
                return num(_real(cur))
            if isinstance(cur, bool):
                return const_bool(cur)
            if cur is None:
                return NULL
            raise EncodingError(f"param {dotted} = {cur!r}")
        if head == "outputs":
            if len(path) < 3 or path[1] not in self.results:
                return NULL
            v = self.results[path[1]].get(path[2], NULL)
            return v if len(path) == 3 else NULL
        if head in self.lets:
            v = self.lets[head]
            if len(path) == 1:
                return v
            if v.kind == "rate" and len(path) == 2:
                return self.enc._rate_field(v.rate_code, path[1])
            return NULL
        if head in STATE_ROOTS:
            return self.enc.state_path(path)
        return NULL


def _walk_dotted(st, dotted):
    cur = st
    for part in dotted.replace("]", "").split("."):
        name, _, idx = part.partition("[")
        if isinstance(cur, dict):
            cur = cur.get(name)
        else:
            return None
        if idx:
            if not isinstance(cur, list) or int(idx) >= len(cur):
                return None
            cur = cur[int(idx)]
    return cur


def _solver_with_rules(handoff_dir, rules_dir):
    """A Solver over handoff_dir whose rule files come from rules_dir (gate outcomes, the blind encoding)."""
    import shutil
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix="stackcheck_enc_")) / "v0.1"
    shutil.copytree(handoff_dir, tmp, ignore=shutil.ignore_patterns("sources", "__pycache__"))
    for f in Path(rules_dir).glob("*.yaml"):
        shutil.copy(f, tmp / "rules" / f.name)
    return Solver(tmp)


# ---------------------------------------------------------------------------
# exact evaluation of the Z3 term DAG (T7 at volume); cross-checked against z3 model evaluation
# ---------------------------------------------------------------------------

class TermEval:
    """Evaluate Z3 terms under a full leaf assignment with Python Fractions, memoised per state on the term DAG."""

    def __init__(self, sub):
        self.env = {}
        for c, val in sub.items():
            self.env[c.get_id()] = _pyval(val)
        self.memo = {}

    def __call__(self, e):
        stack = [(e, False)]
        memo = self.memo
        while stack:
            x, ready = stack.pop()
            i = x.get_id()
            if i in memo:
                continue
            if z3.is_const(x) and x.decl().kind() == z3.Z3_OP_UNINTERPRETED:
                memo[i] = self.env[i]
                continue
            if z3.is_rational_value(x):
                memo[i] = Fraction(x.numerator_as_long(), x.denominator_as_long())
                continue
            if z3.is_int_value(x):
                memo[i] = Fraction(x.as_long())
                continue
            if z3.is_true(x):
                memo[i] = True
                continue
            if z3.is_false(x):
                memo[i] = False
                continue
            kids = x.children()
            if not ready:
                stack.append((x, True))
                for ch in kids:
                    if ch.get_id() not in memo:
                        stack.append((ch, False))
                continue
            a = [memo[ch.get_id()] for ch in kids]
            memo[i] = _apply(x.decl().kind(), a, x)
        return memo[e.get_id()]


def _pyval(v):
    if z3.is_true(v):
        return True
    if z3.is_false(v):
        return False
    if z3.is_rational_value(v):
        return Fraction(v.numerator_as_long(), v.denominator_as_long())
    if z3.is_int_value(v):
        return Fraction(v.as_long())
    raise EncodingError(f"leaf value {v}")


def _apply(k, a, x):
    Z = z3
    if k == Z.Z3_OP_AND:
        return all(a)
    if k == Z.Z3_OP_OR:
        return any(a)
    if k == Z.Z3_OP_NOT:
        return not a[0]
    if k == Z.Z3_OP_IMPLIES:
        return (not a[0]) or a[1]
    if k == Z.Z3_OP_ITE:
        return a[1] if a[0] else a[2]
    if k == Z.Z3_OP_EQ:
        return a[0] == a[1]
    if k == Z.Z3_OP_DISTINCT:
        return len(set(a)) == len(a)
    if k == Z.Z3_OP_LT:
        return a[0] < a[1]
    if k == Z.Z3_OP_LE:
        return a[0] <= a[1]
    if k == Z.Z3_OP_GT:
        return a[0] > a[1]
    if k == Z.Z3_OP_GE:
        return a[0] >= a[1]
    if k == Z.Z3_OP_ADD:
        return sum(a, Fraction(0))
    if k == Z.Z3_OP_SUB:
        out = a[0]
        for y in a[1:]:
            out -= y
        return out
    if k == Z.Z3_OP_UMINUS:
        return -a[0]
    if k == Z.Z3_OP_MUL:
        out = Fraction(1)
        for y in a:
            out *= y
        return out
    if k == Z.Z3_OP_DIV:
        return a[0] / a[1] if a[1] != 0 else Fraction(0)  # value is masked by k whenever the divisor is 0
    if k == Z.Z3_OP_TO_REAL:
        return a[0]
    if k == Z.Z3_OP_TO_INT:
        return Fraction(a[0].__floor__())
    raise EncodingError(f"op {x.decl().name()} not supported by TermEval")

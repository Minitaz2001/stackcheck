"""P3 stack_solver: evaluate every rule in handoff/v0.1/rules for one BuildingState, in both modes.

A generic interpreter of the rule YAML under rule_dsl.md §3, §3a and §5a. It knows nothing about any program:
no rule id, threshold or program name appears in this file except STK-TOT-001 (the stack total, named by §3a).
"""
from __future__ import annotations

import copy
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from . import dsl
from .dsl import UNKNOWN, evaluate, parse
from .intake import check as intake_check

STATE_ROOTS = ("public", "private", "as_of")
TOTAL_RULE = "STK-TOT-001"
_OUT_REF = re.compile(r"outputs\.([A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)\.")
_REL = {"<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b, "==": lambda a, b: a == b}


# ---------------------------------------------------------------------------
# typed leaves (rule_dsl §3a): schema-driven, never pattern-driven
# ---------------------------------------------------------------------------

class _Typer:
    def __init__(self, schema: dict):
        self.schema = schema
        self.defs = schema.get("$defs", {})

    def _resolve(self, node):
        while isinstance(node, dict) and "$ref" in node:
            node = self.defs[node["$ref"].rsplit("/", 1)[-1]]
        return node or {}

    def convert(self, value, node=None):
        node = self.schema if node is None else node
        ref = node.get("$ref", "") if isinstance(node, dict) else ""
        kind = ref.rsplit("/", 1)[-1] if ref else None
        node = self._resolve(node)
        if value is None:
            return None
        if kind in ("money", "decimal"):
            return Decimal(str(value))
        if kind == "date" or node.get("format") == "date":
            return value if isinstance(value, date) else date.fromisoformat(value)
        types = node.get("type")
        types = types if isinstance(types, list) else [types]
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)) and ("integer" in types or "number" in types):
            return Decimal(str(value))
        if isinstance(value, dict):
            props = node.get("properties", {})
            extra = node.get("additionalProperties")
            out = {}
            for k, v in value.items():
                sub = props.get(k, extra if isinstance(extra, dict) else {})
                out[k] = self.convert(v, sub)
            return out
        if isinstance(value, list):
            items = node.get("items", {})
            return [self.convert(v, items) for v in value]
        return value


def _decimalize(x):
    """Params: decimal strings in the YAML -> Decimal (rule_dsl §3a); nested one level."""
    if isinstance(x, dict):
        return {k: _decimalize(v) for k, v in x.items()}
    if isinstance(x, str):
        return Decimal(x)
    if isinstance(x, bool) or x is None or isinstance(x, date):
        return x
    if isinstance(x, (int, float)):
        return Decimal(str(x))
    return x


def _walk(cur, segs):
    for s in segs:
        if isinstance(cur, dict) and s in cur:
            cur = cur[s]
        else:
            return UNKNOWN
    return UNKNOWN if cur is None else cur


# ---------------------------------------------------------------------------
# per-rule environment
# ---------------------------------------------------------------------------

class RuleEnv:
    """Environment for one rule in one mode. Satisfies the dsl environment protocol."""

    def __init__(self, solver, state, params, results, replaces=None):
        self.solver = solver
        self.state = state
        self.params = params
        self.results = results
        self.lets: dict = {}
        self.replaces = replaces or {}  # dotted path -> parsed `with` node (UPSIDE only)
        self.unknown_reads: list[str] = []
        self._replacing: set = set()

    def lookup(self, path):
        dotted = ".".join(path)
        if dotted in self.replaces and dotted not in self._replacing:
            self._replacing.add(dotted)
            try:
                return evaluate(self.replaces[dotted], self)
            finally:
                self._replacing.discard(dotted)
        head = path[0]
        if head == "params":
            return _walk(self.params, path[1:])
        if head == "outputs":
            if len(path) < 3 or path[1] not in self.results:
                return UNKNOWN
            return _walk(self.results[path[1]], path[2:])
        if head in self.lets:
            v = self.lets[head]
            return v if len(path) == 1 else _walk(v, path[1:])
        return _walk(self.state, path)

    def rate(self, rate_id):
        rec = self.solver.rates.get(rate_id)
        return UNKNOWN if rec is None else rec

    def factor(self, period, espm_type):
        rows = (self.solver.factors.get(period) or {})
        v = rows.get(espm_type)
        return UNKNOWN if v is None else v


# ---------------------------------------------------------------------------
# Kleene helpers over Python values
# ---------------------------------------------------------------------------

def _k_and(vals):
    unknown = False
    for v in vals:
        if v is False:
            return False
        if v is UNKNOWN:
            unknown = True
    return UNKNOWN if unknown else True


def _status(v):
    return "TRUE" if v is True else "FALSE" if v is False else "PENDING"


def _fires(status):
    return True if status == "TRUE" else False if status == "FALSE" else UNKNOWN


def _as_bool(v, where):
    if v is True or v is False or v is UNKNOWN:
        return v
    raise TypeError(f"{where}: expected a boolean, got {v!r}")


# ---------------------------------------------------------------------------
# solver
# ---------------------------------------------------------------------------

class ForwardLetError(ValueError):
    """A let (or the floor / upside replacement of one) reads a let defined after it. Lets evaluate in order and an
    unbound name is UNKNOWN, so this would silently turn the rule PENDING; it is refused when the rules load."""


def _bare_names(node, bound=frozenset()):
    """Single-segment paths in a parsed expression (let references), minus sum_over loop variables in scope."""
    if isinstance(node, dsl.Path):
        if len(node.segs) == 1 and node.segs[0] not in bound:
            yield node.segs[0]
        return
    if isinstance(node, dsl.SumOver):
        yield from _bare_names(node.list_path, bound)
        yield from _bare_names(node.body, bound | {node.var})
        return
    for k in getattr(type(node), "__slots__", ()):
        v = getattr(node, k, None)
        for x in (v if isinstance(v, (list, tuple)) else (v,)):
            if isinstance(x, dsl.Node):
                yield from _bare_names(x, bound)


def check_let_order(rule_id: str, lets: list, replacements: dict) -> None:
    """Refuse a let that reads itself or a later let, directly or through a floor / upside replacement it reads
    (replacements resolve at read time; one may name the let it replaces, which then reads the real let)."""
    names = [k for k, _ in lets]
    for i, (k, node) in enumerate(lets):
        bound = set(names[:i])
        reads = set(_bare_names(node))
        via = {}
        for n in reads & set(replacements):
            for kind, r in replacements[n]:
                for x in set(_bare_names(r)) - {n}:
                    via.setdefault(x, f"{kind} assumption for `{n}`")
        for x in sorted((reads | set(via)) & set(names)):
            if x not in bound:
                how = f" (through the {via[x]})" if x in via and x not in reads else ""
                raise ForwardLetError(f"{rule_id}: let `{k}` reads `{x}`{how}, "
                                      f"{'itself' if x == k else 'a let defined after it'}; lets evaluate in order and "
                                      f"an unbound name is UNKNOWN, so the rule would go silently PENDING. Move `{x}` up.")


def load_yaml(path):
    # Both loaders use PyYAML's safe constructors. Wheels with libyaml can parse the corpus in C.
    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    return yaml.load(path.read_text(encoding="utf-8"), Loader=loader)


class Solver:
    def __init__(self, handoff_dir):
        h = Path(handoff_dir)
        self.handoff = h
        self.typer = _Typer(json.loads((h / "schema" / "building_state.json").read_text(encoding="utf-8")))
        self.events = load_yaml(h / "schema" / "events.yaml")["events"]
        rates = load_yaml(h / "rules" / "coned_rates.yaml")["rates"]
        # numeric rate fields are named usd_* or points_* (rule_dsl.md §2; v0.1/v0.2 have only usd_per_unit)
        self.rates = {rid: {k: (Decimal(str(v)) if k.startswith(("usd_", "points_")) else v) for k, v in rec.items()}
                      for rid, rec in rates.items()}
        periods = load_yaml(h / "rules" / "ll97_factors.yaml")["periods"]
        self.factors = {p: {t: Decimal(str(row["factor_tco2e_per_sf"])) for t, row in body["rows"].items()}
                        for p, body in periods.items()}
        self.rules: dict[str, dict] = {}
        self.params: dict[str, dict] = {}
        for f in sorted((h / "rules").glob("*.yaml")):
            doc = load_yaml(f) or {}
            params = _decimalize(doc.get("params") or {})
            for r in doc.get("rules") or []:
                if r["rule_id"] in self.rules:
                    raise ValueError(f"duplicate rule {r['rule_id']} in {f}")
                self.rules[r["rule_id"]] = r
                self.params[r["rule_id"]] = params
        self._compiled = {rid: self._compile(r) for rid, r in self.rules.items()}
        self.order = self._topo()

    # -- compile ------------------------------------------------------------

    def _compile(self, r):
        c = {
            "let": [(k, parse(x)) for k, x in (r.get("let") or {}).items()],
            "pre": [parse(x) for x in r.get("preconditions") or []],
            "exc": [parse(x) for x in r.get("exceptions") or []],
            "payout": parse(r["payout_formula"]) if r.get("payout_formula") else None,
            "caps": [parse(cap["expr"]) for cap in r.get("caps") or []],
            "outputs": [(k, parse(str(x))) for k, x in (r.get("outputs") or {}).items()],
            "upside": {u["replace"]: parse(str(u["with"])) for u in (r.get("upside_assumptions") or {}).values()},
            "floor": {u["replace"]: parse(str(u["with"])) for u in (r.get("floor_assumptions") or {}).values()},
        }
        repl = {}
        for kind, key in (("floor", "floor"), ("upside", "upside")):
            for name, node in c[key].items():
                repl.setdefault(name, []).append((kind, node))
        check_let_order(r["rule_id"], c["let"], repl)
        text = json.dumps({k: r.get(k) for k in ("let", "preconditions", "exceptions", "payout_formula", "caps",
                                                   "outputs", "upside_assumptions", "floor_assumptions")}, default=str)
        c["deps"] = {d for d in _OUT_REF.findall(text) if d != r["rule_id"]}
        return c

    def _topo(self):
        order, state = [], {}

        def visit(rid):
            if state.get(rid) == 2:
                return
            if state.get(rid) == 1:
                raise ValueError(f"reference cycle through {rid}")
            state[rid] = 1
            for d in sorted(self._compiled[rid]["deps"]):
                if d not in self.rules:
                    raise ValueError(f"{rid} references unknown rule {d}")
                visit(d)
            state[rid] = 2
            order.append(rid)

        for rid in self.rules:
            visit(rid)
        return order

    # -- environments -------------------------------------------------------

    MODES = ("FLOOR", "CONSERVATIVE", "UPSIDE")

    def _replaces(self, rid, mode):
        """FLOOR applies floor_assumptions, UPSIDE applies upside_assumptions, CONSERVATIVE (planning) neither."""
        return self._compiled[rid]["floor" if mode == "FLOOR" else "upside"] if mode in ("FLOOR", "UPSIDE") else None

    def typed_state(self, building_state):
        return self.typer.convert(copy.deepcopy(building_state))

    def make_env(self, building_state, mode="CONSERVATIVE", rule_id=None, results=None):
        state = self.typed_state(building_state)
        params = self.params.get(rule_id, {}) if rule_id else {}
        replaces = self._replaces(rule_id, mode) if rule_id else None
        return RuleEnv(self, state, params, results or {}, replaces)

    # -- one rule -----------------------------------------------------------

    def _eval_rule(self, rid, state, results, mode):
        r, c = self.rules[rid], self._compiled[rid]
        env = RuleEnv(self, state, self.params[rid], results, self._replaces(rid, mode))
        as_of = state["as_of"]

        for name, node in c["let"]:
            env.lets[name] = evaluate(node, env)

        win = r.get("effective_window") or {}
        start, end = win.get("start"), win.get("end")
        in_window = (start is None or as_of >= start) and (end is None or as_of <= end)

        outcome = False
        if in_window:
            pre = []
            for i, node in enumerate(c["pre"]):
                v = _as_bool(evaluate(node, env), f"{rid}.preconditions[{i}]")
                pre.append(v)
                if v is False:
                    break
            outcome = _k_and(pre)
            if outcome is not False:
                exc = [_as_bool(evaluate(node, env), f"{rid}.exceptions[{i}]") for i, node in enumerate(c["exc"])]
                if any(v is True for v in exc):
                    outcome = False
                elif any(v is UNKNOWN for v in exc):
                    outcome = UNKNOWN

        amount = None
        if c["payout"] is not None and outcome is not False:
            # evaluated for PENDING rules too, so their amount inputs count as missing (§3a missing_critical_inputs)
            vals = [evaluate(c["payout"], env)] + [evaluate(n, env) for n in c["caps"]]
            if any(v is UNKNOWN for v in vals):
                outcome = UNKNOWN  # §3a unknown amounts: fires, but the amount is not known
            elif outcome is True:
                amount = min(vals)

        # edges (§3a): live when TRUE or PENDING
        edges = {}
        forced = held = False
        held_paths = []
        for e in r.get("chronological_prerequisites") or []:
            key = f"{rid}:{e['before']}{e['relation']}{e['after']}:{e['severity']}"
            if outcome is False:
                edges[key] = "DEAD"
                continue
            a = _walk(state, ("private", "events", e["before"]))
            b = _walk(state, ("private", "events", e["after"]))
            if a is UNKNOWN or b is UNKNOWN:
                edges[key] = "OPEN"
                # strict floor (T9): an undischarged FATAL edge is a fact that could still void the rule
                if mode == "FLOOR" and e["severity"] == "FATAL":
                    held = True
                    held_paths += [f"private.events.{n}" for n, v in ((e["before"], a), (e["after"], b)) if v is UNKNOWN]
            elif _REL[e["relation"]](a, b):
                edges[key] = "SATISFIED"
            else:
                edges[key] = "VIOLATED"
                if e["severity"] == "FATAL":
                    forced = True
        if forced:
            outcome = False
        elif held and outcome is True:
            outcome = UNKNOWN
        else:
            held_paths = []

        status = _status(outcome)
        if c["payout"] is None:
            payout = UNKNOWN if status == "PENDING" else (Decimal(0) if status == "FALSE" else UNKNOWN)
        else:
            payout = amount if status == "TRUE" else Decimal(0) if status == "FALSE" else UNKNOWN

        result = {"fires": _fires(status), "payout": payout}
        reads = list(env.unknown_reads) + held_paths  # §3a: outputs are not a source of missing inputs, so snapshot before them
        outputs = {}
        for key, node in c["outputs"]:  # §3a: outputs are pure, always evaluated
            v = evaluate(node, env)
            result[key] = v
            outputs[f"{rid}.{key}"] = v
        return status, result, outputs, edges, reads

    # -- one mode -----------------------------------------------------------

    def _run(self, state, mode):
        results, statuses, outputs, edges, payouts, reads = {}, {}, {}, {}, {}, {}
        for rid in self.order:
            st, res, outs, eds, rd = self._eval_rule(rid, state, results, mode)
            results[rid] = res
            statuses[rid] = st
            outputs.update(outs)
            edges.update(eds)
            reads[rid] = rd
            if st == "TRUE" and self._compiled[rid]["payout"] is not None:
                payouts[rid] = res["payout"]
        # missing inputs (§3a): UNKNOWN state leaves read by PENDING rules, plus those of PENDING rules they reference
        missing_of = {}
        for rid in self.order:
            m = []
            for p in reads[rid]:
                head = p.split(".", 1)[0]
                if head in STATE_ROOTS:
                    m.append(p)
                elif head == "outputs":
                    ref = p.split(".")[1]
                    if statuses.get(ref) == "PENDING":
                        m.extend(missing_of.get(ref, []))
            missing_of[rid] = list(dict.fromkeys(m))
        missing = []
        for rid in self.order:
            if statuses[rid] == "PENDING":
                missing.extend(missing_of[rid])
        total = results.get(TOTAL_RULE, {}).get("payout")
        return {"rules": statuses, "outputs": outputs, "edges": edges, "payouts": payouts,
                "missing_inputs": list(dict.fromkeys(missing)),
                "missing_by_rule": {r: missing_of[r] for r in self.order if statuses[r] == "PENDING" and missing_of[r]},
                "total": total if isinstance(total, Decimal) else Decimal(0)}

    def trace(self, building_state, rid, mode="CONSERVATIVE"):
        """One rule in one mode, every expression evaluated after its dependencies (stackcheck explain)."""
        if rid not in self.rules:
            raise KeyError(rid)
        state = self.typed_state(building_state)
        results, out = {}, None
        for r in self.order:
            st, res, outs, eds, rd = self._eval_rule(r, state, results, mode)
            results[r] = res
            if r == rid:
                out = {"rule_id": rid, "mode": mode, "status": st, "payout": res["payout"], "edges": eds,
                       "missing": rd, "outputs": outs}
                break
        r, c = self.rules[rid], self._compiled[rid]
        env = RuleEnv(self, state, self.params[rid], results, self._replaces(rid, mode))

        def ev(node):
            try:
                return evaluate(node, env)
            except Exception as e:  # a trace must not crash on a branch the rule itself never takes
                return f"<error: {e}>"

        lets = []
        for (name, node), text in zip(c["let"], (r.get("let") or {}).values()):
            env.lets[name] = ev(node)
            lets.append({"name": name, "expr": text, "value": env.lookup((name,))})
        win = r.get("effective_window") or {}
        field = {"FLOOR": "floor_assumptions", "UPSIDE": "upside_assumptions"}.get(mode)
        out.update({
            "title": r.get("title"), "kind": r.get("kind"), "program": r.get("program"),
            "window": {"start": win.get("start"), "end": win.get("end")},
            "lets": lets,
            "preconditions": [{"expr": t, "value": ev(n)} for t, n in zip(r.get("preconditions") or [], c["pre"])],
            "exceptions": [{"expr": t, "value": ev(n)} for t, n in zip(r.get("exceptions") or [], c["exc"])],
            "payout_formula": {"expr": r["payout_formula"], "value": ev(c["payout"])} if c["payout"] is not None else None,
            "caps": [{"expr": cap["expr"], "basis": cap.get("basis"), "value": ev(n)}
                     for cap, n in zip(r.get("caps") or [], c["caps"])],
            "assumptions": dict((r.get(field) or {}) if field else {}),
            "citation": r.get("citation") or [],
            "notes": r.get("notes"),
            "determinism_flag": r.get("determinism_flag"),
        })
        return out

    def solve(self, building_state, *, floor_as_of=False):
        state = self.typed_state(building_state)
        floor_state = state
        if floor_as_of:
            private = state.get("private") or {}
            events = private.get("events") or {}
            observed = {k: None if isinstance(v, date) and v > state["as_of"] else v for k, v in events.items()}
            floor_state = {**state, "private": {**private, "events": observed}}
        floor = self._run(floor_state, "FLOOR")
        cons = self._run(state, "CONSERVATIVE")
        up = self._run(state, "UPSIDE")
        return {
            "rules": cons["rules"], "edges": cons["edges"], "outputs": cons["outputs"], "payouts": cons["payouts"],
            "totals": {"floor": floor["total"], "conservative": cons["total"], "upside": up["total"]},
            "missing_inputs": cons["missing_inputs"],
            "intake": intake_check(building_state),  # D14: never changes an outcome; the dossier reads it
            "missing_by_rule": cons["missing_by_rule"],
            "upside": {k: up[k] for k in ("rules", "outputs", "payouts", "edges", "missing_inputs", "missing_by_rule")},
            "floor": {k: floor[k] for k in ("rules", "outputs", "payouts", "edges", "missing_inputs", "missing_by_rule")},
        }

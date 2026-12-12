"""G8: static check of every DSL string in rules/*.yaml against schema/rule_dsl.md.

Parses each expression (Python-ast after three mechanical rewrites), rejects any node type, function or arity the
grammar does not allow, and resolves every path: public/private leaves against schema/building_state.json,
params against the rule file, outputs.<rule>.<key> against that rule's declared outputs (+ fires/payout), let names,
sum_over loop variables against the list's item schema, rate(x).field against coned_rates.yaml fields, and
factor() periods against ll97_factors.yaml. This is a static lint, not an evaluator: it does not type-check.
"""
import ast
import json
import re
from pathlib import Path

H = Path(__file__).resolve().parent
RID = re.compile(r"outputs\.((?:LL97|FT|CE|ICAP|STK|MF|ANNY)-[A-Z0-9]+-[0-9]{3})")
IF_CALL = re.compile(r"(?<![A-Za-z_0-9])if\(")
LITS = {"true": "True", "false": "False", "null": "None"}
ARITY = {"min": (2, 9), "max": (2, 9), "known": (1, 1), "coalesce": (2, 2), "iff": (3, 3), "is_true": (1, 1),
         "is_false": (1, 1), "days_between": (2, 2), "add_days": (2, 2), "date": (1, 1), "sum_over": (3, 3),
         "factor": (2, 2), "rate": (1, 1)}
ALLOWED = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.BinOp, ast.Add, ast.Sub,
           ast.Mult, ast.Div, ast.Compare, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Eq, ast.NotEq, ast.In, ast.Call,
           ast.Name, ast.Attribute, ast.Constant, ast.List, ast.Load)


def rewrite(expr):
    e = RID.sub(lambda m: "outputs.R_" + m.group(1).replace("-", "_"), expr)
    e = IF_CALL.sub("iff(", e)
    for k, v in LITS.items():
        e = re.sub(rf"(?<![A-Za-z_0-9.']){k}(?![A-Za-z_0-9])", v, e)
    return e


class Ctx:
    def __init__(self, schema, rate_fields, periods, outputs_by_rule):
        self.schema, self.rate_fields, self.periods, self.out = schema, rate_fields, periods, outputs_by_rule
        import yaml
        self.events = set(yaml.safe_load((H / "schema" / "events.yaml").read_text(encoding="utf-8"))["events"])

    def deref(self, node):
        while isinstance(node, dict) and "$ref" in node:
            node = self.schema["$defs"][node["$ref"].split("/")[-1]]
        return node

    def resolve_schema(self, segs, node=None):
        """returns the schema node at segs, or None"""
        node = self.deref(node if node is not None else self.schema)
        for sg in segs:
            node = self.deref(node)
            props = node.get("properties") if isinstance(node, dict) else None
            if props and sg in props:
                node = props[sg]
            elif isinstance(node, dict) and isinstance(node.get("additionalProperties"), dict):
                node = node["additionalProperties"]
            else:
                return None
        return self.deref(node)


def chain(n):
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
        return list(reversed(parts)), None
    return list(reversed(parts)), n  # base is a non-name (e.g. rate(...))


def lint_expr(expr, where, ctx, params, lets, errs, loopvars=None):
    loopvars = dict(loopvars or {})
    try:
        tree = ast.parse(rewrite(expr), mode="eval")
    except SyntaxError as e:
        errs.append(f"{where}: parse error: {e.msg} in {expr!r}")
        return

    def path_ok(segs, node_for_err):
        root = segs[0]
        if root in ("True", "False", "None"):
            return
        if root == "as_of" and len(segs) == 1:
            return
        if root == "private" and len(segs) >= 2 and segs[1] == "events":
            if len(segs) != 3 or segs[2] not in ctx.events:
                errs.append(f"{where}: unknown event id in {'.'.join(segs)}")
            return
        if root in ("public", "private"):
            if ctx.resolve_schema(segs) is None:
                errs.append(f"{where}: unknown BuildingState path {'.'.join(segs)}")
            return
        if root == "params":
            cur = params
            for sg in segs[1:]:
                if not isinstance(cur, dict) or sg not in cur:
                    errs.append(f"{where}: unknown param {'.'.join(segs)}")
                    return
                cur = cur[sg]
            return
        if root == "outputs":
            if len(segs) != 3 or not segs[1].startswith("R_"):
                errs.append(f"{where}: malformed outputs path {'.'.join(segs)}")
                return
            rid = segs[1][2:].replace("_", "-")
            if rid not in ctx.out:
                errs.append(f"{where}: outputs of unknown rule {rid}")
            elif segs[2] not in ctx.out[rid] | {"fires", "payout"}:
                errs.append(f"{where}: rule {rid} declares no output '{segs[2]}' (has {sorted(ctx.out[rid])})")
            return
        if root in loopvars:
            item = loopvars[root]
            if len(segs) > 1 and (item is None or ctx.resolve_schema(segs[1:], item) is None):
                errs.append(f"{where}: loop variable path {'.'.join(segs)} not in list item schema")
            return
        if root in lets and len(segs) == 1:
            return
        errs.append(f"{where}: unresolved name {'.'.join(segs)}")

    def visit(n, loop):
        nonlocal loopvars
        if not isinstance(n, ALLOWED):
            errs.append(f"{where}: disallowed syntax {type(n).__name__} in {expr!r}")
            return
        if isinstance(n, ast.Call):
            if isinstance(n.func, ast.Name):
                f = n.func.id
                if f not in ARITY:
                    errs.append(f"{where}: unknown function {f}()")
                    return
                lo, hi = ARITY[f]
                if not lo <= len(n.args) <= hi or n.keywords:
                    errs.append(f"{where}: {f}() takes {lo}..{hi} args, got {len(n.args)}")
                if f == "known" and not isinstance(n.args[0], (ast.Attribute, ast.Name)):
                    errs.append(f"{where}: known() needs a path")
                if f == "date" and not (isinstance(n.args[0], ast.Constant) and re.fullmatch(r"\d{4}-\d\d-\d\d", str(n.args[0].value))):
                    errs.append(f"{where}: date() needs an ISO literal")
                if f == "factor" and not (isinstance(n.args[0], ast.Constant) and n.args[0].value in ctx.periods):
                    errs.append(f"{where}: factor() period must be one of {sorted(ctx.periods)}")
                if f == "sum_over":
                    lst, var, body = n.args
                    if not isinstance(var, ast.Name):
                        errs.append(f"{where}: sum_over loop variable must be a bare name")
                        return
                    segs, base = chain(lst)
                    node = ctx.resolve_schema(segs) if base is None and segs and segs[0] in ("public", "private") else None
                    if node is None or "array" not in (node.get("type") if isinstance(node.get("type"), list) else [node.get("type")]):
                        errs.append(f"{where}: sum_over list {'.'.join(segs)} is not a list-valued BuildingState path")
                        item = None
                    else:
                        item = node.get("items")
                    saved = dict(loopvars)
                    loopvars[var.id] = item
                    visit(lst, loop)
                    visit(body, loop)
                    loopvars = saved
                    return
                for a in n.args:
                    visit(a, loop)
                return
            errs.append(f"{where}: call of non-function in {expr!r}")
            return
        if isinstance(n, ast.Attribute):
            segs, base = chain(n)
            if base is not None:  # rate(x).field
                if isinstance(base, ast.Call) and isinstance(base.func, ast.Name) and base.func.id == "rate":
                    if len(segs) != 1 or segs[0] not in ctx.rate_fields:
                        errs.append(f"{where}: rate().{'.'.join(segs)} is not a coned_rates field {sorted(ctx.rate_fields)}")
                    visit(base, loop)
                else:
                    errs.append(f"{where}: attribute on non-path in {expr!r}")
                return
            path_ok(segs, n)
            return
        if isinstance(n, ast.Name):
            path_ok([n.id], n)
            return
        for c in ast.iter_child_nodes(n):
            visit(c, loop)

    visit(tree, None)


def g8_dsl(files):
    errs, count = [], 0
    schema = json.loads((H / "schema" / "building_state.json").read_text(encoding="utf-8"))
    rates = files.get("coned_rates.yaml", {}).get("rates", {})
    rate_fields = set().union(*[set(v) for v in rates.values()]) if rates else set()
    periods = set((files.get("ll97_factors.yaml") or {}).get("periods", {}))
    outputs_by_rule = {}
    for doc in files.values():
        for r in (doc or {}).get("rules", []) or []:
            outputs_by_rule[r["rule_id"]] = set((r.get("outputs") or {}).keys())
    ctx = Ctx(schema, rate_fields, periods, outputs_by_rule)
    rate_ids = set(rates)
    for name, doc in files.items():
        params = (doc or {}).get("params") or {}
        for r in (doc or {}).get("rules", []) or []:
            rid = r["rule_id"]
            lets = list((r.get("let") or {}).keys())
            jobs = []
            for i, x in enumerate(r.get("preconditions") or []):
                jobs.append((f"{rid}.preconditions[{i}]", x, lets))
            for i, x in enumerate(r.get("exceptions") or []):
                jobs.append((f"{rid}.exceptions[{i}]", x, lets))
            for j, (k, x) in enumerate((r.get("let") or {}).items()):
                jobs.append((f"{rid}.let.{k}", x, lets[:j]))  # a let sees only earlier lets
            if r.get("payout_formula"):
                jobs.append((f"{rid}.payout_formula", r["payout_formula"], lets))
            for i, c in enumerate(r.get("caps") or []):
                jobs.append((f"{rid}.caps[{i}]", c["expr"], lets))
            for k, x in (r.get("outputs") or {}).items():
                jobs.append((f"{rid}.outputs.{k}", str(x), lets))
            for field, tag in (("upside_assumptions", "upside"), ("floor_assumptions", "floor")):
                for k, u in (r.get(field) or {}).items():
                    if not isinstance(u, dict) or not {"replace", "with", "basis"} <= set(u):
                        errs.append(f"{rid}.{field}.{k}: needs replace/with/basis")
                        continue
                    jobs.append((f"{rid}.{tag}.{k}.replace", u["replace"], lets))
                    jobs.append((f"{rid}.{tag}.{k}.with", str(u["with"]), lets))
            for where, x, lv in jobs:
                count += 1
                lint_expr(x, where, ctx, params, lv, errs)
            # rate ids used as string literals must exist
            for where, x, _ in jobs:
                for lit in re.findall(r"rate\('([a-z0-9_]+)'\)", x):
                    if lit not in rate_ids:
                        errs.append(f"{where}: unknown rate id {lit}")
    return errs, count


if __name__ == "__main__":
    import yaml
    files = {f.name: yaml.safe_load(f.read_text(encoding="utf-8")) for f in sorted((H / "rules").glob("*.yaml"))}
    e, n = g8_dsl(files)
    print(n, "expressions;", len(e), "errors")
    for x in e:
        print(" -", x)

"""PaySentry rule engine.

Rules are plain data (see config/starter_rules.json). This module turns a rule
into checks on payroll rows. It never runs arbitrary code: formulas are parsed
with Python's `ast` module and only arithmetic, comparisons and a handful of
whitelisted functions are allowed.
"""
from __future__ import annotations

import ast
import math
import re
from collections import defaultdict

SEVERITIES = ["critical", "high", "medium", "advisory"]
SEVERITY_RANK = {s: i for i, s in enumerate(reversed(SEVERITIES), start=1)}  # advisory=1 ... critical=4
SEVERITY_ALIASES = {"low": "advisory", "info": "advisory", "warning": "medium", "error": "high"}

OPERATORS = {
    "<": "is less than",
    "<=": "is at most",
    ">": "is more than",
    ">=": "is at least",
    "=": "equals",
    "!=": "differs from",
}
# What a clean row looks like for each "flag when" operator.
EXPECTED_SYMBOL = {"<": "≥", "<=": ">", ">": "≤", ">=": "<", "=": "≠", "!=": "="}

CONDITION_TYPES = ["compare", "range", "duplicate", "blank", "pattern", "formula"]

SAFE_FUNCS = {"abs": abs, "min": min, "max": max, "round": round}


class RuleError(ValueError):
    """A rule that cannot be applied, with a message a payroll manager can act on."""


# --------------------------------------------------------------------------- #
# Safe formula evaluation
# --------------------------------------------------------------------------- #
_ALLOWED_NODES = (
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.Constant,
    ast.Name, ast.Load, ast.Call, ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Mod,
    ast.Pow, ast.USub, ast.UAdd, ast.Not, ast.And, ast.Or, ast.Lt, ast.LtE, ast.Gt,
    ast.GtE, ast.Eq, ast.NotEq,
)


def parse_formula(expr: str, known_fields: set[str]) -> ast.Expression:
    """Parse a formula such as `basic_pay * 0.12` and check every name is a known column."""
    if expr is None or str(expr).strip() == "":
        raise RuleError("The value or formula is empty.")
    text = str(expr).strip().replace("×", "*").replace("÷", "/")
    # Allow "12%" style percentages: 12% -> (12/100)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", text)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        raise RuleError(f"'{expr}' is not a valid formula. Use numbers, column names and + - * / ( ).")
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            raise RuleError(f"'{expr}' uses something that is not allowed in a rule formula.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in SAFE_FUNCS:
                raise RuleError(f"Only these functions can be used: {', '.join(SAFE_FUNCS)}.")
        if isinstance(node, ast.Name) and node.id not in SAFE_FUNCS and node.id not in ("True", "False"):
            if node.id not in known_fields:
                raise RuleError(f"'{node.id}' is not a column in the payroll file.")
        if isinstance(node, ast.Constant) and not isinstance(node.value, (int, float, str, bool)):
            raise RuleError(f"'{expr}' contains an unsupported value.")
    return tree


class _Missing(Exception):
    """Raised when a formula needs a value the row does not have."""


def _eval(node, row):
    if isinstance(node, ast.Expression):
        return _eval(node.body, row)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in ("True", "False"):
            return node.id == "True"
        val = row.get(node.id)
        if val is None or val == "":
            raise _Missing(node.id)
        return val
    if isinstance(node, ast.UnaryOp):
        v = _eval(node.operand, row)
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return +v
        return not v
    if isinstance(node, ast.BinOp):
        a, b = _eval(node.left, row), _eval(node.right, row)
        op = node.op
        if isinstance(op, ast.Add):
            return a + b
        if isinstance(op, ast.Sub):
            return a - b
        if isinstance(op, ast.Mult):
            return a * b
        if isinstance(op, ast.Div):
            return a / b if b else math.inf
        if isinstance(op, ast.Mod):
            return a % b if b else 0
        if isinstance(op, ast.Pow):
            return a ** b
    if isinstance(node, ast.BoolOp):
        vals = [_eval(v, row) for v in node.values]
        return all(vals) if isinstance(node.op, ast.And) else any(vals)
    if isinstance(node, ast.Compare):
        left = _eval(node.left, row)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval(comp, row)
            ok = {
                ast.Lt: lambda x, y: x < y, ast.LtE: lambda x, y: x <= y,
                ast.Gt: lambda x, y: x > y, ast.GtE: lambda x, y: x >= y,
                ast.Eq: lambda x, y: x == y, ast.NotEq: lambda x, y: x != y,
            }[type(op)](left, right)
            if not ok:
                return False
            left = right
        return True
    if isinstance(node, ast.Call):
        args = [_eval(a, row) for a in node.args]
        return SAFE_FUNCS[node.func.id](*args)
    raise RuleError("Unsupported formula.")


def formula_names(tree: ast.AST) -> list[str]:
    return sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id not in SAFE_FUNCS})


def is_plain_number(expr) -> bool:
    try:
        float(str(expr).strip())
        return True
    except (TypeError, ValueError):
        return False


def fmt(v) -> str:
    """Format a value for the report: whole numbers without decimals, others with 2."""
    if v is None:
        return "(blank)"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, float)):
        if math.isinf(v):
            return "∞"
        if abs(v - round(v)) < 1e-9:
            return f"{int(round(v)):,}"
        return f"{v:,.2f}"
    return str(v)


# --------------------------------------------------------------------------- #
# Rule normalisation and validation
# --------------------------------------------------------------------------- #
def normalize_rule(rule: dict, field_names: set[str]) -> dict:
    """Return a cleaned copy of a rule, or raise RuleError with a readable message."""
    if not isinstance(rule, dict):
        raise RuleError("A rule must be an object.")
    r = dict(rule)
    r["name"] = str(r.get("name") or "").strip()
    if not r["name"]:
        raise RuleError("Give the rule a name.")
    sev = str(r.get("severity") or "medium").strip().lower()
    sev = SEVERITY_ALIASES.get(sev, sev)
    if sev not in SEVERITIES:
        raise RuleError(f"Severity must be one of: {', '.join(SEVERITIES)}.")
    r["severity"] = sev
    r["message"] = str(r.get("message") or "").strip() or r["name"]
    r["active"] = bool(r.get("active", True))
    r["origin"] = r.get("origin") or "Custom"

    cond = dict(r.get("condition") or {})
    ctype = str(cond.get("type") or "compare").strip().lower()
    if ctype not in CONDITION_TYPES:
        raise RuleError(f"Condition type must be one of: {', '.join(CONDITION_TYPES)}.")
    cond["type"] = ctype
    used: set[str] = set()

    def need_field(key="field"):
        f = str(cond.get(key) or "").strip()
        if f not in field_names:
            raise RuleError(f"Choose a column for this rule ('{f or 'none'}' is not a payroll column).")
        cond[key] = f
        used.add(f)
        return f

    if ctype == "compare":
        need_field()
        op = str(cond.get("operator") or "").strip()
        op = {"==": "=", "<>": "!=", "≠": "!=", "≤": "<=", "≥": ">="}.get(op, op)
        if op not in OPERATORS:
            raise RuleError("Choose how to compare (less than, more than, differs from ...).")
        cond["operator"] = op
        tree = parse_formula(cond.get("value"), field_names)
        used.update(formula_names(tree))
        cond["value"] = str(cond.get("value")).strip()
        tol = cond.get("tolerance")
        cond["tolerance"] = float(tol) if tol not in (None, "") else 0.0
        if cond["tolerance"] < 0:
            raise RuleError("Tolerance cannot be negative.")
    elif ctype == "range":
        need_field()
        if cond.get("min") in (None, "") and cond.get("max") in (None, ""):
            raise RuleError("A range rule needs a minimum, a maximum or both.")
        for k in ("min", "max"):
            if cond.get(k) not in (None, ""):
                used.update(formula_names(parse_formula(cond[k], field_names)))
                cond[k] = str(cond[k]).strip()
            else:
                cond[k] = ""
    elif ctype in ("duplicate", "blank"):
        need_field()
    elif ctype == "pattern":
        need_field()
        pat = str(cond.get("pattern") or "")
        if not pat:
            raise RuleError("A format rule needs a pattern, for example PS-\\d{3}.")
        try:
            re.compile(pat)
        except re.error as e:
            raise RuleError(f"The pattern is not valid: {e}.")
        cond["pattern"] = pat
    elif ctype == "formula":
        expr = cond.get("expression")
        tree = parse_formula(expr, field_names)
        used.update(formula_names(tree))
        cond["expression"] = str(expr).strip()
        if cond.get("field"):
            need_field()
        if cond.get("expected"):
            cond["expected"] = str(cond["expected"]).strip()

    r["condition"] = cond
    r["fields"] = sorted(used) if used else list(r.get("fields") or [])
    # keep the primary field first
    primary = cond.get("field")
    if primary and primary in r["fields"]:
        r["fields"].remove(primary)
        r["fields"].insert(0, primary)
    return r


def describe(rule: dict, labels: dict[str, str] | None = None) -> str:
    """Plain-English sentence for a rule's condition."""
    labels = labels or {}
    c = rule.get("condition", {})
    lab = lambda f: labels.get(f, f)  # noqa: E731

    def pretty(expr):
        s = str(expr)
        for f in sorted(labels, key=len, reverse=True):
            s = re.sub(rf"\b{re.escape(f)}\b", labels[f], s)
        return s

    t = c.get("type")
    if t == "compare":
        tol = c.get("tolerance") or 0
        s = f"Flag when {lab(c['field'])} {OPERATORS.get(c['operator'], c['operator'])} {pretty(c['value'])}"
        if tol and c["operator"] in ("=", "!="):
            s += f" (by more than {fmt(tol)})"
        return s
    if t == "range":
        parts = []
        if c.get("min"):
            parts.append(f"below {pretty(c['min'])}")
        if c.get("max"):
            parts.append(f"above {pretty(c['max'])}")
        return f"Flag when {lab(c['field'])} is " + " or ".join(parts)
    if t == "duplicate":
        return f"Flag when the same {lab(c['field'])} appears more than once"
    if t == "blank":
        return f"Flag when {lab(c['field'])} is blank"
    if t == "pattern":
        return f"Flag when {lab(c['field'])} does not match the format {c['pattern']}"
    if t == "formula":
        return f"Flag when {pretty(c['expression'])}"
    return "Unknown condition"


# --------------------------------------------------------------------------- #
# Evaluation
# --------------------------------------------------------------------------- #
def _with_values(expr, row, field_names):
    """'basic_pay * 0.12' -> '20,000 × 0.12' using this row's values."""
    def num(m):
        v = row.get(m.group(0))
        s = fmt(v)
        return f"({s})" if isinstance(v, (int, float)) and v < 0 else s
    names = "|".join(sorted((re.escape(f) for f in field_names), key=len, reverse=True))
    return re.sub(rf"\b({names})\b", num, str(expr)).replace("*", "×")


def _flag(rule, row, field, actual, expected, extra=None):
    f = {
        "rule_id": rule["id"],
        "rule_name": rule["name"],
        "severity": rule["severity"],
        "field": field,
        "actual": fmt(actual),
        "actual_value": actual if isinstance(actual, (int, float)) and not isinstance(actual, bool) else None,
        "expected": expected,
        "message": rule["message"],
        "row_index": row["_index"],
        "row_number": row["_row"],
    }
    if extra:
        f.update(extra)
    return f


def evaluate_rule(rule: dict, rows: list[dict], field_names: set[str]) -> list[dict]:
    """Apply one (normalised) rule to all rows and return its flags."""
    c = rule["condition"]
    t = c["type"]
    flags = []

    if t == "compare":
        field, op, tol = c["field"], c["operator"], float(c.get("tolerance") or 0)
        tree = parse_formula(c["value"], field_names)
        plain = is_plain_number(c["value"])
        for row in rows:
            actual = row.get(field)
            if actual is None or actual == "":
                continue
            try:
                target = _eval(tree, row)
            except _Missing:
                continue
            if isinstance(actual, str) or isinstance(target, str):
                a, b = str(actual).strip().lower(), str(target).strip().lower()
                hit = {"=": a == b, "!=": a != b}.get(op, False)
            else:
                diff = actual - target
                hit = {
                    "<": actual < target - 1e-9,
                    "<=": actual <= target + 1e-9,
                    ">": actual > target + 1e-9,
                    ">=": actual >= target - 1e-9,
                    "=": abs(diff) <= tol + 1e-9,
                    "!=": abs(diff) > tol + 1e-9,
                }[op]
            if hit:
                exp = f"{EXPECTED_SYMBOL[op]} {fmt(target)}"
                if op == "!=":
                    exp = fmt(target) + (f" (±{fmt(tol)})" if tol else "")
                if not plain and not isinstance(target, str) and re.search(r"[-+*/]", str(c["value"])):
                    # show the sum with this row's numbers, e.g. "-8,400 = 20,000 + 5,000 - 2,400 - 1,000 - 30,000"
                    calc = _with_values(c["value"], row, field_names)
                    exp = f"{fmt(target)} = {calc}" if op in ("=", "!=") else f"{exp} (= {calc})"
                flags.append(_flag(rule, row, field, actual, exp))
    elif t == "range":
        field = c["field"]
        tmin = parse_formula(c["min"], field_names) if c.get("min") else None
        tmax = parse_formula(c["max"], field_names) if c.get("max") else None
        for row in rows:
            v = row.get(field)
            if v is None or v == "" or isinstance(v, str):
                continue
            try:
                lo = _eval(tmin, row) if tmin else None
                hi = _eval(tmax, row) if tmax else None
            except _Missing:
                continue
            if (lo is not None and v < lo - 1e-9) or (hi is not None and v > hi + 1e-9):
                if lo is not None and hi is not None:
                    exp = f"{fmt(lo)} to {fmt(hi)}"
                elif lo is not None:
                    exp = f"≥ {fmt(lo)}"
                else:
                    exp = f"≤ {fmt(hi)}"
                flags.append(_flag(rule, row, field, v, exp))
    elif t == "duplicate":
        field = c["field"]
        seen = defaultdict(list)
        for row in rows:
            v = row.get(field)
            if v is None or str(v).strip() == "":
                continue
            seen[str(v).strip().upper()].append(row)
        for _, group in seen.items():
            if len(group) > 1:
                for row in group:
                    others = ", ".join(str(r["_row"]) for r in group if r is not row)
                    flags.append(_flag(rule, row, field, row.get(field), f"Unique (also on row {others})"))
    elif t == "blank":
        field = c["field"]
        for row in rows:
            v = row.get(field)
            if v is None or str(v).strip() == "":
                flags.append(_flag(rule, row, field, None, "A value"))
    elif t == "pattern":
        field, pat = c["field"], re.compile(c["pattern"])
        for row in rows:
            v = row.get(field)
            if v is None or str(v).strip() == "":
                continue
            sval = fmt(v) if isinstance(v, (int, float)) else str(v).strip()
            if not pat.fullmatch(sval):
                flags.append(_flag(rule, row, field, sval, f"Format {c['pattern']}"))
    elif t == "formula":
        tree = parse_formula(c["expression"], field_names)
        names = formula_names(tree)
        field = c.get("field") or (names[0] if names else "")
        for row in rows:
            try:
                hit = bool(_eval(tree, row))
            except _Missing:
                continue
            except (TypeError, ValueError, ZeroDivisionError, OverflowError):
                continue
            if hit:
                actual = row.get(field) if field else None
                flags.append(_flag(rule, row, field, actual, c.get("expected") or "Condition false"))
    return flags


def run_rules(rows: list[dict], rules: list[dict], field_names: set[str], only_active=True):
    """Apply all rules. Returns (flags, rule_errors). A broken rule never stops the run."""
    flags, errors = [], []
    for rule in rules:
        if only_active and not rule.get("active", True):
            continue
        try:
            nr = normalize_rule(rule, field_names)
            nr["id"] = rule["id"]
            flags.extend(evaluate_rule(nr, rows, field_names))
        except RuleError as e:
            errors.append({"rule_id": rule.get("id"), "rule_name": rule.get("name"), "error": str(e)})
    return flags, errors


def summarize(total_rows: int, flags: list[dict], rules: list[dict]) -> dict:
    """Totals for the report header."""
    flagged_rows = {f["row_index"] for f in flags}
    by_rule: dict[str, dict] = {}
    names = {r["id"]: r["name"] for r in rules}
    for f in flags:
        d = by_rule.setdefault(f["rule_id"], {
            "rule_id": f["rule_id"], "rule_name": f["rule_name"], "severity": f["severity"],
            "flags": 0, "rows": set()})
        d["flags"] += 1
        d["rows"].add(f["row_index"])
    by_rule_list = sorted(
        ({**d, "rows": len(d["rows"])} for d in by_rule.values()),
        key=lambda d: (-d["flags"], -SEVERITY_RANK.get(d["severity"], 0), d["rule_id"]))
    by_sev = {s: 0 for s in SEVERITIES}
    for f in flags:
        by_sev[f["severity"]] = by_sev.get(f["severity"], 0) + 1
    most = by_rule_list[0] if by_rule_list else None
    return {
        "total": total_rows,
        "flagged": len(flagged_rows),
        "clean": total_rows - len(flagged_rows),
        "flag_count": len(flags),
        "by_rule": by_rule_list,
        "by_severity": by_sev,
        "most_common": {"rule_id": most["rule_id"], "rule_name": most["rule_name"], "flags": most["flags"]} if most else None,
        "rule_names": names,
    }

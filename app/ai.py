"""Optional AI helpers that run on a local Ollama model.

The detector never depends on AI: every rule is evaluated by the rule engine.
AI only helps people: it drafts a rule from a plain-English sentence and writes
short explanations. When Ollama is not running, each helper falls back to a
deterministic, offline version so the demo never breaks.
"""
from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from . import engine

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/")
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "phi4-mini")
TIMEOUT = float(os.environ.get("OLLAMA_TIMEOUT", "150"))


def _request(path: str, payload: dict | None = None, timeout: float = 3.0):
    url = f"{OLLAMA_URL}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"},
                                 method="POST" if payload is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode())


def status() -> dict:
    try:
        tags = _request("/api/tags", timeout=1.5)
        models = [m.get("name") for m in tags.get("models", [])]
        base = OLLAMA_MODEL.split(":")[0]
        have = OLLAMA_MODEL in models or any(m.split(":")[0] == base for m in models)
        model = OLLAMA_MODEL if OLLAMA_MODEL in models else next((m for m in models if m.split(":")[0] == base), None)
        return {"online": True, "model_ready": have, "model": model or OLLAMA_MODEL, "models": models,
                "url": OLLAMA_URL,
                "hint": None if have else f"Run: ollama pull {OLLAMA_MODEL}"}
    except Exception:
        return {"online": False, "model_ready": False, "model": OLLAMA_MODEL, "models": [], "url": OLLAMA_URL,
                "hint": "Start Ollama (ollama serve) to enable AI help. The detector works without it."}


def _chat(system: str, user: str, json_mode=False, timeout: float | None = None) -> str:
    st = status()
    if not st["model_ready"]:
        raise RuntimeError("ollama unavailable")
    payload = {"model": st["model"], "stream": False, "keep_alive": -1,
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
               "options": {"temperature": 0.1}}
    if json_mode:
        payload["format"] = "json"
    out = _request("/api/chat", payload, timeout=timeout or TIMEOUT)
    return out.get("message", {}).get("content", "").strip()


def warm_up() -> None:
    """Load the model into memory in the background so the first AI click is fast."""
    import threading

    def _go():
        import time
        for _ in range(120):  # keep trying for ~20 minutes (Docker: Ollama and the model may still be starting)
            try:
                st = status()
                if st["model_ready"]:
                    _request("/api/generate", {"model": st["model"], "prompt": "", "keep_alive": -1}, timeout=TIMEOUT)
                    return
            except Exception:
                pass
            time.sleep(10)

    threading.Thread(target=_go, daemon=True).start()


# --------------------------------------------------------------------------- #
# 1. Draft a rule from plain English
# --------------------------------------------------------------------------- #
RULE_SYSTEM = """You convert a payroll manager's sentence into ONE PaySentry rule as JSON.
Columns you may use (name: label):
{columns}

Return only JSON with this shape:
{{"name": str, "severity": "critical"|"high"|"medium"|"advisory", "message": str,
  "condition": {{"type": "compare", "field": <column name>, "operator": "<"|"<="|">"|">="|"="|"!=",
                 "value": <number or formula using column names, e.g. "basic_pay * 0.12">, "tolerance": <number, optional>}}}}
Other condition types you may use instead:
  {{"type": "range", "field": col, "min": "number", "max": "number"}}  (flag outside min..max)
  {{"type": "duplicate", "field": col}}
  {{"type": "blank", "field": col}}
  {{"type": "formula", "expression": "python-like boolean using column names, e.g. overtime_hours > 60 and leave_balance < 0", "field": col}}
The condition says WHEN TO FLAG a row. "Overtime must not exceed 70" means flag when overtime_hours > 70.
"PF must equal 12% of basic" means operator "!=" value "basic_pay * 0.12" tolerance 1.
The message tells the reviewer what to check, in one short sentence.
If the user does not give a severity, use "medium" ("advisory" for words like advisory, warning, review, check).
Always use the exact column name (e.g. "overtime_hours"), never the label.

Example. User: Flag overtime above 70 hours as advisory, message "Check overtime approval."
JSON: {{"name": "Overtime approval", "severity": "advisory", "message": "Check overtime approval.",
       "condition": {{"type": "compare", "field": "overtime_hours", "operator": ">", "value": "70"}}}}
Example. User: allowances should never be more than half of basic pay
JSON: {{"name": "Allowances above 50% of basic", "severity": "medium", "message": "Allowances exceed half of basic pay. Check the allowance entries.",
       "condition": {{"type": "compare", "field": "allowances", "operator": ">", "value": "basic_pay * 0.5"}}}}"""


def _columns_text(schema):
    return "\n".join(f"- {f['name']}: {f['label']} ({f['type']})" for f in schema["fields"])


def draft_rule(text: str, schema: dict) -> dict:
    field_names = {f["name"] for f in schema["fields"]}
    warnings = []
    try:
        raw = _chat(RULE_SYSTEM.format(columns=_columns_text(schema)), text, json_mode=True)
        rule = json.loads(raw)
        if "rule" in rule and isinstance(rule["rule"], dict):
            rule = rule["rule"]
        rule.setdefault("active", True)
        rule["origin"] = "Custom"
        # Small models sometimes answer with a label ("Overtime hours") instead of the column name.
        names = {}
        for f in schema["fields"]:
            for k in [f["name"], f["label"], *f.get("aliases", [])]:
                names[k.strip().lower().replace("_", " ")] = f["name"]
        cond = rule.get("condition") or {}
        if isinstance(cond.get("field"), str):
            cond["field"] = names.get(cond["field"].strip().lower().replace("_", " "), cond["field"])
        rule = engine.normalize_rule(rule, field_names)
        return {"rule": rule, "source": f"Ollama · {status()['model']}", "warnings": warnings}
    except engine.RuleError as e:
        warnings.append(f"The AI draft needed fixing ({e}); the offline parser was used instead.")
    except Exception:
        pass
    rule = offline_parse(text, schema)
    return {"rule": rule, "source": "Offline parser (no AI model running)", "warnings": warnings}


_OPS = [
    (r"must be at least|cannot be less than|can ?not be below|cannot be below|must not be below|should be at least|minimum of", "<"),
    (r"must be at most|cannot exceed|can ?not exceed|must not exceed|should not exceed|cannot be more than|maximum of|not more than|no more than", ">"),
    (r"at least|greater than or equal|>=", ">="),
    (r"at most|less than or equal|<=", "<="),
    (r"more than|greater than|exceeds?|above|over|higher than|>", ">"),
    (r"less than|below|under|lower than|<", "<"),
    (r"does not match|doesn't match|not equal|differs? from|must equal|should equal|must match|!=", "!="),
    (r"equals?|is exactly|==|=", "="),
]


def offline_parse(text: str, schema: dict) -> dict:
    """Deterministic fallback: understands sentences like
    'flag overtime above 70 hours as advisory, message "Check overtime approval"'."""
    t = text.strip()
    low = t.lower()
    field_names = {f["name"] for f in schema["fields"]}

    # message in quotes
    msg = None
    m = re.search(r"[\"“']([^\"”']{4,})[\"”']", t)
    if m:
        msg = m.group(1).strip()
        low = low.replace(m.group(0).lower(), " ")

    # severity
    sev = "medium"
    for word, s in [("critical", "critical"), ("high", "high"), ("medium", "medium"), ("advisory", "advisory"),
                    ("warning", "advisory"), ("low", "advisory")]:
        if re.search(rf"\b{word}\b", low):
            sev = s
            break

    # field: longest matching label / alias / name
    spans = []  # (start, end, field)
    for f in schema["fields"]:
        for key in [f["name"].replace("_", " "), f["label"].lower(), *f.get("aliases", [])]:
            key = key.lower()
            if len(key) < 2:
                continue
            for mm in re.finditer(rf"\b{re.escape(key)}\b", low):
                spans.append((mm.start(), mm.end(), f["name"]))
    # drop matches that sit inside a longer match ("hours" inside "overtime hours")
    spans = [s for s in spans if not any(o[0] <= s[0] and s[1] <= o[1] and (o[1] - o[0]) > (s[1] - s[0]) for o in spans)]
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    ordered = []
    for s in spans:
        if s[2] not in [o[2] for o in ordered]:
            ordered.append(s)
    field = ordered[0][2] if ordered else "net_pay"
    other_fields = [s[2] for s in ordered if s[2] != field]

    cond = None
    if re.search(r"duplicate|repeated|twice|more than once|unique", low):
        cond = {"type": "duplicate", "field": field}
    elif re.search(r"\bblank\b|\bmissing\b|\bempty\b", low):
        cond = {"type": "blank", "field": field}
    elif re.search(r"\bnegative\b", low):
        cond = {"type": "compare", "field": field, "operator": "<", "value": "0"}
    else:
        op = None
        for pat, o in _OPS:
            if re.search(pat, low):
                op = o
                break
        pct = re.search(r"(-?\d+(?:\.\d+)?)\s*%\s*of\s+([a-z ]+)", low)
        if pct and other_fields:
            frac = float(pct.group(1)) / 100
            value = f"{other_fields[0]} * {frac:g}"
            cond = {"type": "compare", "field": field, "operator": op if op in ("<", ">", "<=", ">=") else "!=",
                    "value": value, "tolerance": 1}
        else:
            num = re.search(r"-?\d+(?:\.\d+)?", low.replace(",", ""))
            value = num.group(0) if num else (other_fields[0] if other_fields else "0")
            cond = {"type": "compare", "field": field, "operator": op or ">", "value": value}
    if cond["type"] == "compare" and cond["operator"] in ("=", "!=") and "tolerance" not in cond:
        cond["tolerance"] = 0

    lbl = next(f["label"] for f in schema["fields"] if f["name"] == field)
    if cond["type"] == "compare":
        words = {"<": "below", "<=": "at most", ">": "above", ">=": "at least", "=": "equal to", "!=": "not matching"}
        name = f"{lbl} {words[cond['operator']]} {cond['value'].replace('_', ' ')}"
    elif cond["type"] == "duplicate":
        name = f"Duplicate {lbl}"
    else:
        name = f"{lbl} is blank"
    rule = {"name": name[:80], "severity": sev, "message": msg or f"Check {lbl.lower()}: {name.lower()}.",
            "condition": cond, "active": True, "origin": "Custom"}
    return engine.normalize_rule(rule, field_names)


# --------------------------------------------------------------------------- #
# Grounding: AI only rewrites facts the engine computed. Any answer that brings
# in a number that is not in those facts is rejected and the offline text is used.
# --------------------------------------------------------------------------- #
def _numbers(text: str) -> set[str]:
    out = set()
    # A minus sign counts (a sign error is the point of some flags), but not the hyphen in "PS-177".
    for m in re.findall(r"(?<![\w.])[-−]?\d[\d,]*(?:\.\d+)?|(?<=[\w])\d[\d,]*(?:\.\d+)?", text):
        v = m.replace(",", "").replace("−", "-")
        try:
            f = float(v)
        except ValueError:
            continue
        out.add(f"{f:g}")
    return out


def _grounded(ai_text: str, facts: str) -> bool:
    allowed = _numbers(facts) | {"0", "1", "2", "3", "4", "5"}
    extra = _numbers(ai_text) - allowed
    return bool(ai_text.strip()) and not extra


REWRITE_RULES = ("Rewrite the facts below as plain, friendly text for a payroll colleague. "
                 "Keep every number exactly as written. Do not add any number, formula, rate or fact that is not "
                 "in the facts. Keep minus signs. Refer to people by name, never he/she. Do not repeat yourself. "
                 "Plain text, no markdown, no headings.")


# --------------------------------------------------------------------------- #
# 2. Explain one employee's flags
# --------------------------------------------------------------------------- #
def explain_employee(row: dict, flags: list[dict], schema: dict) -> dict:
    labels = {f["name"]: f["label"] for f in schema["fields"]}
    if not flags:
        return {"text": "No rule flagged this row. It can be paid as it is.", "source": "Offline summary"}
    parts = []
    for f in sorted(flags, key=lambda x: -engine.SEVERITY_RANK.get(x["severity"], 0)):
        parts.append(f"{f['rule_name']} ({f['severity']}): {labels.get(f['field'], f['field'])} is {f['actual']}, "
                     f"expected {f['expected']}. {f['message']}")
    name = row.get("employee_name") or "This employee"
    head = f"{name} has {len(flags)} issue{'s' if len(flags) != 1 else ''} to clear before payment."
    offline = head + "\n• " + "\n• ".join(parts)
    facts = f"Employee {row.get('employee_id') or ''}, {name}. " + offline
    try:
        text = _chat(REWRITE_RULES + " Write 2-4 sentences: what is wrong with this employee's row, most serious "
                     "first, and what the reviewer should check before payment.", facts)
        if _grounded(text, facts):
            return {"text": text, "source": f"Ollama · {status()['model']} (checked against the rule results)"}
    except Exception:
        pass
    return {"text": offline, "source": "Offline summary"}


# --------------------------------------------------------------------------- #
# 3. Run summary
# --------------------------------------------------------------------------- #
def summarize_run(summary: dict, file_name: str) -> dict:
    sev = summary["by_severity"]
    if summary["flag_count"] == 0:
        return {"text": f"All {summary['total']} rows passed every active rule. The file is ready for payment.",
                "source": "Offline summary"}
    first = next((r for r in summary["by_rule"] if r["severity"] == "critical"), summary["by_rule"][0])
    offline = (f"{summary['flagged']} of {summary['total']} rows need review ({summary['flag_count']} flags); "
               f"{summary['clean']} rows are clean. "
               f"{sev.get('critical', 0)} critical and {sev.get('high', 0)} high-severity flags should be cleared before payment. "
               f"Start with \"{first['rule_name']}\" ({first['flags']} flag{'s' if first['flags'] != 1 else ''}). "
               f"The most common problem is \"{summary['most_common']['rule_name']}\".")
    top = "; ".join(f"{r['rule_name']} ({r['severity']}, {r['flags']} flags)" for r in summary["by_rule"][:5])
    facts = offline + f" Rules with the most flags: {top}."
    try:
        text = _chat(REWRITE_RULES + " Write a 3-4 sentence briefing for a two-person payroll team before payday: "
                     "how many rows need review, which problems matter most (critical first) and where to start.", facts)
        if _grounded(text, facts) and str(summary["flagged"]) in text:
            return {"text": text, "source": f"Ollama · {status()['model']} (checked against the rule results)"}
    except Exception:
        pass
    return {"text": offline, "source": "Offline summary"}

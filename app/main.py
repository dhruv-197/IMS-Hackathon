"""PaySentry web server: simple HTML pages + a small JSON API (Flask)."""
from __future__ import annotations

import hashlib
import json
import os
import re

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

from . import ai, db, engine, exporter, validator

BASE_DIR = db.BASE_DIR
WEB_DIR = os.path.join(BASE_DIR, "web")
SAMPLE_DIR = os.path.join(BASE_DIR, "sample_data")
CONFIG_DIR = os.path.join(BASE_DIR, "config")

with open(os.path.join(CONFIG_DIR, "schema.json"), encoding="utf-8") as fh:
    SCHEMA = json.load(fh)
with open(os.path.join(CONFIG_DIR, "starter_rules.json"), encoding="utf-8") as fh:
    STARTER_RULES = json.load(fh)["rules"]

FIELD_NAMES = {f["name"] for f in SCHEMA["fields"]}
LABELS = {f["name"]: f["label"] for f in SCHEMA["fields"]}
LABELS["DQ"] = "Data check"
STATUSES = ["open", "investigating", "fixed", "accepted"]

app = Flask(__name__, static_folder=os.path.join(WEB_DIR, "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024
db.init(STARTER_RULES)

_parsed_cache: dict[str, dict] = {}


def err(msg, code=400, **extra):
    return jsonify({"ok": False, "error": msg, **extra}), code


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
PAGES = {"": "upload.html", "dashboard": "dashboard.html", "upload": "upload.html", "report": "report.html", "rules": "rules.html",
         "export": "export.html", "history": "history.html"}


@app.route("/")
@app.route("/<page>")
def page(page=""):
    name = PAGES.get(page)
    if not name:
        abort(404)
    return send_from_directory(WEB_DIR, name)


@app.route("/samples/<path:name>")
def sample_file(name):
    return send_from_directory(SAMPLE_DIR, name, as_attachment=True)


# --------------------------------------------------------------------------- #
# Core: run the rules on a stored file
# --------------------------------------------------------------------------- #
def load_parsed(file_id: str) -> dict:
    if file_id in _parsed_cache:
        return _parsed_cache[file_id]
    f = db.get_file(file_id)
    if not f or not os.path.exists(f["path"]):
        raise FileNotFoundError("The uploaded file is no longer on the server. Upload it again.")
    with open(f["path"], "rb") as fh:
        data = fh.read()
    v = validator.validate(f["name"], data, SCHEMA, f.get("mapping") or None)
    _parsed_cache[file_id] = v
    return v


def missing_column_notes(v: dict, rules: list[dict]):
    """Rules that cannot run because the file lacks a column they read, and a message per column."""
    available = {c["field"] for c in v.get("columns", [])}
    skipped, notes = [], []
    for r in rules:
        if not r.get("active", True):
            continue
        need = set(r.get("fields") or []) | {r.get("condition", {}).get("field")} - {None, ""}
        lacking = sorted(need - available)
        if lacking:
            skipped.append({"rule_id": r["id"], "rule_name": r["name"], "missing": lacking})
    for fname in v.get("missing_fields", []):
        hit = [s for s in skipped if fname in s["missing"]]
        lbl = LABELS.get(fname, fname)
        if hit:
            names = "; ".join(f"{s['rule_id']} {s['rule_name']}" for s in hit)
            notes.append(f"Missing column: {lbl}. {len(hit)} rule{'s' if len(hit) > 1 else ''} that need it "
                         f"{'were' if len(hit) > 1 else 'was'} skipped ({names}). Add the column and upload again to run "
                         f"{'them' if len(hit) > 1 else 'it'}.")
        else:
            notes.append(f"Missing column: {lbl}. No active rule needs it, so nothing was skipped.")
    return skipped, notes


def enrich(flags, rows):
    for fl in flags:
        r = rows[fl["row_index"]]
        fl["employee_id"] = r.get("employee_id")
        fl["employee_name"] = r.get("employee_name")
        fl["department"] = r.get("department")
    return flags


def rule_fields(rules) -> set[str]:
    """Columns the given rules read (listed fields, the condition column, and names used in a formula)."""
    used = set()
    for r in rules:
        used |= set(r.get("fields") or [])
        cond = r.get("condition") or {}
        used.add(cond.get("field"))
        used |= set(re.findall(r"[a-z_]+", json.dumps(cond))) & FIELD_NAMES
    return used & FIELD_NAMES


def execute_run(file_id: str, file_name: str, trigger="upload", prev_run=None) -> dict:
    v = load_parsed(file_id)
    if not v["ok"]:
        return {"ok": False, "validation": strip_rows(v)}
    rows = v["rows"]
    rules = db.list_rules()
    skipped, notes = missing_column_notes(v, rules)
    skip_ids = {s["rule_id"] for s in skipped}
    runnable = [r for r in rules if r["id"] not in skip_ids]
    flags, rule_errors = engine.run_rules(rows, runnable, FIELD_NAMES)
    # a cell that cannot be read is flagged only when an active rule needs that column
    used = rule_fields(r for r in runnable if r.get("active", True))
    flags += [f for f in validator.data_issue_flags(v, SCHEMA) if f["field"] in used]
    enrich(flags, rows)
    summary = engine.summarize(len(rows), flags, rules)
    summary["active_rules"] = sum(1 for r in runnable if r.get("active", True))
    summary["skipped_rules"] = skipped
    summary["rule_errors"] = rule_errors
    summary["departments"] = sorted({r.get("department") for r in rows if r.get("department")})
    val = strip_rows(v)
    val["warnings"] = notes + list(val["warnings"])
    run_id = db.save_run(file_id, file_name, db.current_version(), rules, summary, val, flags, trigger, prev_run)
    return {"ok": True, "run_id": run_id, "file_id": file_id, "summary": summary, "validation": val}


def strip_rows(v: dict) -> dict:
    return {k: val for k, val in v.items() if k not in ("rows",)}


def ingest(name: str, data: bytes, trigger="upload", prev_run=None, mapping=None):
    if not data:
        return err("The file is empty.")
    file_id = hashlib.sha256(data).hexdigest()[:16]
    db.save_file(file_id, name, data)          # kept even if it fails, so columns can be matched without re-uploading
    if mapping and not (db.get_file(file_id) or {}).get("mapping"):
        db.set_file_mapping(file_id, mapping)  # a corrected file keeps the column matches of the original
    _parsed_cache.pop(file_id, None)
    v = load_parsed(file_id)
    if not v["ok"]:
        return jsonify({"ok": False, "file_id": file_id, "validation": strip_rows(v), "fields": SCHEMA["fields"]}), 422
    return jsonify(execute_run(file_id, name, trigger, prev_run))


@app.post("/api/files/<file_id>/mapping")
def file_mapping(file_id):
    """Save which of the user's columns is which field, then check the file again."""
    f = db.get_file(file_id)
    if not f:
        return err("Upload the file again.", 404)
    mapping = {k: v for k, v in ((request.get_json(silent=True) or {}).get("mapping") or {}).items()
               if k in FIELD_NAMES and v}
    db.set_file_mapping(file_id, mapping)
    _parsed_cache.pop(file_id, None)
    v = load_parsed(file_id)
    if not v["ok"]:
        return jsonify({"ok": False, "file_id": file_id, "validation": strip_rows(v), "fields": SCHEMA["fields"]}), 422
    return jsonify(execute_run(file_id, f["name"], "upload"))


# --------------------------------------------------------------------------- #
# API: upload and runs
# --------------------------------------------------------------------------- #
@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return err("Choose a CSV or Excel file to upload.")
    return ingest(os.path.basename(f.filename), f.read())


@app.get("/api/samples")
def samples():
    out = []
    for name, desc in [
        ("payroll_sample_300.csv", "300 fictional employees with planted problems (CSV)"),
        ("payroll_sample_300.xlsx", "Same file as Excel"),
        ("payroll_three_rows.csv", "The 3-row example from our proposal (PS-014, PS-027, PS-031)"),
        ("payroll_missing_column.csv", "11 columns: no overtime column (rules that need it are skipped)"),
        ("payroll_other_format.csv", "Different headers and only 10 columns (shows column matching)"),
        ("payroll_template.csv", "Empty template with the expected headers"),
    ]:
        if os.path.exists(os.path.join(SAMPLE_DIR, name)):
            out.append({"name": name, "description": desc})
    return jsonify(out)


@app.post("/api/sample")
def run_sample():
    name = (request.get_json(silent=True) or {}).get("name", "payroll_sample_300.csv")
    path = os.path.join(SAMPLE_DIR, os.path.basename(name))
    if not os.path.exists(path):
        return err("Sample not found.", 404)
    with open(path, "rb") as fh:
        return ingest(os.path.basename(path), fh.read(), "sample")


@app.get("/api/runs")
def runs():
    return jsonify(db.list_runs())


@app.get("/api/runs/latest")
def run_latest():
    r = db.latest_run()
    check = request.args.get("check", type=int)
    out = {"run_id": r["id"] if r else None}
    if check:
        out["check_exists"] = db.get_run(check) is not None
    return jsonify(out)


@app.delete("/api/runs")
def runs_clear():
    db.clear_history()
    return jsonify({"ok": True})


def _run_or_404(run_id):
    r = db.get_run(run_id)
    if not r:
        abort(404)
    return r


@app.get("/api/runs/<int:run_id>")
def run_detail(run_id):
    r = _run_or_404(run_id)
    flags = db.get_flags(run_id)
    prev = db.previous_run_same_file(r)
    out = {
        "id": r["id"], "file_id": r["file_id"], "file_name": r["file_name"], "created_at": r["created_at"],
        "rule_version": r["rule_version"], "current_rule_version": db.current_version(), "trigger": r["trigger"],
        "summary": r["summary"], "validation": r["validation"], "flags": flags,
        "rules": [{"id": x["id"], "name": x["name"], "severity": x["severity"], "active": x.get("active", True)}
                  for x in r["rules_snapshot"]],
        "previous_run": prev["id"] if prev else None,
        "from_sample": _from_sample(r),
        "accuracy": answer_key_check(r, flags),
        "labels": LABELS,
    }
    if prev:
        out["diff_previous"] = diff_runs(r, prev, brief=True)
    if r["trigger"] == "recheck":
        # "Check again" pressed several times: show progress since the first check, not just since the last click
        first, seen = r, set()
        while first.get("prev_run") and first["id"] not in seen:
            seen.add(first["id"])
            nxt = db.get_run(first["prev_run"])
            if not nxt:
                break
            first = nxt
        if first["id"] != r["id"]:
            out["diff_first"] = diff_runs(r, first, brief=True)
    return jsonify(out)


@app.get("/api/runs/<int:run_id>/row/<int:row_index>")
def run_row(run_id, row_index):
    r = _run_or_404(run_id)
    try:
        v = load_parsed(r["file_id"])
    except FileNotFoundError as e:
        return err(str(e), 404)
    if row_index >= len(v["rows"]):
        abort(404)
    row = v["rows"][row_index]
    flags = [f for f in db.get_flags(run_id) if f["row_index"] == row_index]
    record = [{"field": f["name"], "label": f["label"], "value": engine.fmt(row.get(f["name"])) if row.get(f["name"]) is not None else (row["_raw"].get(f["name"]) or "(blank)"),
               "flagged": any(fl["field"] == f["name"] for fl in flags)} for f in SCHEMA["fields"]]
    return jsonify({"row_number": row["_row"], "row_index": row_index, "record": record, "flags": flags})


@app.post("/api/runs/<int:run_id>/rerun")
def rerun(run_id):
    r = _run_or_404(run_id)
    try:
        out = execute_run(r["file_id"], r["file_name"], "rerun")
    except FileNotFoundError as e:
        return err(str(e), 404)
    return jsonify(out)


def _from_sample(run: dict) -> bool:
    """True when this run (or the run it re-checked) started from a file in sample_data/."""
    for _ in range(100):
        if run["trigger"] == "sample" or db.file_was_sample(run["file_id"]):
            return True
        if run["trigger"] == "recheck" and run.get("prev_run"):
            run = db.get_run(run["prev_run"])
            if run:
                continue
        return False
    return False


@app.post("/api/runs/<int:run_id>/recheck")
def recheck(run_id):
    """Check again: read the corrected file and compare it with this run.

    The browser sends the latest version of the file from where it was opened (it remembers the file),
    so nobody has to upload it again. For a sample file the server reads it again from sample_data/."""
    r = _run_or_404(run_id)
    old = db.get_file(r["file_id"]) or {}
    f = request.files.get("file")
    if f and f.filename:
        data, name = f.read(), r["file_name"]
    elif _from_sample(r) and os.path.exists(os.path.join(SAMPLE_DIR, os.path.basename(r["file_name"]))):
        path = os.path.join(SAMPLE_DIR, os.path.basename(r["file_name"]))
        with open(path, "rb") as fh:
            data, name = fh.read(), r["file_name"]
    else:
        return jsonify({"ok": False, "need_file": True,
                        "error": f"Choose the corrected {r['file_name']} so PaySentry can check it again."}), 400
    return ingest(name, data, "recheck", prev_run=r["id"], mapping=old.get("mapping") or None)


@app.patch("/api/flags/<int:flag_id>")
def flag_update(flag_id):
    body = request.get_json(silent=True) or {}
    status = body.get("status")
    if status is not None and status not in STATUSES:
        return err(f"Status must be one of {', '.join(STATUSES)}.")
    f = db.update_flag(flag_id, status, body.get("note"))
    if not f:
        abort(404)
    return jsonify(f)


@app.get("/api/runs/<int:run_id>/export.xlsx")
def export_xlsx(run_id):
    r = _run_or_404(run_id)
    flags = db.get_flags(run_id)
    sev = [s for s in request.args.get("severity", "").split(",") if s]
    rules = [s for s in request.args.get("rules", "").split(",") if s]
    statuses = [s for s in request.args.get("status", "").split(",") if s]
    sheets = {s for s in request.args.get("sheets", "").split(",") if s} or None
    if sev:
        flags = [f for f in flags if f["severity"] in sev]
    if rules:
        flags = [f for f in flags if f["rule_id"] in rules]
    if statuses:
        flags = [f for f in flags if f["status"] in statuses]
    data = exporter.build(r, flags, LABELS, sheets)
    base = re.sub(r"[^A-Za-z0-9_-]+", "_", os.path.splitext(r["file_name"])[0])
    import io
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=f"PaySentry_{base}_run{run_id}_exceptions.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# --------------------------------------------------------------------------- #
# Run comparison and answer key
# --------------------------------------------------------------------------- #
def _key(f):
    return (f["row_index"], f["rule_id"], f.get("field"))


def diff_runs(a: dict, b: dict, brief=False) -> dict:
    """What changed from run b (older) to run a (newer)."""
    fa = {_key(f): f for f in db.get_flags(a["id"])}
    fb = {_key(f): f for f in db.get_flags(b["id"])}
    added = [fa[k] for k in fa if k not in fb]
    cleared = [fb[k] for k in fb if k not in fa]
    rows_a = {k[0] for k in fa}
    rows_b = {k[0] for k in fb}
    ra = {r["id"]: r for r in a["rules_snapshot"]}
    rb = {r["id"]: r for r in b["rules_snapshot"]}
    rule_changes = []
    for rid in sorted(set(ra) | set(rb)):
        x, y = ra.get(rid), rb.get(rid)
        if x and not y:
            rule_changes.append({"rule_id": rid, "change": f"Added \"{x['name']}\""})
        elif y and not x:
            rule_changes.append({"rule_id": rid, "change": f"Deleted \"{y['name']}\""})
        else:
            notes = change_notes(y, x)
            if notes:
                rule_changes.append({"rule_id": rid, "change": f"\"{x['name']}\": " + "; ".join(notes)})
    out = {"from_run": b["id"], "to_run": a["id"], "added": len(added), "cleared": len(cleared),
           "rows_joined": len(rows_a - rows_b), "rows_left": len(rows_b - rows_a), "rule_changes": rule_changes,
           "from_summary": {k: b["summary"][k] for k in ("total", "flagged", "clean", "flag_count")},
           "to_summary": {k: a["summary"][k] for k in ("total", "flagged", "clean", "flag_count")},
           "same_file": a["file_id"] == b["file_id"],
           "same_name": a["file_name"] == b["file_name"]}
    if not brief:
        out["added_flags"] = added
        out["cleared_flags"] = cleared
    else:
        out["added_keys"] = [[f["row_index"], f["rule_id"]] for f in added]
        pick = lambda fl: [{k: f.get(k) for k in ("employee_id", "employee_name", "rule_name", "severity", "actual", "expected")}
                           for f in sorted(fl, key=lambda f: -engine.SEVERITY_RANK.get(f["severity"], 0))[:8]]
        out["added_list"], out["cleared_list"] = pick(added), pick(cleared)
    return out


@app.get("/api/runs/<int:run_id>/compare/<int:other_id>")
def compare(run_id, other_id):
    a, b = _run_or_404(run_id), _run_or_404(other_id)
    if a["id"] < b["id"]:
        a, b = b, a
    return jsonify(diff_runs(a, b))


def answer_key_check(run: dict, flags: list[dict]):
    path = os.path.join(SAMPLE_DIR, "answer_key.json")
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as fh:
        key = json.load(fh)
    entry = key.get("files", {}).get(run["file_id"])
    if not entry:
        return None
    expected = {(e["row_number"], e["rule_id"]) for e in entry["expected_flags"]}
    checked_rules = set(entry["rules_checked"])
    found = {(f["row_number"], f["rule_id"]) for f in flags if f["rule_id"] in checked_rules}
    caught = expected & found
    missed = sorted(expected - found)
    extra = sorted(found - expected)
    clean_rows = set(entry["clean_rows"])
    flagged_rows_all = {f["row_number"] for f in flags}
    return {
        "planted": len(expected), "caught": len(caught), "missed": [list(m) for m in missed],
        "unexpected": [list(x) for x in extra],
        "clean_rows": len(clean_rows), "clean_rows_flagged": len(clean_rows & {f["row_number"] for f in flags if f["rule_id"] in checked_rules}),
        "clean_rows_flagged_any_rule": len(clean_rows & flagged_rows_all),
        "rules_checked": sorted(checked_rules),
    }


# --------------------------------------------------------------------------- #
# API: schema and rules
# --------------------------------------------------------------------------- #
@app.get("/api/schema")
def schema():
    return jsonify({"fields": SCHEMA["fields"], "operators": engine.OPERATORS, "severities": engine.SEVERITIES,
                    "condition_types": engine.CONDITION_TYPES, "statuses": STATUSES})


def rule_view(r):
    return {**r, "description": engine.describe(r, LABELS)}


@app.get("/api/rules")
def rules_list():
    return jsonify({"rules": [rule_view(r) for r in db.list_rules()], "version": db.current_version()})


def change_notes(old: dict, new: dict) -> list[str]:
    notes = []
    if old.get("name") != new.get("name"):
        notes.append(f"renamed to \"{new.get('name')}\"")
    if old.get("active", True) != new.get("active", True):
        notes.append("switched on" if new.get("active", True) else "switched off")
    if old.get("severity") != new.get("severity"):
        notes.append(f"severity {old.get('severity')} → {new.get('severity')}")
    oc, nc = old.get("condition", {}), new.get("condition", {})
    for k in sorted(set(oc) | set(nc)):
        if str(oc.get(k, "")) != str(nc.get(k, "")):
            notes.append(f"{k} {oc.get(k, '—')} → {nc.get(k, '—')}")
    if old.get("message") != new.get("message"):
        notes.append("message changed")
    return notes


def _clean_rule(body: dict, rule_id: str):
    r = engine.normalize_rule(body, FIELD_NAMES)
    r["id"] = rule_id
    keep = ["id", "name", "fields", "condition", "severity", "message", "active", "origin"]
    return {k: r[k] for k in keep}


@app.post("/api/rules")
def rules_create():
    body = request.get_json(silent=True) or {}
    try:
        rule = _clean_rule({**body, "origin": body.get("origin") or "Custom"}, db.next_rule_id("U"))
    except engine.RuleError as e:
        return err(str(e))
    v = db.save_rule(rule, f"Added rule {rule['id']} \"{rule['name']}\" ({engine.describe(rule, LABELS)})")
    return jsonify({"ok": True, "rule": rule_view(rule), "version": v})


@app.put("/api/rules/<rule_id>")
def rules_update(rule_id):
    old = db.get_rule(rule_id)
    if not old:
        abort(404)
    body = request.get_json(silent=True) or {}
    try:
        rule = _clean_rule({**old, **body, "origin": old.get("origin")}, rule_id)
    except engine.RuleError as e:
        return err(str(e))
    notes = change_notes(old, rule)
    if not notes:
        return jsonify({"ok": True, "rule": rule_view(rule), "version": db.current_version(), "unchanged": True})
    v = db.save_rule(rule, f"Edited {rule_id} \"{rule['name']}\": " + "; ".join(notes))
    return jsonify({"ok": True, "rule": rule_view(rule), "version": v})


@app.post("/api/rules/<rule_id>/toggle")
def rules_toggle(rule_id):
    r = db.get_rule(rule_id)
    if not r:
        abort(404)
    body = request.get_json(silent=True) or {}
    r["active"] = bool(body["active"]) if "active" in body else not r.get("active", True)
    v = db.save_rule(r, f"{'Switched on' if r['active'] else 'Switched off'} {rule_id} \"{r['name']}\"")
    return jsonify({"ok": True, "rule": rule_view(r), "version": v})


@app.delete("/api/rules/<rule_id>")
def rules_delete(rule_id):
    r = db.get_rule(rule_id)
    if not r:
        abort(404)
    v = db.delete_rule(rule_id, f"Deleted {rule_id} \"{r['name']}\"")
    return jsonify({"ok": True, "version": v})


@app.post("/api/rules/reset")
def rules_reset():
    v = db.replace_rules(STARTER_RULES, "Reset to the 10 starter rules")
    return jsonify({"ok": True, "version": v})


@app.get("/api/rules/export.json")
def rules_export():
    data = json.dumps({"description": "PaySentry rules export", "version": db.current_version(),
                       "rules": db.list_rules()}, indent=2)
    import io
    return send_file(io.BytesIO(data.encode()), as_attachment=True, download_name="paysentry_rules.json",
                     mimetype="application/json")


@app.post("/api/rules/import")
def rules_import():
    f = request.files.get("file")
    try:
        payload = json.loads(f.read().decode("utf-8-sig")) if f else (request.get_json(silent=True) or {})
    except Exception:
        return err("That file is not valid JSON.")
    items = payload.get("rules", payload) if isinstance(payload, dict) else payload
    if not isinstance(items, list) or not items:
        return err("The JSON must contain a list of rules.")
    clean, errors, seen = [], [], set()
    for i, r in enumerate(items, start=1):
        rid = str(r.get("id") or f"I{i:02d}")
        if rid in seen:
            rid = f"{rid}_{i}"
        seen.add(rid)
        try:
            clean.append(_clean_rule(r, rid))
        except engine.RuleError as e:
            errors.append(f"Rule {i} ({r.get('name', 'no name')}): {e}")
    if errors:
        return err("Some rules could not be read. Nothing was imported.", details=errors)
    v = db.replace_rules(clean, f"Imported {len(clean)} rules from JSON")
    return jsonify({"ok": True, "version": v, "count": len(clean)})


@app.get("/api/rules/versions")
def rules_versions():
    return jsonify(db.rule_versions())


@app.post("/api/rules/test")
def rules_test():
    """Rule test mode: show which rows a draft rule would flag on a run's file, before saving it."""
    body = request.get_json(silent=True) or {}
    run_id = body.get("run_id")
    run = db.get_run(int(run_id)) if run_id else db.latest_run()
    if not run:
        return err("Upload a payroll file first, then test the rule on it.")
    try:
        rule = _clean_rule(body.get("rule") or {}, (body.get("rule") or {}).get("id") or "TEST")
    except engine.RuleError as e:
        return err(str(e))
    try:
        v = load_parsed(run["file_id"])
    except FileNotFoundError as e:
        return err(str(e), 404)
    rows = v["rows"]
    try:
        flags = engine.evaluate_rule(rule, rows, FIELD_NAMES)
    except engine.RuleError as e:
        return err(str(e))
    enrich(flags, rows)
    run_flags = db.get_flags(run["id"])
    queued_rows = {f["row_index"] for f in run_flags if f["rule_id"] != rule["id"]}
    old_rule_rows = {f["row_index"] for f in run_flags if f["rule_id"] == rule["id"]}
    new_rows = {f["row_index"] for f in flags}
    sample = sorted(flags, key=lambda f: f["row_number"])[:100]
    for f in sample:
        f["new_to_queue"] = f["row_index"] not in queued_rows and f["row_index"] not in old_rule_rows
    return jsonify({
        "ok": True, "rule": rule_view(rule), "run_id": run["id"], "file_name": run["file_name"],
        "total_rows": len(rows), "flag_count": len(flags), "rows_flagged": len(new_rows),
        "new_to_queue": len(new_rows - queued_rows - old_rule_rows),
        "already_in_queue": len(new_rows & queued_rows),
        "previously_flagged_by_this_rule": len(old_rule_rows) if rule["id"] != "TEST" else None,
        "would_add": len(new_rows - old_rule_rows) if rule["id"] != "TEST" else None,
        "would_clear": len(old_rule_rows - new_rows) if rule["id"] != "TEST" else None,
        "flags": sample,
    })


# --------------------------------------------------------------------------- #
# API: AI (local Ollama, optional)
# --------------------------------------------------------------------------- #
@app.get("/api/ai/status")
def ai_status():
    return jsonify(ai.status())


@app.post("/api/ai/draft-rule")
def ai_draft():
    text = ((request.get_json(silent=True) or {}).get("text") or "").strip()
    if len(text) < 4:
        return err("Describe the rule in a sentence, e.g. \"Flag overtime above 70 hours as advisory\".")
    try:
        out = ai.draft_rule(text, SCHEMA)
    except engine.RuleError as e:
        return err(f"Could not turn that into a rule: {e}")
    out["rule"] = rule_view(out["rule"])
    return jsonify({"ok": True, **out})


@app.post("/api/ai/explain")
def ai_explain():
    body = request.get_json(silent=True) or {}
    run = _run_or_404(int(body.get("run_id", 0)))
    idx = int(body.get("row_index", -1))
    v = load_parsed(run["file_id"])
    if idx < 0 or idx >= len(v["rows"]):
        abort(404)
    flags = [f for f in db.get_flags(run["id"]) if f["row_index"] == idx]
    return jsonify(ai.explain_employee(v["rows"][idx], flags, SCHEMA))


@app.post("/api/ai/summary")
def ai_summary():
    body = request.get_json(silent=True) or {}
    run = _run_or_404(int(body.get("run_id", 0)))
    return jsonify(ai.summarize_run(run["summary"], run["file_name"]))


@app.errorhandler(413)
def too_big(_):
    return err("The file is larger than 15 MB. Upload a smaller file.", 413)


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith("/api/"):
        return err("Not found.", 404)
    return "Not found", 404


def main():
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"\n  PaySentry is running at http://{'localhost' if host in ('0.0.0.0', '127.0.0.1') else host}:{port}")
    st = ai.status()
    print(f"  Local AI (Ollama): {'ready, model ' + st['model'] if st['model_ready'] else st['hint']}\n", flush=True)
    ai.warm_up()
    try:
        from waitress import serve  # production WSGI server (pure Python, open source)
        serve(app, host=host, port=port, threads=8)
    except ImportError:
        app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == "__main__":
    main()

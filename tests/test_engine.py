"""Acceptance tests from the proposal (slide 8). Run: python -m pytest -q"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tempfile  # noqa: E402
os.environ.setdefault("PAYSENTRY_DATA", tempfile.mkdtemp(prefix="paysentry_test_"))  # fresh database every run

from app import engine, validator  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = json.load(open(os.path.join(ROOT, "config", "schema.json"), encoding="utf-8"))
RULES = json.load(open(os.path.join(ROOT, "config", "starter_rules.json"), encoding="utf-8"))["rules"]
FIELDS = {f["name"] for f in SCHEMA["fields"]}
KEY = json.load(open(os.path.join(ROOT, "sample_data", "answer_key.json"), encoding="utf-8"))


def load(name):
    with open(os.path.join(ROOT, "sample_data", name), "rb") as fh:
        return validator.validate(name, fh.read(), SCHEMA)


def all_flags(v, rules=RULES):
    flags, errors = engine.run_rules(v["rows"], rules, FIELDS)
    assert not errors, errors
    return flags + validator.data_issue_flags(v, SCHEMA)


def key_for(name):
    return next(e for e in KEY["files"].values() if e["name"] == name)


def test_every_planted_issue_caught_and_no_false_positives():
    for name in ("payroll_sample_300.csv", "payroll_sample_300.xlsx"):
        v = load(name)
        assert v["ok"], v["errors"]
        assert len(v["rows"]) == 300
        found = {(f["row_number"], f["rule_id"]) for f in all_flags(v)}
        expected = {(e["row_number"], e["rule_id"]) for e in key_for(name)["expected_flags"]}
        assert expected - found == set(), f"missed: {expected - found}"
        assert found - expected == set(), f"false positives: {found - expected}"


def test_upload_messages():
    v = load("payroll_sample_300.csv")
    assert "Row 17 is blank and was skipped." in v["warnings"]
    assert any('Row 23, Overtime hours: replace "eighty-one" with a number.' == w for w in v["warnings"])
    m = load("payroll_missing_column.csv")
    assert m["ok"] and m["missing_fields"] == ["overtime_hours"]


def test_flexible_columns_end_to_end():
    """A file with 11 or 10 columns and different headers still gets checked; rules needing a missing column are skipped."""
    from app import main
    c = main.app.test_client()
    r = c.post("/api/sample", json={"name": "payroll_missing_column.csv"}).get_json()
    assert r["ok"]
    skipped = {s["rule_id"] for s in r["summary"]["skipped_rules"]}
    assert skipped == {"R02", "P04"}
    assert r["validation"]["warnings"][0].startswith("Missing column: Overtime hours. 2 rules that need it were skipped")
    # different headers, 10 columns, employee ID column under an unknown name
    resp = c.post("/api/sample", json={"name": "payroll_other_format.csv"})
    assert resp.status_code == 422
    d = resp.get_json()
    assert "Staff Code" in d["validation"]["unmatched_headers"]
    r = c.post(f"/api/files/{d['file_id']}/mapping", json={"mapping": {"employee_id": "Staff Code"}}).get_json()
    assert r["ok"] and r["summary"]["total"] == 60
    assert {s["rule_id"] for s in r["summary"]["skipped_rules"]} == {"R05", "P03", "P04"}


def test_check_again_reads_corrected_file_and_compares():
    """Check again: the corrected file is checked and compared with the run it replaces (no new upload step)."""
    import io
    from app import main
    c = main.app.test_client()
    with open(os.path.join(ROOT, "sample_data", "payroll_three_rows.csv"), encoding="utf-8") as fh:
        text = fh.read()
    up = c.post("/api/upload", data={"file": (io.BytesIO(text.encode()), "june.csv")}, content_type="multipart/form-data").get_json()
    assert up["ok"] and up["summary"]["flag_count"] == 1                     # PS-027 overtime 81 h
    # without the file the server asks for it (the browser normally sends it from where it was opened)
    assert c.post(f"/api/runs/{up['run_id']}/recheck").status_code == 400
    fixed = "\n".join(l.replace(",81,", ",80,") if l.startswith("PS-027") else l for l in text.splitlines())
    rc = c.post(f"/api/runs/{up['run_id']}/recheck", data={"file": (io.BytesIO(fixed.encode()), "june.csv")},
                content_type="multipart/form-data").get_json()
    assert rc["ok"] and rc["summary"]["flag_count"] == 0
    d = c.get(f"/api/runs/{rc['run_id']}").get_json()
    assert d["trigger"] == "recheck" and d["previous_run"] == up["run_id"]
    assert d["diff_previous"]["cleared"] == 1 and d["diff_previous"]["added"] == 0
    # a sample is read again from sample_data/ without sending anything
    s = c.post("/api/sample", json={"name": "payroll_three_rows.csv"}).get_json()
    assert c.post(f"/api/runs/{s['run_id']}/recheck").get_json()["ok"]


def test_all_rules_off_means_no_flags():
    """Data checks (e.g. "eighty-one" in Overtime) only flag a cell that an active rule needs."""
    from app import main
    c = main.app.test_client()
    ids = [r["id"] for r in c.get("/api/rules").get_json()["rules"]]
    try:
        for i in ids:
            c.post(f"/api/rules/{i}/toggle", json={"active": False})
        r = c.post("/api/sample", json={"name": "payroll_sample_300.csv"}).get_json()
        assert r["summary"]["flag_count"] == 0 and r["summary"]["flagged"] == 0
        c.post("/api/rules/R02/toggle", json={"active": True})          # overtime rule back on
        r = c.post("/api/sample", json={"name": "payroll_sample_300.csv"}).get_json()
        assert {f["rule_id"] for f in r["summary"]["by_rule"]} == {"R02", "DQ"}   # 3 over 80 h + "eighty-one"
    finally:
        for i in ids:
            c.post(f"/api/rules/{i}/toggle", json={"active": True})


def _ot_rule(threshold, op=">"):
    return {"id": "U01", "name": "Overtime approval", "severity": "advisory", "message": "Check overtime approval.",
            "condition": {"type": "compare", "field": "overtime_hours", "operator": op, "value": str(threshold)}}


def test_80_passes_81_flags():
    rows = [{"_row": 2, "_index": 0, "overtime_hours": 80.0}, {"_row": 3, "_index": 1, "overtime_hours": 81.0}]
    r02 = next(r for r in RULES if r["id"] == "R02")
    flags = engine.evaluate_rule(engine.normalize_rule(r02, FIELDS) | {"id": "R02"}, rows, FIELDS)
    assert [f["row_number"] for f in flags] == [3]


def test_rule_edit_rerun_three_row_file():
    v = load("payroll_three_rows.csv")
    base = all_flags(v)
    assert len({f["row_index"] for f in base}) == 1 and len(base) == 1  # version 1: 1 of 3, 1 flag
    with70 = all_flags(v, RULES + [_ot_rule(70)])
    assert len({f["row_index"] for f in with70}) == 2 and len(with70) == 3  # version 2: 2 of 3, 3 flags
    at75 = all_flags(v, RULES + [_ot_rule(75)])
    assert not any(f["employee_id"] == "PS-014" for f in [dict(f, employee_id=v["rows"][f["row_index"]]["employee_id"]) for f in at75])
    off = all_flags(v, RULES + [{**_ot_rule(70), "active": False}])
    assert len(off) == 1


def test_formula_is_sandboxed():
    import pytest
    for bad in ("__import__('os').system('dir')", "open('x')", "basic_pay.__class__", "unknown_col > 1"):
        with pytest.raises(engine.RuleError):
            engine.parse_formula(bad, FIELDS)


def test_offline_rule_parser():
    from app import ai
    r = ai.offline_parse('Flag overtime above 70 hours as advisory, message "Check overtime approval."', SCHEMA)
    c = r["condition"]
    assert (c["field"], c["operator"], c["value"], r["severity"]) == ("overtime_hours", ">", "70", "advisory")
    assert r["message"] == "Check overtime approval."
    r = ai.offline_parse("PF must equal 12% of basic pay", SCHEMA)
    assert r["condition"]["operator"] == "!=" and r["condition"]["value"] == "basic_pay * 0.12"
    r = ai.offline_parse("duplicate employee id", SCHEMA)
    assert r["condition"]["type"] == "duplicate"

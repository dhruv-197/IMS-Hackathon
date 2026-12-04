"""SQLite storage: rules, rule versions (audit trail), uploaded files, runs and flags."""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("PAYSENTRY_DATA", os.path.join(BASE_DIR, "data"))
DB_PATH = os.path.join(DATA_DIR, "paysentry.db")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")

_lock = threading.RLock()

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rules (
    id TEXT PRIMARY KEY,
    position INTEGER NOT NULL,
    data TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rule_versions (
    version INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    note TEXT NOT NULL,
    snapshot TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    path TEXT NOT NULL,
    uploaded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_id TEXT NOT NULL,
    file_name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    rule_version INTEGER NOT NULL,
    rules_snapshot TEXT NOT NULL,
    summary TEXT NOT NULL,
    validation TEXT NOT NULL,
    trigger TEXT NOT NULL DEFAULT 'upload'
);
CREATE TABLE IF NOT EXISTS flags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    row_index INTEGER NOT NULL,
    row_number INTEGER NOT NULL,
    employee_id TEXT,
    employee_name TEXT,
    department TEXT,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    severity TEXT NOT NULL,
    field TEXT,
    actual TEXT,
    actual_value REAL,
    expected TEXT,
    message TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_flags_run ON flags(run_id);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init(starter_rules: list[dict]) -> None:
    with _lock, connect() as con:
        con.executescript(SCHEMA_SQL)
        for ddl in ("ALTER TABLE files ADD COLUMN mapping TEXT",      # column matching
                    "ALTER TABLE runs ADD COLUMN prev_run INTEGER"):  # "check again" of a corrected file
            try:  # databases created by an older version
                con.execute(ddl)
            except sqlite3.OperationalError:
                pass
        n = con.execute("SELECT COUNT(*) FROM rules").fetchone()[0]
        if n == 0:
            _replace_rules(con, starter_rules)
            _snapshot(con, "Loaded 6 IMS starter rules and 4 PaySentry rules")


def _replace_rules(con, rules):
    con.execute("DELETE FROM rules")
    for i, r in enumerate(rules):
        con.execute("INSERT INTO rules(id, position, data, updated_at) VALUES (?,?,?,?)",
                    (r["id"], i, json.dumps(r), now()))


def _snapshot(con, note: str) -> int:
    rules = [json.loads(r["data"]) for r in con.execute("SELECT data FROM rules ORDER BY position")]
    cur = con.execute("INSERT INTO rule_versions(created_at, note, snapshot) VALUES (?,?,?)",
                      (now(), note, json.dumps(rules)))
    return cur.lastrowid


# ---------------------------------------------------------------- rules
def list_rules() -> list[dict]:
    with _lock, connect() as con:
        return [json.loads(r["data"]) for r in con.execute("SELECT data FROM rules ORDER BY position")]


def get_rule(rule_id: str) -> dict | None:
    with _lock, connect() as con:
        r = con.execute("SELECT data FROM rules WHERE id=?", (rule_id,)).fetchone()
        return json.loads(r["data"]) if r else None


def save_rule(rule: dict, note: str) -> int:
    with _lock, connect() as con:
        exists = con.execute("SELECT position FROM rules WHERE id=?", (rule["id"],)).fetchone()
        if exists:
            con.execute("UPDATE rules SET data=?, updated_at=? WHERE id=?", (json.dumps(rule), now(), rule["id"]))
        else:
            pos = con.execute("SELECT COALESCE(MAX(position), -1) + 1 FROM rules").fetchone()[0]
            con.execute("INSERT INTO rules(id, position, data, updated_at) VALUES (?,?,?,?)",
                        (rule["id"], pos, json.dumps(rule), now()))
        return _snapshot(con, note)


def delete_rule(rule_id: str, note: str) -> int:
    with _lock, connect() as con:
        con.execute("DELETE FROM rules WHERE id=?", (rule_id,))
        return _snapshot(con, note)


def replace_rules(rules: list[dict], note: str) -> int:
    with _lock, connect() as con:
        _replace_rules(con, rules)
        return _snapshot(con, note)


def next_rule_id(prefix="U") -> str:
    with _lock, connect() as con:
        ids = {r["id"] for r in con.execute("SELECT id FROM rules")}
        ids |= {r["id"] for v in con.execute("SELECT snapshot FROM rule_versions") for r in json.loads(v["snapshot"])}
    n = 1
    while f"{prefix}{n:02d}" in ids:
        n += 1
    return f"{prefix}{n:02d}"


def current_version() -> int:
    with _lock, connect() as con:
        return con.execute("SELECT COALESCE(MAX(version), 0) FROM rule_versions").fetchone()[0]


def rule_versions(limit=100) -> list[dict]:
    with _lock, connect() as con:
        rows = con.execute("SELECT version, created_at, note, snapshot FROM rule_versions ORDER BY version DESC LIMIT ?",
                           (limit,)).fetchall()
        out = []
        for r in rows:
            snap = json.loads(r["snapshot"])
            out.append({"version": r["version"], "created_at": r["created_at"], "note": r["note"],
                        "rules": len(snap), "active": sum(1 for x in snap if x.get("active", True))})
        return out


def version_snapshot(version: int) -> list[dict] | None:
    with _lock, connect() as con:
        r = con.execute("SELECT snapshot FROM rule_versions WHERE version=?", (version,)).fetchone()
        return json.loads(r["snapshot"]) if r else None


# ---------------------------------------------------------------- files
def save_file(file_id: str, name: str, data: bytes) -> str:
    ext = os.path.splitext(name)[1].lower() or ".csv"
    path = os.path.join(UPLOAD_DIR, f"{file_id}{ext}")
    with open(path, "wb") as fh:
        fh.write(data)
    with _lock, connect() as con:
        con.execute("INSERT INTO files(id, name, path, uploaded_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(id) DO UPDATE SET name=excluded.name, path=excluded.path, uploaded_at=excluded.uploaded_at",
                    (file_id, name, path, now()))
    return path


def get_file(file_id: str) -> dict | None:
    with _lock, connect() as con:
        r = con.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["mapping"] = json.loads(d["mapping"]) if d.get("mapping") else {}
        return d


def set_file_mapping(file_id: str, mapping: dict) -> None:
    with _lock, connect() as con:
        con.execute("UPDATE files SET mapping=? WHERE id=?", (json.dumps(mapping), file_id))


# ---------------------------------------------------------------- runs
def save_run(file_id, file_name, rule_version, rules, summary, validation, flags, trigger="upload", prev_run=None) -> int:
    with _lock, connect() as con:
        # carry review status forward from the previous run (the run that was checked again, or the same file)
        if prev_run:
            prev = con.execute("SELECT id FROM runs WHERE id=?", (prev_run,)).fetchone()
        else:
            prev = con.execute("SELECT id FROM runs WHERE file_id=? ORDER BY id DESC LIMIT 1", (file_id,)).fetchone()
        carry = {}
        if prev:
            for f in con.execute("SELECT row_index, rule_id, field, status, note FROM flags WHERE run_id=?", (prev["id"],)):
                carry[(f["row_index"], f["rule_id"], f["field"])] = (f["status"], f["note"])
        cur = con.execute(
            "INSERT INTO runs(file_id, file_name, created_at, rule_version, rules_snapshot, summary, validation, trigger, prev_run)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (file_id, file_name, now(), rule_version, json.dumps(rules), json.dumps(summary),
             json.dumps(validation), trigger, prev["id"] if prev and prev_run else None))
        run_id = cur.lastrowid
        for f in flags:
            st, note = carry.get((f["row_index"], f["rule_id"], f["field"]), ("open", ""))
            con.execute(
                "INSERT INTO flags(run_id, row_index, row_number, employee_id, employee_name, department, rule_id,"
                " rule_name, severity, field, actual, actual_value, expected, message, status, note)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, f["row_index"], f["row_number"], f.get("employee_id"), f.get("employee_name"),
                 f.get("department"), f["rule_id"], f["rule_name"], f["severity"], f.get("field"), f.get("actual"),
                 f.get("actual_value"), f.get("expected"), f.get("message"), st, note))
        return run_id


def list_runs(limit=200) -> list[dict]:
    with _lock, connect() as con:
        rows = con.execute("SELECT id, file_id, file_name, created_at, rule_version, summary, trigger FROM runs"
                           " ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        out = []
        for r in rows:
            s = json.loads(r["summary"])
            out.append({"id": r["id"], "file_id": r["file_id"], "file_name": r["file_name"],
                        "created_at": r["created_at"], "rule_version": r["rule_version"], "trigger": r["trigger"],
                        "total": s["total"], "flagged": s["flagged"], "clean": s["clean"],
                        "flag_count": s["flag_count"], "most_common": s.get("most_common"),
                        "active_rules": s.get("active_rules")})
        return out


def get_run(run_id: int) -> dict | None:
    with _lock, connect() as con:
        r = con.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in ("rules_snapshot", "summary", "validation"):
            d[k] = json.loads(d[k])
        return d


def latest_run() -> dict | None:
    with _lock, connect() as con:
        r = con.execute("SELECT id FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return get_run(r["id"]) if r else None


def get_flags(run_id: int) -> list[dict]:
    with _lock, connect() as con:
        return [dict(r) for r in con.execute("SELECT * FROM flags WHERE run_id=? ORDER BY row_number, id", (run_id,))]


def update_flag(flag_id: int, status: str | None, note: str | None) -> dict | None:
    with _lock, connect() as con:
        if status is not None:
            con.execute("UPDATE flags SET status=? WHERE id=?", (status, flag_id))
        if note is not None:
            con.execute("UPDATE flags SET note=? WHERE id=?", (note, flag_id))
        r = con.execute("SELECT * FROM flags WHERE id=?", (flag_id,)).fetchone()
        return dict(r) if r else None


def file_was_sample(file_id: str) -> bool:
    with _lock, connect() as con:
        return con.execute("SELECT 1 FROM runs WHERE file_id=? AND trigger='sample' LIMIT 1", (file_id,)).fetchone() is not None


def previous_run_same_file(run: dict) -> dict | None:
    """The run this one should be compared with: the run that was checked again, else the last run of the same file."""
    if run.get("prev_run"):
        return get_run(run["prev_run"])
    with _lock, connect() as con:
        r = con.execute("SELECT id FROM runs WHERE file_id=? AND id<? ORDER BY id DESC LIMIT 1",
                        (run["file_id"], run["id"])).fetchone()
    return get_run(r["id"]) if r else None


def clear_history() -> None:
    with _lock, connect() as con:
        con.execute("DELETE FROM flags")
        con.execute("DELETE FROM runs")

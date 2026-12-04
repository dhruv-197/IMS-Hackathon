"""Read a payroll CSV / Excel file and check its columns, blank rows and data types.

Messages are written for the person uploading the file, e.g.
  "Missing required column: Overtime hours. Add it and upload again."
  "Row 17 is blank and was skipped."
  "Row 23, Overtime hours: replace "eighty-one" with a number."
"""
from __future__ import annotations

import csv
import io
import re

MAX_ROWS = 20000


def _norm(h) -> str:
    s = str(h or "").strip().lower()
    s = re.sub(r"[_\-./]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return s


def read_table(filename: str, data: bytes) -> list[list]:
    """Return the sheet as a list of rows (first row = header)."""
    name = filename.lower()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        try:
            wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception:
            raise ValueError("The Excel file could not be opened. Save it again as .xlsx and upload it.")
        ws = None
        for cand in wb.worksheets:
            if cand.title.strip().lower() in ("payroll", "data", "sheet1"):
                ws = cand
                break
        ws = ws or wb.worksheets[0]
        rows = [list(r) for r in ws.iter_rows(values_only=True)]
        wb.close()
        # trim trailing empty columns
        return rows
    if name.endswith(".xls"):
        raise ValueError("Old .xls files are not supported. Save the sheet as .xlsx or .csv and upload it again.")
    if name.endswith((".csv", ".txt")):
        text = None
        for enc in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = data.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        return [row for row in csv.reader(io.StringIO(text), dialect)]
    raise ValueError("Upload a .csv or .xlsx file.")


def parse_number(raw):
    """Turn '₹1,23,456.50', '(500)', ' 72 ' into a float. Return None if it is not a number."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    s = str(raw).strip()
    if s == "":
        return None
    neg = s.startswith("(") and s.endswith(")")
    s = s.strip("()")
    s = re.sub(r"(?i)^(rs\.?|inr|₹|\$)\s*", "", s)
    s = re.sub(r"(?i)\s*(hrs?|hours?|days?)$", "", s)
    s = s.replace(",", "").replace(" ", "")
    if s.endswith("-") and s[:-1].replace(".", "", 1).isdigit():
        s = "-" + s[:-1]
    try:
        v = float(s)
    except ValueError:
        raise
    return -v if neg else v


def _clean(h) -> str:
    """Looser form of a header for fuzzy matching: drop units and brackets ("Basic Salary (INR)" -> "basic salary")."""
    s = _norm(h)
    s = re.sub(r"\(.*?\)|\[.*?\]", " ", s)
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    s = re.sub(r"\b(inr|rs|amt|amount|in|hrs|hr|days|value|total|monthly|month|rupees)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def match_columns(header: list, schema: dict, mapping: dict | None = None):
    """Map file columns to schema fields. Returns (col_map, matches, unmatched_headers).

    Order: the user's own mapping, then exact names/labels/aliases, then a cleaned form
    (units and brackets removed), then a close spelling match. A field is used once."""
    import difflib

    fields = schema["fields"]
    exact, loose = {}, {}
    for f in fields:
        for key in [f["name"], f["label"], *f.get("aliases", [])]:
            exact.setdefault(_norm(key), f["name"])
            if _clean(key):
                loose.setdefault(_clean(key), f["name"])
    user = {_norm(h): fname for fname, h in (mapping or {}).items() if h and fname in {f["name"] for f in fields}}

    col_map: dict[int, str] = {}
    matches: list[dict] = []
    taken: set[str] = set()
    pending = [(ci, h) for ci, h in enumerate(header) if _norm(h)]

    def take(ci, h, fname, how):
        col_map[ci] = fname
        taken.add(fname)
        matches.append({"index": ci, "header": str(h), "field": fname, "label": label(schema, fname), "how": how})

    for how, finder in (
        ("you matched it", lambda h: user.get(_norm(h))),
        ("exact", lambda h: exact.get(_norm(h))),
        ("similar name", lambda h: loose.get(_clean(h))),
        ("similar name", lambda h: loose.get((difflib.get_close_matches(_clean(h), list(loose), n=1, cutoff=0.84) or [None])[0])),
    ):
        rest = []
        for ci, h in pending:
            fname = finder(h)
            if fname and fname not in taken:
                take(ci, h, fname, how)
            else:
                rest.append((ci, h))
        pending = rest
    return col_map, sorted(matches, key=lambda m: m["index"]), [str(h) for _, h in pending]


def validate(filename: str, data: bytes, schema: dict, mapping: dict | None = None) -> dict:
    """Check a file against the schema. Returns rows ready for the rule engine plus messages.

    Only the key column (employee ID) is mandatory. When another column is missing the file is still
    checked; the rules that need that column are skipped and the report says so."""
    result = {"ok": False, "errors": [], "warnings": [], "info": [], "columns": [],
              "rows": [], "data_issues": [], "blank_rows": 0, "file_name": filename,
              "missing_fields": [], "unmatched_headers": []}
    try:
        table = read_table(filename, data)
    except ValueError as e:
        result["errors"].append(str(e))
        return result

    # first non-empty row is the header
    hdr_idx = next((i for i, r in enumerate(table) if any(str(c or "").strip() for c in r)), None)
    if hdr_idx is None:
        result["errors"].append("The file is empty. Upload a payroll sheet with a header row.")
        return result
    header = table[hdr_idx]

    fields = schema["fields"]
    col_map, matches, unmatched = match_columns(header, schema, mapping)
    seen = set(col_map.values())
    result["columns"] = matches
    result["unmatched_headers"] = unmatched
    for m in matches:
        if m["how"] == "similar name":
            result["info"].append(f"Column \"{m['header']}\" was read as {m['label']}.")
    for h in unmatched:
        result["info"].append(f"Column \"{h}\" is not used by the rules and was kept for reference.")

    key_missing = [f for f in fields if f.get("key") and f["name"] not in seen]
    for f in key_missing:
        result["errors"].append(
            f"Missing required column: {f['label']}. Every row needs it to be identified. "
            f"Add it, or match one of your columns to it below.")
    result["missing_fields"] = [f["name"] for f in fields if f["required"] and f["name"] not in seen]
    if key_missing:
        return result

    types = {f["name"]: f["type"] for f in fields}
    required = {f["name"] for f in fields if f["required"]}
    rows = []
    for i in range(hdr_idx + 1, len(table)):
        raw = table[i]
        excel_row = i + 1  # 1-based like Excel, header on row hdr_idx+1
        if not any(str(c).strip() for c in raw if c is not None):
            result["blank_rows"] += 1
            result["warnings"].append(f"Row {excel_row} is blank and was skipped.")
            continue
        if len(rows) >= MAX_ROWS:
            result["errors"].append(f"The file has more than {MAX_ROWS} rows. Split it and upload each part.")
            return result
        rec = {"_row": excel_row, "_index": len(rows), "_raw": {}}
        for ci, fname in col_map.items():
            cell = raw[ci] if ci < len(raw) else None
            rec["_raw"][fname] = "" if cell is None else str(cell)
            if types[fname] == "number":
                try:
                    val = parse_number(cell)
                except ValueError:
                    val = None
                    lbl = label(schema, fname)
                    result["warnings"].append(f"Row {excel_row}, {lbl}: replace \"{cell}\" with a number.")
                    result["data_issues"].append({"row_index": rec["_index"], "row_number": excel_row,
                                                  "field": fname, "kind": "type", "raw": str(cell)})
                rec[fname] = val
                if val is None and (cell is None or str(cell).strip() == "") and fname in required:
                    result["warnings"].append(f"Row {excel_row}, {label(schema, fname)} is blank.")
                    result["data_issues"].append({"row_index": rec["_index"], "row_number": excel_row,
                                                  "field": fname, "kind": "blank", "raw": ""})
            else:
                val = "" if cell is None else str(cell).strip()
                if isinstance(cell, float) and cell.is_integer():
                    val = str(int(cell))
                rec[fname] = val or None
                if not val and fname in required:
                    result["warnings"].append(f"Row {excel_row}, {label(schema, fname)} is blank.")
                    result["data_issues"].append({"row_index": rec["_index"], "row_number": excel_row,
                                                  "field": fname, "kind": "blank", "raw": ""})
        for f in fields:  # optional columns that are absent
            rec.setdefault(f["name"], None)
        rows.append(rec)

    if not rows:
        result["errors"].append("The file has a header but no payroll rows.")
        return result

    result["rows"] = rows
    result["ok"] = True
    result["info"].insert(0, f"{len(rows)} payroll rows read from {len(result['columns'])} recognised columns.")
    return result


def label(schema: dict, fname: str) -> str:
    for f in schema["fields"]:
        if f["name"] == fname:
            return f["label"]
    return fname


def data_issue_flags(validation: dict, schema: dict) -> list[dict]:
    """Turn type / blank problems into flags so they reach the review queue too."""
    flags = []
    for d in validation.get("data_issues", []):
        lbl = label(schema, d["field"])
        if d["kind"] == "type":
            msg = f"{lbl} is not a number. Correct the source sheet; rules on this column skipped this row."
            exp = "A number"
        else:
            msg = f"{lbl} is blank. Fill it in; rules on this column skipped this row."
            exp = "A value"
        flags.append({
            "rule_id": "DQ", "rule_name": "Data check: invalid or missing value", "severity": "high",
            "field": d["field"], "actual": d["raw"] or "(blank)", "actual_value": None, "expected": exp,
            "message": msg, "row_index": d["row_index"], "row_number": d["row_number"],
        })
    return flags

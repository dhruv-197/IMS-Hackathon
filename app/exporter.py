"""Excel export of flagged rows with reasons, so the payroll team can work through them."""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import engine

NAVY = "12304A"
TEAL = "00736B"
SEV_FILL = {
    "critical": ("FDE2E1", "9B1C1C"),
    "high": ("FDEBD3", "9A4A00"),
    "medium": ("FFF4CC", "7A5B00"),
    "advisory": ("E1F1EF", "005A54"),
}
thin = Side(style="thin", color="D5DEE3")
BORDER = Border(left=thin, right=thin, top=thin, bottom=thin)


def _header(ws, row, headers):
    for ci, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=ci, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(vertical="center", wrap_text=True)
        c.border = BORDER
    ws.row_dimensions[row].height = 30


def _widths(ws, widths):
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w


def build(run: dict, flags: list[dict], labels: dict[str, str], include=None) -> bytes:
    include = include or {"summary", "flags", "employees", "rules", "validation"}
    s = run["summary"]
    wb = Workbook()
    wb.remove(wb.active)

    if "summary" in include:
        ws = wb.create_sheet("Summary")
        ws["A1"] = "PaySentry · Payroll exception report"
        ws["A1"].font = Font(bold=True, size=16, color=NAVY)
        meta = [("File", run["file_name"]), ("Run", f"#{run['id']} · {run['created_at']}"),
                ("Rule version", f"v{run['rule_version']}"),
                ("Total records", s["total"]), ("Clean records", s["clean"]), ("Flagged records", s["flagged"]),
                ("Total flags", s["flag_count"]),
                ("Most common error", f"{s['most_common']['rule_name']} ({s['most_common']['flags']})" if s.get("most_common") else "None"),
                ("Flags in this export", len(flags))]
        for i, (k, v) in enumerate(meta, start=3):
            ws.cell(row=i, column=1, value=k).font = Font(bold=True, color="415A6B")
            ws.cell(row=i, column=2, value=v)
        r0 = len(meta) + 5
        ws.cell(row=r0 - 1, column=1, value="Flags by rule").font = Font(bold=True, size=12, color=NAVY)
        _header(ws, r0, ["Rule ID", "Rule", "Severity", "Flags", "Rows"])
        for i, br in enumerate(s["by_rule"], start=r0 + 1):
            vals = [br["rule_id"], br["rule_name"], br["severity"].title(), br["flags"], br["rows"]]
            for ci, v in enumerate(vals, start=1):
                c = ws.cell(row=i, column=ci, value=v)
                c.border = BORDER
            fill, color = SEV_FILL.get(br["severity"], ("FFFFFF", "000000"))
            ws.cell(row=i, column=3).fill = PatternFill("solid", fgColor=fill)
            ws.cell(row=i, column=3).font = Font(bold=True, color=color)
        _widths(ws, [22, 48, 14, 10, 10])

    if "flags" in include:
        ws = wb.create_sheet("Flagged rows")
        headers = ["Row", "Employee ID", "Employee name", "Department", "Rule ID", "Rule broken", "Field",
                   "Actual value", "Expected value", "Severity", "Reason / what to check", "Review status",
                   "Reviewer note"]
        _header(ws, 1, headers)
        order = sorted(flags, key=lambda f: (-engine.SEVERITY_RANK.get(f["severity"], 0), f["row_number"]))
        for i, f in enumerate(order, start=2):
            vals = [f["row_number"], f.get("employee_id"), f.get("employee_name"), f.get("department"),
                    f["rule_id"], f["rule_name"], labels.get(f.get("field"), f.get("field")),
                    f.get("actual"), f.get("expected"), f["severity"].title(), f.get("message"),
                    (f.get("status") or "open").replace("_", " ").title(), f.get("note") or ""]
            for ci, v in enumerate(vals, start=1):
                c = ws.cell(row=i, column=ci, value=v)
                c.border = BORDER
                c.alignment = Alignment(vertical="top", wrap_text=ci in (6, 11, 13))
            fill, color = SEV_FILL.get(f["severity"], ("FFFFFF", "000000"))
            sc = ws.cell(row=i, column=10)
            sc.fill = PatternFill("solid", fgColor=fill)
            sc.font = Font(bold=True, color=color)
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, len(order) + 1)}"
        _widths(ws, [7, 13, 22, 15, 9, 34, 18, 15, 22, 11, 56, 14, 30])

    if "employees" in include:
        ws = wb.create_sheet("By employee")
        _header(ws, 1, ["Row", "Employee ID", "Employee name", "Department", "Flags", "Highest severity", "Reasons"])
        groups: dict = {}
        for f in flags:
            groups.setdefault(f["row_index"], []).append(f)
        rows = sorted(groups.values(),
                      key=lambda g: (-max(engine.SEVERITY_RANK.get(x["severity"], 0) for x in g), g[0]["row_number"]))
        for i, g in enumerate(rows, start=2):
            top = max(g, key=lambda x: engine.SEVERITY_RANK.get(x["severity"], 0))["severity"]
            reasons = "\n".join(f"• {x['rule_name']}: {x['actual']} (expected {x['expected']})" for x in g)
            vals = [g[0]["row_number"], g[0].get("employee_id"), g[0].get("employee_name"), g[0].get("department"),
                    len(g), top.title(), reasons]
            for ci, v in enumerate(vals, start=1):
                c = ws.cell(row=i, column=ci, value=v)
                c.border = BORDER
                c.alignment = Alignment(vertical="top", wrap_text=ci == 7)
            fill, color = SEV_FILL.get(top, ("FFFFFF", "000000"))
            ws.cell(row=i, column=6).fill = PatternFill("solid", fgColor=fill)
            ws.cell(row=i, column=6).font = Font(bold=True, color=color)
        ws.freeze_panes = "C2"
        ws.auto_filter.ref = f"A1:G{max(2, len(rows) + 1)}"
        _widths(ws, [7, 13, 22, 15, 7, 16, 80])

    if "rules" in include:
        ws = wb.create_sheet("Rules used")
        _header(ws, 1, ["Rule ID", "Name", "Condition", "Severity", "Active", "Message", "Origin"])
        for i, r in enumerate(run["rules_snapshot"], start=2):
            vals = [r["id"], r["name"], engine.describe(r, labels), r["severity"].title(),
                    "Yes" if r.get("active", True) else "No", r.get("message"), r.get("origin")]
            for ci, v in enumerate(vals, start=1):
                c = ws.cell(row=i, column=ci, value=v)
                c.border = BORDER
                c.alignment = Alignment(vertical="top", wrap_text=ci in (3, 6))
        _widths(ws, [9, 36, 60, 11, 8, 60, 14])

    if "validation" in include:
        v = run["validation"]
        msgs = [("Error", m) for m in v.get("errors", [])] + [("Warning", m) for m in v.get("warnings", [])] + \
               [("Info", m) for m in v.get("info", [])]
        if msgs:
            ws = wb.create_sheet("Upload checks")
            _header(ws, 1, ["Type", "Message"])
            for i, (k, m) in enumerate(msgs, start=2):
                ws.cell(row=i, column=1, value=k).border = BORDER
                ws.cell(row=i, column=2, value=m).border = BORDER
            _widths(ws, [10, 110])

    if not wb.worksheets:
        wb.create_sheet("Empty")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

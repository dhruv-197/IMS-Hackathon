"""Generate the fictional sample payroll files and the answer key.

    python scripts/generate_sample.py

All names and figures are fictional. The answer key is computed by a separate,
hand-written checker (not the rule engine) so the app can be tested against it.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import random

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "sample_data")
HEADERS = ["employee_id", "employee_name", "department", "basic_pay", "allowances", "hours_worked",
           "overtime_hours", "pf_deduction", "tax_deduction", "other_deductions", "leave_balance", "net_pay"]

FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Isha", "Vihaan", "Anaya", "Arjun", "Saanvi", "Reyansh",
         "Kiara", "Dev", "Myra", "Aditya", "Tara", "Ishaan", "Nisha", "Yash", "Pooja", "Neel", "Riya", "Kunal",
         "Zara", "Om", "Lavanya", "Pranav", "Sneha", "Harsh", "Aditi", "Manav", "Kavya", "Rahul", "Trisha",
         "Siddharth", "Naina", "Varun", "Esha", "Nikhil", "Gauri"]
LAST = ["Mehta", "Shah", "Patel", "Iyer", "Rao", "Desai", "Joshi", "Kulkarni", "Nair", "Reddy", "Menon",
        "Bhatt", "Trivedi", "Chopra", "Sinha", "Gupta", "Pillai", "Kapoor", "Bose", "Dutta", "Varma", "Saxena",
        "Parekh", "Thakkar", "Dave", "Pandya", "Rathod", "Vyas"]
DEPTS = ["Engineering", "Operations", "Sales", "Finance", "HR", "Support", "Logistics"]

RULES = ["R01", "R02", "R03", "R04", "R05", "R06", "P01", "P02", "P03", "P04", "DQ"]


def num(x):
    return None if x is None or isinstance(x, str) else float(x)


def independent_check(rows):
    """Hand-written version of the 10 starter rules + data check, used only to build the answer key."""
    out = {}
    ids = {}
    for r in rows:
        ids.setdefault(str(r["employee_id"]).upper(), []).append(r)
    for r in rows:
        hit = []
        b, a, h, ot = num(r["basic_pay"]), num(r["allowances"]), num(r["hours_worked"]), num(r["overtime_hours"])
        pf, tax, oth, lv, net = (num(r["pf_deduction"]), num(r["tax_deduction"]), num(r["other_deductions"]),
                                 num(r["leave_balance"]), num(r["net_pay"]))
        if net is not None and net < 0:
            hit.append("R01")
        if ot is not None and ot > 80:
            hit.append("R02")
        if lv is not None and lv < -2:
            hit.append("R03")
        if pf is not None and b is not None and abs(pf - b * 0.12) > 1:
            hit.append("R04")
        if None not in (net, b, a, pf, tax, oth) and abs(net - (b + a - pf - tax - oth)) > 1:
            hit.append("R05")
        if None not in (tax, b, a) and tax > (b + a) * 0.30:
            hit.append("R06")
        if len(ids[str(r["employee_id"]).upper()]) > 1:
            hit.append("P01")
        if b is not None and b < 0:
            hit.append("P02")
        if h is not None and h < 0:
            hit.append("P03")
        if ot is not None and h is not None and ot > h:
            hit.append("P04")
        for k in HEADERS[3:]:
            v = r[k]
            if isinstance(v, str) or v is None:
                hit.append("DQ")
                break
        out[r["_row"]] = hit
    return out


def make_rows(rng):
    rows = []
    for i in range(1, 300):  # PS-001 .. PS-299 (+1 duplicate row = 300 rows)
        basic = rng.randrange(15000, 90001, 500)
        allow = round(basic * rng.uniform(0.2, 0.5) / 100) * 100
        roll = rng.random()
        ot = rng.choice([0, 0, 2, 4, 6, 8, 10, 12, 16, 20]) if roll < 0.7 else rng.choice([24, 28, 32, 36, 40, 44, 48, 52, 56, 60])
        hours = rng.randint(160, 184) + ot
        pf = round(basic * 0.12, 2)
        gross = basic + allow
        tax = round(gross * rng.uniform(0, 0.2) / 10) * 10
        other = rng.choice([0, 0, 0, 200, 500, 1000, 1500, 2500])
        leave = rng.choice([rng.randint(0, 24) for _ in range(5)] + [-1, -2, 0])
        rows.append({
            "employee_id": f"PS-{i:03d}",
            "employee_name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
            "department": rng.choice(DEPTS),
            "basic_pay": basic, "allowances": allow, "hours_worked": hours, "overtime_hours": ot,
            "pf_deduction": pf, "tax_deduction": tax, "other_deductions": other, "leave_balance": leave,
        })
    for r in rows:
        r["net_pay"] = recompute(r)
    return rows


def recompute(r):
    v = r["basic_pay"] + r["allowances"] - r["pf_deduction"] - r["tax_deduction"] - r["other_deductions"]
    return round(v, 2)


def by_id(rows, eid):
    return next(r for r in rows if r["employee_id"] == eid)


def plant(rows):
    """Plant known problems. Returns a description list for the README / presentation."""
    notes = []

    def note(eid, what):
        notes.append({"employee_id": eid, "problem": what})

    # Proposal examples
    r = by_id(rows, "PS-014"); r["overtime_hours"] = 72; r["hours_worked"] = 176 + 72; r["net_pay"] = recompute(r)
    r = by_id(rows, "PS-031"); r["overtime_hours"] = 40; r["hours_worked"] = 176 + 40; r["net_pay"] = recompute(r)
    r = by_id(rows, "PS-027"); r["overtime_hours"] = 81; r["hours_worked"] = 176 + 81; r["net_pay"] = recompute(r)
    note("PS-027", "Overtime 81 h (above 80 h maximum)")
    # Boundary rows that must stay clean
    r = by_id(rows, "PS-055"); r["overtime_hours"] = 80; r["hours_worked"] = 176 + 80
    r = by_id(rows, "PS-066"); r["leave_balance"] = -2
    r = by_id(rows, "PS-110"); r["pf_deduction"] = round(r["basic_pay"] * 0.12 + 0.4, 2); r["net_pay"] = recompute(r)

    r = by_id(rows, "PS-021"); r["overtime_hours"] = "eighty-one"
    note("PS-021", "Overtime typed as text \"eighty-one\" (data type error)")
    r = by_id(rows, "PS-009")
    r.update(basic_pay=20000, allowances=5000, pf_deduction=2400, tax_deduction=1000, other_deductions=30000)
    r["net_pay"] = recompute(r)
    note("PS-009", "Loan recovery of 30,000 makes net pay negative")
    r = by_id(rows, "PS-120"); r["other_deductions"] = r["basic_pay"] + r["allowances"]; r["net_pay"] = recompute(r)
    note("PS-120", "Other deductions equal full gross pay, net pay negative")
    r = by_id(rows, "PS-045"); r["net_pay"] = recompute(r) + 9000
    note("PS-045", "Net pay 9,000 higher than earnings minus deductions")
    r = by_id(rows, "PS-063"); r["leave_balance"] = -5
    note("PS-063", "Leave balance -5 (below -2)")
    r = by_id(rows, "PS-290"); r["leave_balance"] = -3
    note("PS-290", "Leave balance -3 (just below -2)")
    r = by_id(rows, "PS-088"); r["pf_deduction"] = round(r["basic_pay"] * 0.10, 2); r["net_pay"] = recompute(r)
    note("PS-088", "PF taken at 10% instead of 12% of basic")
    r = by_id(rows, "PS-102"); gross = r["basic_pay"] + r["allowances"]
    r["tax_deduction"] = round(gross * 0.40); r["other_deductions"] = 0; r["net_pay"] = recompute(r)
    note("PS-102", "Tax deducted at 40% of gross pay")
    r = by_id(rows, "PS-075"); r["overtime_hours"] = 200; r["hours_worked"] = 176 + 200
    note("PS-075", "Overtime 200 h in one month")
    r = by_id(rows, "PS-251"); r["overtime_hours"] = 95; r["hours_worked"] = 170 + 95; r["leave_balance"] = -4
    note("PS-251", "Overtime 95 h and leave balance -4")
    r = by_id(rows, "PS-177"); good = dict(r); r["basic_pay"] = -good["basic_pay"]
    note("PS-177", "Basic pay entered with a minus sign (PF, net pay and tax checks follow)")
    r = by_id(rows, "PS-199"); r["hours_worked"] = -8; r["overtime_hours"] = 0
    note("PS-199", "Hours worked -8")
    r = by_id(rows, "PS-214"); r["overtime_hours"] = 60; r["hours_worked"] = 40
    note("PS-214", "Overtime 60 h but total hours worked only 40")
    r = by_id(rows, "PS-233"); r["net_pay"] = None
    note("PS-233", "Net pay left blank")
    r = by_id(rows, "PS-266"); right = recompute(r); r["pf_deduction"] = round(r["basic_pay"] * 0.12 - 1500, 2); r["net_pay"] = right
    note("PS-266", "PF reduced by 1,500 but net pay not recalculated")
    # Duplicate: PS-150 appears twice
    dup = dict(by_id(rows, "PS-150"))
    rows.insert(229, dup)
    note("PS-150", "Employee appears twice in the run (rows for the same ID)")
    return notes


def layout(rows):
    """Assign spreadsheet row numbers. Row 1 = header, row 17 is left blank on purpose."""
    out, excel_row = [], 2
    blank_rows = [17]
    for r in rows:
        while excel_row in blank_rows:
            excel_row += 1
        r["_row"] = excel_row
        out.append(r)
        excel_row += 1
    return out, blank_rows


def cell_text(v, eid, key):
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    if key == "basic_pay" and eid in ("PS-038", "PS-124"):
        return f"{v:,.0f}"  # comma formatted, still a valid number
    if float(v).is_integer():
        return str(int(v))
    return f"{v:.2f}"


def write_csv(path, rows, blank_rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(HEADERS)
        row_no = 2
        for r in rows:
            while row_no in blank_rows:
                w.writerow([""] * len(HEADERS))
                row_no += 1
            w.writerow([cell_text(r[h], r["employee_id"], h) for h in HEADERS])
            row_no += 1


def write_xlsx(path, rows, blank_rows):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    ws = wb.active
    ws.title = "Payroll"
    ws.append(HEADERS)
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="12304A")
    row_no = 2
    for r in rows:
        while row_no in blank_rows:
            ws.append([""] * len(HEADERS))
            row_no += 1
        ws.append([("" if r[h] is None else r[h]) for h in HEADERS])
        row_no += 1
    for col, w in zip("ABCDEFGHIJKL", [12, 22, 14, 11, 11, 12, 14, 12, 13, 15, 13, 12]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C2"
    wb.save(path)


def sha16(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()[:16]


def main():
    os.makedirs(OUT, exist_ok=True)
    rng = random.Random(2026)
    rows = make_rows(rng)
    notes = plant(rows)
    rows, blanks = layout(rows)
    expected = independent_check(rows)

    csv_path = os.path.join(OUT, "payroll_sample_300.csv")
    xlsx_path = os.path.join(OUT, "payroll_sample_300.xlsx")
    write_csv(csv_path, rows, blanks)
    write_xlsx(xlsx_path, rows, blanks)

    flags = [{"row_number": rn, "employee_id": next(r["employee_id"] for r in rows if r["_row"] == rn), "rule_id": rid}
             for rn, hits in sorted(expected.items()) for rid in hits]
    clean = [rn for rn, hits in sorted(expected.items()) if not hits]
    entry = {"expected_flags": flags, "clean_rows": clean, "rules_checked": RULES,
             "planted_problems": notes, "blank_rows": blanks}
    key = {"description": "Answer key for the fictional sample file. Built by an independent checker in "
                          "scripts/generate_sample.py, not by the rule engine.",
           "files": {sha16(csv_path): {"name": "payroll_sample_300.csv", **entry},
                     sha16(xlsx_path): {"name": "payroll_sample_300.xlsx", **entry}}}

    # Small 3-row file from the proposal (slides 6-7)
    three = [r for r in rows if r["employee_id"] in ("PS-014", "PS-027", "PS-031")]
    three_rows = []
    for i, r in enumerate(sorted(three, key=lambda x: x["employee_id"]), start=2):
        three_rows.append({**r, "_row": i})
    three_path = os.path.join(OUT, "payroll_three_rows.csv")
    write_csv(three_path, three_rows, [])
    exp3 = independent_check(three_rows)
    key["files"][sha16(three_path)] = {
        "name": "payroll_three_rows.csv",
        "expected_flags": [{"row_number": rn, "employee_id": next(r["employee_id"] for r in three_rows if r["_row"] == rn), "rule_id": rid}
                           for rn, hits in sorted(exp3.items()) for rid in hits],
        "clean_rows": [rn for rn, hits in exp3.items() if not hits], "rules_checked": RULES,
        "planted_problems": [{"employee_id": "PS-027", "problem": "Overtime 81 h"}], "blank_rows": []}

    with open(os.path.join(OUT, "answer_key.json"), "w", encoding="utf-8") as fh:
        json.dump(key, fh, indent=2)

    # Broken file: no overtime column
    with open(os.path.join(OUT, "payroll_missing_column.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        hdr = [h for h in HEADERS if h != "overtime_hours"]
        w.writerow(hdr)
        for r in rows[:20]:
            w.writerow([cell_text(r[h], r["employee_id"], h) for h in hdr])
    # Another company's export: different headers, 10 columns (no hours worked, no other deductions).
    other = [("Staff Code", "employee_id"), ("Full Name", "employee_name"), ("Dept", "department"),
             ("Basic Salary (INR)", "basic_pay"), ("HRA + Allowances", "allowances"), ("OT Hrs", "overtime_hours"),
             ("Provident Fund", "pf_deduction"), ("TDS", "tax_deduction"), ("Leaves Left", "leave_balance"),
             ("Take Home Pay", "net_pay")]
    with open(os.path.join(OUT, "payroll_other_format.csv"), "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow([h for h, _ in other])
        for r in rows[:60]:
            w.writerow([cell_text(r[k], r["employee_id"], k) for _, k in other])
    with open(os.path.join(OUT, "payroll_template.csv"), "w", newline="", encoding="utf-8") as fh:
        csv.writer(fh).writerow(HEADERS)

    flagged_rows = sum(1 for h in expected.values() if h)
    print(f"Rows: {len(rows)}  flagged rows expected: {flagged_rows}  flags expected: {len(flags)}  clean: {len(clean)}")
    for n in notes:
        print(f"  {n['employee_id']}: {n['problem']}")


if __name__ == "__main__":
    main()

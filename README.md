# PaySentry: payroll anomaly detector (IMS Hackathon 2026 · NUC-05)

Before payday, two reviewers must decide which of 300 payroll records need action, and why.
PaySentry checks the file against **rules that are stored as data**, shows only the exceptions, explains
each flag, and lets a payroll manager add, edit or switch off a rule **without changing code**, then
re-run the same file and see what changed.

- Open source only (Python, Flask, openpyxl, SQLite, waitress, plain HTML/CSS/JS). No CDN, works offline.
- AI runs on a **local model through Ollama** and is optional. The detector itself never uses AI.
- All sample data is **fictional**.

---

## Run it

### Option A: Docker (one command, includes the local AI model)

```bash
docker compose up --build
```

Open **http://localhost:8000**. The first start downloads the `phi4-mini` model (about 2.5 GB) in the
background. PaySentry works immediately; the AI badge in the top bar turns green ("AI ready · phi4-mini") when the model is ready.
Follow the download with `docker compose logs -f ollama-pull`. Stop with `docker compose down`
(add `-v` to also delete the saved runs and the model).

Already running Ollama on the host machine? Skip the second model download and point the container at it:

```bash
OLLAMA_URL=http://host.docker.internal:11434 docker compose up --build app      # PowerShell: $env:OLLAMA_URL="..."; docker compose up --build app
```

### Option B: One command without Docker

Needs Python 3.10 or newer.

| OS | Command |
|---|---|
| Windows | `run.bat` (or double-click it) |
| macOS / Linux | `./run.sh` |

Both create a virtual environment, install the three dependencies and open http://localhost:8000.

Manual equivalent:

```bash
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # Windows  (macOS/Linux: .venv/bin/pip)
.venv/Scripts/python run_server.py                  # Windows  (macOS/Linux: .venv/bin/python)
```

### Turning on the local AI (Option B)

1. Install Ollama from https://ollama.com
2. `ollama pull phi4-mini`
3. Keep Ollama running and refresh PaySentry. Settings (environment variables):
   `OLLAMA_URL` (default `http://localhost:11434`), `OLLAMA_MODEL` (default `phi4-mini`).

Without Ollama, the AI features use deterministic offline fallbacks, so the demo never breaks.

### Option C: Pen drive (any Windows PC, nothing to install)

On a machine where PaySentry already runs with Option B and Ollama has `phi4-mini`:

```
powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1
```

This makes a `PaySentry_PenDrive` folder (about 2.5 GB) next to the project, with portable Python, the
packages, Ollama and the model. Copy it to a pen drive, then on any Windows PC double-click
**START PaySentry.bat** and the browser opens http://localhost:8765. Add `-NoAI` for a 100 MB version without the model.

### Tests

```bash
.venv/Scripts/pip install pytest
.venv/Scripts/python -m pytest -q tests
```

The tests check the acceptance criteria from our proposal: every planted issue is caught, no clean row is
flagged, 80 h passes and 81 h flags, and a 70 h advisory flags 72 h, passes at 75 h and clears when switched off.

### Troubleshooting

| Problem | Fix |
|---|---|
| Port 8000 is in use | Set another port: `PORT=8080` (PowerShell: `$env:PORT=8080`) before starting, or change `8000:8000` to `8080:8000` in `docker-compose.yml`. |
| "AI offline" in the top bar | Ollama is not running. Start the Ollama app (or `ollama serve`). The detector still works; AI helpers use offline versions. |
| "AI: model missing" | Run `ollama pull phi4-mini`. |
| First AI answer is slow | The model loads into memory on first use (PaySentry pre-loads it at start-up). Later answers take a few seconds. |
| Start again with an empty history | Stop the server and delete the `data/` folder (Docker: `docker compose down -v`). |

---

## Pages

A left sidebar links every page; a moon/sun button switches dark mode.

| Page | What it does |
|---|---|
| **Upload** (home) | CSV or Excel upload (drag and drop). Shows which of your columns were matched to what, which are missing and which are not used. Checks data types and blank rows, with messages such as *"Row 17 is blank and was skipped."* and *"Row 23, Overtime hours: replace "eighty-one" with a number."* Accepts number formats like `₹1,23,456` and `(500)`. |
| **Dashboard** (second in the menu) | One look before payday: a **Ready to pay / Not ready** verdict, employees checked, clean, need review, most common problem, a bar chart of problems by rule, a severity donut, the six employees to look at first, an AI briefing, and the answer-key accuracy on the sample. Every chart links to the matching rows in the report. |
| **Report** | Flagged employees with **rule broken, value in the file, what it should be, and severity**. Severity chips with counts, filters (rule, department, review status, search), sortable columns, "by employee" or "every problem" view. Click a row for the full record, review status and notes, and a plain-English explanation. **Check again** after the file is corrected (see below). Shows what changed since the previous check, and any rule skipped because a column is missing. |
| **Rules** | Add, edit, switch off or delete a rule with no code change. **Rule test mode**: preview which rows a draft rule would flag on the current file (and which are new to the queue) before saving. "Describe in plain English" drafts a rule with the local AI. A second tab for JSON import / export. |
| **Export** | Flagged rows to Excel with reasons, filtered by severity (more options: rule, status, sheets). Sheets: Summary, Flagged rows (with empty *Review status* and *Reviewer note* columns for the team), By employee, Rules used, Upload checks. Severity colours in the workbook. |
| **History** | Every check with its file and rule version. Compare two checks: totals before and after, rule changes, new flags and cleared flags. |

### Your own file: different headers, 10 or 11 columns

The file does not need the exact 12 columns of the sample.

- **Only Employee ID is required.** Headers are matched by name, by alias (`Emp No`, `OT Hrs`,
  `Take Home Pay`, `Provident Fund`…) and by a close spelling (`Basic Salary (INR)` is read as Basic pay).
  Column order does not matter.
- **A missing column skips only the rules that need it.** For example, a file without *Hours worked* still
  gets the overtime, PF, tax, leave and net-pay checks; the report says which rules were skipped and why.
- **A column PaySentry cannot guess** (for example `Staff Code` holding the employee ID): the Upload page
  shows a *Match your columns* panel. Pick the column once, click *Save and check again*; the choice is
  remembered for that file.

Try it by uploading `sample_data/payroll_other_format.csv` (10 columns, different headers: 9 are matched
automatically and you match `Staff Code` once) or `sample_data/payroll_missing_column.csv` (11 columns, runs
straight away).

### Check again after corrections (no re-upload)

The report flags 19 problems; the payroll team fixes them in the same Excel or CSV file and saves it.
On the Report or the Dashboard, click **Check again**. PaySentry reads the saved file again **from the place it
was opened** and compares it with the previous check:

> Checked again after corrections: **19 fixed** · 0 still to fix · 0 new · everything is clear, ready to pay.

- Chrome and Edge remember where the file came from (the File System Access API; the browser asks once
  "Allow PaySentry to view this file?"). The file itself stays on your computer; only its contents are sent
  to the local PaySentry server, as with an upload.
- Other browsers, or the first time in a new browser: *Check again* opens the file picker on the corrected
  file, once.
- Fix the problem itself, not just the number that was flagged. Setting a negative net pay to 40,000 clears
  "Net pay cannot be negative" but breaks "Net pay must equal earnings minus deductions", which is also critical.
- Rehearse on a **copy** of a sample file (for example on the Desktop), not on the files in `sample_data/`:
  Excel changes number formats when it saves, and the answer-key check only recognises the original files.
- Review statuses and notes carry over to the new check, and History marks it *Checked again*.

Different from **Re-run** (shown when rules have changed): Re-run applies the new rules to the same copy
of the file; Check again reads the corrected file.

---

## Rule design

A rule is a JSON object stored in SQLite (`data/paysentry.db`) and seeded from
[`config/starter_rules.json`](config/starter_rules.json):

```json
{
  "id": "R04",
  "name": "PF must equal 12% of basic pay",
  "fields": ["pf_deduction", "basic_pay"],
  "condition": {"type": "compare", "field": "pf_deduction", "operator": "!=",
                "value": "basic_pay * 0.12", "tolerance": 1},
  "severity": "high",
  "message": "PF deduction does not match 12% of basic pay. Recalculate the PF deduction.",
  "active": true
}
```

The **condition says when to flag a row**. Condition types:

| Type | Flags a row when | Example |
|---|---|---|
| `compare` | `field <op> value`; `value` can be a number, another column or a formula | overtime_hours `>` `80` |
| `range` | the value is outside `min`…`max` | hours_worked outside 0 to 300 |
| `duplicate` | the same value appears more than once | employee_id |
| `blank` | the value is missing | employee_name |
| `pattern` | the value does not match a format | employee_id not `PS-\d{3}` |
| `formula` | a true/false formula is true | `overtime_hours > 60 and leave_balance < 0` |

Formulas are parsed with Python's `ast` module and only numbers, column names, `+ - * / %`, comparisons,
`and/or/not` and `abs/min/max/round` are allowed, so a rule can never run arbitrary code. A broken rule is
skipped with a message; it never stops a run. The **expected value** in the report is derived from the
condition (for example `≤ 80`, or the computed `5,400 (±1)` for the PF rule).

Severities: **Critical**, **High**, **Medium**, **Advisory**.

### The 10 rules that ship

| ID | Rule | Condition | Severity | Source |
|---|---|---|---|---|
| R01 | Net pay cannot be negative | net_pay < 0 | Critical | IMS starter |
| R02 | Overtime cannot exceed 80 hours | overtime_hours > 80 | High | IMS starter |
| R03 | Leave balance cannot be below −2 | leave_balance < −2 | Medium | IMS starter |
| R04 | PF must equal 12% of basic pay | pf_deduction ≠ basic_pay × 0.12 (±1) | High | IMS starter |
| R05 | Net pay must equal earnings minus deductions | net_pay ≠ basic + allowances − PF − tax − other (±1) | Critical | IMS starter (our choice for the 5th) |
| R06 | Tax cannot exceed 30% of gross pay | tax_deduction > (basic + allowances) × 0.30 | Medium | IMS starter (our choice for the 6th) |
| P01 | Employee ID appears only once | duplicate employee_id | High | PaySentry |
| P02 | Basic pay cannot be negative | basic_pay < 0 | Critical | PaySentry |
| P03 | Hours worked cannot be negative | hours_worked < 0 | High | PaySentry |
| P04 | Overtime cannot exceed total hours worked | overtime_hours > hours_worked | High | PaySentry |

Plus a built-in **data check (DQ)**: a cell with the wrong type or a blank value (for example `eighty-one` in
Overtime hours) is put in the review queue **when an active rule needs that column**, because that rule could
not check the row. Switch every rule off and nothing is flagged.

If IMS supplies its own six starter rules, use **Rules → Import JSON** (same format as above), or edit them in
the rule editor.

### How a rule is added (no code)

1. Rules → **Add rule**.
2. Type *"Flag overtime above 70 hours as advisory, message "Check overtime approval.""* and press **Draft**
   (local AI, or the offline parser), or fill the form by hand.
3. The preview shows the rows of the current file it would flag, and which are **new to the review queue**.
4. **Save and activate**. The rule version goes up (v1 → v2) and the page offers to re-run the file.
5. **Re-run this file**. The report shows `+N new flags` and which employees joined the queue.

---

## How AI is used (and kept safe)

The rule engine decides every flag; AI never adds or removes one. The local model (Ollama, `phi4-mini`, MIT
licence, nothing leaves the machine) does three helper jobs:

| Feature | Where | Safeguard |
|---|---|---|
| Draft a rule from a sentence | Rules → "Describe the rule in plain English" | The draft is validated like any rule (known columns, safe formula) and shown in the form and the live preview. Nothing is saved until the manager clicks *Save*. |
| Reviewer briefing for a run | Dashboard → "AI briefing" | The model only rewrites numbers the engine computed. An answer that contains any number not in those facts is rejected and the exact offline text is shown instead. |
| Explain one employee's flags | Report → click a row → "Explain" | Same number check, per employee (it catches a dropped minus sign, for example). |

Each answer shows its source ("Ollama · phi4-mini (checked against the rule results)" or "Offline summary").
The model is pre-loaded at start-up, so answers take about 7–15 seconds on a laptop CPU.

---

## Sample data (fictional)

`sample_data/` is generated by [`scripts/generate_sample.py`](scripts/generate_sample.py):

| File | Purpose |
|---|---|
| `payroll_sample_300.csv` / `.xlsx` | 300 fictional employees, 18 rows with planted problems, 282 clean rows |
| `payroll_three_rows.csv` | The 3-row example from our proposal (PS-014 72 h, PS-027 81 h, PS-031 40 h) |
| `payroll_missing_column.csv` | 11 columns: no overtime column, so the overtime rules are skipped and the rest run |
| `payroll_other_format.csv` | 60 employees, 10 columns with different headers (`OT Hrs`, `Take Home Pay`…); the ID column is called `Staff Code`, so it shows the *Match your columns* panel |
| `payroll_template.csv` | Empty template with the expected headers |
| `answer_key.json` | Expected flags for each row, built by an **independent** checker (not the rule engine) |

Planted problems: overtime 81 h, 95 h and 200 h; overtime typed as "eighty-one"; two negative net pays; a net pay
9,000 too high; leave balances −3, −4 and −5; PF at 10%; tax at 40%; a basic pay with a minus sign; hours
worked −8; overtime larger than total hours; a blank net pay; PF changed without recalculating net pay; a
duplicate employee. Boundary rows that must stay clean: overtime exactly 80 h, leave exactly −2, PF off by
₹0.40 (inside the ₹1 tolerance), comma-formatted numbers.

When the sample is uploaded, the dashboard shows an **answer-key check**: 24 of 24 planted issues caught,
0 of 282 clean rows flagged.

---

## Five-minute demo script

1. **Upload** `sample_data/payroll_sample_300.csv`, then open **Dashboard**. The verdict reads
   *Not ready to pay yet*: 300 employees, 282 clean, 18 need review. Accuracy card: 24 of 24 planted
   problems caught, 0 clean rows flagged.
2. Click *Review now* (or *Critical* in the "How serious" card). **Report** opens filtered to the critical problems.
   Open Saanvi Trivedi (PS-177) to show a sign error that breaks three other checks, then *Explain*.
3. **Check again**: copy `sample_data/payroll_three_rows.csv` to the Desktop, upload the copy (1 flag: PS-027 at 81 h),
   change 81 to 80 in Excel and save, then click *Check again* on the report: "1 fixed · 0 still to fix",
   ready to pay. No second upload.
4. **Rules** → *Add rule* → click the first example ("Flag overtime above 70 hours as advisory…") → *Draft*.
   The preview shows PS-014 (72 h) and PS-055 (80 h) as **new to the queue**. Rename to "Overtime approval",
   *Save and activate*, then *Re-run this file*. The report shows "+5 new".
5. **Rules** → edit the rule to 75 → re-run: PS-014 passes. Switch it off → re-run: the advisory clears.
6. **Upload** `sample_data/payroll_other_format.csv` (10 columns, other names). Nine are matched automatically;
   in *Match your columns* pick `Staff Code` for Employee ID → *Save and check again*. 60 employees are
   checked and the 3 rules that need a missing column are skipped, not failed.
7. **History**: compare two checks. **Export**: choose Critical + High, download the Excel file.
8. Toggle dark mode (moon icon, top right).

---

## Architecture

```
Browser (6 plain HTML pages + vanilla JS, light and dark theme)
        │  JSON over HTTP
Flask app (app/main.py) ── validator.py   read CSV/XLSX, check columns, types, blank rows
        │                ├ engine.py      apply rules (data) to rows, safe formula evaluation
        │                ├ exporter.py    Excel workbook with reasons (openpyxl)
        │                ├ ai.py          local Ollama helpers + offline fallbacks
        │                └ db.py          SQLite: rules, rule versions, files, runs, flags
        └─ Ollama (optional, local) for rule drafting, row explanations and run briefings
```

Adding a payroll column, or another accepted header name, is a change to
[`config/schema.json`](config/schema.json) only (name, label, type, required, aliases).

### API (for reference)

`POST /api/upload` · `POST /api/sample` · `GET /api/runs` · `GET /api/runs/<id>` · `POST /api/runs/<id>/rerun` · `POST /api/runs/<id>/recheck` ·
`GET /api/runs/<id>/export.xlsx` · `GET /api/runs/<a>/compare/<b>` · `GET|POST /api/rules` ·
`PUT|DELETE /api/rules/<id>` · `POST /api/rules/<id>/toggle` · `POST /api/rules/test` ·
`GET /api/rules/export.json` · `POST /api/rules/import` · `GET /api/rules/versions` · `PATCH /api/flags/<id>` ·
`POST /api/files/<id>/mapping` · `GET /api/ai/status` · `POST /api/ai/draft-rule` ·
`POST /api/ai/explain` · `POST /api/ai/summary`

### Project layout

```
app/            Flask backend (engine, validator, exporter, ai, db)
web/            HTML pages, CSS and JS (no build step)
config/         schema.json (columns) and starter_rules.json (10 rules)
sample_data/    fictional payroll files and the answer key
scripts/        sample data generator
tests/          acceptance tests (pytest)
data/           created at run time: SQLite database and uploaded files
```

To start fresh, stop the server and delete the `data/` folder.

## License

MIT. Dependencies: Flask (BSD-3), openpyxl (MIT), waitress (ZPL 2.1), Ollama (MIT), Phi-4-mini model (MIT). Any other Ollama model can be used with `OLLAMA_MODEL`, e.g. `qwen2.5:7b` or `mistral` (Apache 2.0).

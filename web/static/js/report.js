PS.shell("report");
const { esc, api, toast, ICON, sev, n, SEV_RANK, SEV_COLOR } = PS;

const S = { run: null, flags: [], view: "emp", sev: "", sort: { key: "severity", dir: "desc" }, labels: {}, newKeys: new Set() };
const $ = id => document.getElementById(id);
const SEVS = ["critical", "high", "medium", "advisory"];
const cap = s => s[0].toUpperCase() + s.slice(1);

async function load() {
  $("emptyIco").innerHTML = ICON.report;
  const runId = await PS.resolveRun();
  if (!runId) { $("empty").classList.remove("hidden"); return; }
  let run;
  try { run = await api(`/api/runs/${runId}`); }
  catch (e) {
    if (e.status === 404) { localStorage.removeItem("paysentry.run"); const l = await api("/api/runs/latest"); if (l.run_id) { location.href = `/report?run=${l.run_id}`; return; } }
    $("empty").classList.remove("hidden"); return;
  }
  S.run = run; S.flags = run.flags; S.labels = run.labels;
  S.newKeys = new Set(((run.diff_previous || {}).added_keys || []).map(k => k.join("|")));
  PS.setRun(run.id);
  render();
  // deep links from the dashboard: ?sev= ?rule= ?q= ?row=
  const p = new URLSearchParams(location.search);
  if (p.get("sev")) S.sev = p.get("sev");
  if (p.get("rule")) $("fRule").value = p.get("rule");
  if (p.get("q")) $("q").value = p.get("q");
  if (p.get("sev") || p.get("rule")) { S.view = "flags"; setView(); }
  renderTable();
  if (p.get("row") !== null && p.get("row") !== "") openDrawer(Number(p.get("row")));
}

function render() {
  const r = S.run, s = r.summary;
  $("report").classList.remove("hidden");
  $("title").textContent = r.file_name;
  $("meta").innerHTML = `${n(s.total)} employees checked · <b style="color:var(--crit)">${s.flagged} employees need review</b> (${s.flag_count} problem${s.flag_count === 1 ? "" : "s"} in total) · ${s.clean} clean · ${esc(r.created_at)}`;
  $("checkBtn").innerHTML = `${ICON.redo}Check again`;
  $("checkBtn").title = `Read your corrected ${r.file_name} again from where you opened it and compare. No re-upload needed.`;
  $("exportBtn").innerHTML = `${ICON.excel}Export to Excel`;
  $("exportBtn").href = `/export?run=${r.id}`;

  // banners: only what needs action
  const b = [];
  if (r.current_rule_version !== r.rule_version) {
    b.push(`<div class="banner warn"><span><b>Rules have changed</b> since this check. Re-run to apply them to the same file.</span>
      <button class="btn btn-primary btn-sm" onclick="rerun(this)">${ICON.redo}Re-run now</button></div>`);
  }
  const d = r.trigger === "recheck" ? (r.diff_first || r.diff_previous) : r.diff_previous;
  if (d && r.trigger === "recheck") {
    const still = d.from_summary.flag_count - d.cleared;
    b.push(`<div class="banner ${s.flag_count ? "info" : "ok"}"><span><b>Checked again (compared with your first check):</b>
      <span class="delta-down">${d.cleared} fixed</span> · ${still} still to fix · ${d.added ? `<span class="delta-up">${d.added} new</span>` : "0 new"}
      ${s.flag_count ? "" : " · <b>everything is clear, ready to pay.</b>"}
      ${changeLines(d.cleared_list, "Fixed", "delta-down", d.cleared)}${changeLines(d.added_list, "Still wrong", "delta-up", d.added,
        " The value was changed, but the numbers in that row still do not add up. Correct the number that is actually wrong.")}</span>
      <a class="btn btn-ghost btn-sm" href="/history?a=${d.to_run}&b=${d.from_run}">See what changed</a></div>`);
  } else if (d && (d.added || d.cleared || d.rule_changes.length)) {
    b.push(`<div class="banner info"><span><b>Compared with the previous check of this file:</b>
      ${d.added ? `<span class="delta-up">+${d.added} new</span>` : "no new problems"},
      ${d.cleared ? `<span class="delta-down">−${d.cleared} cleared</span>` : "none cleared"}${ruleChangeText(d.rule_changes)}.</span>
      <a class="btn btn-ghost btn-sm" href="/history?a=${d.to_run}&b=${d.from_run}">Compare</a></div>`);
  }
  if ((s.skipped_rules || []).length) {
    const cols = [...new Set(s.skipped_rules.flatMap(x => x.missing))].map(m => esc(S.labels[m] || m));
    b.push(`<div class="banner warn"><span><b>${s.skipped_rules.length} rule${s.skipped_rules.length > 1 ? "s" : ""} skipped</b> because the file has no ${cols.join(", ")} column:
      ${s.skipped_rules.map(x => esc(x.rule_name)).join(" · ")}.</span></div>`);
  }
  if ((s.rule_errors || []).length) {
    b.push(`<div class="banner warn"><span>${s.rule_errors.map(e => `Rule "${esc(e.rule_name)}" could not run: ${esc(e.error)}`).join("<br>")}</span></div>`);
  }
  $("banners").innerHTML = b.join("");

  // filters
  const opt = (sel, items, first) => { const cur = sel.value; sel.innerHTML = `<option value="">${first}</option>` + items.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join(""); sel.value = cur; };
  const rulesSeen = [...new Map(S.flags.map(f => [f.rule_id, f.rule_name])).entries()].sort((a, b) => a[1].localeCompare(b[1]));
  opt($("fRule"), rulesSeen, "All rules");
  opt($("fDept"), (s.departments || []).map(d => [d, d]), "All departments");
  opt($("fStatus"), ["open", "investigating", "fixed", "accepted"].map(k => [k, cap(k)]), "Any status");

  // file notes
  const v = r.validation;
  const msgs = [...v.errors.map(m => ["error", m]), ...v.warnings.map(m => ["warning", m]), ...v.info.map(m => ["info", m])];
  $("valBox").classList.toggle("hidden", !msgs.length);
  $("valCount").textContent = `(${msgs.length})`;
  $("val").innerHTML = `<ul class="msgs">${msgs.map(([k, m]) => `<li class="${k}"><span class="k">${k === "warning" ? "Check" : k === "info" ? "Note" : k}</span><span>${esc(m)}</span></li>`).join("")}</ul>`;
}

// one line per fixed / new problem under the "Checked again" banner
function changeLines(list, label, cls, total, note = "") {
  if (!list || !list.length) return "";
  return `<div class="small" style="margin-top:6px">${list.map(f => `<div><b class="${cls}">${label}:</b> ${esc(f.employee_id || "")} ${esc(f.employee_name || "")}, ${esc(f.rule_name)} (${esc(f.severity)}${label === "Still wrong" ? `: file has ${esc(f.actual)}, but ${esc(f.expected)}` : ""})</div>`).join("")}${total > list.length ? `<div class="muted">and ${total - list.length} more</div>` : ""}${note ? `<div class="muted">${note}</div>` : ""}</div>`;
}

// "3 rules switched off, 1 rule edited" instead of a long list (the full list is on the Compare page)
function ruleChangeText(changes) {
  if (!changes.length) return "";
  if (changes.length <= 2) return ` (${changes.map(c => esc(c.change)).join(" · ")})`;
  const kinds = {};
  changes.forEach(c => {
    const k = /switched off/.test(c.change) ? "switched off" : /switched on/.test(c.change) ? "switched on"
      : /^Added/.test(c.change) ? "added" : /^Deleted/.test(c.change) ? "deleted" : "edited";
    kinds[k] = (kinds[k] || 0) + 1;
  });
  return " (" + Object.entries(kinds).map(([k, n]) => `${n} rule${n > 1 ? "s" : ""} ${k}`).join(", ") + ")";
}

// Chip numbers count what the table shows: employees in "By employee", problems in "Every problem".
// In "By employee" each employee is counted once, under their worst problem, so the chips add up to the total
// (6 critical problems sit with 5 employees; an employee with a critical and a high problem counts as critical).
function worstOf(rowIndex) {
  let best = "";
  S.flags.forEach(f => { if (f.row_index === rowIndex && (SEV_RANK[f.severity] || 0) > (SEV_RANK[best] || 0)) best = f.severity; });
  return best;
}
function sevCount(k) {
  if (S.view === "emp") {
    const ids = new Set(S.flags.map(f => f.row_index));
    return k ? [...ids].filter(i => worstOf(i) === k).length : ids.size;
  }
  return S.flags.filter(f => !k || f.severity === k).length;
}
function renderChips() {
  const unit = S.view === "emp" ? "employees" : "problems";
  const chip = (k, label, color) => { const c = sevCount(k);
    return `<button class="chip ${S.sev === k ? "on" : ""}" data-sev="${k}" title="${c} ${k || "flagged"} ${unit}">${color ? `<i style="background:${color}"></i>` : ""}${label} <b>${c}</b></button>`; };
  $("sevChips").innerHTML = chip("", S.view === "emp" ? "All employees" : "All problems") + SEVS.filter(k => sevCount(k)).map(k => chip(k, cap(k), SEV_COLOR[k])).join("");
  $("sevChips").querySelectorAll("[data-sev]").forEach(c => c.onclick = () => { S.sev = c.dataset.sev; renderTable(); });
}

function filtered() {
  const q = $("q").value.trim().toLowerCase();
  const fr = $("fRule").value, fd = $("fDept").value, fst = $("fStatus").value, fs = S.sev;
  $("clearF").classList.toggle("hidden", !(q || fr || fd || fst || fs));
  return S.flags.filter(f =>
    (!q || `${f.employee_id} ${f.employee_name}`.toLowerCase().includes(q)) &&
    (!fr || f.rule_id === fr) && (!fd || f.department === fd) && (!fst || f.status === fst) &&
    (!fs || (S.view === "emp" ? worstOf(f.row_index) === fs : f.severity === fs)));
}

function cmp(a, b, key) {
  const get = {
    row: f => f.row_number, employee: f => f.employee_id || "", department: f => f.department || "",
    rule: f => f.rule_name, field: f => f.field || "", actual: f => (f.actual_value ?? Number.NEGATIVE_INFINITY),
    severity: f => SEV_RANK[f.severity] || 0, status: f => f.status, flags: g => g.length,
  }[key] || (f => f.row_number);
  const x = get(a), y = get(b);
  return x < y ? -1 : x > y ? 1 : 0;
}

function th(key, label) {
  const s = S.sort;
  const cls = s.key === key ? s.dir : "";
  return `<th class="sort ${cls}" data-sort="${key}">${label}<span class="arr">${cls === "asc" ? "▲" : cls === "desc" ? "▼" : "↕"}</span></th>`;
}

const empCell = f => `<td class="emp"><b>${esc(f.employee_name || "—")}</b><span>${esc(f.employee_id || "")} · row ${f.row_number}</span></td>`;
const empty = cols => `<tr><td colspan="${cols}" class="muted" style="text-align:center;padding:48px">${S.flags.length
  ? "Nothing matches these filters." : "<b style=\"color:var(--ok)\">All clear.</b> Every employee passed every active rule. Ready to pay."}</td></tr>`;

function renderTable() {
  renderChips();
  const rows = filtered();
  const dir = S.sort.dir === "asc" ? 1 : -1;
  const tbl = $("tbl");
  if (S.view === "flags") {
    rows.sort((a, b) => dir * cmp(a, b, S.sort.key) || a.row_number - b.row_number);
    $("count").textContent = `${rows.length} problem${rows.length === 1 ? "" : "s"} · ${new Set(rows.map(f => f.row_index)).size} employees`;
    tbl.innerHTML = `<thead><tr>${th("employee", "Employee")}${th("rule", "Problem")}
      ${th("actual", "Value in file")}<th>Should be</th>${th("severity", "Severity")}${th("status", "Status")}</tr></thead>
      <tbody>${rows.map(f => `<tr class="click" data-row="${f.row_index}">
        ${empCell(f)}
        <td><b style="font-weight:600">${esc(f.rule_name)}</b> ${S.newKeys.has(f.row_index + "|" + f.rule_id) ? '<span class="tag new">New</span>' : ""}<div class="small faint">${esc(S.labels[f.field] || f.field || "")}</div></td>
        <td class="actual">${esc(f.actual)}</td>
        <td class="expected">${esc(f.expected)}</td>
        <td>${sev(f.severity)}</td>
        <td><span class="status ${f.status}">${esc(f.status)}</span></td></tr>`).join("") || empty(6)}</tbody>`;
  } else {
    const groups = new Map();
    rows.forEach(f => { if (!groups.has(f.row_index)) groups.set(f.row_index, []); groups.get(f.row_index).push(f); });
    const list = [...groups.values()];
    const key = S.sort.key;
    list.sort((a, b) => {
      if (key === "severity") return dir * (Math.max(...a.map(f => SEV_RANK[f.severity])) - Math.max(...b.map(f => SEV_RANK[f.severity]))) || b.length - a.length || a[0].row_number - b[0].row_number;
      if (key === "flags") return dir * (a.length - b.length) || a[0].row_number - b[0].row_number;
      return dir * cmp(a[0], b[0], key) || a[0].row_number - b[0].row_number;
    });
    $("count").textContent = `${list.length} employee${list.length === 1 ? "" : "s"} · ${rows.length} problem${rows.length === 1 ? "" : "s"}`;
    tbl.innerHTML = `<thead><tr>${th("employee", "Employee")}${th("department", "Department")}${th("severity", "Worst")}<th>What is wrong</th><th></th></tr></thead>
      <tbody>${list.map(g => {
        g.sort((a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity]);
        const top = g[0].severity;
        return `<tr class="click" data-row="${g[0].row_index}">
          ${empCell(g[0])}
          <td class="small">${esc(g[0].department || "")}</td>
          <td>${sev(top)}</td>
          <td><div class="reasons">${g.map(f => `<div class="reason">${esc(f.rule_name)}: <b>${esc(f.actual)}</b> <span class="muted">(should be ${esc(f.expected)})</span></div>`).join("")}</div></td>
          <td><span class="btn btn-ghost btn-sm">Details</span></td></tr>`;
      }).join("") || empty(5)}</tbody>`;
  }
  tbl.querySelectorAll("th[data-sort]").forEach(h => h.onclick = () => {
    const k = h.dataset.sort;
    S.sort = { key: k, dir: S.sort.key === k && S.sort.dir === "desc" ? "asc" : "desc" };
    renderTable();
  });
  tbl.querySelectorAll("tr[data-row]").forEach(tr => tr.onclick = () => openDrawer(Number(tr.dataset.row)));
}

async function rerun(btn) {
  PS.busy(btn, true, "Re-running…");
  try {
    const res = await api(`/api/runs/${S.run.id}/rerun`, { method: "POST" });
    if (!res.ok) throw new Error("The file could not be re-checked.");
    location.href = `/report?run=${res.run_id}`;
  } catch (e) { toast(e.message, { error: true }); PS.busy(btn, false); }
}
window.rerun = rerun;

// ---------------- drawer
async function openDrawer(rowIndex) {
  const d = await api(`/api/runs/${S.run.id}/row/${rowIndex}`);
  const f0 = d.flags[0] || {};
  const rec = Object.fromEntries(d.record.map(c => [c.label, c.value]));
  $("dEyebrow").textContent = `Row ${d.row_number} · ${d.flags.length} problem${d.flags.length === 1 ? "" : "s"}`;
  $("dTitle").textContent = f0.employee_name || rec["Employee name"] || "";
  $("dSub").textContent = [f0.employee_id || rec["Employee ID"], f0.department || rec["Department"]].filter(Boolean).join(" · ");
  $("dBody").innerHTML = `
    ${d.flags.length ? d.flags.sort((a, b) => SEV_RANK[b.severity] - SEV_RANK[a.severity]).map(f => `
      <div class="flagcard ${f.severity}">
        <div class="row">${sev(f.severity)}<b>${esc(f.rule_name)}</b></div>
        <div class="av"><div><span class="small muted">${esc(S.labels[f.field] || f.field)} in file</span><br><b style="color:var(--crit)">${esc(f.actual)}</b></div>
          <div><span class="small muted">Should be</span><br><b>${esc(f.expected)}</b></div></div>
        <div class="small muted">${esc(f.message)}</div>
        <div class="row" style="margin-top:10px">
          <select class="input sm" style="width:auto" data-flag="${f.id}" data-k="status" title="Review status">
            ${["open", "investigating", "fixed", "accepted"].map(s => `<option value="${s}" ${s === f.status ? "selected" : ""}>${cap(s)}</option>`).join("")}
          </select>
          <input class="input sm" style="flex:1" placeholder="Add a note" value="${esc(f.note)}" data-flag="${f.id}" data-k="note">
        </div>
      </div>`).join("") : '<div class="banner ok"><span>This row is clean.</span></div>'}
    <div class="card brief" style="margin:18px 0;box-shadow:none">
      <div class="card-h"><h3>Explain in plain English</h3><button class="btn btn-soft btn-sm" id="explainBtn">${ICON.spark}Explain</button></div>
      <div class="card-b"><p id="explain" class="muted small">Uses the local AI when it is running.</p><div class="src" id="explainSrc"></div></div>
    </div>
    <details class="box"><summary>Full payroll record</summary>
      <div><div class="rec">${d.record.map(c => `<div class="${c.flagged ? "bad" : ""}"><span>${esc(c.label)}</span><b>${esc(c.value)}</b></div>`).join("")}</div></div></details>`;
  $("dClose").innerHTML = ICON.x;
  $("drawer").classList.add("open"); $("scrim").classList.add("open");

  $("dBody").querySelectorAll("[data-flag]").forEach(el => el.addEventListener("change", async () => {
    const body = { [el.dataset.k]: el.value };
    try {
      const upd = await api(`/api/flags/${el.dataset.flag}`, { method: "PATCH", body });
      const f = S.flags.find(x => x.id === upd.id); Object.assign(f, upd);
      renderTable(); toast("Saved");
    } catch (e) { toast(e.message, { error: true }); }
  }));
  $("explainBtn").onclick = async () => {
    const btn = $("explainBtn"); PS.busy(btn, true, "Thinking…");
    try {
      const out = await api("/api/ai/explain", { method: "POST", body: { run_id: S.run.id, row_index: rowIndex } });
      $("explain").textContent = out.text; $("explain").className = ""; $("explainSrc").textContent = out.source;
    } catch (e) { toast(e.message, { error: true }); }
    PS.busy(btn, false);
  };
}
function closeDrawer() { $("drawer").classList.remove("open"); $("scrim").classList.remove("open"); }
$("scrim").onclick = closeDrawer; $("dClose").onclick = closeDrawer;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeDrawer(); });

// ---------------- wiring
function setView() { $("viewSeg").querySelectorAll("button").forEach(x => x.classList.toggle("on", x.dataset.v === S.view)); }
["q", "fRule", "fDept", "fStatus"].forEach(id => $(id).addEventListener("input", renderTable));
$("clearF").onclick = () => { ["q", "fRule", "fDept", "fStatus"].forEach(id => $(id).value = ""); S.sev = ""; renderTable(); };
$("viewSeg").querySelectorAll("button").forEach(b => b.onclick = () => { S.view = b.dataset.v; setView(); renderTable(); });
$("checkBtn").onclick = () => PS.checkAgain(S.run, $("checkBtn"));
load();

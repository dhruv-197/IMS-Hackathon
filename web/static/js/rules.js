PS.shell("rules");
const { esc, api, toast, ICON, sev, n } = PS;
const $ = id => document.getElementById(id);

const S = { rules: [], schema: null, run: null, version: 0, editing: null, severity: "medium", previewTimer: null };

const EXAMPLES = [
  'Flag overtime above 70 hours as advisory, message "Check overtime approval."',
  "Net pay must be at least 10000",
  "Allowances more than 60% of basic pay, high",
  "Leave balance below -5 is critical",
];

async function init() {
  $("addBtn").innerHTML = `${ICON.plus}Add rule`;
  $("previewBtn").innerHTML = `${ICON.eye}Preview rule`;
  $("aiIco").innerHTML = ICON.spark;
  S.schema = await api("/api/schema");
  $("fField").innerHTML = S.schema.fields.map(f => `<option value="${f.name}">${esc(f.label)}</option>`).join("");
  $("fOp").innerHTML = Object.entries(S.schema.operators).map(([k, v]) => `<option value="${esc(k)}">${esc(v)}</option>`).join("");
  $("colChips").innerHTML = S.schema.fields.filter(f => f.type === "number").map(f => `<button type="button" data-col="${f.name}">${f.name}</button>`).join("");
  $("examples").innerHTML = EXAMPLES.map(e => `<button type="button" data-ex="${esc(e)}">${esc(e.length > 46 ? e.slice(0, 44) + "…" : e)}</button>`).join("");
  $("examples").querySelectorAll("[data-ex]").forEach(b => b.onclick = () => { $("aiText").value = b.dataset.ex; draft(); });
  $("colChips").querySelectorAll("[data-col]").forEach(b => b.onclick = () => insertCol(b.dataset.col));
  try {
    const runId = await PS.resolveRun();
    if (runId) S.run = await api(`/api/runs/${runId}`);
  } catch (_) { S.run = null; }
  await refresh();
}

async function refresh() {
  const res = await api("/api/rules");
  S.rules = res.rules; S.version = res.version;
  renderList(); renderBanner();
  const sample = S.rules.find(r => r.id === "R04") || S.rules[0];
  if (sample) {
    const { description, ...plain } = sample;
    $("jsonSample").textContent = JSON.stringify(plain, null, 2);
  }
}

function hitsFor(id) {
  if (!S.run) return null;
  const x = S.run.summary.by_rule.find(b => b.rule_id === id);
  return x ? x.flags : 0;
}

function renderList() {
  const of = $("originFilter").value;
  const list = S.rules.filter(r => !of || (of === "Custom" ? !["IMS starter", "PaySentry"].includes(r.origin) : r.origin === of));
  const active = S.rules.filter(r => r.active).length;
  $("listTitle").innerHTML = `Rules <span class="small faint">${active} active of ${S.rules.length} · version v${S.version}</span>`;
  $("hitsNote").textContent = S.run ? `Flags shown are from run #${S.run.id}` : "";
  $("rules").innerHTML = list.map(r => {
    const h = hitsFor(r.id);
    return `<div class="rule ${r.active ? "" : "off"}">
      <label class="switch" title="${r.active ? "Switch off" : "Switch on"}"><input type="checkbox" data-toggle="${esc(r.id)}" ${r.active ? "checked" : ""}><span></span></label>
      <div>
        <div class="rname"><span class="rid">${esc(r.id)}</span>${esc(r.name)}</div>
        <div class="rdesc">${esc(r.description)}</div>
        <div class="rmeta">${sev(r.severity)}${PS.originTag(r.origin)}<span class="small faint">“${esc(r.message)}”</span></div>
      </div>
      <div class="ract">
        ${h === null ? "" : `<div class="hits" title="Flags in the last run"><b>${h}</b> flag${h === 1 ? "" : "s"}</div>`}
        <button class="btn btn-ghost btn-sm" data-edit="${esc(r.id)}">${ICON.edit}Edit</button>
        <button class="btn btn-ghost btn-sm btn-icon" data-del="${esc(r.id)}" title="Delete rule">${ICON.trash}</button>
      </div></div>`;
  }).join("") || '<div class="card-b muted">No rules in this group.</div>';
  $("rules").querySelectorAll("[data-toggle]").forEach(el => el.onchange = () => toggle(el.dataset.toggle, el.checked));
  $("rules").querySelectorAll("[data-edit]").forEach(el => el.onclick = () => openEditor(S.rules.find(r => r.id === el.dataset.edit)));
  $("rules").querySelectorAll("[data-del]").forEach(el => el.onclick = () => del(el.dataset.del));
}

function renderBanner() {
  const b = $("runBanner");
  if (!S.run) { b.innerHTML = `<div class="banner info"><span>No file has been checked yet. Upload a file (or run the sample) to preview rules on real rows.</span><a class="btn btn-primary btn-sm" href="/upload">Upload</a></div>`; return; }
  const stale = S.run.rule_version !== S.version;
  b.innerHTML = `<div class="banner ${stale ? "warn" : "ok"}"><span>${stale
    ? `<b>Rules changed since the last run</b> (v${S.run.rule_version} → v${S.version}). Re-run <b>${esc(S.run.file_name)}</b> to see the effect.`
    : `Current file: <b>${esc(S.run.file_name)}</b> (run #${S.run.id}, ${n(S.run.summary.total)} rows, ${S.run.summary.flagged} flagged). Rule previews use this file.`}</span>
    <button class="btn ${stale ? "btn-primary" : "btn-ghost"} btn-sm" id="rerunBtn">${ICON.redo}Re-run this file</button></div>`;
  $("rerunBtn").onclick = () => rerun($("rerunBtn"));
}

async function rerun(btn) {
  if (!S.run) return;
  PS.busy(btn, true, "Re-running…");
  try {
    const res = await api(`/api/runs/${S.run.id}/rerun`, { method: "POST" });
    location.href = `/report?run=${res.run_id}`;
  } catch (e) { toast(e.message, { error: true }); PS.busy(btn, false); }
}

function savedToast(msg) {
  toast(msg, S.run ? { action: { label: "Re-run file now", run: () => rerun(null) } } : {});
}

async function toggle(id, on) {
  try {
    await api(`/api/rules/${id}/toggle`, { method: "POST", body: { active: on } });
    await refresh();
    savedToast(`${id} switched ${on ? "on" : "off"}.`);
  } catch (e) { toast(e.message, { error: true }); }
}

async function del(id) {
  const r = S.rules.find(x => x.id === id);
  if (!confirm(`Delete rule ${id} "${r.name}"? You can switch it off instead to keep it for later.`)) return;
  try { await api(`/api/rules/${id}`, { method: "DELETE" }); await refresh(); savedToast(`Deleted ${id}.`); }
  catch (e) { toast(e.message, { error: true }); }
}

// ---------------------------------------------------------------- editor
function openEditor(rule) {
  S.editing = rule ? rule.id : null;
  $("mTitle").textContent = rule ? `Edit rule ${rule.id}` : "Add rule";
  $("mSub").textContent = rule ? PS.esc(rule.origin || "") : "New rules get an ID like U01";
  const c = (rule && rule.condition) || { type: "compare", field: "overtime_hours", operator: ">", value: "" };
  fill({ name: rule ? rule.name : "", severity: rule ? rule.severity : "medium", message: rule ? rule.message : "", active: rule ? rule.active : true, condition: c });
  $("aiText").value = "";
  $("formErr").textContent = "";
  $("preview").innerHTML = emptyPreview();
  $("modal").classList.remove("hidden");
  setTimeout(() => (rule ? $("fName") : $("aiText")).focus(), 50);
  if (rule) schedulePreview(0);
}

function fill(r) {
  const c = r.condition || {};
  $("fName").value = r.name || "";
  $("fType").value = c.type || "compare";
  $("fField").value = c.field || S.schema.fields[0].name;
  $("fOp").value = c.operator || ">";
  $("fValue").value = c.value ?? "";
  $("fTol").value = c.tolerance ?? 0;
  $("fMin").value = c.min ?? ""; $("fMax").value = c.max ?? "";
  $("fPattern").value = c.pattern ?? "";
  $("fExpr").value = c.expression ?? ""; $("fExpected").value = c.expected ?? "";
  $("fMsg").value = r.message || "";
  $("fActive").checked = r.active !== false;
  setSev(r.severity || "medium");
  syncType();
}

function setSev(s) { S.severity = s; $("fSev").querySelectorAll("button").forEach(b => b.classList.toggle("on", b.dataset.s === s)); }

function syncType() {
  const t = $("fType").value;
  $("wCompare").classList.toggle("hidden", t !== "compare");
  $("wRange").classList.toggle("hidden", t !== "range");
  $("wPattern").classList.toggle("hidden", t !== "pattern");
  $("wFormula").classList.toggle("hidden", t !== "formula");
  $("wTol").style.visibility = ["=", "!="].includes($("fOp").value) ? "visible" : "hidden";
  $("colChips").classList.toggle("hidden", !["compare", "range", "formula"].includes(t));
  $("fField").previousElementSibling.textContent = t === "formula" ? "Column shown as “actual” (optional)" : "Column";
  sentence();
}

function collect() {
  const t = $("fType").value;
  const c = { type: t };
  if (t !== "formula" || $("fField").value) c.field = $("fField").value;
  if (t === "compare") { c.operator = $("fOp").value; c.value = $("fValue").value.trim(); c.tolerance = Number($("fTol").value || 0); }
  if (t === "range") { c.min = $("fMin").value.trim(); c.max = $("fMax").value.trim(); }
  if (t === "pattern") c.pattern = $("fPattern").value.trim();
  if (t === "formula") { c.expression = $("fExpr").value.trim(); c.expected = $("fExpected").value.trim(); }
  const rule = { name: $("fName").value.trim(), severity: S.severity, message: $("fMsg").value.trim(), active: $("fActive").checked, condition: c };
  if (S.editing) rule.id = S.editing;
  return rule;
}

function label(f) { const x = S.schema.fields.find(y => y.name === f); return x ? x.label : f; }
function pretty(expr) { let s = String(expr || "…"); S.schema.fields.forEach(f => { s = s.replace(new RegExp(`\\b${f.name}\\b`, "g"), f.label); }); return s; }

function sentence() {
  const r = collect(), c = r.condition;
  let s = "";
  if (c.type === "compare") {
    s = `Flag when <b>${esc(label(c.field))}</b> ${esc(S.schema.operators[c.operator])} <b>${esc(pretty(c.value))}</b>`;
    if (["=", "!="].includes(c.operator) && c.tolerance) s += ` (by more than ${c.tolerance})`;
  } else if (c.type === "range") s = `Flag when <b>${esc(label(c.field))}</b> is outside <b>${esc(c.min || "−∞")}</b> to <b>${esc(c.max || "∞")}</b>`;
  else if (c.type === "duplicate") s = `Flag when the same <b>${esc(label(c.field))}</b> appears more than once`;
  else if (c.type === "blank") s = `Flag when <b>${esc(label(c.field))}</b> is blank`;
  else if (c.type === "pattern") s = `Flag when <b>${esc(label(c.field))}</b> does not match <b class="mono">${esc(c.pattern || "…")}</b>`;
  else s = `Flag when <b>${esc(pretty(c.expression))}</b>`;
  $("sentence").innerHTML = `${s}${r.message ? `<div class="small muted" style="margin-top:4px">Reviewer sees “${esc(r.message)}”</div>` : ""}`;
}

function insertCol(col) {
  const t = $("fType").value;
  const el = t === "formula" ? $("fExpr") : t === "range" ? (document.activeElement === $("fMin") ? $("fMin") : $("fMax")) : $("fValue");
  const pos = el.selectionStart ?? el.value.length;
  el.value = el.value.slice(0, pos) + col + el.value.slice(pos);
  el.focus(); onChange();
}

function emptyPreview() {
  return `<div class="preview-empty">${ICON.eye}<p>${S.run ? `See which rows of <b>${esc(S.run.file_name)}</b> this rule would flag, before you save it.` : "Upload a file first to preview rules on real rows."}</p></div>`;
}

function schedulePreview(ms = 450) { clearTimeout(S.previewTimer); S.previewTimer = setTimeout(preview, ms); }

async function preview() {
  if (!S.run) { $("preview").innerHTML = emptyPreview(); return; }
  const rule = collect();
  if (!rule.name) rule.name = "Draft rule";
  try {
    const p = await api("/api/rules/test", { method: "POST", body: { rule, run_id: S.run.id } });
    $("formErr").textContent = "";
    const editStats = S.editing && p.previously_flagged_by_this_rule !== null
      ? `<div class="small muted" style="margin:-6px 0 12px">Compared with the saved version: <span class="delta-up">+${p.would_add} row${p.would_add === 1 ? "" : "s"}</span>, <span class="delta-down">−${p.would_clear} cleared</span>.</div>` : "";
    $("preview").innerHTML = `
      <h3 style="margin-top:6px">${esc(p.file_name)}</h3>
      <div class="pv-stats">
        <div><b>${p.rows_flagged}</b><span>of ${n(p.total_rows)} rows would be flagged</span></div>
        <div class="hl"><b>${p.new_to_queue}</b><span>new to the review queue</span></div>
        <div><b>${p.already_in_queue}</b><span>already flagged by other rules</span></div>
      </div>${editStats}
      ${p.flags.length ? `<div class="table-wrap" style="max-height:330px;overflow-y:auto;border:1px solid var(--line);border-radius:8px;background:#fff">
        <table class="t"><thead><tr><th>Row</th><th>Employee</th><th>Actual</th><th>Expected</th><th></th></tr></thead><tbody>
        ${p.flags.map(f => `<tr><td class="num">${f.row_number}</td><td class="emp"><b>${esc(f.employee_id || "")}</b><span>${esc(f.employee_name || "")}</span></td>
          <td class="actual">${esc(f.actual)}</td><td class="expected">${esc(f.expected)}</td>
          <td>${f.new_to_queue ? '<span class="tag new">New</span>' : '<span class="tag">In queue</span>'}</td></tr>`).join("")}
        </tbody></table></div>${p.flag_count > p.flags.length ? `<div class="small faint" style="margin-top:6px">Showing first ${p.flags.length} of ${p.flag_count}.</div>` : ""}`
        : `<div class="banner ok" style="margin-top:6px"><span>No rows in this file would be flagged. Every row passes this rule.</span></div>`}`;
  } catch (e) {
    $("formErr").textContent = e.message;
    $("preview").innerHTML = `<div class="banner warn" style="margin-top:10px"><span>${esc(e.message)}</span></div>`;
  }
}

async function save() {
  const rule = collect();
  const btn = $("saveBtn");
  PS.busy(btn, true, "Saving…");
  try {
    const res = S.editing
      ? await api(`/api/rules/${S.editing}`, { method: "PUT", body: rule })
      : await api("/api/rules", { method: "POST", body: rule });
    $("modal").classList.add("hidden");
    await refresh();
    savedToast(res.unchanged ? "No changes to save." : `Saved ${res.rule.id} “${res.rule.name}” as rule version v${res.version}.`);
  } catch (e) { $("formErr").textContent = e.message; }
  PS.busy(btn, false);
}

async function draft() {
  const text = $("aiText").value.trim();
  if (!text) { $("aiText").focus(); return; }
  const btn = $("aiBtn");
  PS.busy(btn, true);
  try {
    const out = await api("/api/ai/draft-rule", { method: "POST", body: { text } });
    fill(out.rule);
    $("aiHelp").innerHTML = `Drafted by <b>${esc(out.source)}</b>. Check each field, preview, then save.${out.warnings.length ? " " + esc(out.warnings.join(" ")) : ""}`;
    schedulePreview(0);
  } catch (e) { toast(e.message, { error: true }); }
  PS.busy(btn, false);
}

function onChange() { syncType(); schedulePreview(); }

// wiring
["fName", "fType", "fField", "fOp", "fValue", "fTol", "fMin", "fMax", "fPattern", "fExpr", "fExpected", "fMsg", "fActive"].forEach(id => {
  $(id).addEventListener("input", onChange); $(id).addEventListener("change", onChange);
});
$("fSev").querySelectorAll("button").forEach(b => b.onclick = () => { setSev(b.dataset.s); sentence(); });
$("addBtn").onclick = () => openEditor(null);
$("mClose").onclick = () => $("modal").classList.add("hidden");
$("modal").addEventListener("click", e => { if (e.target === $("modal")) $("modal").classList.add("hidden"); });
document.addEventListener("keydown", e => { if (e.key === "Escape") $("modal").classList.add("hidden"); });
$("previewBtn").onclick = preview;
$("saveBtn").onclick = save;
$("aiBtn").onclick = draft;
$("aiText").addEventListener("keydown", e => { if (e.key === "Enter") draft(); });
$("originFilter").onchange = renderList;
$("resetBtn").onclick = async () => {
  if (!confirm("Replace all rules with the 6 IMS starter rules and 4 PaySentry rules? Custom rules will be removed (they stay in the change log).")) return;
  await api("/api/rules/reset", { method: "POST" }); await refresh(); savedToast("Rules reset to the 10 starter rules.");
};
$("importBtn").onclick = () => $("importFile").click();
$("importFile").onchange = async () => {
  const f = $("importFile").files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  try { const r = await api("/api/rules/import", { method: "POST", body: fd }); await refresh(); savedToast(`Imported ${r.count} rules.`); }
  catch (e) { toast(e.message + (e.data && e.data.details ? " " + e.data.details.join(" ") : ""), { error: true, ms: 8000 }); }
  $("importFile").value = "";
};
init();

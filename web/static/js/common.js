/* Shared helpers for every PaySentry page: app shell (top bar + sidebar), theme, API, toasts and "check again".
   Plain JavaScript, no build step. Loaded in <head> so the saved theme applies before the page paints. */
const PS = (() => {
  const THEME_KEY = "paysentry.theme";
  try { document.documentElement.dataset.theme = localStorage.getItem(THEME_KEY) || "light"; } catch (_) {}

  const sv = (d, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;
  const ICON = {
    shield: sv('<path d="M12 3l7 3v5c0 4.6-3 8.3-7 10-4-1.7-7-5.4-7-10V6l7-3z"/><path d="M9 12l2 2 4-4"/>', 'stroke="#fff" stroke-width="2.2"'),
    dashboard: sv('<rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/><rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/>'),
    upload: sv('<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 001 1h14a1 1 0 001-1v-3"/>'),
    report: sv('<path d="M9 5H7a2 2 0 00-2 2v12a2 2 0 002 2h10a2 2 0 002-2V7a2 2 0 00-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/><path d="M9 12h6M9 16h4"/>'),
    rules: sv('<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>'),
    export: sv('<path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 20h16"/>'),
    history: sv('<path d="M3 12a9 9 0 109-9 9.7 9.7 0 00-6.7 2.8L3 8"/><path d="M3 3v5h5M12 7v5l3 3"/>'),
    sun: sv('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
    moon: sv('<path d="M21 12.8A9 9 0 1111.2 3a7 7 0 009.8 9.8z"/>'),
    menu: sv('<path d="M4 6h16M4 12h16M4 18h16"/>'),
    chevron: sv('<path d="M15 6l-6 6 6 6"/>'),
    check: sv('<path d="M5 12l5 5 9-10"/>', 'stroke-width="2.4"'),
    x: sv('<path d="M6 6l12 12M18 6L6 18"/>', 'stroke-width="2.4"'),
    alert: sv('<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>'),
    users: sv('<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0113 0"/><path d="M16 4.5a3.5 3.5 0 010 7M21.5 20a6.5 6.5 0 00-4-6"/>'),
    flag: sv('<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>'),
    excel: sv('<path d="M14 3H6a1 1 0 00-1 1v16a1 1 0 001 1h12a1 1 0 001-1V8z"/><path d="M14 3v5h5M9 12l4 5M13 12l-4 5"/>'),
    redo: sv('<path d="M20 11a8 8 0 10-2.3 5.7"/><path d="M20 4v7h-7"/>'),
    spark: sv('<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z"/><path d="M19 17l.7 2 2 .7-2 .7-.7 2-.7-2-2-.7 2-.7z"/>'),
    eye: sv('<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>'),
    plus: sv('<path d="M12 5v14M5 12h14"/>', 'stroke-width="2.4"'),
    edit: sv('<path d="M4 20h4L19 9l-4-4L4 16z"/>'),
    trash: sv('<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>'),
    file: sv('<path d="M14 3H6a1 1 0 00-1 1v16a1 1 0 001 1h12a1 1 0 001-1V8z"/><path d="M14 3v5h5"/>'),
    download: sv('<path d="M12 4v11M7 10l5 5 5-5"/><path d="M5 20h14"/>'),
    columns: sv('<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/>'),
    arrow: sv('<path d="M5 12h14M13 6l6 6-6 6"/>'),
  };

  const NAV = [
    ["upload", "/upload", "Upload"],
    ["dashboard", "/dashboard", "Dashboard"],
    ["report", "/report", "Report"],
    ["rules", "/rules", "Rules"],
    ["export", "/export", "Export"],
    ["history", "/history", "History"],
  ];

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function api(path, opts = {}) {
    const o = { ...opts, headers: { ...(opts.headers || {}) } };
    if (o.body && !(o.body instanceof FormData) && typeof o.body !== "string") {
      o.body = JSON.stringify(o.body);
      o.headers["Content-Type"] = "application/json";
    }
    const res = await fetch(path, o);
    let data = null;
    try { data = await res.json(); } catch (_) { /* not json */ }
    if (!res.ok && !(data && data.validation)) {
      const e = new Error((data && data.error) || `Request failed (${res.status})`);
      e.data = data; e.status = res.status;
      throw e;
    }
    return data;
  }

  function toast(msg, opts = {}) {
    let box = document.querySelector(".toasts");
    if (!box) { box = document.createElement("div"); box.className = "toasts"; document.body.appendChild(box); }
    const t = document.createElement("div");
    t.className = "toast" + (opts.error ? " err" : "");
    t.innerHTML = `<span>${esc(msg)}</span>`;
    if (opts.action) {
      const b = document.createElement("button");
      b.className = "btn"; b.textContent = opts.action.label;
      b.onclick = () => { t.remove(); opts.action.run(); };
      t.appendChild(b);
    }
    box.appendChild(t);
    setTimeout(() => t.remove(), opts.ms || (opts.action ? 9000 : 3800));
  }

  const runKey = "paysentry.run";
  function currentRun() { try { return Number(localStorage.getItem(runKey)) || null; } catch (_) { return null; } }
  function setRun(id) { try { localStorage.setItem(runKey, String(id)); } catch (_) {} }
  async function resolveRun() {
    const q = Number(new URLSearchParams(location.search).get("run"));
    if (q) { setRun(q); return q; }
    const c = currentRun();
    const l = await api("/api/runs/latest" + (c ? `?check=${c}` : ""));
    if (c && l.check_exists) return c;          // remembered run still exists
    if (l.run_id) setRun(l.run_id);
    else { try { localStorage.removeItem(runKey); } catch (_) {} }
    return l.run_id;
  }

  function sev(s) { return `<span class="sev ${esc(s)}">${esc(s)}</span>`; }
  function originTag(o) {
    const cls = o === "IMS starter" ? "ims" : o === "PaySentry" ? "ps" : "custom";
    return `<span class="tag ${cls}">${esc(o || "Custom")}</span>`;
  }
  function n(v) { return Number(v || 0).toLocaleString("en-IN"); }
  const SEV_RANK = { critical: 4, high: 3, medium: 2, advisory: 1 };
  const SEV_COLOR = { critical: "#ef4444", high: "#f97316", medium: "#eab308", advisory: "#06b6d4" };

  // ------------------------------------------------------------------ theme
  function setTheme(t) {
    document.documentElement.dataset.theme = t;
    try { localStorage.setItem(THEME_KEY, t); } catch (_) {}
    const b = document.getElementById("themeBtn");
    if (b) { b.innerHTML = t === "dark" ? ICON.sun : ICON.moon; b.title = t === "dark" ? "Switch to light mode" : "Switch to dark mode"; }
  }

  // ------------------------------------------------------------------ shell
  function shell(active) {
    document.body.classList.add("shell");
    try { if (localStorage.getItem("paysentry.side") === "mini") document.body.classList.add("side-mini"); } catch (_) {}

    const top = document.createElement("header");
    top.className = "topbar";
    top.innerHTML = `
      <button class="iconbtn menu-btn" id="menuBtn" aria-label="Menu">${ICON.menu}</button>
      <a class="brand" href="/"><span class="mark">${ICON.shield}</span><span><b>PaySentry</b><small>Payroll anomaly detector</small></span></a>
      <span class="spacer"></span>
      <span class="pill" id="aiPill" title="Checking local AI…"><span class="dot"></span><span class="lbl">AI: checking</span></span>
      <button class="iconbtn" id="themeBtn" aria-label="Toggle dark mode"></button>`;
    const side = document.createElement("aside");
    side.className = "sidebar";
    side.innerHTML = `
      <div class="navlbl">Menu</div>
      <nav>${NAV.map(([k, href, label]) => `<a href="${href}" class="${k === active ? "active" : ""}" title="${label}" data-nav="${k}">${ICON[k]}<span>${label}</span></a>`).join("")}</nav>
      <div class="side-foot"><b>Fictional sample data</b>Runs on this computer. Open source.</div>
      <button class="collapse" id="collapseBtn">${ICON.chevron}<span>Collapse</span></button>`;
    const scrim = document.createElement("div");
    scrim.className = "side-scrim";
    document.body.prepend(scrim);
    document.body.prepend(side);
    document.body.prepend(top);

    setTheme(document.documentElement.dataset.theme || "light");
    document.getElementById("themeBtn").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
    document.getElementById("menuBtn").onclick = () => document.body.classList.toggle("side-open");
    scrim.onclick = () => document.body.classList.remove("side-open");
    document.getElementById("collapseBtn").onclick = () => {
      const mini = document.body.classList.toggle("side-mini");
      try { localStorage.setItem("paysentry.side", mini ? "mini" : ""); } catch (_) {}
    };
    aiStatus();
  }

  let _ai = null;
  async function aiStatus() {
    const pill = document.getElementById("aiPill");
    try {
      _ai = await api("/api/ai/status");
      if (!pill) return _ai;
      const lbl = pill.querySelector(".lbl");
      if (_ai.model_ready) {
        pill.className = "pill on";
        lbl.textContent = `AI ready · ${_ai.model.replace(/:latest$/, "")}`;
        pill.title = `Local AI is connected (Ollama, model ${_ai.model}). Used for rule drafting, explanations and the briefing.`;
      } else if (_ai.online) {
        pill.className = "pill warn";
        lbl.textContent = "AI: model missing";
        pill.title = _ai.hint;
      } else {
        pill.className = "pill";
        lbl.textContent = "AI offline";
        pill.title = "Ollama is not running. Everything still works; AI helpers use offline versions.";
      }
    } catch (_) { /* ignore */ }
    return _ai;
  }

  // ------------------------------------------------------------------ check again
  // The browser remembers where each file was opened from (a file handle kept in IndexedDB), so after the
  // payroll team corrects the file, "Check again" reads the new version from the same place: no re-upload.
  const fileStore = (() => {
    const openDb = () => new Promise((res, rej) => {
      const r = indexedDB.open("paysentry", 1);
      r.onupgradeneeded = () => r.result.createObjectStore("files");
      r.onsuccess = () => res(r.result); r.onerror = () => rej(r.error);
    });
    async function tx(mode, fn) {
      const db = await openDb();
      return new Promise((res, rej) => {
        const t = db.transaction("files", mode);
        const req = fn(t.objectStore("files"));
        t.oncomplete = () => res(req ? req.result : undefined); t.onerror = () => rej(t.error);
      });
    }
    return {
      put: (name, h) => tx("readwrite", st => st.put(h, name)).catch(() => {}),
      get: name => tx("readonly", st => st.get(name)).catch(() => null),
    };
  })();
  const canRemember = "showOpenFilePicker" in window;
  const ACCEPT = ".csv,.xlsx,.xlsm,.txt";

  // Choose a file. Returns {file, handle}; handle is null in browsers that cannot remember files.
  async function pickFile() {
    if (canRemember) {
      try {
        const [handle] = await window.showOpenFilePicker({ multiple: false, types: [{ description: "Payroll file (CSV or Excel)",
          accept: { "text/csv": [".csv", ".txt"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx", ".xlsm"] } }] });
        const file = await handle.getFile();
        await fileStore.put(file.name, handle);
        return { file, handle };
      } catch (e) { if (e.name === "AbortError") return null; }
    }
    return new Promise(res => {
      const i = document.createElement("input");
      i.type = "file"; i.accept = ACCEPT;
      i.onchange = () => res(i.files[0] ? { file: i.files[0], handle: null } : null);
      i.click();
    });
  }

  // Remember a dropped file's location (Chrome / Edge). Call synchronously inside the drop handler.
  function rememberDrop(ev) {
    const it = ev.dataTransfer && ev.dataTransfer.items && ev.dataTransfer.items[0];
    if (!it || !it.getAsFileSystemHandle) return;
    it.getAsFileSystemHandle().then(h => { if (h && h.kind === "file") fileStore.put(h.name, h); }).catch(() => {});
  }

  async function latestFile(name) {
    const h = await fileStore.get(name);
    if (!h) return null;
    try {
      let p = await h.queryPermission({ mode: "read" });
      if (p !== "granted") p = await h.requestPermission({ mode: "read" });
      return p === "granted" ? await h.getFile() : null;
    } catch (_) { return null; }
  }

  // run: {id, file_name}. Reads the corrected file, checks it, opens the new report.
  async function checkAgain(run, btn) {
    busy(btn, true, "Checking…");
    try {
      // always read the user's own (corrected) file: from where it was opened, or chosen once
      let file = await latestFile(run.file_name);
      if (!file) {
        toast(`Choose your corrected ${run.file_name}. PaySentry will remember where it is for next time.`);
        const picked = await pickFile();
        if (!picked) { busy(btn, false); return; }
        file = picked.file;
        if (picked.handle) await fileStore.put(run.file_name, picked.handle);
      }
      const fd = new FormData();
      if (file) fd.append("file", file, run.file_name);
      const res = await fetch(`/api/runs/${run.id}/recheck`, { method: "POST", body: fd });
      const data = await res.json().catch(() => ({}));
      if (data.ok) { setRun(data.run_id); location.href = `/report?run=${data.run_id}`; return; }
      const why = data.validation ? (data.validation.errors[0] || "it could not be read.") : (data.error || `Request failed (${res.status})`);
      throw new Error(data.validation ? `The corrected file has a problem: ${why} Open Upload to fix it.` : why);
    } catch (e) { toast(e.message, { error: true }); busy(btn, false); }
  }

  function download(url) {
    const a = document.createElement("a");
    a.href = url; a.download = "";
    document.body.appendChild(a); a.click(); a.remove();
  }

  function busy(btn, on, text) {
    if (!btn) return;
    if (on) { btn.dataset.html = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spinner${btn.classList.contains("btn-primary") || btn.classList.contains("btn-navy") ? "" : " dark"}"></span>${text ? esc(text) : ""}`; }
    else { btn.disabled = false; if (btn.dataset.html) btn.innerHTML = btn.dataset.html; }
  }

  return { ICON, esc, api, toast, currentRun, setRun, resolveRun, sev, originTag, n, shell, aiStatus, download, busy, pickFile, rememberDrop, checkAgain, SEV_RANK, SEV_COLOR };
})();

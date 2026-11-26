// Program summary: every task the user can see, rolled up for a customer executive (see ext/program.py).
(function () {
  "use strict";
  MMX.nav.push({sec: "Migrate", href: "#/program", key: "program", label: "Program summary"});

  const q = s => document.querySelector(s);
  const n0 = v => Math.round(Number(v) || 0).toLocaleString("en-US");
  const money = v => { v = Number(v) || 0; const a = Math.abs(v), s = v < 0 ? "-" : "";
    return a >= 1e6 ? `${s}$${(a / 1e6).toFixed(2)}M` : `${s}$${Math.round(a).toLocaleString("en-US")}`; };
  const fmin = m => { m = Number(m) || 0; return m < 1 ? `${Math.round(m * 60)} s` : m < 90 ? `${m.toFixed(1)} min` : `${(m / 60).toFixed(1)} h`; };
  const STATUS = {complete: ["Complete", "ok"], live: ["Live on CockroachDB", "ok"], running: ["Running", "run"], blocked: ["Blocked", "bad"],
                  waiting: ["Waiting for a decision", "warn"], "in-progress": ["In progress", "run"], "not-started": ["Not started", ""]};
  const PLAN_STATUS = {done: ["Done", "ok"], "in-progress": ["In progress", "run"], "not-started": ["Planned", ""]};
  const OWNERS = {crl: "Cockroach Labs", dba: "Customer DBA", app: "Customer application team"};
  const pill = (txt, cls) => `<span class="chip ${cls || ""}">${esc(txt)}</span>`;
  const TABS = [["summary", "Executive summary"], ["cost", "Cost and payback"], ["plan", "Project plan"]];
  let saveTimer = null;

  MMX.pages.program = async (arg) => {
    const tab = TABS.some(t => t[0] === arg) ? arg : "summary";
    view.innerHTML = `<div class="head"><div><h1>Program summary</h1><p id="pgSub">Every migration task you can see, rolled up for a customer executive.</p></div>
      <div style="display:flex;gap:8px;flex-wrap:wrap"><a class="btn" href="/api/x/program/report?inline=1" target="_blank" rel="noopener" title="Opens the report in a new tab; print it or save it as PDF from there">Printable view</a>
      <a class="btn primary" href="/api/x/program/report" download>Download report</a></div></div>
      <div class="tabs">${TABS.map(([k, l]) => `<a class="${k === tab ? "on" : ""}" href="#/program/${k}">${l}</a>`).join("")}</div>
      <div id="pgBody"><div class="empty">Loading…</div></div>`;
    let d, brand = null;
    try {
      [d, brand] = await Promise.all([api("/api/x/program/summary"), api("/api/x/brand").catch(() => null)]);
    } catch (x) { q("#pgBody").innerHTML = `<div class="err">${esc(x.message)}</div>`; return; }
    if (!location.hash.startsWith("#/program")) return;   // the user moved on while it loaded
    const cust = (brand && brand.customer) || d.customers.join(", ");
    if (cust) q("#pgSub").innerHTML = `${brand && brand.logo_data_url && /^data:image\//.test(brand.logo_data_url) ? `<img src="${esc(brand.logo_data_url)}" alt="" style="height:20px;vertical-align:middle;margin-right:8px">` : ""}${esc(cust)} · Oracle → CockroachDB · as of ${esc(d.generated)}`;
    ({summary: renderSummary, cost: renderCost, plan: renderPlan}[tab])(d);
  };

  /* ---------------- executive summary ---------------- */
  function renderSummary(d) {
    const b = q("#pgBody");
    if (!d.tasks.length) {
      b.innerHTML = `<div class="panel"><div class="pb empty">No migration tasks yet. <a href="#/tasks">Create a migration task</a> and the program summary fills in as it runs.</div></div>`;
      return;
    }
    const tiles = d.tiles.map(t => `<div class="panel" style="margin:0"><div class="pb kv stat"><div class="k">${esc(t.k)}</div><div class="v">${esc(t.v)}</div><div class="hint">${esc(t.d)}</div></div></div>`).join("");
    const rows = d.tasks.map(t => {
      if (t.error) return `<tr><td class="mono">${esc(t.name)}</td><td colspan="6" class="hint">Could not be read: ${esc(t.error)}</td></tr>`;
      const [st, cls] = STATUS[t.status] || [t.status, ""];
      const path = t.path || (t.recommended_path ? `${t.recommended_path} (recommended)` : "not decided");
      const v = t.verify;
      const val = !v ? pill("Not run yet") : pill(`${v.tables_match}/${v.tables} tables` + (v.dates ? `, ${v.dates_ok}/${v.dates} DATE columns` : ""), v.ok ? "ok" : "bad");
      const a = t.app;
      const app = !a ? `<span class="hint">No application check</span>` : !a.proven ? `${n0(a.statements)} statements found, proof not run`
        : `${n0(a.match)}/${n0(a.statements)} identical` + (a.manual ? `, ${a.manual} app change${a.manual === 1 ? "" : "s"}` : "") + (a.unconverted ? `, ${a.unconverted} not converted` : "");
      const fr = t.freeze_minutes != null ? fmin(t.freeze_minutes) : t.path === "offline" ? `<span class="hint">offline window${t.estimate_minutes ? ` ≈ ${fmin(t.estimate_minutes)}` : ""}</span>` : "–";
      return `<tr><td><a href="#/task/${encodeURIComponent(t.name)}"><b>${esc(t.schema || t.name)}</b></a><div class="hint">${esc(t.name)}</div></td><td>${esc(path)}</td>
        <td>${pill(st, cls)}${["complete", "live"].includes(t.status) ? "" : `<div class="hint">${esc(t.step)} · ${t.done}/12 steps</div>`}</td>
        <td style="text-align:right">${t.rows_loaded ? n0(t.rows_loaded) : "–"}</td><td>${val}</td><td>${app}</td><td>${fr}</td></tr>`;
    }).join("");
    const findings = d.findings.length ? `<div class="tw"><table><tr><th>Finding</th><th>What it means</th><th>Objects</th><th>Tasks</th></tr>${d.findings.map(g =>
        `<tr><td><b>${esc(g.title)}</b></td><td class="hint" style="margin:0">${esc(g.message)}</td><td class="mono">${esc(g.objects.slice(0, 6).join(", ") + (g.objects.length > 6 ? ` and ${g.objects.length - 6} more` : "")) || esc(g.count + " found")}</td><td>${esc([...new Set(g.tasks)].join(", "))}</td></tr>`).join("")}</table></div>
        ${d.medium_findings ? `<p class="hint">Plus ${d.medium_findings} medium-severity finding${d.medium_findings === 1 ? "" : "s"} handled during conversion; see each task's Diagnostic tab.</p>` : ""}`
      : `<p class="hint">${d.tasks.some(t => t.diagnosed) ? "No high-severity findings." : "No findings yet: run the diagnostic on each schema."}</p>`;
    const lo = d.leftovers.length ? `<div class="tw"><table><tr><th>Object</th><th>Kind</th><th>How it is handled</th><th>Owner</th><th>Tasks</th></tr>${d.leftovers.map(g =>
        `<tr><td class="mono">${esc(g.object)}</td><td>${esc(g.kind.replace(/_/g, " "))}</td><td>${esc(g.handling)}</td><td>${pill(g.owner, g.mode === "manual" ? "warn" : "")}</td><td class="hint">${esc(g.tasks.join(", "))}</td></tr>`).join("")}</table></div>
        ${d.auto_leftovers ? `<p class="hint">${d.auto_leftovers} further item${d.auto_leftovers === 1 ? " is" : "s are"} handled automatically by the migration scripts.</p>` : ""}`
      : `<p class="hint">Nothing outstanding.</p>`;
    const dec = (d.decisions.length ? `<div class="tw"><table><tr><th>When</th><th>Step</th><th>Decision</th><th>Why</th></tr>${d.decisions.slice(0, 20).map(g =>
        `<tr><td class="hint" style="white-space:nowrap;margin:0">${esc(g.at)}</td><td>${esc(g.phase)}</td><td><b>${esc(g.text)}</b><div class="hint">${esc(g.tasks.join(", "))}</div></td><td>${esc(g.why)}</td></tr>`).join("")}</table></div>` : "")
      + (d.tuning.length ? `<h3 style="font-size:14px;margin:16px 0 6px">Performance tuning</h3><ul style="margin:0;padding-left:20px">${d.tuning.map(x =>
        `<li><b>${esc(x.text)}</b> <span class="hint">(${esc(x.where)}, ${esc(x.task)})</span></li>`).join("")}</ul>` : "")
      || `<p class="hint">No decisions recorded yet.</p>`;
    b.innerHTML = `
      <div class="callout" style="font-size:15px;margin:0 0 16px">${esc(d.narrative)}</div>
      <div class="grid" style="margin-bottom:18px">${tiles}</div>
      <div class="panel"><div class="ph"><h2>Status by schema</h2><span class="hint">${d.headline.complete} of ${d.headline.tasks} live on CockroachDB</span></div>
        <div class="tw"><table><tr><th>Schema</th><th>Path</th><th>Step</th><th style="text-align:right">Rows</th><th>Validation</th><th>Application SQL</th><th>Write freeze</th></tr>${rows}</table></div></div>
      <div class="panel"><div class="ph"><h2>Key findings</h2><span class="hint">high-severity items from the Oracle diagnostic</span></div><div class="pb">${findings}</div></div>
      <div class="panel"><div class="ph"><h2>Objects that need an owner</h2><span class="hint">what the migration tools do not move on their own</span></div><div class="pb">${lo}</div></div>
      <div class="panel"><div class="ph"><h2>Decisions taken</h2></div><div class="pb">${dec}</div></div>`;
  }

  /* ---------------- cost and payback ---------------- */
  const COST_INPUTS = [
    ["Oracle today", [["licenses", "Processor licenses", 1, "licenses_basis"], ["price", "License list price per processor ($)", 500, null, "Enterprise Edition list: $47,500"],
                      ["support_pct", "Annual support (% of license)", 1, null, "Oracle list: 22% a year"], ["other_oracle", "Other annual Oracle costs ($)", 1000, null, "options, hardware, hosting"]]],
    ["CockroachDB", [["tier", "Plan"], ["vcpus", "vCPUs", 1, "vcpus_basis"], ["rate", "Price per vCPU-hour ($)", 0.001, null, "list prices, illustrative"],
                     ["other_crdb", "Other annual CockroachDB costs ($)", 1000, null, "storage, support add-ons"]]],
    ["Migration (one time)", [["hours", "Effort (hours)", 1, "hours_basis"], ["hourly", "Rate per hour ($)", 5, null, "blended services rate"]]],
  ];
  const TIERS = {standard: ["Standard ($0.092 per vCPU-hour)", 0.092], mission: ["Mission Critical ($0.162 per vCPU-hour)", 0.162], custom: ["Custom rate", null]};

  function renderCost(d) {
    const c = d.cost, i = c.inputs, ctx = c.context;
    const field = ([k, label, step, basis, hint]) => {
      if (k === "tier") return `<div><label for="pc_tier">${label}</label><select id="pc_tier" data-k="tier">${Object.entries(TIERS).map(([v, [l]]) =>
        `<option value="${v}" ${i.tier === v ? "selected" : ""}>${esc(l)}</option>`).join("")}</select><div class="hint">list prices, illustrative</div></div>`;
      return `<div><label for="pc_${k}">${esc(label)}</label><input id="pc_${k}" data-k="${k}" type="number" min="0" step="${step}" value="${esc(i[k])}">
        <div class="hint">${esc(basis ? ctx[basis] : hint || "")}</div></div>`;
    };
    const src = ctx.sources.length ? ctx.sources.map(s => `${esc(s.database)}: Oracle ${esc(s.version)}, ${esc(s.edition)}, ${s.cpu_count} CPUs${s.rac > 1 ? ` × ${s.rac} RAC nodes` : ""}`).join("<br>")
      : "No diagnostic has run yet; the Oracle inputs below are assumptions.";
    q("#pgBody").innerHTML = `
      <div class="callout warn">Illustrative only: list prices, before discounts, taxes or hardware. Replace the inputs with the customer's contract figures; changes are saved for you and used in the downloaded report.</div>
      <div class="panel"><div class="ph"><h2>Inputs</h2><button class="btn link" id="pcReset" title="Go back to the values derived from the diagnostic and assessment">Reset to diagnostic values</button></div><div class="pb">
        <div class="kv" style="margin-bottom:12px"><div class="k">From the diagnostic</div><div class="v" style="font-size:13.5px;font-weight:400">${src}${ctx.free_edition ? `<div class="hint">The diagnostic ran on a Free/Express edition; the inputs assume the production database runs Enterprise Edition.</div>` : ""}<div class="hint">${esc(Number(ctx.data_bytes) ? (ctx.data_bytes / 1e9).toFixed(2) + " GB of application data across the program" : "")}</div></div></div>
        ${COST_INPUTS.map(([sec, fs]) => `<h3 style="font-size:14px;margin:16px 0 0">${esc(sec)}</h3><div class="grid">${fs.map(field).join("")}</div>`).join("")}
      </div></div>
      <div class="panel"><div class="ph"><h2>Result</h2><span class="hint" id="pcState"></span></div><div class="pb" id="pcOut"></div></div>`;
    costOut(c, d.svg.cost);
    const save = (extra = {}) => {
      clearTimeout(saveTimer);
      q("#pcState").textContent = "saving…";
      saveTimer = setTimeout(async () => {
        const cost = {};
        document.querySelectorAll("#pgBody [data-k]").forEach(el => { cost[el.dataset.k] = el.dataset.k === "tier" ? el.value : el.value === "" ? null : Number(el.value); });
        try { const r = await api("/api/x/program/settings", {method: "POST", body: Object.assign({cost}, extra)});
              if (q("#pcOut")) { costOut(r.cost, r.svg.cost); q("#pcState").textContent = "saved"; } }
        catch (x) { if (q("#pcState")) q("#pcState").textContent = ""; toast(x.message); }
      }, 400);
    };
    document.querySelectorAll("#pgBody input[data-k]").forEach(el => el.addEventListener("input", () => {
      if (el.dataset.k === "rate") { const t = q("#pc_tier"); const m = Object.entries(TIERS).find(([, [, r]]) => r === Number(el.value)); t.value = m ? m[0] : "custom"; }
      save();
    }));
    q("#pc_tier").onchange = () => { const r = TIERS[q("#pc_tier").value][1]; if (r != null) q("#pc_rate").value = r; save(); };
    q("#pcReset").onclick = async () => {
      try { await api("/api/x/program/settings", {method: "POST", body: {reset: "cost"}}); toast("Back to the values from the diagnostic"); MMX.pages.program("cost"); }
      catch (x) { toast(x.message); }
    };
  }

  function costOut(c, svg) {
    const sav = c.savings_annual;
    q("#pcOut").innerHTML = `<div class="grid" style="margin-bottom:14px">
        ${kv("Oracle, per year", money(c.oracle_annual))}
        ${kv("CockroachDB, per year", money(c.crdb_annual))}
        ${kv("Savings per year", `<span style="color:${sav >= 0 ? "var(--ok)" : "var(--bad)"}">${money(sav)}</span>`)}
        ${kv("Migration (one time)", money(c.one_time))}
        ${kv("Payback", esc(c.payback_text))}
        ${kv("Net over three years", `<span style="color:${c.three_year_savings >= 0 ? "var(--ok)" : "var(--bad)"}">${money(c.three_year_savings)}</span>`)}
      </div>
      <div style="max-width:680px">${svg}</div>
      <p class="hint">Oracle: ${n0(c.inputs.licenses)} licenses × ${money(c.inputs.price)} × ${c.inputs.support_pct}% support${c.inputs.other_oracle ? ` + ${money(c.inputs.other_oracle)} other` : ""}.
        CockroachDB: ${n0(c.inputs.vcpus)} vCPUs × $${Number(c.inputs.rate).toFixed(3)} × 8,760 hours${c.inputs.other_crdb ? ` + ${money(c.inputs.other_crdb)} other` : ""}.
        Migration: ${n0(c.inputs.hours)} h × ${money(c.inputs.hourly)}. Bars are cumulative; the grey cap is the one-time migration effort.</p>`;
  }

  /* ---------------- project plan ---------------- */
  function renderPlan(d) {
    const p = d.plan;
    q("#pgBody").innerHTML = (d.tasks.length ? "" : `<div class="callout">No migration tasks yet, so this is the standard plan shape. It fills in from each task's diagnostic, assessment, loads and application check once you <a href="#/tasks">create a task</a>.</div>`) + `
      <div class="panel"><div class="pb"><div class="grid" style="align-items:end">
        <div><label for="pp_people">Team size (people)</label><input id="pp_people" type="number" min="1" max="50" step="1" value="${p.people}"><div class="hint">Cockroach Labs and customer engineers working on the migration together</div></div>
        <div><label for="pp_start">Start date <small>(optional)</small></label><input id="pp_start" type="date" value="${esc(p.start || "")}"><div class="hint">Shows calendar dates instead of week numbers</div></div>
        <div class="kv stat" id="ppWeeks"></div>
      </div></div></div>
      <div class="panel"><div class="ph"><h2>Plan</h2><span class="hint" id="ppState">derived from the diagnostics, assessments, loads and application checks</span></div><div class="pb" id="ppOut"></div></div>`;
    planOut(p, d.svg.gantt);
    const save = () => {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(async () => {
        const people = Math.max(1, Math.min(50, parseInt(q("#pp_people").value, 10) || 1));
        try { const r = await api("/api/x/program/settings", {method: "POST", body: {plan: {people, start: q("#pp_start").value || ""}}});
              if (q("#ppOut")) { planOut(r.plan, r.svg.gantt); q("#ppState").textContent = "saved"; } }
        catch (x) { toast(x.message); }
      }, 350);
    };
    q("#pp_people").addEventListener("input", save);
    q("#pp_start").addEventListener("change", save);
  }

  function planOut(p, svg) {
    q("#ppWeeks").innerHTML = `<div class="k">Estimated duration</div><div class="v">${p.weeks} weeks</div>`;
    q("#ppOut").innerHTML = `<div class="tw"><div style="min-width:760px">${svg}</div></div>
      <div class="tw" style="margin-top:14px"><table><tr><th>Phase</th><th style="text-align:right">Weeks</th><th>Owners</th><th>Status</th><th>Basis</th></tr>${p.rows.map(r => {
        const [st, cls] = PLAN_STATUS[r.status] || [r.status, ""];
        return `<tr><td style="${r.indent ? "padding-left:28px;color:var(--muted)" : "font-weight:600"}">${esc(r.label)}</td><td style="text-align:right">${r.milestone ? "1 day" : r.weeks}</td>
          <td>${esc(r.owners.map(o => OWNERS[o]).join(", "))}</td><td>${pill(st, cls)}</td><td class="hint" style="margin:0">${esc(r.detail)}</td></tr>`; }).join("")}</table></div>
      <h3 style="font-size:14px;margin:16px 0 6px">Assumptions</h3><ul style="margin:0;padding-left:20px;color:var(--muted)">${p.assumptions.map(a => `<li>${esc(a)}</li>`).join("")}</ul>`;
  }
})();

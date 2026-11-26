/* PL/SQL tab: the schema's packages/procedures/functions/triggers, their CockroachDB conversion and the proof on both databases. */
(() => {
  const ST = {"proven identical": "ok", "compiles": "run", "converted": "", "manual": "warn", "differs": "bad", "compile failed": "bad", "not converted": ""};
  const CLS = {easy: "ok", medium: "warn", hard: "bad"};
  const enc = encodeURIComponent;
  let sel = null;

  if (!document.getElementById("plsqlCss")) {
    const s = document.createElement("style"); s.id = "plsqlCss";
    s.textContent = `.plx-side{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:12px}
      .plx-side pre{max-height:460px;overflow:auto;margin:4px 0 0;white-space:pre-wrap;word-break:break-word}
      @media (max-width:900px){.plx-side{grid-template-columns:minmax(0,1fr)}}
      .plx-row{cursor:pointer}.plx-row.on td{background:var(--soft)}
      .plx-ok{color:var(--ok);font-weight:700}.plx-bad{color:var(--bad);font-weight:700}`;
    document.head.appendChild(s);
  }

  const stChip = s => `<span class="chip ${ST[s] ?? ""}">${esc(s)}</span>`;
  const clsChip = c => `<span class="chip ${CLS[c] ?? ""}">${esc(c)}</span>`;
  const val = v => v === null || v === undefined ? "NULL" : typeof v !== "object" ? String(v) : v.error ? "error: " + v.error
    : v.rows !== undefined && v.cols !== undefined ? `${v.rows} rows × ${v.cols} cols`
    : v.row_count_change ? Object.keys(v.row_count_change).map(t => `${t}: ${v.rows_changed[t]} rows changed, count ${v.row_count_change[t] >= 0 ? "+" : ""}${v.row_count_change[t]}`).join("; ")
    : JSON.stringify(v);

  function detail(u) {
    const p = u.proof || {}, c = u.conversion || {}, comp = u.compile || {};
    const findings = (u.hits || []).map(h => `<li>${clsChip(h.cls)} <b>${esc(h.title)}</b> <span class="hint">→ ${esc(h.fix)}</span></li>`).join("");
    const samples = (p.samples || []).map(s => `<tr><td class="mono">${esc((s.args || []).map(val).join(", "))}</td>
        <td class="mono">${esc(val(s.oracle))}</td><td class="mono">${esc(val(s.crdb))}</td>
        <td>${s.match ? `<span class="plx-ok">identical${s.approx ? " (±1e-12)" : ""}</span>` : `<span class="plx-bad">different</span>`}
        ${s.first_difference ? `<div class="hint">${esc(s.first_difference)}</div>` : ""}</td></tr>`).join("");
    const sig = u.kind === "trigger" ? `on ${esc((u.trigger || {}).table || "?")} (${esc((u.trigger || {}).timing || "")} ${esc((u.trigger || {}).event || "")})`
      : `(${(u.params || []).map(x => esc(x.name + " " + x.in_out + " " + (x.type || ""))).join(", ")})${u.returns ? " → " + esc(u.returns) : ""}`;
    return `<div class="panel"><div class="ph"><h2 class="mono">${esc(u.id)} → ${esc(u.target_name)}</h2>
        <div>${stChip(u.status)} ${u.private ? '<span class="chip">private</span>' : ""}</div></div><div class="pb">
      <p class="hint mono">${u.kind} ${sig}</p>
      ${findings ? `<ul style="margin:6px 0 10px;padding-left:18px">${findings}</ul>` : `<p class="hint">No construct that needs special handling.</p>`}
      <div class="plx-side">
        <div><b>Oracle PL/SQL</b><pre class="console">${esc(u.source)}</pre></div>
        <div><b>CockroachDB</b>${c.model === "rules" ? ` <span class="hint">built-in rules (no AI)${c.manual ? ", manual" : ""}</span>` : c.model ? ` <span class="hint">AI: ${esc(c.model)}, confidence ${esc(c.confidence || "?")}${c.manual ? ", manual" : ""}</span>` : ""}
          <pre class="console">${c.sql ? esc(c.sql) : c.manual ? "-- manual: no faithful conversion" : "-- not converted yet"}</pre></div>
      </div>
      ${c.notes ? `<p style="margin-top:8px"><b>Notes:</b> ${esc(c.notes)}</p>` : ""}
      ${!c.sql && u.rules && (u.rules.residual || []).length ? `<p class="hint" style="margin-top:6px">Not converted by the rules: ${esc(u.rules.residual.join("; "))}</p>` : ""}
      ${comp.ok === false ? `<div class="err" style="margin-top:8px">Doesn't compile on CockroachDB: ${esc(comp.error || "")}</div>` : ""}
      ${comp.ok ? `<p class="hint" style="margin-top:6px">Compiles on CockroachDB (scratch copy of the target, ${esc(comp.at || "")}).</p>` : ""}
      ${p.status ? `<h3 style="margin:12px 0 4px">Proof: ${p.status === "match" ? '<span class="plx-ok">identical</span>' : p.status === "differs" ? '<span class="plx-bad">differs</span>' : esc(p.status.replace("_", " "))}
          ${p.cases ? `<span class="hint">${p.matched}/${p.cases} cases identical${p.both_errored ? `, ${p.both_errored} raise an error on both` : ""}</span>` : ""}</h3>
        <p class="hint">${esc([p.method, p.arguments ? "arguments from " + p.arguments : "", p.reason].filter(Boolean).join(" · "))}</p>
        ${samples ? `<div class="tw"><table><tr><th>Arguments</th><th>Oracle</th><th>CockroachDB</th><th></th></tr>${samples}</table></div>` : ""}` : ""}
      ${MMX_plsql.ai.enabled ? `<div style="margin-top:10px"><button class="btn" id="plxRedo" ${MMX_plsql.running ? "disabled" : ""}>Convert this one again with AI</button></div>` : ""}
    </div></div>`;
  }

  const MMX_plsql = {ai: {enabled: false}, running: false};

  let task = null;   // the task as the console returned it (app login state)

  async function render(name) {
    const body = document.getElementById("tabBody");
    if (!body) return;
    let r;
    try { r = await api(`/api/x/plsql/${enc(name)}`); } catch (x) { body.innerHTML = `<div class="err">${esc(x.message)}</div>`; return; }
    if (!location.hash.includes("/plsql")) return;
    const d = r.data, run = r.run, S = (d && d.summary) || {};
    MMX_plsql.ai = r.ai; MMX_plsql.running = run && run.status === "running";
    const running = MMX_plsql.running;
    const aiLine = r.ai.enabled
      ? `<span class="chip ok">AI: on</span> <span class="hint">${esc(r.ai.label)}. The PL/SQL source (literals that look like data masked) and the target DDL are sent; no table data.</span>`
      : `<span class="chip">AI: off</span> <span class="hint">${esc(r.ai.label)}. AI conversion needs it${me && me.admin ? ' (<a href="#/settings">Settings</a>)' : ""}; extract, rules, compile and prove don't.</span>`;
    const units = (d && d.units) || [];
    if (sel && !units.find(u => u.id === sel)) sel = null;
    const pd = u => { const p = u.proof || {};
      if (p.status === "match" || p.status === "differs") return `${p.matched}/${p.cases} cases identical`;
      return p.reason || (u.compile && u.compile.error) || (u.conversion && u.conversion.notes) || ""; };
    body.innerHTML = `
      <div class="panel"><div class="ph"><h2>PL/SQL conversion with proof</h2><div>
        <button class="btn" id="plxExt" ${running ? "disabled" : ""} title="Read the packages, procedures, functions and triggers from Oracle again">Re-read from Oracle</button>
        <button class="btn" id="plxProve" ${running || !S.converted ? "disabled" : ""} title="Create the conversions on a scratch copy of the target schema and data, then compare with Oracle">Compile &amp; prove</button>
        <button class="btn" id="plxRules" ${running ? "disabled" : ""} title="Convert with the built-in rules (no AI), then compile and prove">Convert with rules</button>
        <button class="btn primary" id="plxConv" ${running ? "disabled" : ""} title="${r.ai.enabled ? "Convert with the rules first, then AI for every unit still without a working conversion; then compile and prove" : "AI is off"}">Convert with AI</button></div></div>
        <div class="pb"><p class="hint">Every package (split into its functions and procedures), standalone procedure/function and trigger of the schema, classified Easy / Medium / Hard
          (autonomous transactions, dynamic SQL, DBMS_*/UTL_*, database links and package state are Hard). Built-in rules (ora2pg-style, adapted to CockroachDB) convert every unit
          whose constructs all have a faithful rewrite; AI converts the rest to CockroachDB PL/pgSQL. Each conversion is then
          <b>compiled</b> on a scratch database holding the target schema and a copy of the migrated data, and <b>proven</b>: functions are called on Oracle and CockroachDB with
          arguments sampled from the migrated rows (plus 0 / NULL edge cases) and must return the same; procedures run in a rolled-back transaction on both and must change the same rows.
          Anything that can't be exercised safely is shown as "compiles", not proven.</p>
        <p style="margin:6px 0">${aiLine}</p>
        ${task && typeof appLoginCallout === "function" ? appLoginCallout(name, task, "plsql") : ""}
        ${d ? `<p class="hint">${esc(d.mapping)}</p>` : ""}
        ${d ? `<div class="grid">${kv("Units", `${S.units} <span class="hint">easy ${S.easy} · medium ${S.medium} · hard ${S.hard}</span>`)}${kv("Proven identical", `${S.proven} / ${S.units}`)}
          ${kv("Compiles, not proven", S.compiles)}${kv("Manual", S.manual)}${kv("Differs / compile failed", `${S.differs} / ${S.compile_failed}`)}${kv("Not converted", S.not_converted)}${kv("Converted by rules", S.by_rules ?? 0)}${S.no_login ? kv("Not proven: no application login", S.no_login) : ""}
          ${S.cost_level ? kv("Estimate (ora2pg-style)", `${S.cost_units} units · ${S.cost_days} day(s) <span class="hint">level ${esc(S.cost_level)}</span>`) : ""}</div>` : ""}
        ${run ? `<div style="margin-top:10px">${chip(run.status)} <span class="hint">${esc(run.action)}${run.unit ? " " + esc(run.unit) : ""} by ${esc(run.by || "")}</span>
          ${run.error ? `<div class="err" style="margin-top:6px">${esc(run.error)}</div>` : ""}
          ${running || run.status === "failed" ? `<pre class="console" style="max-height:220px;margin-top:6px">${esc(run.log || "")}</pre>` : ""}</div>` : ""}
        ${r.files["plsql-report.md"] ? `<div style="margin-top:10px"><a class="btn link" href="/api/x/plsql/${enc(name)}/file/plsql-report.md" target="_blank" rel="noopener">Report</a>
          ${r.files["converted.sql"] ? `<a class="btn link" href="/api/x/plsql/${enc(name)}/file/converted.sql" target="_blank" rel="noopener">converted.sql</a>` : ""}
          <a class="btn link" href="/api/x/plsql/${enc(name)}/file/plsql.json" target="_blank" rel="noopener">plsql.json</a></div>` : ""}
      </div></div>
      ${d ? `<div class="panel"><div class="ph"><h2>Units</h2><span class="hint">${units.length} · click one for Oracle vs CockroachDB and the proof</span></div>
        ${units.length ? `<div class="tw"><table><tr><th>Unit</th><th>Kind</th><th>Difficulty</th><th>Status</th><th>Detail</th></tr>
        ${units.map(u => `<tr class="plx-row ${u.id === sel ? "on" : ""}" data-u="${esc(u.id)}"><td class="mono">${esc(u.id)}${u.private ? ' <span class="hint">(private)</span>' : ""}</td>
          <td>${esc(u.kind)}</td><td>${clsChip(u.cls)}</td><td>${stChip(u.status)}</td>
          <td class="hint" style="max-width:420px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(pd(u))}">${esc(pd(u))}</td></tr>`).join("")}</table></div>`
          : `<div class="empty">This schema has no PL/SQL.</div>`}</div>
        <div id="plxDetail">${sel ? detail(units.find(u => u.id === sel)) : ""}</div>`
      : `<div class="panel"><div class="empty">Not read yet. <b>Convert with AI</b> reads the PL/SQL from Oracle first; <b>Re-read from Oracle</b> only lists it.</div></div>`}`;

    const go = async (action, unit) => {
      try { await api(`/api/x/plsql/${enc(name)}/run`, {method: "POST", body: {action, unit}}); toast(action === "convert" ? "Converting with rules and AI, then compiling and proving…" : action === "translate" ? "Converting with rules, then compiling and proving…" : action === "prove" ? "Compiling and proving…" : "Reading from Oracle…"); render(name); }
      catch (x) { toast(x.message); }
    };
    if (typeof bindAppLogin === "function") bindAppLogin(name, "plsql");
    document.getElementById("plxExt").onclick = () => go("extract");
    document.getElementById("plxProve").onclick = () => go("prove");
    document.getElementById("plxRules").onclick = () => go("translate");
    document.getElementById("plxConv").onclick = () => r.ai.enabled ? go("convert") : toast("AI is off: turn it on in Settings to convert. Compile & prove works without it.");
    body.querySelectorAll("[data-u]").forEach(tr => tr.onclick = () => {
      sel = sel === tr.dataset.u ? null : tr.dataset.u;
      body.querySelectorAll("[data-u]").forEach(x => x.classList.toggle("on", x.dataset.u === sel));
      const u = units.find(x => x.id === sel);
      document.getElementById("plxDetail").innerHTML = u ? detail(u) : "";
      bindRedo(u);
      if (u) document.getElementById("plxDetail").scrollIntoView({behavior: "smooth", block: "nearest"});
    });
    const bindRedo = u => { const b = document.getElementById("plxRedo"); if (b && u) b.onclick = () => go("convert", u.id); };
    bindRedo(units.find(u => u.id === sel));
    clearInterval(pollTimer);
    if (running) pollTimer = setInterval(() => { if (location.hash.includes("/plsql")) { clearInterval(pollTimer); render(name); } else clearInterval(pollTimer); }, 3000);
  }

  MMX.taskTabs.push({key: "plsql", label: "PL/SQL", render: (name, t) => { task = t; document.getElementById("tabBody").innerHTML = '<div class="panel"><div class="empty">Loading…</div></div>'; render(name); }});
})();

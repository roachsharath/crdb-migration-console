/* Failback tab: after cut-over, MOLT Replicator keeps the original Oracle schema in step with CockroachDB
   (a CockroachDB changefeed -> Replicator -> Oracle), so the application can switch back. Steps run as
   `mm failback ...` jobs through /api/x/failback (ext/failback.py). */
(() => {
  let fbTimer = null;
  const enc = encodeURIComponent;
  const stopTimer = () => { clearInterval(fbTimer); fbTimer = null; };
  const onTab = name => location.hash.startsWith(`#/task/${enc(name)}/failback`);

  async function post(name, act) {
    try { await api(`/api/x/failback/${enc(name)}/${act}`, {method: "POST"}); toast(`mm failback ${act.replace("-now", " --no-drain")} started`); task(name, "failback"); }
    catch (e) { toast(e.message); }
  }

  async function loadStatus(name, quick) {
    const out = $("#fbStatus"); if (!out) return;
    out.textContent = quick ? "checking…" : "checking (row counts and DATE values on both sides, can take a minute)…";
    try { const r = await api(`/api/x/failback/${enc(name)}/status${quick ? "?quick=1" : ""}`); if ($("#fbStatus")) $("#fbStatus").textContent = r.text; }
    catch (e) { if ($("#fbStatus")) $("#fbStatus").textContent = e.message; }
  }

  async function render(name, t) {
    stopTimer();
    const body = $("#tabBody");
    if (!t.state.cutover) {
      body.innerHTML = `<div class="panel"><div class="empty">Failback is available after cut-over: it keeps Oracle in step with CockroachDB once the application writes to CockroachDB.</div></div>`;
      return;
    }
    body.innerHTML = `<div class="panel"><div class="empty">loading…</div></div>`;
    let d; try { d = await api(`/api/x/failback/${enc(name)}`); } catch (e) { body.innerHTML = `<div class="panel"><div class="empty">${esc(e.message)}</div></div>`; return; }
    const fb = d.failback || {}, started = !!fb.job_id, running = !!fb.running;
    const busy = d.job && ["running", "queued"].includes(d.job.status);
    const lc = fb.last_check, skipped = Object.entries(fb.skipped || {});
    const state = running ? chip("running") : started ? `<span class="chip">Stopped</span>` : `<span class="chip">Not started</span>`;
    const dis = busy ? "disabled" : "";
    body.innerHTML = `
      <div class="panel"><div class="ph"><h2>Failback: the way back to Oracle</h2>${state}</div><div class="pb">
        <p class="hint">After the switch the application writes to CockroachDB only, so Oracle falls behind. Failback closes that gap: a
        CockroachDB changefeed on the migrated tables sends every insert, update and delete to MOLT Replicator, which applies it to the
        original Oracle schema <span class="mono">${esc(d.schema || "")}</span>. If something goes wrong after cut-over, freeze writes on
        CockroachDB, press <b>Stop</b> (it waits for the last changes, restores DATE times and compares both sides) and point the
        application back at Oracle.</p>
        <div class="callout warn" style="margin-top:8px">Know the limits: changes made on CockroachDB <i>before</i> Start are not carried back
        (start it right at the switch); tables without a primary key or with object-type columns are not carried; Replicator 1.5.0 writes Oracle
        DATE without its time of day, so failback repairs DATE values from CockroachDB (<b>Repair DATEs</b>, and automatically on Stop);
        Oracle triggers fire for every applied row (see the DBA script from Plan).</div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:12px">
          <button class="btn" id="fbPlan" ${dis}>Plan</button>
          ${running ? "" : `<button class="btn primary" id="fbStart" ${dis}>Start</button>`}
          <button class="btn" id="fbStat">Status</button>
          ${started ? `<button class="btn" id="fbFull">Full check (row counts, DATE values)</button>` : ""}
          ${started ? `<button class="btn" id="fbRepair" ${dis}>Repair DATEs</button>` : ""}
          ${running ? `<button class="btn" id="fbStop" ${dis}>Stop</button><button class="btn danger" id="fbStopNow" ${dis}>Stop now</button>` : ""}
        </div></div>
        <div class="pb grid" style="padding-top:0">
          ${kv("Changefeed", started ? `<span class="mono">${esc(fb.job_id)}</span>` : "–")}
          ${kv("Replicator", fb.port ? `webhook :${esc(fb.port)} · metrics :${esc(fb.metrics_port)}` : "–")}
          ${kv("Oracle writer", esc(fb.writer || "–"))}
          ${kv("Started / stopped", esc(fb.started || "–") + (fb.stopped ? " / " + esc(fb.stopped) : ""))}
          ${kv("Tables carried back", esc((fb.tables || []).join(", ") || "–"))}
          ${kv("Not carried back", skipped.length ? skipped.map(([k, v]) => `<span class="mono">${esc(k)}</span> <span class="hint">${esc(v)}</span>`).join("<br>") : "none")}
          ${kv("Last check", lc ? `${esc(lc.at)}: ${lc.differ.length ? `<span style="color:var(--bad)">row counts differ on ${esc(lc.differ.join(", "))}</span>` : "row counts equal"}${(lc.dates_differ || []).length ? `; <span style="color:var(--bad)">DATE values differ on ${esc(lc.dates_differ.join(", "))}</span>` : ""}${lc.lag != null ? `; lag ${esc(lc.lag)}s` : ""}` : "–")}
        </div></div>
      <div class="panel"><div class="ph"><h2>Status</h2><span class="hint">mm failback status</span></div><div class="pb"><div class="console" id="fbStatus">${started ? "press Status" : "Failback hasn't been started."}</div></div></div>
      <div class="panel"><div class="ph"><h2>Last failback step</h2>${d.job ? chip(d.job.status) : ""}</div><div class="pb">
        ${d.tail ? `<p class="hint mono">${esc(d.log)}</p><div class="console" id="fbTail">${esc(d.tail)}</div>` : `<div class="empty">No failback step has run from the console yet.</div>`}</div></div>`;
    const on = (id, fn) => { const b = $(id); if (b) b.onclick = fn; };
    on("#fbPlan", () => post(name, "plan"));
    on("#fbStart", async () => { if (await confirmModal("Start failback?", `<p>Creates a changefeed on the migrated tables and starts MOLT Replicator, which applies every change on CockroachDB to Oracle <span class="mono">${esc(d.schema || "")}</span> from now on.</p><p class="hint">The Oracle writer needs INSERT/UPDATE/DELETE on those tables (Plan writes the DBA script).</p>`, "Start failback")) post(name, "start"); });
    on("#fbStat", () => loadStatus(name, true));
    on("#fbFull", () => loadStatus(name, false));
    on("#fbRepair", () => post(name, "repair"));
    on("#fbStop", async () => { if (await confirmModal("Stop failback?", "<p>Waits until the changefeed has caught up (up to 3 minutes), restores DATE times on Oracle and compares row counts and DATE values. To switch back, freeze writes on CockroachDB first.</p><p class=\"hint\">After this Oracle no longer receives CockroachDB's changes.</p>", "Stop")) post(name, "stop"); });
    on("#fbStopNow", async () => { if (await confirmModal("Stop failback now?", "<p>Cancels the changefeed and removes Replicator at once: no drain, no DATE repair, no final comparison.</p>", "Stop now")) post(name, "stop-now"); });
    if (busy) fbTimer = setInterval(async () => {
      if (!onTab(name)) return stopTimer();
      try { const r = await api(`/api/x/failback/${enc(name)}`); const el = $("#fbTail"); if (el && r.tail) { el.textContent = r.tail; el.scrollTop = el.scrollHeight; } } catch { stopTimer(); }
    }, 3000);
  }

  MMX.taskTabs.push({key: "failback", label: "Failback", render});
  // the tab only appears once the task has cut over
  MMX.onTask.push((name, t) => {
    if (t.state && t.state.cutover) return;
    const a = document.querySelector(`#tk .tabs a[href$="/failback"]`); if (a) a.remove();
  });
})();

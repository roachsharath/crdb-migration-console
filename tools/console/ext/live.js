// Live view: the cut-over step strip with its write-freeze clock (above the task tabs), and a "Live" tab with
// full-load throughput per table and replication progress over time. Server side: ext/live.py.
(() => {
  "use strict";
  const enc = encodeURIComponent;
  const n0 = x => x == null || isNaN(x) ? "–" : Math.round(Number(x)).toLocaleString();
  const css = `
  .lv-cut{overflow:hidden}
  .lv-cut .lv-top{display:flex;gap:24px;align-items:center;flex-wrap:wrap;padding:18px}
  .lv-clock{min-width:210px}
  .lv-clock .k{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.06em}
  .lv-clock .v{font:700 52px/1.05 var(--mono);letter-spacing:-.02em;color:var(--fg);font-variant-numeric:tabular-nums}
  .lv-clock.live .v{color:var(--accent)}
  .lv-clock .s{font-size:12.5px;color:var(--muted)}
  .lv-steps{flex:1;min-width:0;display:grid;grid-template-columns:repeat(8,minmax(78px,1fr));overflow-x:auto;padding-bottom:4px}
  .lv-step{position:relative;text-align:center;padding:0 4px;font-size:12.5px;color:var(--muted)}
  .lv-step:not(:last-child):after{content:"";position:absolute;top:19px;left:calc(50% + 21px);right:calc(-50% + 21px);height:3px;border-radius:2px;background:var(--line)}
  .lv-step .o{width:40px;height:40px;border-radius:50%;margin:0 auto 7px;display:grid;place-items:center;font-weight:800;font-size:16px;border:3px solid var(--line);background:var(--panel);color:var(--muted)}
  .lv-step .l{font-weight:600;color:var(--fg)}
  .lv-step .d{font-size:11.5px;margin-top:2px;word-break:break-word}
  .lv-step.done .o{background:var(--ok);border-color:var(--ok);color:#fff}.lv-step.done:after{background:var(--ok)}
  .lv-step.running .o{border-color:var(--accent);color:var(--accent);animation:lvPulse 1.4s ease-in-out infinite}
  .lv-step.running .l{color:var(--accent)}
  .lv-step.failed .o{background:var(--bad);border-color:var(--bad);color:#fff}.lv-step.failed .l{color:var(--bad)}
  .lv-step.skipped .o{border-style:dashed;opacity:.6}.lv-step.skipped .l{color:var(--muted);font-weight:400}
  .lv-step.pending .l{color:var(--muted)}
  @keyframes lvPulse{0%,100%{box-shadow:0 0 0 0 var(--accent-soft)}50%{box-shadow:0 0 0 8px var(--accent-soft)}}
  .lv-nums{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:1px;background:var(--line);border-top:1px solid var(--line)}
  .lv-nums>div{background:var(--soft);padding:10px 18px}
  .lv-nums .k{font-size:12px;color:var(--muted)}.lv-nums .v{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums}
  .lv-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:14px;margin-bottom:14px}
  .lv-tiles .v{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums}
  .lv-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:18px}
  .lv-chart h3{font-size:13px;margin:0 0 6px;color:var(--muted);font-weight:600}
  .lv-chart svg{width:100%;height:auto;display:block}
  .lv-chart svg text{fill:var(--muted);font-size:11px;font-family:inherit}
  .lv-chart svg text.lv-val{fill:var(--fg)}
  @media (max-width:820px){.lv-clock .v{font-size:40px}}`;
  if (!document.getElementById("lvCss")) { const s = document.createElement("style"); s.id = "lvCss"; s.textContent = css; document.head.appendChild(s); }

  // ---------------------------------------------------------------- cut-over strip
  const clock = sec => {
    sec = Math.max(0, Math.round(sec || 0));
    const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60, p = x => String(x).padStart(2, "0");
    return h ? `${h}:${p(m)}:${p(s)}` : `${p(m)}:${p(s)}`;
  };
  // seconds of write freeze: live while the job runs, the logged value once the switch is reached
  function freezeSeconds(d, nowEpoch) {
    if (d.freeze_minutes != null) return d.freeze_minutes * 60;
    if (d.running) return nowEpoch - d.started;
    return d.ended && d.started ? d.ended - d.started : null;
  }
  const ICON = {done: "✓", failed: "✗", running: "●", skipped: "–"};
  function stripHTML(d, nowEpoch) {
    const sec = freezeSeconds(d, nowEpoch), N = d.numbers || {};
    const status = d.running ? chip("running") : d.status === "succeeded" ? '<span class="chip ok">Switched</span>' : chip("failed");
    const clockSub = d.running && d.freeze_minutes == null ? "minutes:seconds since writes to Oracle were frozen"
      : d.freeze_minutes != null ? `${d.freeze_minutes} min from the freeze to the switch` : d.running ? "" : "until the run stopped";
    const steps = d.steps.map((s, i) => `<div class="lv-step ${s.status}" title="${esc(s.label + ": " + s.status + (s.detail ? " (" + s.detail + ")" : ""))}">
      <div class="o">${ICON[s.status] || i + 1}</div><div class="l">${esc(s.label)}</div><div class="d">${esc(s.status === "pending" ? "waiting" : s.detail || "")}</div></div>`).join("");
    const nums = [
      N.drained != null && ["Changes drained", n0(N.drained)],
      N.reloaded_rows != null ? ["Rows reloaded in the freeze", n0(N.reloaded_rows)] : (N.reloaded_tables || []).length ? ["Tables reloaded in the freeze", N.reloaded_tables.length] : null,
      N.repaired_rows != null && ["DATE rows repaired", n0(N.repaired_rows)],
      N.tables_total && ["Tables matched", `${N.tables_matched}/${N.tables_total}`],
      N.fk_statements && ["FK and sequence statements", n0(N.fk_statements)]].filter(Boolean);
    const src = {job: "live from the console job", log: "from the console's cut-over log", commands: "rebuilt from the cut-over command log and the saved results"}[d.source] || "";
    return `<div class="panel lv-cut"><div class="ph"><h2>Cut-over</h2><div style="display:flex;gap:8px;align-items:center"><span class="hint">${esc(src)}${d.log ? ` · ${esc(d.log)}` : ""}</span>${status}</div></div>
      <div class="lv-top"><div class="lv-clock ${d.frozen_live ? "live" : ""}"><div class="k">Write freeze</div><div class="v" data-lvclock>${sec == null ? "–" : clock(sec)}</div><div class="s">${esc(clockSub)}</div></div>
        <div class="lv-steps">${steps}</div></div>
      ${d.error ? `<div style="padding:0 18px 14px"><div class="callout warn"><b>Stopped:</b> ${esc(d.error)}</div></div>` : ""}
      ${nums.length ? `<div class="lv-nums">${nums.map(([k, v]) => `<div><div class="k">${esc(k)}</div><div class="v">${v}</div></div>`).join("")}</div>` : ""}</div>`;
  }

  async function cutStrip(name) {
    const tabs = document.querySelector("#tk .tabs"); if (!tabs) return;
    let d; try { d = await api(`/api/x/live/cutover/${enc(name)}`); } catch { return; }
    if (!d.source || !document.body.contains(tabs)) return;
    let el = document.getElementById("lvCut");
    if (!el) { el = document.createElement("div"); el.id = "lvCut"; tabs.before(el); }
    let skew = d.now - Date.now() / 1000;
    const draw = () => { el.innerHTML = stripHTML(d, Date.now() / 1000 + skew); };
    draw();
    if (!d.running) return;
    const tick = setInterval(() => {
      if (!document.body.contains(el)) return clearInterval(tick);
      const c = el.querySelector("[data-lvclock]"), s = freezeSeconds(d, Date.now() / 1000 + skew);
      if (c && s != null) c.textContent = clock(s);
    }, 1000);
    const poll = setInterval(async () => {
      if (!document.body.contains(el)) return clearInterval(poll);
      try { d = await api(`/api/x/live/cutover/${enc(name)}`); skew = d.now - Date.now() / 1000; } catch { return; }
      if (!document.body.contains(el)) return clearInterval(poll);
      draw();
      if (!d.running) { clearInterval(poll); clearInterval(tick); }
    }, 2000);
  }
  MMX.onTask.push((name, t, tab) => { cutStrip(name); });

  // ---------------------------------------------------------------- charts (inline SVG)
  const short = (s, n) => s.length > n ? s.slice(0, n - 1) + "…" : s;
  function hbar(items, fmt, color) {
    if (!items.length) return `<div class="empty">No data.</div>`;
    const W = 580, L = 190, R = 150, rowH = 26, H = items.length * rowH + 6;
    const max = Math.max(1, ...items.map(i => i.value || 0));
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="bar chart">${items.map((it, i) => {
      const y = i * rowH + 4, w = Math.max(it.value ? 2 : 0, (W - L - R) * (it.value || 0) / max);
      return `<g><title>${esc(it.label)}: ${esc(fmt(it.value))}</title>
        <text x="${L - 8}" y="${y + 15}" text-anchor="end">${esc(short(it.label, 22))}</text>
        <rect x="${L}" y="${y + 3}" width="${W - L - R}" height="16" rx="3" fill="var(--soft)"/>
        <rect x="${L}" y="${y + 3}" width="${w.toFixed(1)}" height="16" rx="3" fill="${it.color || color}"/>
        <text class="lv-val" x="${L + w + 6}" y="${y + 15}">${esc(fmt(it.value))}</text></g>`;
    }).join("")}</svg>`;
  }
  const hhmm = t => { const d = new Date(t * 1000); return d.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"}); };
  function lineChart(pts, key, color, unit) {
    const ok = pts.filter(p => p.up && p[key] != null);
    if (ok.length < 1) return `<div class="empty">Waiting for samples (every 10 s).</div>`;
    const W = 560, H = 180, L = 52, R = 10, T = 12, B = 24;
    const t0 = pts[0].t, t1 = Math.max(pts[pts.length - 1].t, t0 + 1);
    const max = Math.max(2, ...ok.map(p => p[key]));
    const X = t => L + (W - L - R) * (t - t0) / (t1 - t0), Y = v => T + (H - T - B) * (1 - v / max);
    const segs = []; let cur = [];
    for (const p of pts) { if (p.up && p[key] != null) cur.push(p); else if (cur.length) { segs.push(cur); cur = []; } }
    if (cur.length) segs.push(cur);
    const path = s => s.map((p, i) => `${i ? "L" : "M"}${X(p.t).toFixed(1)},${Y(p[key]).toFixed(1)}`).join("");
    const area = s => `${path(s)}L${X(s[s.length - 1].t).toFixed(1)},${Y(0)}L${X(s[0].t).toFixed(1)},${Y(0)}Z`;
    const grid = [0, .5, 1].map(f => `<line x1="${L}" x2="${W - R}" y1="${Y(max * f)}" y2="${Y(max * f)}" stroke="var(--line)" stroke-width="1"/>
      <text x="${L - 6}" y="${Y(max * f) + 4}" text-anchor="end">${esc(n0(max * f))}</text>`).join("");
    const last = ok[ok.length - 1];
    return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(key)} over time">${grid}
      ${segs.map(s => `<path d="${area(s)}" fill="${color}" fill-opacity=".12"/><path d="${path(s)}" fill="none" stroke="${color}" stroke-width="2" stroke-linejoin="round"/>`).join("")}
      ${segs.map(s => s.length === 1 ? `<circle cx="${X(s[0].t)}" cy="${Y(s[0][key])}" r="3" fill="${color}"/>` : "").join("")}
      <circle cx="${X(last.t)}" cy="${Y(last[key])}" r="4" fill="${color}"><title>${esc(n0(last[key]))} ${esc(unit)} at ${hhmm(last.t)}</title></circle>
      <text x="${L}" y="${H - 6}">${hhmm(t0)}</text><text x="${W - R}" y="${H - 6}" text-anchor="end">${hhmm(t1)}</text></svg>`;
  }
  const tile = (k, v, sub) => `<div class="panel" style="margin:0"><div class="pb kv"><div class="k">${esc(k)}</div><div class="v">${v}</div>${sub ? `<div class="hint">${sub}</div>` : ""}</div></div>`;

  // ---------------------------------------------------------------- Live tab
  function loadHTML(d) {
    if (!d.tables.length && !d.rows) return `<div class="ph"><h2>Full load</h2></div><div class="empty">${d.running ? "The full load is starting…" : "No full load yet."}</div>`;
    const pal = s => s === "side-load" ? "var(--info)" : "var(--accent)";
    const byRows = d.tables.map(t => ({label: t.table, value: t.rows, color: pal(t.source)}));
    const byRate = d.tables.filter(t => t.rows_per_s).sort((a, b) => b.rows_per_s - a.rows_per_s).map(t => ({label: t.table, value: t.rows_per_s, color: pal(t.source)}));
    return `<div class="ph"><h2>Full load</h2><div>${d.running ? chip("running") : ""}<span class="hint">${d.log ? esc(d.log) : ""}</span></div></div><div class="pb">
      <div class="lv-tiles">${tile("Rows loaded", n0(d.rows))}${tile("Load time", d.seconds != null ? d.seconds + " s" : "–", d.passes.length ? esc(d.passes.length + " passes") : "")}
        ${tile("Throughput", d.rows_per_s ? n0(d.rows_per_s) + " rows/s" : "–", "all tables, whole load")}${tile("Measured rate", d.mbps ? esc(d.mbps) + " MB/s" : "–")}</div>
      <div class="lv-charts"><div class="lv-chart"><h3>Rows per table</h3>${hbar(byRows, v => n0(v) + " rows", "var(--accent)")}</div>
        <div class="lv-chart"><h3>Rows per second, per table</h3>${hbar(byRate, v => n0(v) + " /s", "var(--accent)")}</div></div>
      <p class="hint" style="margin-bottom:0">MOLT Fetch tables in purple${d.tables.some(t => t.source === "side-load") ? "; object-type tables loaded by the side-load in blue" : ""}. Per-table time is MOLT's own measurement for that table; tables load in parallel, so they add up to more than the load time.</p></div>`;
  }
  function lagChip(d) {
    const c = d.current, last = d.points.length ? d.points[d.points.length - 1] : null;
    if (!d.replicating) return '<span class="chip">Stopped</span>';
    if (c && !c.up) return '<span class="chip bad">Replicator not answering</span>';
    if (last && d.now - last.t > 3 * d.every) return `<span class="chip warn">No sample for ${Math.round(d.now - last.t)} s</span>`;
    const src = c && c.up ? c : last;
    if (!src) return '<span class="chip run">Starting</span>';
    if (src.errors) return `<span class="chip bad">${n0(src.errors)} apply error(s): see Replication › Refresh</span>`;
    const waiting = (d.pending || 0) + (src.inflight || 0);
    if (waiting && src.sweep_age_s > 60) return `<span class="chip bad">Stalled? ${n0(d.pending || 0)} change(s) waiting, nothing applied for ${n0(src.sweep_age_s)} s</span>`;
    if (d.lag_s != null && d.lag_s > 30) return `<span class="chip warn">About ${esc(d.lag_s)} s behind Oracle</span>`;
    if (waiting) return `<span class="chip warn">Catching up: ${n0(d.pending || 0)} change(s) waiting, ${n0(src.inflight)} open transaction(s)</span>`;
    return `<span class="chip ok">Caught up${d.lag_s != null ? ` (about ${esc(d.lag_s)} s behind Oracle)` : ""}</span>`;
  }
  function replHTML(d) {
    if (d.path !== "online") return `<div class="ph"><h2>Replication</h2></div><div class="empty">The offline path doesn't replicate: there is nothing to chart here.</div>`;
    const pts = d.points || [];
    if (!d.replicating && !pts.length) return `<div class="ph"><h2>Replication</h2><span class="chip">Not running</span></div><div class="empty">Replication isn't running. Once it starts, the console samples it every ${d.every} s and the charts appear here.</div>`;
    const c = d.current && d.current.up ? d.current : [...pts].reverse().find(p => p.up);
    const tables = Object.entries(d.by_table || {}).sort((a, b) => b[1] - a[1]);
    return `<div class="ph"><h2>Replication</h2>${lagChip(d)}</div><div class="pb">
      <div class="lv-tiles">${tile("Changes applied", c ? n0(c.applied) : "–", "since the Replicator started")}
        ${tile("Transactions in flight", c ? n0(c.inflight) : "–", "read from Oracle, not yet committed")}
        ${tile("Apply rate", d.rate_per_s != null ? (d.rate_per_s < 10 ? d.rate_per_s.toFixed(1) : n0(d.rate_per_s)) + " /s" : "–", "changes per second, last 10 s")}
        ${tile("Waiting to apply", d.pending != null ? n0(d.pending) : "–", "received minus applied" + (c && c.sweep_age_s != null ? `; last apply ${n0(c.sweep_age_s)} s ago` : ""))}</div>
      <div class="lv-charts"><div class="lv-chart"><h3>Changes applied (running total)</h3>${lineChart(pts, "applied", "var(--accent)", "changes")}</div>
        <div class="lv-chart"><h3>Transactions in flight</h3>${lineChart(pts, "inflight", "var(--info)", "transactions")}</div></div>
      ${tables.length ? `<div class="lv-chart" style="margin-top:16px"><h3>Changes received, by table</h3>${hbar(tables.map(([k, v]) => ({label: k, value: v})), v => n0(v), "var(--info)")}</div>` : ""}
      <p class="hint" style="margin-bottom:0">${d.replicating ? `Sampled every ${d.every} s by the console; this page refreshes on its own.` : "Replication has stopped; these are the last samples."} ${pts.length} sample(s) over the last hours.</p></div>`;
  }
  async function liveTab(name, t) {
    $("#tabBody").innerHTML = `<div class="panel" id="lvLoad"><div class="pb">Loading…</div></div><div class="panel" id="lvRepl"><div class="pb">Loading…</div></div>`;
    const box = $("#lvRepl");
    const refreshLoad = async () => { try { const d = await api(`/api/x/live/load/${enc(name)}`); if ($("#lvLoad")) $("#lvLoad").innerHTML = loadHTML(d); return d; } catch (x) { if ($("#lvLoad")) $("#lvLoad").innerHTML = `<div class="pb err">${esc(x.message)}</div>`; } };
    const refreshRepl = async () => { try { const d = await api(`/api/x/live/repl/${enc(name)}`); if ($("#lvRepl")) $("#lvRepl").innerHTML = replHTML(d); return d; } catch (x) { if ($("#lvRepl")) $("#lvRepl").innerHTML = `<div class="pb err">${esc(x.message)}</div>`; } };
    const [ld, rd] = await Promise.all([refreshLoad(), refreshRepl()]);
    if (!(ld && ld.running) && !(rd && rd.replicating)) return;
    const iv = setInterval(async () => {
      if (!document.body.contains(box)) return clearInterval(iv);
      const [l2, r2] = await Promise.all([ld && ld.running ? refreshLoad() : null, refreshRepl()]);
      if (l2 && !l2.running) ld.running = false;
      if (!(ld && ld.running) && r2 && !r2.replicating) clearInterval(iv);
    }, 10000);
  }
  MMX.taskTabs.push({key: "live", label: "Live", render: liveTab});
  MMX._live = {stripHTML, hbar, lineChart, loadHTML, replHTML, clock, freezeSeconds};
})();

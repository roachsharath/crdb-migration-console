// Resilience demo: a 3-node CockroachDB cluster keeps serving reads and writes while a node fails (admin only).
// Server side: ext/resilience.py (+ lab/crdb3/cluster.sh). Charts are inline SVG, redrawn every 2 s.
(function () {
  "use strict";
  const NODE_VARS = ["--rz1", "--rz2", "--rz3"];

  /* ---------------- pure helpers (no DOM; node-testable via window.MMXResilience) ---------------- */
  const niceMax = v => { if (!(v > 0)) return 1; const e = Math.pow(10, Math.floor(Math.log10(v))); const f = v / e; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * e; };
  const fmt = v => v == null ? "–" : v >= 100 ? Math.round(v).toString() : v >= 10 ? v.toFixed(1).replace(/\.0$/, "") : (+v.toFixed(2)).toString();
  const clock = s => new Date(s * 1000).toTimeString().slice(0, 8);
  const evColor = k => ({kill: "var(--bad)", "stop-node": "var(--bad)", "start-node": "var(--ok)", "node-back": "var(--ok)", cluster: "var(--info)"}[k] || "var(--muted)");

  // pts: [[sec, ok, err, failovers, p50, p99, {gatewayNode: ok}]...]; kind: "ops" | "errors" | "latency"
  function chartSVG(kind, pts, events, opt = {}) {
    const W = 920, H = opt.h || 170, L = 46, R = 14, T = 22, B = 24, iw = W - L - R, ih = H - T - B;
    const t0 = opt.t0 ?? (pts.length ? pts[0][0] : 0), win = opt.window || Math.max(1, pts.length);
    const x = s => L + (s - t0) / win * iw, bw = Math.max(1, iw / win);
    let ymax, body = "", legend = [];
    if (kind === "ops") {
      const tot = p => p[1];
      ymax = niceMax(Math.max(opt.rate ? opt.rate * 1.25 : 1, ...pts.map(tot)));
      const y = v => T + ih - v / ymax * ih;
      const base = pts.map(() => 0);
      for (let n = 1; n <= 3; n++) {   // stacked area: which node served each transaction
        const top = pts.map((p, i) => base[i] + ((p[6] || {})[n] || (p[6] || {})[String(n)] || 0));
        if (top.some((v, i) => v !== base[i])) {
          const up = pts.map((p, i) => `${x(p[0]).toFixed(1)},${y(top[i]).toFixed(1)} ${(x(p[0]) + bw).toFixed(1)},${y(top[i]).toFixed(1)}`).join(" ");
          const dn = pts.map((p, i) => `${(x(p[0]) + bw).toFixed(1)},${y(base[i]).toFixed(1)} ${x(p[0]).toFixed(1)},${y(base[i]).toFixed(1)}`).reverse().join(" ");
          body += `<polygon points="${up} ${dn}" fill="var(${NODE_VARS[n - 1]})" fill-opacity=".78" stroke="none"/>`;
        }
        top.forEach((v, i) => base[i] = v);
        legend.push([`via n${n}`, `var(${NODE_VARS[n - 1]})`]);
      }
      if (opt.rate) body += `<line x1="${L}" x2="${L + iw}" y1="${y(opt.rate)}" y2="${y(opt.rate)}" stroke="var(--muted)" stroke-dasharray="4 4" stroke-width="1"/><text x="${L + iw - 4}" y="${y(opt.rate) - 4}" text-anchor="end" font-size="10.5" fill="var(--muted)">target ${opt.rate}/s</text>`;
    } else if (kind === "errors") {
      ymax = niceMax(Math.max(4, ...pts.map(p => p[2] + p[3])));
      const y = v => T + ih - v / ymax * ih;
      pts.forEach(p => {
        if (p[2]) body += `<rect x="${x(p[0]).toFixed(1)}" y="${y(p[2]).toFixed(1)}" width="${Math.max(1, bw - .5).toFixed(1)}" height="${(ih - (y(p[2]) - T)).toFixed(1)}" fill="var(--bad)"/>`;
        if (p[3]) body += `<rect x="${x(p[0]).toFixed(1)}" y="${y(p[2] + p[3]).toFixed(1)}" width="${Math.max(1, bw - .5).toFixed(1)}" height="${(y(p[2]) - y(p[2] + p[3])).toFixed(1)}" fill="var(--warn)"/>`;
      });
      legend = [["failed transactions", "var(--bad)"], ["retried on another node (succeeded)", "var(--warn)"]];
    } else {
      const vals = pts.flatMap(p => [p[4], p[5]]).filter(v => v != null);
      ymax = niceMax(Math.max(10, ...vals));
      const y = v => T + ih - Math.min(v, ymax) / ymax * ih;
      const line = (idx, color, w) => {
        let d = "", pen = false;
        pts.forEach(p => { const v = p[idx]; if (v == null) { pen = false; return; } d += `${pen ? "L" : "M"}${(x(p[0]) + bw / 2).toFixed(1)},${y(v).toFixed(1)}`; pen = true; });
        return d ? `<path d="${d}" fill="none" stroke="${color}" stroke-width="${w}" stroke-linejoin="round" stroke-linecap="round"/>` : "";
      };
      body = line(4, "var(--muted)", 1.4) + line(5, "var(--accent)", 2);
      legend = [["p99", "var(--accent)"], ["p50", "var(--muted)"]];
    }
    const y = v => T + ih - v / ymax * ih;
    let grid = "";
    for (let i = 0; i <= 4; i++) {
      const v = ymax * i / 4;
      grid += `<line x1="${L}" x2="${L + iw}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}" stroke="var(--line)" stroke-width="1"/>` +
              `<text x="${L - 6}" y="${(y(v) + 3.5).toFixed(1)}" text-anchor="end" font-size="10.5" fill="var(--muted)">${fmt(v)}</text>`;
    }
    const step = win <= 120 ? 30 : win <= 300 ? 60 : 120;
    for (let s = Math.ceil(t0 / step) * step; s <= t0 + win; s += step)
      grid += `<text x="${x(s).toFixed(1)}" y="${H - 6}" text-anchor="middle" font-size="10.5" fill="var(--muted)">${clock(s)}</text>`;
    let marks = "";
    const rows = [];
    (events || []).filter(e => e.t >= t0 && e.t <= t0 + win && e.kind !== "probe").forEach(e => {
      const ex = x(e.t).toFixed(1), c = evColor(e.kind);
      marks += `<line x1="${ex}" x2="${ex}" y1="${T - 4}" y2="${T + ih}" stroke="${c}" stroke-width="1.6" stroke-dasharray="5 3"/>`;
      if (opt.labels) {   // greedy row packing so labels of nearby events don't overlap
        const w = String(e.label).length * 6.3 + 6, right = +ex + 4 + w > L + iw;
        const a = right ? +ex - 4 - w : +ex + 4, b = a + w;
        let r = rows.findIndex(iv => iv.every(([p, q]) => b < p || a > q));
        if (r < 0) { r = rows.length; rows.push([]); }
        rows[r].push([a, b]);
        marks += `<text x="${right ? +ex - 4 : +ex + 4}" y="${T + 9 + r * 13}" text-anchor="${right ? "end" : "start"}" font-size="11" font-weight="600" fill="${c}" paint-order="stroke" stroke="var(--panel)" stroke-width="3">${esc0(e.label)}</text>`;
      }
    });
    const tips = pts.map(p => `<rect x="${x(p[0]).toFixed(1)}" y="${T}" width="${bw.toFixed(1)}" height="${ih}" fill="transparent"><title>${clock(p[0])}  ${p[1]} ok · ${p[2]} errors · ${p[3]} failovers · p50 ${fmt(p[4])} ms · p99 ${fmt(p[5])} ms</title></rect>`).join("");
    const leg = legend.map(([t, c], i) => `<g transform="translate(${L + i * 150},4)"><rect width="10" height="10" rx="2" fill="${c}"/><text x="14" y="9" font-size="11" fill="var(--muted)">${t}</text></g>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="${kind} chart" style="display:block">${grid}${body}${marks}${leg}${tips}</svg>`;
  }
  function esc0(s) { return String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c])); }

  // window summary: rate, errors, latency over the last `secs` seconds that have data
  function summary(pts, secs) {
    const s = pts.slice(-secs), ok = s.reduce((a, p) => a + p[1], 0), err = s.reduce((a, p) => a + p[2], 0), fo = s.reduce((a, p) => a + p[3], 0);
    const p99 = s.map(p => p[5]).filter(v => v != null).sort((a, b) => a - b), p50 = s.map(p => p[4]).filter(v => v != null).sort((a, b) => a - b);
    return {ops: s.length ? ok / s.length : 0, ok, err, fo, p99: p99.length ? p99[Math.floor(p99.length / 2)] : null, p50: p50.length ? p50[Math.floor(p50.length / 2)] : null,
            p99max: p99.length ? p99[p99.length - 1] : null};
  }

  // replica diagram: 3 nodes x 6 sample ranges (illustrative leaseholders spread over live nodes)
  function replicaSVG(up) {
    const W = 920, H = 190, nodes = [1, 2, 3], live = nodes.filter(n => up[n - 1]), R = 6;
    let g = "";
    nodes.forEach((n, i) => {
      const x0 = 20 + i * 300, alive = up[i];
      g += `<rect x="${x0}" y="10" width="280" height="130" rx="10" fill="${alive ? "var(--soft)" : "var(--bad-soft)"}" stroke="${alive ? `var(${NODE_VARS[i]})` : "var(--bad)"}" stroke-width="2" ${alive ? "" : 'stroke-dasharray="6 4"'}/>`;
      g += `<text x="${x0 + 14}" y="32" font-size="14" font-weight="700" fill="var(--fg)">n${n}</text><text x="${x0 + 266}" y="32" text-anchor="end" font-size="12" font-weight="600" fill="${alive ? "var(--ok)" : "var(--bad)"}">${alive ? "serving" : "down"}</text>`;
      for (let r = 0; r < R; r++) {
        const lh = live.length >= 2 ? live[r % live.length] === n : false;
        const cx = x0 + 16 + (r % 3) * 88, cy = 46 + Math.floor(r / 3) * 44;
        g += `<rect x="${cx}" y="${cy}" width="76" height="34" rx="6" fill="${!alive ? "var(--panel)" : lh ? `var(${NODE_VARS[i]})` : "var(--panel)"}" stroke="${alive ? `var(${NODE_VARS[i]})` : "var(--line)"}" stroke-width="1.5" ${alive ? "" : 'opacity=".55"'}/>` +
             `<text x="${cx + 38}" y="${cy + 15}" text-anchor="middle" font-size="12" font-weight="700" fill="${alive && lh ? "var(--panel)" : alive ? "var(--fg)" : "var(--muted)"}">R${r + 1}</text>` +
             `<text x="${cx + 38}" y="${cy + 28}" text-anchor="middle" font-size="9.5" fill="${alive && lh ? "var(--panel)" : "var(--muted)"}">${!alive ? "behind" : lh ? "leaseholder" : "replica"}</text>`;
      }
      if (!alive) g += `<line x1="${x0 + 100}" y1="40" x2="${x0 + 180}" y2="120" stroke="var(--bad)" stroke-width="4" stroke-linecap="round" opacity=".7"/><line x1="${x0 + 180}" y1="40" x2="${x0 + 100}" y2="120" stroke="var(--bad)" stroke-width="4" stroke-linecap="round" opacity=".7"/>`;
    });
    const n = live.length, ok = n >= 2;
    const msg = n === 3 ? "Every range: 3 of 3 replicas up. A write commits once 2 of them (a majority) have it."
      : n === 2 ? "Every range still has 2 of 3 replicas: a majority. Leases moved to the live nodes; reads and writes continue."
      : n === 1 ? "Only 1 of 3 replicas per range: no majority. Writes stop rather than risk diverging copies (no split brain)."
      : "Cluster stopped.";
    g += `<text x="${W / 2}" y="170" text-anchor="middle" font-size="13.5" font-weight="700" fill="${ok ? "var(--ok)" : "var(--bad)"}">${msg}</text>`;
    return `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="replica placement" style="display:block">${g}</svg>`;
  }

  window.MMXResilience = {chartSVG, replicaSVG, summary, niceMax, fmt};
  if (typeof me === "undefined" || !(me && me.admin)) return;

  /* ---------------- page ---------------- */
  const css = document.createElement("style");
  css.textContent = `:root{--rz1:#6933ff;--rz2:#0972d3;--rz3:#0b8a7a}
    @media (prefers-color-scheme:dark){:root:not([data-theme=light]){--rz1:#9f84ff;--rz2:#6cb2ff;--rz3:#3fd0b8}}
    :root[data-theme=dark]{--rz1:#9f84ff;--rz2:#6cb2ff;--rz3:#3fd0b8}
    .rz-nodes{display:grid;grid-template-columns:repeat(auto-fit,minmax(240px,1fr));gap:14px;margin-bottom:18px}
    .rz-node{border:1px solid var(--line);border-top:4px solid var(--c);border-radius:10px;background:var(--panel);padding:14px 16px;transition:background .3s}
    .rz-node.down{border-top-color:var(--bad);background:var(--bad-soft)}
    .rz-node .t{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px}.rz-node .t b{font-size:18px}
    .rz-node .m{display:grid;grid-template-columns:1fr 1fr;gap:8px 12px;margin:10px 0}
    .rz-node .acts{display:flex;gap:6px;flex-wrap:wrap}
    .rz-tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:12px;margin-bottom:18px}
    .rz-tile{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
    .rz-tile .k{color:var(--muted);font-size:12px}.rz-tile .v{font-size:26px;font-weight:700;margin-top:2px;font-variant-numeric:tabular-nums}
    .rz-tile .s{color:var(--muted);font-size:11.5px}
    .rz-tile.good .v{color:var(--ok)}.rz-tile.bad .v{color:var(--bad)}
    .rz-ch h3{font-size:13px;margin:12px 0 2px;color:var(--fg)}.rz-ch h3 span{color:var(--muted);font-weight:400}
    .rz-win{display:flex;gap:4px}.rz-win .btn{padding:3px 10px}.rz-win .btn.on{background:var(--accent-soft);border-color:var(--accent)}
    .rz-badge{display:inline-block;font-size:11px;font-weight:700;padding:1px 7px;border-radius:9px;background:var(--accent-soft);color:var(--accent);margin-left:6px}
    .rz-phase{display:flex;gap:3px;margin:8px 0}.rz-phase i{flex:1;height:8px;border-radius:3px;background:var(--line)}.rz-phase i.done{background:var(--ok)}.rz-phase i.run{background:var(--info)}`;
  document.head.appendChild(css);

  let win = 300, attached = "", tasksLoaded = false, last = null, inflight = false;

  view.addEventListener("click", e => onClick(e));   // once; onClick ignores clicks on other pages
  MMX.nav.push({sec: "Explore", href: "#/resilience", key: "resilience", label: "Resilience"});
  MMX.pages.resilience = () => {
    view.innerHTML = `<div class="crumb">Explore › Resilience</div>
      <div class="head"><div><h1>Resilience: a node fails, the migration keeps going</h1>
        <p>A local 3-node CockroachDB cluster (SQL ports 26401-26403). Crash a node while transactions run, watch them carry on, bring it back.</p></div>
        <div style="display:flex;gap:8px;flex-wrap:wrap" id="rzClusterBtns"></div></div>
      <div id="rzAction"></div>
      <div class="callout"><b>Why it keeps working.</b> CockroachDB splits data into ranges and keeps <b>3 replicas</b> of each range, one per node.
        A write commits once a <b>majority</b> (2 of 3) has it. When a node stops, the other two still form a majority, so reads and writes continue;
        the leases it held move to the survivors within seconds (a crashed leaseholder means a pause of a few seconds for its ranges: slower, not failed; a graceful stop hands leases over first, so there is no pause). When it returns it <b>catches up</b> from the others and takes traffic again. Clients just reconnect to any other node, as a load balancer would.</div>
      <div class="rz-nodes" id="rzNodes"></div>
      <div class="rz-tiles" id="rzTiles"></div>
      <div class="panel"><div class="ph"><h2>Live probe</h2><div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap">
          <div class="rz-win" id="rzWin">${[120, 300, 600].map(w => `<button class="btn ${w === win ? "on" : ""}" data-w="${w}">${w / 60} min</button>`).join("")}</div>
          <span id="rzProbeBtns"></span></div></div>
        <div class="pb"><p class="hint" style="margin-top:0">${"4 clients, 20 transactions/s in total: each one inserts a row into <span class=\"mono\">resilience.probe</span> and reads it back in one transaction, through whichever node it is connected to. If that node disappears the client reconnects to the next one and retries."}</p>
          <div class="rz-ch" id="rzCharts"><div class="empty">Loading…</div></div></div></div>
      <div class="panel"><div class="ph"><h2>Replicas and majority</h2><span class="hint">illustration: 6 sample ranges, live state of the nodes</span></div><div class="pb" id="rzDiagram"></div></div>
      <div class="panel"><div class="ph"><h2>Attach a migration task</h2><select id="rzTask" style="max-width:340px"><option value="">(none)</option></select></div>
        <div class="pb" id="rzTaskBody"><p class="hint" style="margin:0">Tasks whose target is this cluster show up here (endpoint <span class="mono">postgresql://root@localhost:26401/&lt;db&gt;?sslmode=disable</span>, see the top of <span class="mono">lab/crdb3/cluster.sh</span>). Run its load or replication, then crash a node: the row counts keep growing.</p></div></div>
      <div class="panel"><div class="ph"><h2>Recent probe errors</h2></div><div class="pb"><div class="console" id="rzErrs" style="max-height:180px">none</div></div></div>`;
    $("#rzWin").onclick = e => { const b = e.target.closest("[data-w]"); if (!b) return; win = +b.dataset.w; $("#rzWin").querySelectorAll(".btn").forEach(x => x.classList.toggle("on", x === b)); load(); };
    $("#rzTask").onchange = e => { attached = e.target.value; load(); };
    tasksLoaded = false; last = null;
    load();
    pollTimer = setInterval(() => { if (location.hash.startsWith("#/resilience")) load(); else clearInterval(pollTimer); }, 2000);
  };

  async function act(path, title, body, okLabel) {
    if (title && !(await confirmModal(title, body, okLabel))) return;
    try { await api("/api/x/resilience/" + path, {method: "POST"}); setTimeout(load, 300); }
    catch (x) { toast(x.message); }
  }

  function onClick(e) {
    const b = e.target.closest("[data-rz]"); if (!b || !location.hash.startsWith("#/resilience")) return;
    const [what, n] = b.dataset.rz.split(":");
    const live = last ? last.cluster.nodes.filter(x => x.proc !== "down").length : 3;
    const warn2 = live <= 2 ? `<div class="callout warn">Only ${live} node(s) are up: stopping another one leaves ranges without a majority, so writes <b>will</b> stop until a node returns. That is the point where a 3-node cluster can no longer tolerate failures.</div>` : "";
    ({
      "start": () => act("cluster/start", null),
      "stop": () => act("cluster/stop", "Stop the whole cluster?", "<p>All three nodes stop. The data stays on disk (<span class=\"mono\">~/.mm-lab/crdb3</span>) and comes back with Start cluster. The probe stops too.</p>", "Stop cluster"),
      "reset": () => act("cluster/reset", "Delete the demo cluster?", "<p>Kills the three nodes and deletes their stores, including any migrated data on this cluster. Start cluster creates a fresh one.</p>", "Delete"),
      "kill": () => act(`node/${n}/kill`, `Crash node n${n}?`, `<p>Sends <span class="mono">kill -9</span> to n${n}: no warning, no drain, like pulling the power cord. Its clients lose their connection and reconnect to another node; leases it held move to the survivors after a few seconds.</p>${warn2}`, `Crash n${n}`),
      "stopn": () => act(`node/${n}/stop`, `Stop node n${n} gracefully?`, `<p>n${n} drains first (hands its leases to the other nodes, finishes in-flight statements), then stops: what a rolling upgrade does.</p>${warn2}`, `Stop n${n}`),
      "startn": () => act(`node/${n}/start`, null),
      "pstart": () => act("probe/start", null),
      "pstop": () => act("probe/stop", null),
      "pclear": () => act("probe/clear", null),
    }[what] || (() => {}))();
  }

  function nodeCard(nd, d, sumNow) {
    const down = nd.proc === "down", c = `var(${NODE_VARS[nd.n - 1]})`, busy = !!d.action.busy;
    const state = down ? `<span class="chip bad">Down</span>` : nd.proc !== "ready" ? `<span class="chip warn">${d.cluster.initialized ? "Starting" : "Not initialised"}</span>`
      : nd.liveness === "draining" ? `<span class="chip warn">Draining</span>` : `<span class="chip ok">Serving</span>`;
    const conns = Object.values(d.probe.conns || {}).filter(v => v === nd.n).length;
    const via = sumNow[nd.n] || 0;
    const lh = d.cluster.probe_leaseholder === nd.n ? `<span class="rz-badge" title="the probe table's range lease is on this node">probe leaseholder</span>` : "";
    const stale = down && nd.replicas != null;
    const cluster = d.cluster.live > 0 && d.cluster.initialized;
    return `<div class="rz-node ${down ? "down" : ""}" style="--c:${c}">
      <div class="t"><div><b>n${nd.n}</b>${lh}<div class="hint mono">SQL :${nd.sql} · UI :${nd.http}${nd.node_id ? ` · node id ${nd.node_id}` : ""}</div></div>${state}</div>
      <div class="m">${kv("Replicas" + (stale ? " (last known)" : ""), fmt(nd.replicas))}${kv("Leaseholders", fmt(nd.leaseholders))}
        ${kv("Probe clients", down ? "0" : String(conns))}${kv("Transactions via this node", down ? "0/s" : `${fmt(via)}/s`)}</div>
      ${!down && nd.liveness && nd.liveness !== "live" ? `<p class="hint">liveness: ${esc(nd.liveness)}</p>` : ""}
      ${down && nd.liveness === "live" ? `<p class="hint">The cluster still sees its liveness record for a few seconds, then marks it unavailable.</p>` : ""}
      <div class="acts">${down
        ? (cluster ? `<button class="btn primary" data-rz="startn:${nd.n}" ${busy ? "disabled" : ""}>Start n${nd.n}</button>` : "")
        : `<button class="btn danger" data-rz="kill:${nd.n}" ${busy ? "disabled" : ""}>Crash (kill -9)</button><button class="btn" data-rz="stopn:${nd.n}" ${busy ? "disabled" : ""}>Stop gracefully</button>
           <a class="btn link" href="http://localhost:${nd.http}" target="_blank" rel="noopener">DB Console</a>`}</div></div>`;
  }

  function tile(k, v, s, cls = "") { return `<div class="rz-tile ${cls}"><div class="k">${esc(k)}</div><div class="v">${v}</div><div class="s">${s || "&nbsp;"}</div></div>`; }

  async function load() {
    if (inflight) return; inflight = true;
    let d;
    try { d = await api(`/api/x/resilience/status?window=${win}${attached ? `&task=${encodeURIComponent(attached)}` : ""}`); }
    catch (x) { inflight = false; const a = $("#rzAction"); if (a) a.innerHTML = `<div class="callout warn">${esc(x.message)}</div>`; return; }
    inflight = false;
    if (!location.hash.startsWith("#/resilience") || !$("#rzNodes")) return;
    last = d;
    const C = d.cluster, up = C.nodes.map(n => n.proc !== "down"), anyUp = up.some(Boolean), busy = !!d.action.busy;
    $("#rzClusterBtns").innerHTML = !anyUp
      ? `<button class="btn primary" data-rz="start" ${busy ? "disabled" : ""}>Start cluster</button>${C.initialized ? `<button class="btn danger" data-rz="reset" ${busy ? "disabled" : ""}>Delete cluster</button>` : ""}`
      : `${up.every(Boolean) ? "" : `<button class="btn" data-rz="start" ${busy ? "disabled" : ""}>Start all nodes</button>`}<button class="btn" data-rz="stop" ${busy ? "disabled" : ""}>Stop cluster</button><button class="btn danger" data-rz="reset" ${busy ? "disabled" : ""}>Delete cluster</button>`;
    $("#rzAction").innerHTML = busy ? `<div class="callout"><span class="chip run">Working</span> ${esc(d.action.busy)}…</div>`
      : d.action.rc ? `<div class="callout warn"><b>Last action failed.</b><pre class="mono" style="white-space:pre-wrap;margin:6px 0 0">${esc(d.action.out)}</pre></div>`
      : !anyUp ? `<div class="callout warn">The demo cluster is not running. <b>Start cluster</b> creates it on first use (3 nodes, ~400 MB of memory in all) under <span class="mono">${esc(C.store)}</span>.</div>` : "";
    const pts = d.points, lastSec = pts.length ? pts[pts.length - 1] : null, gwNow = {};
    pts.slice(-3).forEach(p => Object.entries(p[6] || {}).forEach(([k, v]) => gwNow[k] = (gwNow[k] || 0) + v / 3));
    $("#rzNodes").innerHTML = C.nodes.map(nd => nodeCard(nd, d, gwNow)).join("");
    const s10 = MMXResilience.summary(pts, 10), all = d.totals, live = up.filter(Boolean).length;
    const stalled = d.probe.running && pts.length >= 3 && pts.slice(-3).every(p => !p[1]) && (Date.now() / 1000 - (d.probe.started || 0)) > 5;
    const rate = all.ok + all.err ? (100 * all.ok / (all.ok + all.err)) : null;
    $("#rzTiles").innerHTML = [
      tile("Nodes up", `${live}/3`, live === 3 ? "full strength" : live === 2 ? "1 down: majority intact" : live === 1 ? "no majority" : "stopped", live >= 2 ? "good" : "bad"),
      tile("Transactions/s", d.probe.running ? fmt(s10.ops) : "–", !d.probe.running ? "probe stopped" : stalled ? "stalled: no commits in the last 3 s" : "last 10 s", stalled ? "bad" : ""),
      tile("Success rate", rate == null ? "–" : (rate >= 99.995 ? "100" : rate.toFixed(2)) + "%", `${all.ok.toLocaleString()} ok of ${(all.ok + all.err).toLocaleString()}`, rate == null ? "" : all.err ? "bad" : "good"),
      tile("Errors", all.err.toLocaleString(), `${s10.err} in the last 10 s`, all.err ? "bad" : "good"),
      tile("Failovers", all.fo.toLocaleString(), "client moved to another node"),
      tile("p99 latency", s10.p99 == null ? "–" : fmt(s10.p99) + " ms", s10.p50 == null ? "" : `p50 ${fmt(s10.p50)} ms`),
      tile("Ranges", C.ranges.total == null ? "–" : String(C.ranges.total), C.ranges.underreplicated == null ? "" : `${C.ranges.underreplicated} under-replicated · ${C.ranges.unavailable} unavailable`, C.ranges.unavailable ? "bad" : ""),
    ].join("");
    $("#rzProbeBtns").innerHTML = d.probe.running
      ? `<button class="btn" data-rz="pstop">Stop probe</button>`
      : `<button class="btn primary" data-rz="pstart" ${anyUp ? "" : "disabled"}>Start probe</button>${all.ok + all.err ? ` <button class="btn link" data-rz="pclear">Clear</button>` : ""}`;
    const opt = {t0: d.now - win, window: win, rate: d.probe.rate};
    const hasData = pts.some(p => p[1] || p[2]);
    $("#rzCharts").innerHTML = !hasData && !d.events.length ? `<div class="empty">${anyUp ? "Press <b>Start probe</b>, then crash a node." : "Start the cluster first."}</div>`
      : `<h3>Committed transactions per second <span>· coloured by the node that served them</span></h3>${chartSVG("ops", pts, d.events, {...opt, labels: true})}
         <h3>Errors per second <span>· a client whose node vanished retries once on another node</span></h3>${chartSVG("errors", pts, d.events, {...opt, h: 120})}
         <h3>Latency, ms <span>· per second</span></h3>${chartSVG("latency", pts, d.events, opt)}`;
    $("#rzDiagram").innerHTML = replicaSVG(up);
    $("#rzErrs").textContent = d.errors.length ? d.errors.map(e => `${clock(e.t)}  ${e.node ? "n" + e.node + "  " : ""}${e.msg}`).join("\n") : "none";
    if (!tasksLoaded) {
      tasksLoaded = true;
      api("/api/x/resilience/tasks").then(r => {
        const sel = $("#rzTask"); if (!sel) return;
        sel.innerHTML = `<option value="">${r.tasks.length ? "(none)" : "(no task targets this cluster)"}</option>` + r.tasks.map(t => `<option value="${esc(t.name)}" ${t.name === attached ? "selected" : ""}>${esc(t.name)} → :${t.port}/${esc(t.db)}</option>`).join("");
      }).catch(() => {});
    }
    if (d.task) {
      const t = d.task;
      $("#rzTaskBody").innerHTML = t.error ? `<div class="callout warn">${esc(t.error)}</div>` : `
        <div class="grid">${kv("Task", `<a href="#/task/${encodeURIComponent(t.name)}">${esc(t.name)}</a>`)}${kv("Target database", `<span class="mono">${esc(t.db)}</span>`)}
          ${kv("Steps done", `${t.phases.filter(p => p.status === "done").length} of ${t.phases.length}`)}${kv("Now", t.job && t.job.status === "running" ? `<span class="chip run">${esc(t.job.cmd || "running")}</span>` : esc(t.next || "complete"))}</div>
        <div class="rz-phase" title="${esc(t.phases.map(p => `${p.label}: ${p.status}`).join(" · "))}">${t.phases.map(p => `<i class="${p.status === "done" ? "done" : p.status === "running" || p.status === "in-progress" ? "run" : ""}"></i>`).join("")}</div>
        ${t.tables ? `<div class="tw"><table><tr><th>Table on the target</th><th>Rows (estimated)</th></tr>${t.tables.map(r => `<tr><td class="mono">${esc(r.table)}</td><td>${r.rows.toLocaleString()}</td></tr>`).join("")}</table></div><p class="hint">Read through n${t.via}.</p>`
          : `<p class="hint">${esc(t.tables_error || "no tables yet")}</p>`}`;
    }
  }
})();

// Side-by-side proof: a "Compare" button on each proven statement (Oracle vs CockroachDB: SQL, first rows, latency,
// verdict) and a summary strip on the Application tab. Reads item.proof.evidence written by app/prove.py equivalence;
// statements without evidence (older inventories) get no button.
(function () {
  const $1 = s => document.querySelector(s);
  const median = a => { if (!a.length) return null; const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
  const fmtMs = v => v == null ? "–" : v < 1 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v).toLocaleString();
  const hasEv = i => !!(i && i.proof && i.proof.evidence && i.proof.evidence.oracle);
  const where = i => i.kind === "view" ? "view " + i.object : String(i.file || "").split("/").pop() + ":" + i.line;

  function style() {
    if ($1("#mmxProofCss")) return;
    const s = document.createElement("style"); s.id = "mmxProofCss";
    s.textContent = `
.pf-strip{display:flex;align-items:center;gap:18px;flex-wrap:wrap;padding:12px 18px}
.pf-strip .pf-num{font-size:15px;font-weight:600}.pf-strip svg{max-width:100%}
.pf-cols{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:12px}
@media (max-width:800px){.pf-cols{grid-template-columns:1fr}}
.pf-side{border:1px solid var(--line);border-radius:8px;min-width:0;display:flex;flex-direction:column}
.pf-side>.pf-h{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:8px 12px;border-bottom:1px solid var(--line);background:var(--soft);border-radius:8px 8px 0 0}
.pf-side>.pf-h h3{margin:0;font-size:14px}
.pf-side pre{margin:0;padding:10px 12px;white-space:pre-wrap;word-break:break-word;font:12px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;max-height:220px;overflow:auto;border-bottom:1px solid var(--line)}
.pf-side .tw{overflow:auto;max-height:260px}.pf-side table{font-size:12px}.pf-side td,.pf-side th{padding:5px 8px;white-space:nowrap}
.pf-side tr.pf-diff td{background:var(--bad-soft);color:var(--bad)}
.pf-side .pf-foot{padding:8px 12px;color:var(--muted);font-size:12px;margin-top:auto}
.pf-add{background:var(--accent-soft);color:var(--accent);border-radius:3px}.pf-del{background:var(--bad-soft);color:var(--bad);border-radius:3px;text-decoration:line-through}
.pf-verdict{padding:10px 14px;border-radius:8px;margin-top:12px;font-weight:600}
.pf-verdict .hint{font-weight:400}
.pf-verdict.ok{background:var(--ok-soft);color:var(--ok)}.pf-verdict.bad{background:var(--bad-soft);color:var(--bad)}.pf-verdict.warn{background:var(--warn-soft);color:var(--warn)}
.pf-null{color:var(--muted);font-style:italic}`;
    document.head.appendChild(s);
  }

  // word-level diff of the two SQL texts, so what the rule rewrite / AI changed stands out
  function diffSql(a, b) {
    const ta = a.match(/\s+|[\w$#]+|'(?:''|[^'])*'|./g) || [], tb = b.match(/\s+|[\w$#]+|'(?:''|[^'])*'|./g) || [];
    if (ta.length * tb.length > 2.5e6) return [esc(a), esc(b)];
    const n = ta.length, m = tb.length, L = Array.from({length: n + 1}, () => new Uint16Array(m + 1));
    const eq = (x, y) => x === y || (/^\s+$/.test(x) && /^\s+$/.test(y));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = eq(ta[i], tb[j]) ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
    let i = 0, j = 0; const oa = [], ob = [];
    const mark = (out, tok, cls) => out.push(/^\s+$/.test(tok) ? esc(tok) : `<span class="${cls}">${esc(tok)}</span>`);
    while (i < n && j < m) {
      if (eq(ta[i], tb[j])) { oa.push(esc(ta[i++])); ob.push(esc(tb[j++])); }
      else if (L[i + 1][j] >= L[i][j + 1]) mark(oa, ta[i++], "pf-del");
      else mark(ob, tb[j++], "pf-add");
    }
    while (i < n) mark(oa, ta[i++], "pf-del");
    while (j < m) mark(ob, tb[j++], "pf-add");
    return [oa.join(""), ob.join("")];
  }

  function resultTable(s) {
    if (s.error) return `<div class="err" style="margin:10px 12px">${esc(s.error)}</div>`;
    if (s.rowcount != null) return `<div style="padding:10px 12px"><b>${esc(s.rowcount)}</b> row(s) changed <span class="hint">(write, rolled back)</span></div>`;
    const diff = new Set(s.differs || []), cols = s.columns || [];
    if (!(s.rows || []).length) return `<div class="empty" style="padding:14px">No rows</div>`;
    return `<div class="tw"><table><tr>${cols.map(c => `<th>${esc(c)}</th>`).join("")}${(s.ncols || 0) > cols.length ? "<th>…</th>" : ""}</tr>
      ${s.rows.map((r, k) => `<tr class="${diff.has(k) ? "pf-diff" : ""}" ${diff.has(k) ? 'title="This row is not in the other database\'s result"' : ""}>${r.map(v => v == null ? '<td class="pf-null">NULL</td>' : `<td>${esc(v)}</td>`).join("")}</tr>`).join("")}</table></div>`;
  }

  function countLine(s) {
    if (s.error) return "error";
    if (s.rowcount != null) return `${s.rowcount} row(s) changed`;
    const n = s.row_count || 0, shown = (s.rows || []).length;
    return `${n.toLocaleString()}${s.more ? "+" : ""} row(s)${n > shown ? `, first ${shown} shown` : ""}`;
  }

  function latencyBars(o, c) {
    if (o == null || c == null) return "";
    const W = 560, max = Math.max(o, c, 0.001), lab = 110, bw = W - lab - 90;
    const bar = (y, label, v, color) => `<text x="0" y="${y + 13}" fill="var(--fg)" font-size="12">${label}</text>
      <rect x="${lab}" y="${y}" width="${Math.max(2, bw * v / max).toFixed(1)}" height="18" rx="3" fill="${color}"/>
      <text x="${lab + Math.max(2, bw * v / max) + 6}" y="${y + 13}" fill="var(--fg)" font-size="12" font-weight="600">${fmtMs(v)} ms</text>`;
    const r = c > 0 && o > 0 ? (o >= c ? `CockroachDB ${(o / c).toFixed(1)}× faster` : `CockroachDB ${(c / o).toFixed(1)}× slower`) : "";
    return `<div style="margin-top:14px"><div class="hint" style="margin-bottom:4px">Execution time, first run (execute + fetch, from the proof host)${r ? " · " + esc(r) : ""}</div>
      <svg viewBox="0 0 ${W} 48" width="100%" style="max-width:${W}px" role="img" aria-label="Oracle ${fmtMs(o)} ms, CockroachDB ${fmtMs(c)} ms">
      ${bar(2, "Oracle", o, "var(--muted)")}${bar(26, "CockroachDB", c, "var(--accent)")}</svg></div>`;
  }

  function verdict(i) {
    const p = i.proof, ev = p.evidence, runs = p.runs || [];
    const nruns = runs.filter(r => r.status === "match").length;
    if (p.status === "match") return `<div class="pf-verdict ok">Identical: ${esc(p.detail || "")}
      <div class="hint">${nruns > 1 ? `${nruns} sample bind sets compared, all identical; the first is shown.` : "Compared on the same migrated data."}</div></div>`;
    if (p.status === "mismatch") {
      const d = (ev.oracle.differs || []).length + ((ev.cockroachdb || {}).differs || []).length;
      return `<div class="pf-verdict bad">Results differ: ${esc(p.detail || "")}
        <div class="hint">${d ? "Highlighted rows are missing from the other database's result." : "The rows shown match; the difference is further down, in the order, or in the count."}${runs.length > 1 ? ` Differs on sample ${runs.length} of the bind sets (the first is shown).` : ""}</div></div>`;
    }
    if (p.status === "manual") return `<div class="pf-verdict warn">Application change needed: ${esc(p.detail || "")}</div>`;
    if (p.status === "fails") return `<div class="pf-verdict bad">The conversion fails on CockroachDB: ${esc(p.detail || "")}</div>`;
    if (p.status === "source error") return `<div class="pf-verdict warn">The original fails on Oracle, so it can't be compared: ${esc(p.detail || "")}</div>`;
    return `<div class="pf-verdict warn">${esc(p.status)}: ${esc(p.detail || "")}</div>`;
  }

  function openCompare(i) {
    style();
    const p = i.proof, ev = p.evidence, o = ev.oracle, c = ev.cockroachdb || {sql: "", error: "not run (the original failed on Oracle)"};
    const conv = p.converted || "original";
    const changed = conv !== "original" && o.sql && c.sql;
    const [os, cs] = changed ? diffSql(o.sql, c.sql) : [esc(o.sql), esc(c.sql)];
    const convChip = conv === "original" ? '<span class="chip ok">runs as is</span>'
      : conv === "AI" ? '<span class="chip run">AI conversion</span>' : `<span class="chip warn">${esc(conv)}</span>`;
    const side = (title, s, sql, extra) => `<div class="pf-side"><div class="pf-h"><h3>${title}</h3><span>${extra}${s.ms != null ? ` <span class="chip">${fmtMs(s.ms)} ms</span>` : ""}</span></div>
      <pre>${sql}</pre>${resultTable(s)}<div class="pf-foot">${esc(countLine(s))}</div></div>`;
    const m = modal(`Compare: <span class="mono">${esc(where(i))}</span>`, `
      ${verdict(i)}
      ${changed ? `<p class="hint" style="margin:10px 0 0">Converted by ${convChip}: <span class="pf-del">struck</span> text is the Oracle original, <span class="pf-add">highlighted</span> text is what the ${conv === "AI" ? "AI conversion" : "rule rewrite"} put in its place. Bind values sampled from the migrated data are written in.</p>`
        : `<p class="hint" style="margin:10px 0 0">${convChip} The same SQL ran on both databases, with bind values sampled from the migrated data written in.</p>`}
      <div class="pf-cols">${side("Oracle", o, os, "original")}${side("CockroachDB", c, cs, conv === "original" ? "" : convChip)}</div>
      ${latencyBars(o.ms, c.ms)}`, `<button class="btn" data-close>Close</button>`);
    if (m) { m.style.maxWidth = "1240px"; m.querySelectorAll("[data-close]").forEach(b => b.onclick = closeModal); }
  }

  function strip(rows) {
    const ev = rows.filter(hasEv);
    if (!ev.length) return "";
    const ok = rows.filter(i => i.proof.status === "match").length;
    const both = ev.filter(i => i.proof.evidence.cockroachdb && i.proof.evidence.oracle.ms != null && i.proof.evidence.cockroachdb.ms != null);
    const om = both.map(i => i.proof.evidence.oracle.ms), cm = both.map(i => i.proof.evidence.cockroachdb.ms);
    const mo = median(om), mc = median(cm);
    // strip plot on a log scale: one tick per statement, a bar at the median
    const W = 360, lab = 92, H = 44, all = om.concat(cm).map(v => Math.max(v, 0.01));
    let svg = "";
    if (all.length) {
      const lo = Math.log10(Math.min(...all)), hi = Math.log10(Math.max(...all)), span = Math.max(hi - lo, 0.3);
      const x = v => lab + (W - lab - 8) * (Math.log10(Math.max(v, 0.01)) - lo) / span;
      const row = (y, label, vals, med, color) => `<text x="0" y="${y + 4}" font-size="11" fill="var(--muted)">${label}</text>
        <line x1="${lab}" x2="${W - 8}" y1="${y}" y2="${y}" stroke="var(--line)"/>
        ${vals.map(v => `<line x1="${x(v).toFixed(1)}" x2="${x(v).toFixed(1)}" y1="${y - 5}" y2="${y + 5}" stroke="${color}" stroke-opacity=".45"/>`).join("")}
        <rect x="${(x(med) - 2).toFixed(1)}" y="${y - 8}" width="4" height="16" rx="1" fill="${color}"><title>median ${fmtMs(med)} ms</title></rect>`;
      svg = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="Per-statement latency, log scale">
        ${row(12, "Oracle", om, mo, "var(--muted)")}${row(32, "CockroachDB", cm, mc, "var(--accent)")}</svg>`;
    }
    return `<div class="panel" id="pfStrip"><div class="pf-strip">
      <div><div class="pf-num">${ok} statement${ok === 1 ? "" : "s"} proven identical${both.length ? ` · median latency Oracle ${fmtMs(mo)} ms vs CockroachDB ${fmtMs(mc)} ms` : ""}</div>
      <div class="hint">First run of each statement (execute + fetch), ${both.length} measured on both databases; log scale, one tick per statement. Use Compare on a row for the side-by-side.</div></div>
      ${svg}</div></div>`;
  }

  MMX.onAppTab.push((name, t, inv, rows) => {
    const body = document.getElementById("appBody");
    if (!body || !rows || !rows.some(hasEv)) return;
    style();
    const table = body.querySelector("table");
    if (!table) return;
    const trs = [...table.querySelectorAll("tr")].slice(1);
    trs.forEach((tr, k) => {
      const i = rows[k];
      if (!hasEv(i) || tr.querySelector("[data-pfcmp]")) return;
      const td = tr.children[3] || tr.lastElementChild;
      const b = document.createElement("button");
      b.className = "btn link"; b.dataset.pfcmp = String(k); b.textContent = "Compare";
      b.title = "Oracle and CockroachDB side by side: SQL, results, latency";
      b.onclick = () => openCompare(i);
      td.appendChild(document.createTextNode(" ")); td.appendChild(b);
    });
    const panel = table.closest(".panel");
    if (panel && !document.getElementById("pfStrip")) panel.insertAdjacentHTML("beforebegin", strip(rows));
  });
})();

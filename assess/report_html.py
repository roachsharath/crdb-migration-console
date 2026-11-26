#!/usr/bin/env python3
"""Customer-facing readiness report: one self-contained HTML file.

  report_html.py <workspace>     reads collector/, assessment/, leftovers/, blueprint.yaml, mm-state.json,
                                 x-plsql/plsql.json (PL/SQL conversion and proof, when it has been run)
                                 writes <workspace>/report.html
"""
import html
import json
import os
import sys

try:
    import yaml
except ImportError:
    yaml = None


def load(path, default=None):
    if not os.path.exists(path):
        return default
    if path.endswith((".yaml", ".yml")):
        return yaml.safe_load(open(path)) if yaml else default
    return json.load(open(path))


def esc(x):
    return html.escape(str(x if x is not None else ""))


def size(b):
    b = float(b or 0)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024:
            return f"{b:.0f} {u}"
        b /= 1024
    return f"{b:.1f} PB"


PHASES = [("intake", "Start"), ("collect", "Diagnose"), ("assess", "Assess"), ("design", "Decide"),
          ("convert", "Convert"), ("prepare", "Prepare"), ("load", "Load"), ("replicate", "Replicate"),
          ("finalize", "Finalize"), ("verify", "Verify"), ("cutover", "Cut over"), ("retire", "Retire")]


def score(assessment, leftovers):
    hits = assessment.get("migration_hits") or []
    tables = assessment.get("tables") or []
    blockers = sum(1 for h in hits if h.get("severity") == "blocker")
    manual_t = sum(1 for t in tables if t.get("verdict") == "manual")
    fix_t = sum(1 for t in tables if t.get("verdict") == "fix-then-MOLT")
    manual_lo = sum(1 for r in leftovers if r["mode"] == "manual")
    s = 100 - 12 * blockers - 8 * manual_t - 2 * fix_t - 3 * manual_lo
    return max(5, min(100, s))


def light(ok, warn):
    return "green" if ok else ("amber" if warn else "red")


def plsql_section(pl):
    """PL/SQL conversion results (app/plsql.py): totals, the ora2pg-style estimate and one row per unit."""
    units, s = pl.get("units") or [], pl.get("summary") or {}
    conv = lambda u: u.get("conversion") or {}
    by_ai = sum(1 for u in units if conv(u).get("sql") and conv(u).get("model") != "rules")
    compiled = sum(1 for u in units if (u.get("compile") or {}).get("ok"))
    reasons = {}
    for u in units:
        p = u.get("proof") or {}
        if (u.get("compile") or {}).get("ok") and p.get("status") not in ("match", "differs"):
            r = p.get("reason") or "not run yet"
            r = "private to the package" if r.startswith("private") else "trigger (not exercised)" if r.startswith("trigger") else r.split(":")[0]
            reasons[r] = reasons.get(r, 0) + 1
    left = sum(1 for u in units if not conv(u))
    card = lambda label, big, sub="": (f"<div class=card><div class=muted>{esc(label)}</div><div class=big style='font-size:28px'>{big}</div>"
                                       f"<div class=muted>{sub}</div></div>")
    h = [f"<h2>PL/SQL: conversion and proof</h2><p class=muted>{esc(pl.get('schema'))} → CockroachDB PL/pgSQL, updated {esc(pl.get('updated'))}. "
         "Each conversion is compiled on a scratch copy of the target and proven by running the original on Oracle and the conversion on "
         "CockroachDB with the same arguments (procedures in a rolled-back transaction on both).</p><div class=grid>",
         card("Units", s.get("units", len(units)), f"easy {s.get('easy', 0)} · medium {s.get('medium', 0)} · hard {s.get('hard', 0)}"),
         card("Converted", s.get("converted", 0), f"by rules {s.get('by_rules', 0)} · by AI {by_ai} · manual / already replaced {s.get('manual', 0)}"),
         card("Compiled", compiled, f"compile failed {s.get('compile_failed', 0)}"),
         card("Proven identical", f"<span class='dot {light(s.get('proven') == s.get('units'), s.get('proven', 0) > 0)}'></span>{s.get('proven', 0)}",
              f"differs {s.get('differs', 0)} · compiles, not proven {s.get('compiles', 0)}"),
         card("Left for AI / an engineer", left, "no faithful rule-based rewrite yet")]
    if s.get("cost_level"):
        h.append(card("Estimate (ora2pg-style)", f"{esc(s['cost_days'])} day(s)",
                      f"{esc(s['cost_units'])} cost units · level {esc(s['cost_level'])} (A mechanical, B code to rewrite, C B and over 5 days)"))
    h.append("</div>")
    if reasons:
        h.append("<p class=muted>Not proven: " + " · ".join(f"{esc(r)} {n}" for r, n in sorted(reasons.items(), key=lambda x: -x[1])) + "</p>")
    if s.get("no_login"):
        h.append(f"<p><span class='dot amber'></span>{s['no_login']} unit(s) not proven: no application login. Add an Oracle login that can run "
                 f"{esc(pl.get('schema'))}'s code (usually the schema owner) and prove again.</p>")
    if units:
        h.append("<div class=wrap><table><tr><th>Unit</th><th>Type</th><th>Converted by</th><th>Compile</th><th>Proof</th><th>Reason</th></tr>")
        for u in units:
            c, comp, p = conv(u), u.get("compile") or {}, u.get("proof") or {}
            by = ("manual" if c.get("manual") and not c.get("sql") else "rules" if c.get("model") == "rules" else f"AI ({c.get('model')})") if c else "–"
            cs = "ok" if comp.get("ok") else "failed" if comp.get("ok") is False else "–"
            ps = {"match": "identical", "differs": "differs"}.get(p.get("status"), "not proven" if p else "–")
            if p.get("status") in ("match", "differs") and p.get("cases"):
                ps += f" ({p.get('matched')}/{p.get('cases')})"
            why = p.get("reason") or comp.get("error") or (c.get("notes") if c.get("manual") else "") or \
                ("; ".join((u.get("rules") or {}).get("residual") or []) if not c else "")
            h.append(f"<tr><td><code>{esc(u.get('id'))}</code>{' <span class=muted>(private)</span>' if u.get('private') else ''}</td><td>{esc(u.get('kind'))}</td>"
                     f"<td>{esc(by)}</td><td>{cs}</td><td><span class=pill>{esc(ps)}</span></td><td class=muted>{esc(str(why)[:240])}</td></tr>")
        h.append("</table></div>")
    return "".join(h)


def main(ws):
    col = load(f"{ws}/collector/collector-output.json", {})
    asm = load(f"{ws}/assessment/assessment.json", {})
    lo = load(f"{ws}/leftovers/leftovers.json", {"leftovers": [], "path": {}})
    bp = load(f"{ws}/blueprint.yaml", {}) or {}
    st = load(f"{ws}/mm-state.json", {}) or {}
    sz = load(f"{ws}/sizing/sizing.json") or ((asm.get("migration") or {}).get("sizing") or {}).get("detail")
    meta = col.get("meta") or {}
    leftovers, path = lo.get("leftovers", []), lo.get("path", {})
    tables = asm.get("tables") or []
    hits = asm.get("migration_hits") or []
    sc = score(asm, leftovers) if asm else None
    c07 = col.get("C07_routines") or {}
    plsql_c = sum(1 for r in c07.get("routines") or [] if r.get("score") == "C")
    areas = [
        ("Schema", light(not any(t.get("verdict") == "manual" for t in tables), any(t.get("verdict") == "fix-then-MOLT" for t in tables)),
         f"{sum(1 for t in tables if t.get('verdict') == 'MOLT-ready')} ready, {sum(1 for t in tables if t.get('verdict') == 'fix-then-MOLT')} need fixes, {sum(1 for t in tables if t.get('verdict') == 'manual')} manual"),
        ("Code (PL/SQL)", light(c07.get("routine_count", 0) == 0, plsql_c == 0),
         f"{c07.get('routine_count', 0)} routines, {c07.get('total_plsql_lines', 0)} lines, {plsql_c} complex"),
        ("Leftover objects", light(not leftovers, not any(r['mode'] == 'manual' for r in leftovers)),
         f"{len(leftovers)} items, {sum(1 for r in leftovers if r['mode'] == 'manual')} need manual work"),
        ("Online (CDC) readiness", light(not path.get("online_blockers"), False),
         "ready" if not path.get("online_blockers") else "missing: " + ", ".join(path.get("online_blockers", []))),
        ("Size", "green", f"{size((col.get('C01_object_inventory') or {}).get('total_application_bytes'))}, ~{(col.get('C01_object_inventory') or {}).get('total_est_rows', 0):,} rows"),
    ]
    status_of = {p["name"]: p.get("status", "not-started") for p in bp.get("status") or [] if isinstance(p, dict)}

    css = """
:root{--bg:#fff;--fg:#1d1d21;--muted:#666;--card:#f6f7f9;--line:#e3e5e8;--green:#1a8f4c;--amber:#b7791f;--red:#c53030;--accent:#6933ff}
@media (prefers-color-scheme:dark){:root:not([data-theme=light]){--bg:#121317;--fg:#ececf1;--muted:#a0a3ab;--card:#1c1e24;--line:#2c2f36;--green:#3ccf7a;--amber:#f0b44c;--red:#ff6b6b;--accent:#9f84ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:1080px;margin:0 auto;padding:24px 16px 64px}h1{font-size:26px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 10px}
.muted{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px}
.big{font-size:40px;font-weight:700}.dot{display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:6px}
.green{background:var(--green)}.amber{background:var(--amber)}.red{background:var(--red)}
table{width:100%;border-collapse:collapse;font-size:13px}th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-weight:600}td:nth-child(2) code,.nw{white-space:nowrap}.wrap{overflow-x:auto}.pill{padding:1px 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.steps{display:flex;flex-wrap:wrap;gap:6px}.step{padding:6px 10px;border-radius:8px;border:1px solid var(--line);font-size:13px}
.step.done{background:var(--green);color:#fff;border-color:transparent}.step.in-progress,.step.waiting-approval{border-color:var(--accent);color:var(--accent)}
.step.blocked{background:var(--red);color:#fff}code{font-size:12px}
"""
    h = [f"<!doctype html><html lang=en><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
         f"<title>Migration Readiness</title><style>{css}</style></head><body><main>"]
    h.append(f"<h1>Migration readiness: {esc(meta.get('engine', '').title())} → CockroachDB</h1>")
    h.append(f"<div class=muted>{esc(meta.get('database'))} · {esc(meta.get('version'))} · collected {esc(meta.get('collected_at'))}</div>")
    h.append("<h2>Progress</h2><div class=steps>" + "".join(
        f"<span class='step {esc(status_of.get(k, 'not-started'))}'>{i}. {esc(lbl)}</span>" for i, (k, lbl) in enumerate(PHASES)) + "</div>")
    h.append("<h2>Summary</h2><div class=grid>")
    if sc is not None:
        h.append(f"<div class=card><div class=muted>Readiness score</div><div class=big>{sc}</div><div class=muted>out of 100</div></div>")
    e = path.get("estimate_minutes") or {}
    h.append(f"<div class=card><div class=muted>Recommended path</div><div class=big style='font-size:28px'>{esc(path.get('recommendation', '?')).title()}</div>"
             f"<div class=muted>{esc(path.get('reason', ''))}</div></div>")
    if e:
        h.append(f"<div class=card><div class=muted>Estimated cut-over work</div><div class=big style='font-size:28px'>{e.get('total')} min</div>"
                 f"<div class=muted>load {e.get('load')} · finalize {e.get('finalize')} · verify {e.get('verify')} · switch {e.get('switch')}"
                 f"{'' if path.get('rate_measured') else ' (default rate; rehearsal will measure)'}</div></div>")
    if asm.get("migration"):
        m = asm["migration"]
        h.append(f"<div class=card><div class=muted>Effort</div><div class=big style='font-size:28px'>{esc(m.get('effort_days'))} days</div>"
                 f"<div class=muted>complexity {esc(m.get('complexity'))}</div></div>")
    h.append("</div><h2>Areas</h2><div class=grid>")
    for name, lt, txt in areas:
        h.append(f"<div class=card><span class='dot {lt}'></span><b>{esc(name)}</b><div class=muted>{esc(txt)}</div></div>")
    h.append("</div>")
    # table-level hits grouped by rule, plus migration-level hits
    by_rule = {}
    for t in tables:
        for x in t.get("hits") or []:
            if x.get("severity") in ("blocker", "fix", "warn"):
                r = by_rule.setdefault(x["id"], dict(x, objects=[]))
                r["objects"].append(f"{t.get('schema')}.{t.get('name')}")
    allhits = list(by_rule.values()) + [h2 for h2 in hits if h2.get("id") not in by_rule]
    top = sorted(allhits, key=lambda x: {"blocker": 0, "fix": 1, "warn": 2, "info": 3}.get(x.get("severity"), 9))[:12]
    if top:
        h.append("<h2>Top risks</h2><div class=wrap><table><tr><th>Severity</th><th>Rule</th><th>What</th><th>Fix</th></tr>")
        for x in top:
            h.append(f"<tr><td><span class=pill>{esc(x.get('severity'))}</span></td><td class=nw>{esc(x.get('rule') or x.get('id'))}</td>"
                     f"<td>{esc(x.get('topic'))}{(': ' + esc(', '.join(x.get('objects', [])[:5]))) if x.get('objects') else ''}</td><td>{esc(x.get('fix'))}</td></tr>")
        h.append("</table></div>")
    if tables:
        h.append("<h2>Tables</h2><div class=wrap><table><tr><th>Table</th><th>Rows</th><th>Size</th><th>Verdict</th><th>Rules</th></tr>")
        for t in tables:
            rules = ", ".join(f"{r.get('id')}({r.get('severity', '?')[0]})" for r in (t.get("hits") or []) if r.get("severity") != "info")
            h.append(f"<tr><td>{esc(t.get('schema'))}.{esc(t.get('name'))}</td><td>{int(t.get('rows') or 0):,}</td><td>{size(t.get('size_bytes'))}</td>"
                     f"<td><span class=pill>{esc(t.get('verdict'))}</span></td><td><code>{esc(rules)}</code></td></tr>")
        h.append("</table></div>")
    if sz:
        c, cf = sz["recommendation"], sz["confidence"]
        where = f" · {c['regions']} regions" if c["regions"] > 1 else ""
        cloud = f"{c['cloud_standard_vcpus']} provisioned vCPUs" if c["cloud_tier"] == "Standard" else "or self-hosted as sized"
        dot = light(cf["level"] == "High", cf["level"] == "Medium")
        h.append(f"<h2>Sizing: CockroachDB cluster</h2><div class=grid>"
                 f"<div class=card><div class=muted>Nodes</div><div class=big style='font-size:28px'>{c['nodes']} × {c['vcpu_per_node']} vCPU</div>"
                 f"<div class=muted>{c['ram_gib_per_node']} GiB RAM · {c['disk_gib_per_node']:,} GiB disk · {c['iops_per_node']:,} IOPS each{where}</div></div>"
                 f"<div class=card><div class=muted>CockroachDB Cloud</div><div class=big style='font-size:28px'>{esc(c['cloud_tier'])}</div>"
                 f"<div class=muted>{cloud}{' · connection pooler recommended' if c['pooler'] else ''}</div></div>"
                 f"<div class=card><div class=muted>Confidence</div><div class=big style='font-size:28px'><span class='dot {dot}'></span>{esc(cf['level'])}</div>"
                 f"<div class=muted>{esc(cf['reason'])}</div></div></div>")
        h.append("<div class=wrap><table><tr><th>Input (from the diagnostic)</th><th>Value</th></tr>" +
                 "".join(f"<tr><td>{esc(x['name'])}</td><td>{esc(x['value'])}</td></tr>" for x in sz["inputs"]) + "</table></div>")
        h.append("<div class=wrap style='margin-top:12px'><table><tr><th>Step</th><th>Result</th><th>How</th></tr>" +
                 "".join(f"<tr><td>{esc(x['step'])}</td><td class=nw><b>{esc(x['value'])}</b></td><td class=muted>{esc(x['formula'])}</td></tr>" for x in sz["steps"]) +
                 "</table></div><p class=muted>What would change the answer:</p><ul class=muted>" +
                 "".join(f"<li>{esc(a)}</li>" for a in sz["assumptions"]) + "</ul>")
    if leftovers:
        h.append("<h2>Leftover list: what MOLT does not move</h2><p class=muted>Cut-over waits until every item is done or waived.</p>"
                 "<div class=wrap><table><tr><th>Kind</th><th>Object</th><th>Detail</th><th>Handling</th><th>Owner</th><th>Status</th></tr>")
        for r in leftovers:
            h.append(f"<tr><td>{esc(r['kind'])}</td><td>{esc(r['object'])}</td><td>{esc(r['detail'])}</td><td>{esc(r['handling'])}</td>"
                     f"<td>{esc(r['owner'])}</td><td><span class=pill>{esc(r['status'])}</span></td></tr>")
        h.append("</table></div>")
    pl = load(f"{ws}/x-plsql/plsql.json")
    if pl and pl.get("units") is not None:
        h.append(plsql_section(pl))
    if st.get("load"):
        h.append("<h2>Load results</h2><div class=wrap><table><tr><th>Pass</th><th>Tables</th><th>Rows</th><th>OK</th><th>Seconds</th></tr>")
        for p in st["load"].get("passes", []):
            h.append(f"<tr><td>{esc(p['name'])}</td><td>{esc(', '.join(p.get('tables', [])) or 'all others')}</td><td>{p.get('rows', 0):,}</td><td>{'yes' if p.get('ok') else 'no'}</td><td>{p.get('seconds')}</td></tr>")
        h.append("</table></div>")
        if st["load"].get("scn"):
            h.append(f"<p class=muted>Snapshot SCN {esc(st['load']['scn'])} (replication starts here).</p>")
    if st.get("verify"):
        v = st["verify"]
        h.append(f"<h2>Verify</h2><p><span class='dot {'green' if v.get('ok') else 'red'}'></span>{esc(v.get('summary'))}</p>"
                 "<div class=wrap><table><tr><th>Table</th><th>Source</th><th>Matched</th><th>Missing</th><th>Mismatch</th><th>Extra</th><th>Method</th></tr>")
        for t in v.get("tables", []):
            h.append(f"<tr><td>{esc(t['table'])}</td><td>{t.get('truth', '')}</td><td>{t.get('ok', '')}</td><td>{t.get('missing', '')}</td><td>{t.get('mismatch', '')}</td><td>{t.get('extra', '')}</td><td>{esc(t.get('method'))}</td></tr>")
        h.append("</table></div>")
    h.append("<p class=muted style='margin-top:40px'>Generated by the CockroachDB Migration Method (mm). Contains object names and counts only, no row data.</p>")
    h.append("</main></body></html>")
    open(f"{ws}/report.html", "w").write("\n".join(h))
    return f"{ws}/report.html"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(main(sys.argv[1]))

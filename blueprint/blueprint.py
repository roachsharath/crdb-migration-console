#!/usr/bin/env python3
"""Migration Blueprint driver.

  blueprint.py init <ws> --engine E --target T --customer C [--owner-ea X]
  blueprint.py status <ws>
  blueprint.py set-phase <ws> <n> --status S [--evidence TEXT] [--owner X]
  blueprint.py import-intake <ws> <intake.yaml>
  blueprint.py import-assessment <ws> <assessment.json> [--collector-report PATH]
  blueprint.py set <ws> <dotted.key> <value>
  blueprint.py render <ws>

<ws> is a migration workspace directory holding blueprint.yaml. Secrets are never
written; only env var names. Requires PyYAML.
"""
import argparse, datetime, json, os, shutil, sys
try:
    import yaml
except ImportError:
    sys.exit("PyYAML is required: pip3 install pyyaml")

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, "blueprint.schema.yaml")
TEMPLATE = os.path.join(HERE, "BLUEPRINT-TEMPLATE.md")
PHASES = ["intake","collect","assess","design","convert","prepare","load",
          "replicate","finalize","verify","cutover","retire"]
STATUSES = ["not-started","in-progress","blocked","waiting-approval","done"]
ENGINES = ["postgresql","mysql","oracle","sqlserver","cockroachdb"]
TARGETS = ["self-hosted","advanced","standard","basic"]

def now(): return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
def bp_path(ws): return os.path.join(ws, "blueprint.yaml")
def load(ws):
    p = bp_path(ws)
    if not os.path.exists(p): sys.exit(f"no blueprint at {p}; run init first")
    with open(p) as f: return yaml.safe_load(f)
def save(ws, bp, by="migrate"):
    bp["metadata"]["last_updated"] = now()
    bp["metadata"]["last_updated_by"] = by
    with open(bp_path(ws), "w") as f:
        yaml.safe_dump(bp, f, sort_keys=False, allow_unicode=True, width=120)

def blank_from_schema():
    with open(SCHEMA) as f: bp = yaml.safe_load(f)
    # Schema uses "a | b | c" strings as enums; blank them so nothing looks decided.
    def scrub(o):
        if isinstance(o, dict):
            return {k: scrub(v) for k, v in o.items()}
        if isinstance(o, list):
            return [scrub(v) for v in o]
        if isinstance(o, str) and " | " in o:
            return ""
        return o
    return scrub(bp)

def cmd_init(a):
    os.makedirs(a.ws, exist_ok=True)
    if os.path.exists(bp_path(a.ws)) and not a.force:
        sys.exit(f"{bp_path(a.ws)} exists; use --force to overwrite")
    for d in ["collector","assessment","schema","config","logs"]:
        os.makedirs(os.path.join(a.ws, d), exist_ok=True)
    bp = blank_from_schema()
    today = datetime.date.today().strftime("%Y%m%d")
    bp["metadata"].update({
        "blueprint_id": f"BP-{a.customer.replace(' ','-')}-{a.engine}-{today}",
        "customer": a.customer, "owner_ea": a.owner_ea or os.environ.get("USER",""),
        "created": now(), "current_phase": 0})
    bp["summary"]["source"]["engine"] = a.engine
    bp["summary"]["target"]["kind"] = a.target
    bp["execution_config"]["prepare"]["target"]["kind"] = a.target
    bp["execution_config"]["prepare"]["target"]["url_env"] = "MM_TARGET_URL"
    bp["execution_config"]["prepare"]["source"]["url_env"] = "MM_SOURCE_URL"
    bp["status"][0]["status"] = "in-progress"; bp["status"][0]["started"] = now()
    save(a.ws, bp)
    print(f"initialized {bp_path(a.ws)}")
    cmd_render(a)

def cmd_status(a):
    bp = load(a.ws)
    print(f"{bp['metadata']['blueprint_id']}  source={bp['summary']['source']['engine']}  "
          f"target={bp['summary']['target']['kind']}  current_phase={bp['metadata']['current_phase']}")
    print(f"{'#':>2}  {'phase':10} {'status':17} {'owner':12} {'started':16} {'finished':16} evidence")
    for s in bp["status"]:
        print(f"{s['phase']:>2}  {s['name']:10} {s['status']:17} {str(s.get('owner') or ''):12} "
              f"{str(s.get('started') or ''):16} {str(s.get('finished') or ''):16} {s.get('evidence') or ''}")
    nxt = next((s for s in bp["status"] if s["status"] != "done"), None)
    print("next:", f"phase {nxt['phase']} {nxt['name']} (gate: {nxt['gate']})" if nxt else "all phases done")

def cmd_set_phase(a):
    bp = load(a.ws); n = a.phase
    if a.status not in STATUSES: sys.exit(f"status must be one of {STATUSES}")
    prev_done = all(s["status"] == "done" for s in bp["status"] if s["phase"] < n)
    if a.status in ("in-progress","done") and not prev_done and not a.override:
        sys.exit(f"phase {n} cannot start: an earlier phase is not done. Use --override 'who approved' to bypass.")
    s = bp["status"][n]
    s["status"] = a.status
    if a.owner: s["owner"] = a.owner
    if a.evidence: s["evidence"] = a.evidence
    if a.status == "in-progress" and not s.get("started"): s["started"] = now()
    if a.status == "done":
        s["finished"] = now()
        if not s.get("started"): s["started"] = s["finished"]
        if n + 1 < len(PHASES): bp["metadata"]["current_phase"] = n + 1
    if a.override:
        s["evidence"] = (s.get("evidence") or "") + f" [gate override approved by {a.override} at {now()}]"
    if a.status == "in-progress": bp["metadata"]["current_phase"] = n
    save(a.ws, bp, a.by); cmd_render(a)
    print(f"phase {n} {PHASES[n]} -> {a.status}")

def cmd_import_intake(a):
    bp = load(a.ws)
    with open(a.file) as f: intake = yaml.safe_load(f) or {}
    for k in bp["intake"]:
        v = intake.get(k)
        if v is None: continue
        if isinstance(v, dict): bp["intake"][k].update(v)
        else: bp["intake"][k]["answer"] = str(v)
    for k in ("customer","go_live_target"):
        if intake.get(k): bp["summary"]["go_live_target" if k=="go_live_target" else k] = intake[k]
    if intake.get("target_tier"): bp["summary"]["target"]["kind"] = intake["target_tier"]
    if intake.get("downtime_tolerance"): bp["decisions"]["D1_downtime_tolerance"]["chosen"] = intake["downtime_tolerance"]
    save(a.ws, bp, a.by); cmd_render(a); print("intake imported")

def cmd_import_assessment(a):
    bp = load(a.ws)
    with open(a.file) as f: asm = json.load(f)
    m = asm.get("migration", {})
    vmap = {"MOLT-ready":"molt-ready","fix-then-MOLT":"fix-then-molt","manual":"manual","skip":"skip"}
    tables = []
    for t in asm.get("tables", []):
        hits = t.get("hits", [])
        tables.append({
            "name": f"{t.get('schema','')}.{t.get('name','')}".strip("."),
            "rows": t.get("rows", 0), "size_mb": round((t.get("size_bytes") or 0)/1048576, 1),
            "verdict": vmap.get(t.get("verdict"), t.get("verdict")),
            "rule_ids": [h.get("id") for h in hits],
            "reasons": [h.get("topic") or h.get("id") for h in hits if h.get("severity") in ("blocker","fix")],
            "fix": "; ".join(sorted({h.get("fix","") for h in hits if h.get("severity") in ("blocker","fix") and h.get("fix")}))[:400],
            "wave": 1})
    bp["assessment"]["tables"] = tables
    c = asm.get("counts", {})
    bp["assessment"]["verdict_counts"] = {"molt_ready": c.get("MOLT-ready",0), "fix_then_molt": c.get("fix-then-MOLT",0),
                                          "manual": c.get("manual",0), "skip": c.get("skip",0)}
    inc = []
    for i, h in enumerate(asm.get("migration_hits", []), 1):
        if h.get("severity") in ("blocker","fix","warn"):
            inc.append({"id": i, "object": h.get("section",""), "finding": h.get("topic",""), "rule_id": h.get("id",""),
                        "fix": h.get("fix",""), "effort": {"blocker":"high","fix":"medium","warn":"low"}[h["severity"]],
                        "phase_applied": "convert"})
    bp["assessment"]["incompatibilities"] = inc
    sz = m.get("sizing", {})
    bp["assessment"]["sizing"] = {"nodes": sz.get("nodes",0), "vcpu_per_node": sz.get("vcpu_per_node") or (sz.get("vcpus_total",0)//max(1,sz.get("nodes",1))),
                                  "storage_gb_per_node": round(sz.get("replicated_storage_gb",0)/max(1,sz.get("nodes",1)),1),
                                  "regions": [], "tier_notes": f"recommended {sz.get('recommended_tier','')}; " + "; ".join(sz.get("tier_constraints", []))}
    approach_map = {"Classic Bulk Load":"classic-bulk","Phased Bulk Load":"phased-bulk","Delta Migration":"delta",
                    "Phased Delta with Failback":"phased-delta-failback"}
    bp["assessment"]["recommended_approach"] = approach_map.get(m.get("approach",""), m.get("approach",""))
    bp["summary"]["approach"] = bp["assessment"]["recommended_approach"]
    bp["summary"]["complexity"] = m.get("complexity","")
    bp["summary"]["effort_days"] = {"ea": round(m.get("effort_days",0),1), "customer": round(m.get("routine_days",0),1)}
    bp["summary"]["scope"]["tables"] = len(tables)
    bp["summary"]["scope"]["size_gb"] = round(sum(t["size_mb"] for t in tables)/1024, 2)
    bp["summary"]["source"]["version"] = asm.get("version","")
    bp["collector_summary"]["method"] = "collector-script"
    bp["collector_summary"]["run_date"] = now()
    if a.collector_report: bp["collector_summary"]["raw_report_path"] = a.collector_report
    bp["summary"]["risk_level"] = {"A":"low","B":"medium","C":"high"}.get(m.get("complexity",""), "")
    save(a.ws, bp, a.by); cmd_render(a)
    print(f"assessment imported: {len(tables)} tables, {len(inc)} incompatibilities, complexity {m.get('complexity')}, approach {bp['summary']['approach']}")

def cmd_set(a):
    bp = load(a.ws); node = bp; keys = a.key.split(".")
    for k in keys[:-1]:
        node = node[int(k)] if isinstance(node, list) else node.setdefault(k, {})
    val = yaml.safe_load(a.value)
    if isinstance(node, list): node[int(keys[-1])] = val
    else: node[keys[-1]] = val
    save(a.ws, bp, a.by); cmd_render(a); print(f"{a.key} = {val!r}")

def md_table(rows, cols):
    if not rows: return "_none yet_\n"
    out = ["| " + " | ".join(cols) + " |", "|" + "---|"*len(cols)]
    for r in rows:
        out.append("| " + " | ".join(str(r.get(c, "") if not isinstance(r.get(c), list) else ", ".join(map(str, r.get(c)))).replace("|","/") for c in cols) + " |")
    return "\n".join(out) + "\n"

def cmd_render(a):
    bp = load(a.ws); m = bp["metadata"]; s = bp["summary"]
    L = []
    L.append(f"# Migration Blueprint {m['blueprint_id']}\n")
    L.append(f"Customer: {m['customer']}  |  EA: {m['owner_ea']}  |  Created: {m['created']}  |  Updated: {m['last_updated']} by {m['last_updated_by']}  |  Current phase: {m['current_phase']} ({PHASES[m['current_phase']]})\n")
    L.append("## 1. Summary\n")
    L.append(md_table([{"k":"Source","v":f"{s['source']['engine']} {s['source']['version']} ({s['source']['hosting']})"},
                       {"k":"Target","v":f"{s['target']['kind']} {s['target']['provider']} {s['target']['crdb_version']}"},
                       {"k":"Scope","v":f"{s['scope']['tables']} tables, {s['scope']['size_gb']} GB"},
                       {"k":"Approach","v":s["approach"]},{"k":"Complexity","v":s["complexity"]},
                       {"k":"Effort (days)","v":f"EA {s['effort_days']['ea']}, customer {s['effort_days']['customer']}"},
                       {"k":"Risk","v":s["risk_level"]},{"k":"Go-live target","v":s["go_live_target"]}], ["k","v"]))
    L.append("\n## Status board\n")
    L.append(md_table(bp["status"], ["phase","name","status","gate","owner","started","finished","evidence"]))
    L.append("\n## 2. Intake\n")
    L.append(md_table([{"id":k, **v} for k, v in bp["intake"].items()], ["id","answer","unknown_until","owner"]))
    cs = bp["collector_summary"]
    L.append(f"\n## 3. Collector summary\n\nMethod: {cs['method']}  |  Run: {cs['run_date']}  |  Report: {cs['raw_report_path']}\n")
    L.append(md_table([{"section":k, **v} for k, v in cs["sections"].items() if v.get("headline")], ["section","headline","withheld","detail"]))
    A = bp["assessment"]
    L.append(f"\n## 4. Assessment\n\nVerdicts: {A['verdict_counts']}  |  Recommended approach: {A['recommended_approach']}  |  Accepted by: {A['customer_acceptance']['by']} {A['customer_acceptance']['date']}\n")
    L.append("\n### Per-table verdicts\n"); L.append(md_table(A["tables"], ["name","rows","size_mb","verdict","rule_ids","fix","wave"]))
    L.append("\n### Incompatibilities\n"); L.append(md_table(A["incompatibilities"], ["id","object","finding","rule_id","fix","effort","phase_applied"]))
    L.append("\n### Routines\n"); L.append(md_table(A["routines"], ["name","type","lines","class","disposition"]))
    L.append("\n### Hotspots\n"); L.append(md_table(A["hotspots"], ["object","pattern","evidence","remedy"]))
    L.append(f"\n### Sizing\n\n{A['sizing']}\n")
    L.append("\n## 5. Decisions\n")
    L.append(md_table([{"decision":k, "options":", ".join(v.get("options",[])), "chosen":v.get("chosen",""), "rationale":v.get("rationale",""), "by":v.get("decided_by",""), "date":v.get("date","")}
                       for k, v in bp["decisions"].items() if k != "derived"], ["decision","options","chosen","rationale","by","date"]))
    d = bp["decisions"]["derived"]
    L.append(f"\nDerived: isolation={d['isolation_level']} retry={d['retry_handling']} ddl_freeze_from={d['ddl_freeze_from']} waves={[w['name']+':'+str(len(w['tables'])) for w in d['waves']]}\n")
    S = bp["schema"]
    L.append(f"\n## 6. Schema\n\nConverted DDL: {S['converted_ddl_path']}  |  Tool: {S['conversion_tool']}  |  Scratch apply clean: {S['scratch_apply']['clean']}\n")
    L.append("\n### Edit log\n"); L.append(md_table(S["edit_log"], ["id","object","source_definition","target_definition","rule_id","made_by"]))
    L.append("\n### Finalize list\n"); L.append(md_table(S["finalize_list"], ["order","item","statement_or_script","applied","verified"]))
    L.append("\n## 7. Execution config\n\n```yaml\n" + yaml.safe_dump(bp["execution_config"], sort_keys=False) + "```\n")
    C = bp["cutover"]
    L.append("\n## 8. Cutover\n\n### Pre-window\n"); L.append(md_table(C["pre_window"], ["step","owner","done"]))
    L.append("\n### Window\n"); L.append(md_table(C["window"], ["step","action","expected_minutes","owner","rollback_point"]))
    L.append(f"\nRollback: {C['rollback']}  |  Post-window checks: {C['post_window_checks']}\n")
    L.append("\n## 9. Post-migration\n\n```yaml\n" + yaml.safe_dump(bp["post_migration"], sort_keys=False) + "```\n")
    out = os.path.join(a.ws, "BLUEPRINT.md")
    if os.path.exists(out): shutil.copy(out, os.path.join(a.ws, "BLUEPRINT.prev.md"))
    with open(out, "w") as f: f.write("\n".join(L))
    if getattr(a, "cmd", "") == "render": print(f"rendered {out}")

def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--by", default="migrate")
    sp = p.add_subparsers(dest="cmd", required=True)
    x = sp.add_parser("init"); x.add_argument("ws"); x.add_argument("--engine", required=True, choices=ENGINES)
    x.add_argument("--target", required=True, choices=TARGETS); x.add_argument("--customer", required=True)
    x.add_argument("--owner-ea"); x.add_argument("--force", action="store_true"); x.set_defaults(fn=cmd_init)
    x = sp.add_parser("status"); x.add_argument("ws"); x.set_defaults(fn=cmd_status)
    x = sp.add_parser("set-phase"); x.add_argument("ws"); x.add_argument("phase", type=int, choices=range(12))
    x.add_argument("--status", required=True); x.add_argument("--evidence"); x.add_argument("--owner"); x.add_argument("--override")
    x.set_defaults(fn=cmd_set_phase)
    x = sp.add_parser("import-intake"); x.add_argument("ws"); x.add_argument("file"); x.set_defaults(fn=cmd_import_intake)
    x = sp.add_parser("import-assessment"); x.add_argument("ws"); x.add_argument("file"); x.add_argument("--collector-report")
    x.set_defaults(fn=cmd_import_assessment)
    x = sp.add_parser("set"); x.add_argument("ws"); x.add_argument("key"); x.add_argument("value"); x.set_defaults(fn=cmd_set)
    x = sp.add_parser("render"); x.add_argument("ws"); x.set_defaults(fn=cmd_render)
    a = p.parse_args(); a.fn(a)

if __name__ == "__main__": main()

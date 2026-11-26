#!/usr/bin/env python3
"""Migration assessment: collector output + intake + rules -> assessment.json / assessment.md.

Usage:
  assess.py --collector collector-output.json [--intake intake.yaml]
            [--rules rules.yaml] [--out-dir .] [--export-rules-json rules.json]

Only the standard library is required. PyYAML is used when present; otherwise
pass --rules rules.json (generate it once on a machine that has PyYAML with
--export-rules-json).
"""
import argparse
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict

try:
    import yaml  # type: ignore
except ImportError:  # pragma: no cover
    yaml = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from normalize import normalize, is_normalized  # noqa: E402
import sizing  # noqa: E402

SEVERITY_RANK = {"info": 0, "warn": 1, "fix": 2, "blocker": 3}
VERDICT_FOR = {0: "MOLT-ready", 1: "MOLT-ready", 2: "fix-then-MOLT", 3: "manual"}
ENGINE_CODES = {
    "postgres": "PG", "postgresql": "PG", "pg": "PG", "aurora-postgresql": "PG",
    "mysql": "MY", "mariadb": "MY", "aurora-mysql": "MY",
    "oracle": "ORA", "sqlserver": "MS", "mssql": "MS",
    "cockroachdb": "CRDB", "crdb": "CRDB",
}
BASE_MINUTES = 2400
PER_READY_TABLE_MIN = 5
PER_TOP_SQL_MIN = 10
IMPORT_MBPS_PER_8VCPU = sizing.constants()["import_mbps_per_8vcpu"]


# ----------------------------------------------------------------- helpers exposed to rules
def get(obj, path, default=None):
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return default
    return cur if cur is not None else default


def col_types(t):
    return [str(c.get("type", "")).lower() for c in t.get("columns", [])]


def has_type(t, patterns):
    types = col_types(t)
    return any(p.lower() in ty for ty in types for p in patterns)


def has_exact_type(t, names):
    names = [n.lower() for n in names]
    return any(re.sub(r"\(.*\)$", "", ty).strip() in names or ty in names for ty in col_types(t))


def cols_of_type(t, patterns):
    return [c for c in t.get("columns", []) if any(p.lower() in str(c.get("type", "")).lower() for p in patterns)]


def idx_leading_type(i):
    return str(i.get("leading_type", "")).lower()


def pk_types(t):
    return [str(c.get("type", "")).lower() for c in t.get("pk_columns", [])]


def count_where(items, pred):
    return sum(1 for x in items if pred(x))


def any_where(items, pred):
    return any(pred(x) for x in items)


SAFE_GLOBALS = {
    "__builtins__": {},
    "get": get, "has_type": has_type, "has_exact_type": has_exact_type, "col_types": col_types, "cols_of_type": cols_of_type,
    "idx_leading_type": idx_leading_type, "pk_types": pk_types, "count_where": count_where,
    "any_where": any_where, "len": len, "any": any, "all": all, "sum": sum, "str": str,
    "int": int, "float": float, "max": max, "min": min, "True": True, "False": False, "None": None,
}


# ----------------------------------------------------------------- loading
def load_rules(path):
    with open(path) as f:
        text = f.read()
    if path.endswith(".json"):
        return json.loads(text)
    if yaml is None:
        sys.exit("PyYAML not installed; pass --rules rules.json (see --export-rules-json)")
    return yaml.safe_load(text)


def load_intake(path):
    if not path:
        return {}
    with open(path) as f:
        text = f.read()
    if path.endswith(".json"):
        return json.loads(text)
    if yaml is None:
        sys.exit("PyYAML not installed; provide intake as .json")
    return yaml.safe_load(text) or {}


def merge_intake(doc, intake):
    tgt = doc.setdefault("C15_network_target", {})
    for k, v in intake.items():
        tgt.setdefault(k, v)
    # excluded tables from intake
    excl = set(intake.get("exclude_tables", []) or [])
    for t in get(doc, "C01_object_inventory.tables", []) or []:
        if f"{t.get('schema')}.{t.get('name')}" in excl or t.get("name") in excl:
            t["excluded"] = True
    return doc


def engine_code(doc):
    return ENGINE_CODES.get(str(doc.get("engine", "")).lower(), str(doc.get("engine", "")).upper())


def rule_applies(rule, code):
    eng = rule.get("engine", ["ALL"])
    return "ALL" in eng or code in eng


def evaluate(cond, env):
    if isinstance(cond, bool):
        return cond
    try:
        return bool(eval(cond, SAFE_GLOBALS, env))
    except Exception as e:  # rule bugs should be visible, not fatal
        return f"ERROR: {e}"


# ----------------------------------------------------------------- core
def hit_record(rule, count=1):
    return {
        "id": rule["id"], "severity": rule["severity"], "topic": rule.get("topic", ""),
        "fix": rule.get("fix", ""), "doc": rule.get("doc", ""), "section": rule.get("section", ""),
        "count": count, "effort_min": rule.get("effort_min", 0) * count,
    }


def assess(doc, rules):
    code = engine_code(doc)
    tables = get(doc, "C01_object_inventory.tables", []) or []
    table_rules = [r for r in rules if r.get("scope") == "table" and rule_applies(r, code)]
    mig_rules = [r for r in rules if r.get("scope") == "migration" and rule_applies(r, code)]
    errors = []

    table_results = []
    for t in tables:
        hits = []
        if t.get("excluded"):
            table_results.append({"schema": t.get("schema"), "name": t.get("name"), "verdict": "skip",
                                  "rows": t.get("rows", 0), "size_bytes": t.get("size_bytes", 0), "hits": []})
            continue
        for r in table_rules:
            res = evaluate(r["condition"], {"t": t, "d": doc})
            if isinstance(res, str):
                errors.append(f"{r['id']} on {t.get('name')}: {res}")
            elif res:
                hits.append(hit_record(r))
        worst = max((SEVERITY_RANK[h["severity"]] for h in hits), default=0)
        verdict = VERDICT_FOR[worst]
        table_results.append({"schema": t.get("schema"), "name": t.get("name"), "verdict": verdict,
                              "rows": t.get("rows", 0), "size_bytes": t.get("size_bytes", 0),
                              "write_rate_rps": t.get("write_rate_rps", 0), "hits": hits})

    mig_hits = []
    for r in mig_rules:
        res = evaluate(r["condition"], {"d": doc})
        if isinstance(res, str):
            errors.append(f"{r['id']}: {res}")
        elif res:
            count = 1
            if r["id"] == "R-ALL-082":  # per routine line
                count = sum(x.get("lines", 0) for x in get(doc, "C07_routines.items", []) or []
                            if x.get("kind") in ("function", "procedure", "package", "package_body", "trigger_function"))
            elif r["id"] == "R-ALL-070":
                count = len(get(doc, "C06_sequences_identity.sequences", []) or [])
            elif r["id"] == "R-ALL-111":
                count = len(get(doc, "C10_privileges_roles.roles", []) or [])
            mig_hits.append(hit_record(r, count))

    counts = Counter(t["verdict"] for t in table_results)
    blocked = any(h["severity"] == "blocker" for h in mig_hits)

    # effort
    minutes = BASE_MINUTES
    minutes += counts.get("MOLT-ready", 0) * PER_READY_TABLE_MIN
    minutes += sum(h["effort_min"] for t in table_results for h in t["hits"])
    minutes += sum(h["effort_min"] for h in mig_hits)
    minutes += len(get(doc, "C11_workload.top_sql", []) or []) * PER_TOP_SQL_MIN
    routine_min = sum(h["effort_min"] for h in mig_hits if h["section"] == "C07")
    effort_days = round(minutes / 480, 1)
    routine_days = round(routine_min / 480, 1)

    routine_lines = sum(x.get("lines", 0) for x in get(doc, "C07_routines.items", []) or [])
    manual_ratio = counts.get("manual", 0) / max(1, len([t for t in table_results if t["verdict"] != "skip"]))
    if counts.get("manual", 0) == 0 and not blocked and effort_days <= 10:
        complexity = "A"
    elif manual_ratio <= 0.10 and routine_lines <= 5000 and effort_days <= 40:
        complexity = "B"
    else:
        complexity = "C"

    approach, load_hours = recommend_approach(doc, code, counts)
    sizing = size_cluster(doc)

    return {
        "engine": doc.get("engine"), "engine_code": code, "version": doc.get("version"),
        "database": doc.get("database"),
        "migration": {
            "status": "blocked" if blocked else "ok", "complexity": complexity,
            "effort_days": effort_days, "routine_days": routine_days, "approach": approach,
            "load_time_hours_import": load_hours[0], "load_time_hours_copy": load_hours[1],
            "sizing": sizing,
        },
        "counts": dict(counts), "tables": table_results, "migration_hits": mig_hits,
        "rule_errors": errors, "normalize_notes": doc.get("_normalize_notes", []),
    }


def recommend_approach(doc, code, counts):
    size = get(doc, "C01_object_inventory.summary.total_size_bytes", 0) or 0
    vcpus = get(doc, "C15_network_target.target_vcpus", 24) or 24
    mbps = IMPORT_MBPS_PER_8VCPU * max(1, vcpus / 8)
    import_h = round(size / (mbps * 1024 * 1024) / 3600, 1) if size else 0.0
    copy_h = round(import_h * 3, 1)
    downtime = get(doc, "C15_network_target.downtime_tolerance_min", None)
    rollback = bool(get(doc, "C15_network_target.rollback_required", False))
    tables = get(doc, "C01_object_inventory.summary.tables", 0) or 0
    change_gb_h = (get(doc, "C11_workload.change_bytes_per_hour", 0) or 0) / 1024**3

    if code == "CRDB":
        path = get(doc, "C15_network_target.transfer_path", "")
        if path == "pcr":
            return "Physical Cluster Replication (Delta with failback by reversing the stream)", (import_h, copy_h)
        if path == "ldr":
            return "Logical Data Replication (Delta, self-hosted only)", (import_h, copy_h)
        return "BACKUP/RESTORE (Classic Bulk Load with downtime)", (import_h, copy_h)

    if downtime is None:
        approach = "Delta Migration (downtime tolerance not provided; confirm in intake)"
    elif downtime >= import_h * 60 and not rollback:
        approach = "Classic Bulk Load"
    elif (size > 2 * 1024**4 or tables > 200) and downtime >= (import_h * 60) / max(1, math.ceil(tables / 50)):
        approach = "Phased Bulk Load"
    elif change_gb_h > 50:
        approach = "Phased Bulk Load (change rate too high for single Replicator stream; or split streams)"
    elif rollback:
        approach = "Phased Delta with Failback"
    else:
        approach = "Delta Migration"
    if code == "MS":
        approach += " via AWS DMS full-load and CDC"
    return approach, (import_h, copy_h)


def size_cluster(doc):
    """assess/sizing.py does the math; these keys stay as the report and blueprint import read them."""
    r = sizing.size(doc)
    c = r["recommendation"]
    needs = []
    if get(doc, "C15_network_target.transfer_path", "") == "pcr":
        needs.append("PCR requires Advanced or self-hosted")
    if get(doc, "C15_network_target.private_connectivity_required", False):
        needs.append("private connectivity requires Standard or Advanced")
    return {
        "heuristic": True, "nodes": c["nodes"], "vcpus_total": c["vcpus_total"], "vcpu_per_node": c["vcpu_per_node"],
        "replicated_storage_gb": c["storage_gb_total"], "recommended_tier": c["cloud_tier"],
        "tier_constraints": needs, "pooler_recommended": c["pooler"], "confidence": r["confidence"]["level"], "detail": r,
    }


# ----------------------------------------------------------------- markdown
def fmt_bytes(n):
    n = n or 0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def to_markdown(a):
    m = a["migration"]
    out = []
    out.append(f"# Assessment: {a['engine']} {a.get('version') or ''} `{a.get('database') or ''}`\n")
    out.append(f"**Status:** {m['status']}  |  **Complexity:** {m['complexity']}  |  "
               f"**Effort:** {m['effort_days']} person-days (routines {m['routine_days']})  |  "
               f"**Approach:** {m['approach']}\n")
    c = a["counts"]
    out.append("## Table verdicts\n")
    out.append("| Verdict | Tables |\n|---|---|")
    for v in ("MOLT-ready", "fix-then-MOLT", "manual", "skip"):
        out.append(f"| {v} | {c.get(v, 0)} |")
    out.append("\n| Schema | Table | Rows | Size | Writes/s | Verdict | Rule hits |\n|---|---|---|---|---|---|---|")
    for t in sorted(a["tables"], key=lambda x: (-SEVERITY_RANK.get(max((h['severity'] for h in x['hits']), default='info'), 0), x["name"])):
        ids = ", ".join(f"{h['id']}({h['severity'][0]})" for h in t["hits"]) or "-"
        out.append(f"| {t['schema']} | {t['name']} | {t['rows']:,} | {fmt_bytes(t['size_bytes'])} | "
                   f"{t.get('write_rate_rps', 0)} | **{t['verdict']}** | {ids} |")

    out.append("\n## Findings by severity\n")
    grouped = defaultdict(lambda: defaultdict(list))
    for t in a["tables"]:
        for h in t["hits"]:
            grouped[h["severity"]][h["id"]].append(f"{t['schema']}.{t['name']}")
    mig_by_sev = defaultdict(list)
    for h in a["migration_hits"]:
        mig_by_sev[h["severity"]].append(h)
    rule_index = {h["id"]: h for t in a["tables"] for h in t["hits"]}
    rule_index.update({h["id"]: h for h in a["migration_hits"]})
    for sev in ("blocker", "fix", "warn", "info"):
        items_t = grouped.get(sev, {})
        items_m = mig_by_sev.get(sev, [])
        if not items_t and not items_m:
            continue
        out.append(f"### {sev.upper()}\n")
        for h in items_m:
            out.append(f"- **{h['id']}** (migration) {h['topic']}: {h['fix']}" + (f" [doc]({h['doc']})" if h['doc'] else ""))
        for rid, tbls in items_t.items():
            h = rule_index[rid]
            shown = ", ".join(tbls[:8]) + (f" (+{len(tbls)-8} more)" if len(tbls) > 8 else "")
            out.append(f"- **{rid}** {h['topic']} on {len(tbls)} table(s): {shown}. Fix: {h['fix']}" + (f" [doc]({h['doc']})" if h['doc'] else ""))
        out.append("")

    s = m["sizing"]
    out.append("## Load time and sizing (heuristic)\n")
    out.append(f"- Estimated load: IMPORT INTO via bucket {m['load_time_hours_import']} h, COPY/direct-copy {m['load_time_hours_copy']} h")
    out.append(f"- Nodes {s['nodes']} x {s.get('vcpu_per_node', 8)} vCPU ({s['vcpus_total']} vCPU), replicated storage {s['replicated_storage_gb']} GB, "
               f"recommended tier: {s['recommended_tier']}" + (f" ({'; '.join(s['tier_constraints'])})" if s['tier_constraints'] else ""))
    if s["pooler_recommended"]:
        out.append("- Connection pooler recommended (peak connections exceed 4 x vCPU)")
    if s.get("confidence"):
        out.append(f"- Sizing confidence {s['confidence']}: {s['detail']['confidence']['reason']} (math: `mm size`)")
    out.append("- Validate with a load test before Design sign-off.\n")
    if a.get("normalize_notes"):
        out.append("## Collector coverage notes\n")
        out.append("Facts the collector could not provide; rules depending on them did not fire.\n")
        out.extend(f"- {n}" for n in a["normalize_notes"])
        out.append("")
    if a["rule_errors"]:
        out.append("## Rule evaluation errors\n")
        out.extend(f"- {e}" for e in a["rule_errors"])
    return "\n".join(out) + "\n"


# ----------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument("--collector", required=True)
    ap.add_argument("--intake")
    ap.add_argument("--rules", default=os.path.join(here, "rules.yaml"))
    ap.add_argument("--out-dir", default=".")
    ap.add_argument("--export-rules-json")
    ap.add_argument("--dump-normalized", help="write the normalized model (input to the rules) to this path")
    args = ap.parse_args()

    rules_doc = load_rules(args.rules)
    if args.export_rules_json:
        with open(args.export_rules_json, "w") as f:
            json.dump(rules_doc, f, indent=1)
    rules = rules_doc["rules"]
    with open(args.collector) as f:
        doc = json.load(f)
    intake = load_intake(args.intake)
    if not is_normalized(doc):
        # raw collector contract (collectors/README.md) -> rules model
        doc = normalize(doc, intake)
    doc = merge_intake(doc, intake)
    if args.dump_normalized:
        with open(args.dump_normalized, "w") as f:
            json.dump({k: v for k, v in doc.items() if k != "_raw"}, f, indent=1, default=str)

    result = assess(doc, rules)
    os.makedirs(args.out_dir, exist_ok=True)
    jp = os.path.join(args.out_dir, "assessment.json")
    mp = os.path.join(args.out_dir, "assessment.md")
    with open(jp, "w") as f:
        json.dump(result, f, indent=1)
    with open(mp, "w") as f:
        f.write(to_markdown(result))
    m = result["migration"]
    print(f"{result['engine']}: status={m['status']} complexity={m['complexity']} effort_days={m['effort_days']} "
          f"approach='{m['approach']}' tables={result['counts']} -> {jp}, {mp}")
    if result["rule_errors"]:
        print(f"{len(result['rule_errors'])} rule evaluation error(s), see assessment.md", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

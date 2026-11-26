#!/usr/bin/env python3
"""Leftover list + migration path decision from an Oracle collector run.

"What is left in the source database" after MOLT moves tables and data:
every object MOLT does not carry, with how it is handled on CockroachDB and
who owns it. Cut-over waits until every row is done or explicitly waived.

It also decides offline vs online from data size, a load rate and the
downtime window the customer gave:

  load_minutes = data_bytes / rate     (rate measured in a rehearsal, or a default)
  offline when load + finalize + verify + switch fits in the window

  leftovers.py <collector-output.json> <outdir> [--window-min N] [--rate-mbps R]
"""
import argparse
import json
import os

DEFAULT_RATE_MBPS = 20.0   # conservative MOLT Fetch rate until a rehearsal measures it

HANDLING = {
    "sequence":   ("create on target; setval(last_number + cache) at cut-over", "EA (scripted: finalize.sql)", "auto"),
    "pk_trigger": ("replace with DEFAULT nextval()/unique_rowid(); drop the trigger", "Convert (auto)", "auto"),
    "trigger":    ("rewrite as PL/pgSQL trigger or move to the application", "Customer (assisted)", "manual"),
    "package":    ("split into UDFs/procedures (PL/pgSQL) or move to the app; package state removed", "Customer + partner", "manual"),
    "procedure":  ("rewrite in PL/pgSQL or move to the app", "Customer (assisted)", "manual"),
    "function":   ("rewrite as UDF (SQL/PL/pgSQL)", "Customer (assisted)", "manual"),
    "type":       ("flatten to JSONB or child table; loaded via side-load", "Convert (assisted)", "assisted"),
    "view":       ("converted and proven by mm appverify (same rows on both databases), then created", "EA + Convert", "assisted"),
    "mview":      ("CREATE MATERIALIZED VIEW + scheduled REFRESH (no ON COMMIT)", "EA", "assisted"),
    "synonym":    ("search_path or a view", "Convert", "auto"),
    "db_link":    ("no equivalent; app-level integration or changefeed", "Customer", "manual"),
    "job":        ("external scheduler (cron, Airflow, K8s CronJob); row-level TTL for purge jobs", "Customer", "manual"),
    "aq":         ("changefeed to Kafka/PubSub", "Customer", "manual"),
    "grants":     ("recreate users, roles and grants on target", "EA (scripted)", "auto"),
    "vpd":        ("row-level security policies or app logic", "Customer", "manual"),
    "no_pk":      ("add a PK, or bulk-load with --skip-pk-check (can't replicate or row-verify)", "EA", "assisted"),
    "xml":        ("stored as STRING; XPath logic moves to the app", "Customer", "assisted"),
    "long_name":  ("rename (> 30 chars) or keep in a bulk-only wave: LogMiner can't replicate it", "EA", "assisted"),
}


def rows(c):
    out = []

    def add(kind, obj, detail=""):
        how, owner, mode = HANDLING[kind]
        out.append({"kind": kind, "object": obj, "detail": detail, "handling": how, "owner": owner,
                    "mode": mode, "status": "open"})

    seq_users = {u["sequence"]: u for u in (c.get("C06_sequences") or {}).get("usage") or []}
    for s in (c.get("C06_sequences") or {}).get("sequences") or []:
        if s["object"].split(".")[-1].startswith("ISEQ$$"):
            continue   # identity sequence, handled with its column
        u = seq_users.get(s["object"])
        add("sequence", s["object"], f"last_number {s.get('last_number')}, cache {s.get('cache_size')}" + (f", used by {u['object']} via {u['via']}" if u else ""))
    c07 = c.get("C07_routines") or {}
    pk_trig_tables = {u["object"] for u in seq_users.values() if u.get("via") == "trigger"}
    for t in c07.get("triggers") or []:
        if t.get("table") in pk_trig_tables and "INSERT" in str(t.get("triggering_event")) and str(t.get("trigger_type", "")).startswith("BEFORE"):
            add("pk_trigger", t["object"], f"on {t['table']}")
        else:
            add("trigger", t["object"], f"{t.get('trigger_type')} {t.get('triggering_event')} on {t.get('table')}")
    seen_pkg = set()
    for r in c07.get("routines") or []:
        typ = r.get("type", "")
        if typ == "TRIGGER":
            continue
        if typ.startswith("PACKAGE"):
            if r["object"] in seen_pkg:
                continue
            seen_pkg.add(r["object"])
            body = [x for x in c07["routines"] if x["object"] == r["object"]]
            lines = sum(x.get("lines", 0) for x in body)
            flags = [k for k in ("dynamic_sql", "autonomous_txn", "db_links", "pipelined") if any(x.get(k) for x in body)]
            add("package", r["object"], f"{lines} lines, score {max(x.get('score', 'A') for x in body)}" + (f", uses {', '.join(flags)}" if flags else ""))
        elif typ in ("PROCEDURE", "FUNCTION"):
            add(typ.lower(), r["object"], f"{r.get('lines')} lines, score {r.get('score')}")
        elif typ == "TYPE":
            add("type", r["object"])
    c08 = c.get("C08_partitioning_special") or {}
    for v in c08.get("materialized_views") or []:
        add("mview", v["object"], f"refresh {v.get('refresh_method')} {v.get('refresh_mode')}")
    for s in c08.get("synonyms") or []:
        add("db_link" if s.get("db_link") else "synonym", s["object"], f"-> {s.get('target')}")
    for d in c08.get("db_links") or []:
        add("db_link", d.get("object") or d.get("db_link"), d.get("host", ""))
    for p in c08.get("vpd_policies") or []:
        add("vpd", p.get("object"), p.get("policy", ""))
    views = [o for o in (c.get("C01_object_inventory") or {}).get("objects_by_owner_type") or [] if o["object_type"] == "VIEW"]
    for v in views:
        add("view", f"{v['owner']}.* ({v['count']} view(s))")
    c14 = c.get("C14_features_extensions") or {}
    for j in c14.get("scheduler_jobs") or []:
        add("job", j["object"], f"{j.get('type')} {j.get('repeat_interval') or ''}".strip())
    if (c14.get("aq_queue_tables") or 0) > 0:
        add("aq", "Advanced Queuing", f"{c14['aq_queue_tables']} queue table(s)")
    for t in (c.get("C02_tables_without_pk") or {}).get("tables") or []:
        add("no_pk", t["object"], f"~{t.get('est_rows')} rows")
    for u in (c.get("C04_type_histogram") or {}).get("udt_columns") or []:
        add("type", u["object"], f"column of type {u.get('type')}")
    for f in (c.get("C04_type_histogram") or {}).get("flagged_columns") or []:
        if "XML" in str(f.get("data_type")).upper():
            add("xml", f["object"])
    for o in (c.get("C05_collation") or {}).get("over_30_list") or []:
        add("long_name", o["object"], f"{o.get('length')} characters")
    users = [u["username"] for u in (c.get("C10_privileges") or {}).get("users") or []]
    if users:
        add("grants", f"{len(users)} user(s)", ", ".join(users[:8]))
    return out


def path_decision(c, window_min, rate_mbps):
    meta = c.get("meta") or {}
    data_bytes = (c.get("C01_object_inventory") or {}).get("total_application_bytes") or meta.get("used_segment_bytes") or 0
    rate = rate_mbps or DEFAULT_RATE_MBPS
    load_min = data_bytes / (rate * 1024 * 1024) / 60
    finalize_min = max(5, load_min * 0.25)     # indexes + FK validation
    verify_min = max(5, load_min * 0.5)
    switch_min = 10
    total = load_min + finalize_min + verify_min + switch_min
    c12 = c.get("C12_cdc_prereqs") or {}
    cdc_ready = {
        "archivelog": c12.get("log_mode") == "ARCHIVELOG",
        "supplemental_min": c12.get("supplemental_log_data_min") in ("YES", "IMPLICIT"),
        # Replicator's preflight wants PK logging explicitly, even with ALL COLUMNS on
        "supplemental_pk": c12.get("supplemental_log_data_pk") == "YES",
        "force_logging": c12.get("force_logging") == "YES",
    }
    if window_min is None:
        rec, why = "undecided", "no downtime window given (mm start --downtime-minutes N)"
    elif total <= window_min * 0.7:   # keep 30% headroom
        rec, why = "offline", f"estimated {total:.0f} min fits the {window_min} min window with headroom"
    else:
        rec, why = "online", f"estimated {total:.0f} min does not fit the {window_min} min window; load while live, replicate, short write freeze"
    return {
        "recommendation": rec, "reason": why, "window_minutes": window_min,
        "data_bytes": data_bytes, "rate_mbps": rate, "rate_measured": bool(rate_mbps),
        "estimate_minutes": {"load": round(load_min, 1), "finalize": round(finalize_min, 1), "verify": round(verify_min, 1),
                             "switch": switch_min, "total": round(total, 1)},
        "online_prereqs": cdc_ready,
        "online_blockers": [k for k, v in cdc_ready.items() if not v],
        "redo_bytes_per_hour": (c.get("C11_workload") or {}).get("redo_bytes_per_hour_7d_est"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("collector")
    ap.add_argument("outdir")
    ap.add_argument("--window-min", type=float)
    ap.add_argument("--rate-mbps", type=float)
    a = ap.parse_args()
    c = json.load(open(a.collector))
    lo = rows(c)
    pd = path_decision(c, a.window_min, a.rate_mbps)
    os.makedirs(a.outdir, exist_ok=True)
    json.dump({"leftovers": lo, "path": pd}, open(os.path.join(a.outdir, "leftovers.json"), "w"), indent=1)
    with open(os.path.join(a.outdir, "leftovers.md"), "w") as f:
        f.write("# Leftover list: what MOLT does not move\n\nCut-over waits until every row is `done` or `waived`.\n\n")
        f.write("| # | Kind | Object | Detail | Handling on CockroachDB | Owner | Status |\n|---|---|---|---|---|---|---|\n")
        for i, r in enumerate(lo, 1):
            f.write(f"| {i} | {r['kind']} | {r['object']} | {r['detail']} | {r['handling']} | {r['owner']} | {r['status']} |\n")
        e = pd["estimate_minutes"]
        f.write(f"\n# Path: **{pd['recommendation']}**\n\n{pd['reason']}.\n\n"
                f"Load {e['load']} + finalize {e['finalize']} + verify {e['verify']} + switch {e['switch']} = **{e['total']} min** "
                f"at {pd['rate_mbps']} MB/s ({'measured' if pd['rate_measured'] else 'default; measure it in a rehearsal'}).\n\n"
                f"Online prerequisites missing: {', '.join(pd['online_blockers']) or 'none'}.\n")
    print(json.dumps({"leftovers": len(lo), "path": pd["recommendation"], "total_min": e["total"]}))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""mm tune: tune CockroachDB for the application that will run on it, from the application's own SQL.

  tune.py <app-inventory.json> --target URL --schema app [--source ORACLE_URL] [--vcpus N] [--apply] [--out DIR]

Works on the statements `prove.py equivalence` proved (the SQL the application will really send):
  1. EXPLAIN each one with bind values sampled from the migrated data; collect CockroachDB's index
     recommendations and full scans, weighted by how often Oracle ran the statement (collector C11)
  2. measures latency, applies the indexes (--apply), measures again: every index has a before/after number
  3. makes the configuration decisions the code scan and the data support (isolation, time zone, sequence
     cache, pool size, driver, URL, dialect) and records each one with its reason and evidence

Decisions that change only the database are applied with --apply. Ones that change the application
(driver, URL, pool, ROWID, XML, stored procedures) are written out as the change to make, never applied.
"""
import argparse
import collections
import json
import os
import re
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from prove import Sampler, bind_columns, binds_in, candidate, is_write   # noqa: E402

REC = re.compile(r"CREATE INDEX ON ([\w.\"]+) \(([^)]*)\)(?: STORING \(([^)]*)\))?", re.I)
MAX_NEW_INDEXES_PER_TABLE = 3


def crdb_text(sql, cols, sampler, n=0):
    vals, out, pos = [], [], 0
    for (s, e, _), col in zip(binds_in(sql), cols):
        out.append(sql[pos:s].replace("%", "%%") + "%s"); pos = e
        vals.append(sampler.value(col, sql, n))
    return ("".join(out) + sql[pos:].replace("%", "%%"), vals) if vals else (sql, None)


def explain(pg, sql, cols, sampler):
    text, vals = crdb_text(sql, cols, sampler)
    cur = pg.cursor()
    try:
        cur.execute("EXPLAIN " + text, vals)
        plan = "\n".join(r[0] for r in cur.fetchall())
    except Exception as e:
        pg.rollback()
        return {"error": str(e).split("\n")[0][:200]}
    pg.rollback()
    recs = [m.groups() for m in REC.finditer(plan)]
    return {"recs": [{"table": t.split(".")[-1].strip('"'), "keys": k.strip(), "storing": (s or "").strip()} for t, k, s in recs],
            "replacement": "index replacement" in plan, "full_scan": "FULL SCAN" in plan.upper(), "plan": plan}


def latency(pg, sql, cols, sampler, runs=7):
    """Median ms over `runs` executions (writes run in a transaction that is rolled back)."""
    text, vals = crdb_text(sql, cols, sampler)
    cur, ms = pg.cursor(), []
    try:
        cur.execute(text, vals); cur.fetchall() if cur.description else None   # warm-up
        pg.rollback()
        for _ in range(runs):
            t0 = time.perf_counter()
            cur.execute(text, vals)
            if cur.description:
                cur.fetchall()
            ms.append((time.perf_counter() - t0) * 1000)
            pg.rollback()
    except Exception:
        pg.rollback()
        return None
    return round(statistics.median(ms), 2)


def mm_indexes(pg, schema):
    """{table: {index: [key columns]}} for indexes an earlier mm tune run created."""
    rows = pg.execute("SELECT table_name, index_name, column_name FROM information_schema.statistics "
                      f"WHERE table_schema = '{schema}' AND index_name LIKE 'mm\\_%' AND storing = 'NO' AND implicit = 'NO' "
                      "ORDER BY table_name, index_name, seq_in_index").fetchall()
    pg.rollback()
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    for t, i, c in rows:
        out[t][i].append(c)
    return out


def merge_indexes(found, existing=None):
    """Same table and key columns -> one index storing the union of what each statement needs."""
    by = collections.OrderedDict()
    for f in found:
        r = f["rec"]
        k = (r["table"], r["keys"])
        cur = by.setdefault(k, {"table": r["table"], "keys": r["keys"], "storing": [], "statements": [], "weight": 0, "replacement": False})
        for s in [x.strip() for x in r["storing"].split(",") if x.strip()]:
            if s not in cur["storing"]:
                cur["storing"].append(s)
        cur["statements"].append(f["at"]); cur["weight"] += f["weight"]; cur["replacement"] |= f["replacement"]
    per_table = collections.Counter({t: len(ix) for t, ix in (existing or {}).items()})   # earlier runs count too
    out = []
    for ix in sorted(by.values(), key=lambda x: -x["weight"]):
        if per_table[ix["table"]] >= MAX_NEW_INDEXES_PER_TABLE:
            ix["skipped"] = f"more than {MAX_NEW_INDEXES_PER_TABLE} new indexes on {ix['table']}: each one slows writes"
        per_table[ix["table"]] += 1
        name = "mm_" + ix["table"] + "_" + "_".join(re.sub(r"\W+", "", c.split()[0]) for c in ix["keys"].split(",")) + "_ix"
        ix["name"] = name[:60]
        out.append(ix)
    return out


def supersede(pg, schema, ix, applied):
    """An existing secondary index whose key columns lead the new one is now redundant: make it NOT VISIBLE
    (the optimizer stops using it, writes still maintain it, ALTER INDEX ... VISIBLE undoes it). Dropping it is
    left to a person once the workload has run on the new index."""
    rows = pg.execute(f"SELECT index_name, non_unique, column_name, storing, implicit FROM [SHOW INDEXES FROM {schema}.{ix['table']}] "
                      "ORDER BY index_name, seq_in_index").fetchall()
    keys = collections.defaultdict(list)
    unique = {}
    for name, non_unique, col, storing, implicit in rows:
        unique[name] = not non_unique
        if not storing and not implicit:
            keys[name].append(col)
    new = [c.split()[0].lower() for c in ix["keys"].split(",")]
    out = []
    for name, cols in keys.items():
        if name == ix["name"] or name.startswith("mm_") or unique[name] or name.endswith("_pkey") or name.endswith("_pk"):
            continue
        if cols and cols == new[:len(cols)]:
            q = f"ALTER INDEX {schema}.{ix['table']}@{name} NOT VISIBLE"
            try:
                pg.execute(q); applied.append(q)
                out.append({"index": name, "now": "NOT VISIBLE",
                            "next": f"after a representative workload: DROP INDEX {schema}.{ix['table']}@{name} (undo: ALTER INDEX ... VISIBLE)"})
            except Exception as e:
                out.append({"index": name, "error": str(e).split(chr(10))[0][:200]})
    return out


def index_sql(ix, schema):
    st = f" STORING ({', '.join(ix['storing'])})" if ix["storing"] else ""
    return f"CREATE INDEX IF NOT EXISTS {ix['name']} ON {schema}.{ix['table']} ({ix['keys']}){st}"


def oracle_tz(source):
    if not source:
        return None
    import oracledb
    from urllib.parse import unquote, urlparse
    u = urlparse(source)
    with oracledb.connect(user=unquote(u.username), password=unquote(u.password or ""), dsn=f"{u.hostname}:{u.port or 1521}/{u.path.lstrip('/')}") as c:
        cur = c.cursor()
        cur.execute("SELECT TO_CHAR(SYSTIMESTAMP, 'TZH:TZM'), DBTIMEZONE FROM dual")
        return cur.fetchone()


def decisions(inv, pg, db, schema, source, vcpus):
    code = inv.get("code", [])
    rules_in_code = {c["rule"] for c in code}
    items = [i for i in inv["items"] if i["kind"] in ("dml", "view")]
    sqls = " ".join(((candidate(i)[0] or "") + " " + i["sql"]) for i in items)
    D = []

    def add(id_, area, decision, why, evidence, sql=None, app=None):
        D.append({"id": id_, "area": area, "decision": decision, "why": why, "evidence": evidence,
                  "apply_sql": sql or [], "app_change": app, "auto": bool(sql) and not app})

    # isolation: Oracle runs READ COMMITTED; without retry handling SERIALIZABLE would surface 40001 errors
    if "A11" not in rules_in_code:
        add("D1", "isolation", f"READ COMMITTED as the default for database {db}",
            "Oracle's default is READ COMMITTED and the code has no retry handling for 40001 (serialization) errors, "
            "which CockroachDB's default SERIALIZABLE can return under contention",
            "code scan: no retry loop / SQLSTATE 40001 handling found",
            ["SET CLUSTER SETTING sql.txn.read_committed_isolation.enabled = true",
             f"ALTER DATABASE {db} SET default_transaction_isolation = 'read committed'"])
    else:
        add("D1", "isolation", "keep SERIALIZABLE", "the application already retries 40001 errors",
            "code scan: retry handling found (A11)")
    # time zone: SYSDATE is the database host's clock; localtimestamp follows the session time zone
    if re.search(r"\b(SYSDATE|SYSTIMESTAMP|localtimestamp|current_timestamp|now\(\))", sqls, re.I):
        tz = oracle_tz(source)
        if tz:
            off = tz[0]
            target = "UTC" if off in ("+00:00", "-00:00") else off
            add("D2", "time zone", f"session time zone {target} for database {db}",
                f"SYSDATE returns the Oracle host's local time ({off}); converted statements use localtimestamp, "
                "which follows the session time zone, so both must agree or date filters shift",
                f"Oracle SYSTIMESTAMP offset {off}, DBTIMEZONE {tz[1]}",
                [f"ALTER DATABASE {db} SET timezone = '{target}'"])
    # sequences the application draws keys from: per-node cache avoids a round trip per value
    seqs = sorted({m.group(1).split(".")[-1].lower() for m in re.finditer(r"nextval\('([\w.]+)'\)", sqls, re.I)} |
                  {m.group(1).split(".")[-1].lower() for m in re.finditer(r"([\w.]+)\.NEXTVAL\b", sqls, re.I)})
    if seqs:
        add("D3", "sequences", f"PER NODE CACHE 256 on {', '.join(seqs)}",
            "the application takes keys from these sequences; uncached, every value is a write to one range. "
            "Oracle's sequences were cached too, so gaps in values are not new",
            "statements calling NEXTVAL / nextval()",
            [f"ALTER SEQUENCE {schema}.{s} PER NODE CACHE 256" for s in seqs])
    # connection pool
    pool = next((c for c in code if c["rule"] == "A10"), None)
    if pool:
        m = re.search(r"(\d+)", pool["snippet"])
        current = int(m.group(1)) if m else None
        rec = 4 * vcpus if vcpus else None
        add("D4", "connection pool",
            f"pool size {rec} (4 x {vcpus} vCPUs)" if rec else "pool size = 4 x total vCPUs of the cluster",
            "CockroachDB's guidance is about 4 active connections per vCPU across the cluster; more queue in the database",
            f"{pool['file']}:{pool['line']} {pool['snippet']}" + (f" (now {current})" if current else ""),
            app=f"set maximumPoolSize to {rec}" if rec else "set maximumPoolSize to 4 x total vCPUs")
    # drivers, URL, dialect
    changes = []
    if rules_in_code & {"A01", "A02"}:
        changes.append("JDBC: org.postgresql:postgresql driver; url jdbc:postgresql://<host>:26257/" + db +
                       "?sslmode=verify-full&reWriteBatchedInserts=true&currentSchema=" + schema)
    if "A04" in rules_in_code:
        changes.append("Hibernate: org.hibernate.dialect.CockroachDialect")
    if "A03" in rules_in_code:
        changes.append("oracle.jdbc API (OracleTypes.CURSOR, Oracle connection classes): replace with java.sql types and plain result sets")
    if "A05" in rules_in_code:
        changes.append("Python: psycopg (3) instead of oracledb; binds :name -> %(name)s")
    if changes:
        add("D5", "driver and configuration", "switch drivers, URL and dialect",
            "Oracle drivers and dialects can't connect to CockroachDB; reWriteBatchedInserts turns JDBC batches into multi-row INSERTs",
            "; ".join(sorted({f"{c['rule']} {c['file']}" for c in code if c["rule"] in ('A01', 'A02', 'A03', 'A04', 'A05')})),
            app="\n".join(changes))
    # statements whose results depend on row order Oracle never promised
    nd = [f"{i['file']}:{i['line']}" for i in items if re.search(r"\bROWNUM\b", i["sql"], re.I) and "ORDER BY" not in i["sql"].upper()]
    if nd:
        add("D6", "result order", "add ORDER BY where ROWNUM picks rows",
            "without ORDER BY, which rows come back is arbitrary on Oracle and on CockroachDB, and differs between them",
            ", ".join(nd), app="add an ORDER BY on a unique key to each statement listed")
    # what can't move as SQL
    manual = [i for i in items if (i.get("proof") or {}).get("status") == "manual"]
    if manual:
        add("D7", "application changes", f"{len(manual)} statement(s) move into application code",
            "no CockroachDB SQL has the same meaning; each note says what to do",
            "; ".join(f"{i['file']}:{i['line']}" for i in manual),
            app="\n".join(f"{i['file']}:{i['line']}: {(i.get('proof') or {}).get('detail', '')}" for i in manual))
    return D


def tune(inv_path, target, schema, source=None, vcpus=None, apply=False, out=None):
    import psycopg
    from urllib.parse import urlparse
    db = urlparse(target).path.lstrip("/") or "defaultdb"
    inv = json.load(open(inv_path))
    runtime_w = lambda i: max(1, (i.get("runtime") or {}).get("executions", 0))
    pg = psycopg.connect(target)
    pg.execute(f"SET search_path = {schema}, public"); pg.commit()
    sampler = Sampler(pg, schema)
    stmts, seen = [], set()
    for i in inv["items"]:
        if i["kind"] not in ("dml", "view") or (i.get("proof") or {}).get("status") != "match":
            continue
        sql, origin = candidate(i)
        if i["kind"] == "view" and i.get("applied"):
            sql = f"SELECT * FROM {i['object'].lower()}"
        key = (i["source"], i["fingerprint"])
        if key in seen or not sql:
            continue
        seen.add(key)
        stmts.append({"item": i, "sql": sql, "cols": bind_columns(sql), "at": f"{i['file']}:{i['line']}", "weight": runtime_w(i)})
    found = []
    for s in stmts:
        e = explain(pg, s["sql"], s["cols"], sampler)
        s["explain"] = {k: v for k, v in e.items() if k != "plan"}
        s["before_ms"] = None if is_write(s["sql"]) else latency(pg, s["sql"], s["cols"], sampler)
        for r in e.get("recs", []):
            found.append({"rec": r, "at": s["at"], "weight": s["weight"], "replacement": e.get("replacement")})
    indexes = merge_indexes(found, mm_indexes(pg, schema))
    D = decisions(inv, pg, db, schema, source, vcpus)
    applied = []
    if apply:
        pg.autocommit = True
        for ix in indexes:
            if ix.get("skipped"):
                continue
            q = index_sql(ix, schema)
            try:
                pg.execute(q); applied.append(q); ix["applied"] = True
            except Exception as e:
                ix["error"] = str(e).split("\n")[0][:200]
        for t, ixs in mm_indexes(pg, schema).items():     # this run's and earlier runs' indexes
            for name, cols in ixs.items():
                sup = supersede(pg, schema, {"table": t, "name": name, "keys": ", ".join(cols)}, applied)
                mine = next((ix for ix in indexes if ix["name"] == name), None)
                if mine is not None:
                    mine["superseded"] = sup
                elif sup:
                    indexes.append({"table": t, "keys": ", ".join(cols), "storing": [], "statements": [], "weight": 0,
                                    "name": name, "applied": True, "earlier_run": True, "superseded": sup})
        for d in D:
            if not d["auto"]:
                continue
            try:
                for q in d["apply_sql"]:
                    pg.execute(q); applied.append(q)
                d["applied"] = True
            except Exception as e:
                d["error"] = str(e).split("\n")[0][:200]
        pg.autocommit = False
        pg.execute(f"SET search_path = {schema}, public"); pg.commit()
        for s in stmts:
            if not is_write(s["sql"]):
                s["after_ms"] = latency(pg, s["sql"], s["cols"], sampler)
                s["after_recs"] = len(explain(pg, s["sql"], s["cols"], sampler).get("recs", []))
    result = {"target": db, "schema": schema, "statements": len(stmts), "indexes": indexes, "decisions": D, "applied": applied,
              "per_statement": [{"at": s["at"], "weight": s["weight"], "recs": len(s["explain"].get("recs", [])),
                                 "full_scan": s["explain"].get("full_scan"), "before_ms": s.get("before_ms"), "after_ms": s.get("after_ms"),
                                 "after_recs": s.get("after_recs"), "error": s["explain"].get("error")} for s in stmts]}
    inv["tune"] = result
    json.dump(inv, open(inv_path, "w"), indent=1)
    out = out or os.path.dirname(os.path.abspath(inv_path))
    with open(os.path.join(out, "tune.sql"), "w") as f:
        f.write("-- mm tune: database changes derived from the application's SQL\n")
        for ix in indexes:
            f.write(("-- skipped: " + ix["skipped"] + "\n-- " if ix.get("skipped") else f"-- serves {len(ix['statements'])} statement(s): {', '.join(ix['statements'][:4])}\n")
                    + index_sql(ix, schema) + ";\n")
        for d in D:
            for q in d["apply_sql"]:
                f.write(f"-- {d['id']} {d['area']}: {d['decision']}\n{q};\n")
    open(os.path.join(out, "tune-report.md"), "w").write(report(result))
    return result


def report(r):
    L = [f"# Tuning for the application: {r['target']}.{r['schema']}", "",
         f"Derived from {r['statements']} application statements proven equivalent on the migrated data.", "",
         "## Indexes from the application's queries", "", "| Index | Serves | Status |", "|---|---|---|"]
    for ix in r["indexes"]:
        st = "skipped: " + ix["skipped"] if ix.get("skipped") else ("created" if ix.get("applied") else ix.get("error", "proposed"))
        st += "".join(f"; replaces `{x['index']}` (now NOT VISIBLE; drop after a workload run)" for x in ix.get("superseded", []) if "now" in x)
        L.append(f"| `{ix['table']} ({ix['keys']})`" + (f" storing ({', '.join(ix['storing'])})" if ix["storing"] else "") +
                 f" | {', '.join(ix['statements'][:3])}{' ...' if len(ix['statements']) > 3 else ''} | {st} |")
    timed = [s for s in r["per_statement"] if s.get("before_ms") is not None]
    if any(s.get("after_ms") is not None for s in timed):
        L += ["", "## Latency before and after (median of 7 runs, ms)", "", "| Statement | Before | After | Change |", "|---|---|---|---|"]
        for s in sorted(timed, key=lambda s: -(s["before_ms"] or 0)):
            if s.get("after_ms") is None:
                continue
            ch = (s["after_ms"] - s["before_ms"]) / s["before_ms"] * 100 if s["before_ms"] else 0
            L.append(f"| {s['at']} | {s['before_ms']} | {s['after_ms']} | {ch:+.0f}% |")
    L += ["", "## Decisions", ""]
    for d in r["decisions"]:
        how = "applied" if d.get("applied") else ("application change" if d["app_change"] else ("error: " + d["error"] if d.get("error") else "proposed"))
        L += [f"### {d['id']} {d['area']}: {d['decision']} ({how})", "", f"- Why: {d['why']}", f"- Evidence: {d['evidence']}"]
        if d["apply_sql"]:
            L.append("- Database: " + "; ".join(f"`{q}`" for q in d["apply_sql"]))
        if d["app_change"]:
            L += ["- Change in the application:", "", "```", d["app_change"], "```"]
        L.append("")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inventory")
    ap.add_argument("--target", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--source", help="Oracle URL, to read the database time zone")
    ap.add_argument("--vcpus", type=int, help="total vCPUs of the CockroachDB cluster (for the pool size)")
    ap.add_argument("--apply", action="store_true", help="create the indexes and apply database-only decisions")
    ap.add_argument("--out")
    a = ap.parse_args()
    r = tune(a.inventory, a.target, a.schema.lower(), a.source, a.vcpus, a.apply, a.out)
    print(json.dumps({"statements": r["statements"], "indexes": [(ix["table"], ix["keys"], ix.get("applied", False)) for ix in r["indexes"]],
                      "decisions": [(d["id"], d["decision"], "applied" if d.get("applied") else ("app" if d["app_change"] else "proposed")) for d in r["decisions"]],
                      "faster": [(s["at"], s["before_ms"], s["after_ms"]) for s in r["per_statement"] if s.get("after_ms") is not None and s["before_ms"]
                                 and s["after_ms"] < s["before_ms"] * 0.7]}, indent=1))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""mm appscan: application-layer compatibility scan for Oracle -> CockroachDB.

  appscan.py <source-dir> [<source-dir> ...] --out DIR [--name APP] [--collector collector-output.json]

Read-only and local: source code never leaves the machine. Writes:
  DIR/app-inventory.json   every SQL statement found (file, line, kind, class, Oracle constructs,
                           easy auto-rewrite, runtime executions when matched) + driver/config findings
  DIR/app-report.md        Easy / Medium / Hard per application and module, effort, top constructs,
                           hot statements, what to change in the code and config

With --collector (the Diagnose output), each statement is matched to the SQL Oracle actually ran
(V$SQLSTATS / AWR), so the report ranks work by how often it runs, not just by how many there are.
"""
import argparse
import collections
import hashlib
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rules import CODE_RULES, EFFORT_HOURS, ORDER, auto_rewrite, classify   # noqa: E402
from extract import extract                                                  # noqa: E402


def fingerprint(sql):
    s = re.sub(r"/\*.*?\*/|--[^\n]*", " ", sql, flags=re.S)
    s = re.sub(r"'(?:''|[^'])*'", "?", s)
    s = re.sub(r"(:\w+|\$\d+|#\{[^}]*\}|%\(\w+\)s|%s|@\w+)", "?", s)
    s = re.sub(r"\b\d+(\.\d+)?\b", "?", s)
    s = re.sub(r"\s+", " ", s).strip().rstrip(";").upper()
    return s


def module_of(path, depth):
    parts = path.split(os.sep)
    return os.sep.join(parts[:min(depth, max(1, len(parts) - 1))]) or "."


def runtime_index(collector):
    idx = {}
    if not collector:
        return idx
    c11 = (json.load(open(collector)).get("C11_workload") or {})
    for key in ("top_by_elapsed", "top_by_executions", "top_by_buffer_gets", "long_running"):
        for r in c11.get(key) or []:
            if r.get("sql_text"):
                fp = fingerprint(r["sql_text"])[:200]
                cur = idx.get(fp, {})
                idx[fp] = {"executions": max(r.get("executions") or 0, cur.get("executions", 0)),
                           "elapsed_ms": max(r.get("elapsed_ms") or 0, cur.get("elapsed_ms", 0)), "sql_id": r.get("sql_id")}
    return idx


VIEW_DDL = re.compile(r'CREATE\s+(?:OR\s+REPLACE\s+)?(?:(?:NO\s*)?FORCE\s+)?(?:(?:NON)?EDITIONABLE\s+)?VIEW\s+(?:"?\w+"?\.)?"?([\w$#]+)"?\s*'
                      r'(?:\(([^)]*)\))?\s*AS\s+(.*?);\s*$', re.I | re.S | re.M)


def schema_views(path):
    """Views from the exported schema (schema/source.sql). They're SELECT statements the database runs for the
    application, so they go through the same convert -> compile -> prove pipeline."""
    text = open(path).read()
    for m in VIEW_DDL.finditer(text):
        cols = [c.strip().strip('"').lower() for c in m.group(2).split(",")] if m.group(2) else []
        yield {"object": m.group(1).upper(), "columns": cols, "sql": re.sub(r"\s+", " ", m.group(3)).strip(),
               "line": text.count("\n", 0, m.start()) + 1}


def scan(roots, name, collector=None, depth=2, schema_sql=None):
    runtime = runtime_index(collector)
    items, code, seen = [], [], set()
    if schema_sql:
        for v in schema_views(schema_sql):
            cls, hits = classify(v["sql"], "dml")
            item = {"id": hashlib.sha1(("view:" + v["object"]).encode()).hexdigest()[:10], "app": "database", "module": "views",
                    "file": os.path.basename(schema_sql), "line": v["line"], "lang": "sql", "kind": "view", "source": "schema",
                    "object": v["object"], "columns": v["columns"], "cls": cls, "rules": [h["id"] for h in hits],
                    "sql": v["sql"][:4000], "fingerprint": fingerprint(v["sql"])[:300]}
            if cls == "easy":
                rw = auto_rewrite(v["sql"], hits)
                if rw and rw != v["sql"]:
                    item["rewrite"] = rw
            items.append(item)
    t0 = time.time()
    files = 0
    for root in roots:
        label = os.path.basename(os.path.abspath(root))
        for rec in extract(root):
            if "code" in rec:
                files += 1
                for r in CODE_RULES:
                    ms = list(r["rx"].finditer(rec["code"]))
                    if ms:
                        code.append({"app": label, "file": rec["file"], "line": rec["code"].count("\n", 0, ms[0].start()) + 1,
                                     "rule": r["id"], "cls": r["cls"], "title": r["title"], "fix": r["fix"], "count": len(ms),
                                     "snippet": rec["code"][ms[0].start():ms[0].end() + 60].split("\n")[0][:120]})
                continue
            key = (label, rec["file"], rec["line"], rec["sql"][:80])
            if key in seen:
                continue
            seen.add(key)
            cls, hits = classify(rec["sql"], rec["kind"])
            fp = fingerprint(rec["sql"])
            item = {"id": hashlib.sha1(repr(key).encode()).hexdigest()[:10], "app": label, "module": module_of(rec["file"], depth),
                    "file": rec["file"], "line": rec["line"], "lang": rec["lang"], "kind": rec["kind"], "source": rec.get("source", "code"), "cls": cls,
                    "rules": [h["id"] for h in hits], "sql": rec["sql"][:4000], "fingerprint": fp[:300]}
            if cls == "easy":
                rw = auto_rewrite(rec["sql"], hits)
                if rw and rw != rec["sql"]:
                    item["rewrite"] = rw
            rt = runtime.get(fp[:200])
            if rt:
                item["runtime"] = rt
            items.append(item)
    return {"name": name, "roots": [os.path.abspath(r) for r in roots], "scanned_at": time.strftime("%Y-%m-%d %H:%M"),
            "seconds": round(time.time() - t0, 1), "files": files, "items": items, "code": code}


def summarize(inv):
    from rules import RULES
    title = {r["id"]: r["title"] for r in RULES}
    work = [i for i in inv["items"] if i["kind"] not in ("ddl", "data")]
    uniq = {}
    for i in work:                                   # effort counts each distinct statement once
        uniq.setdefault((i["source"], i["fingerprint"]), i)
    u = list(uniq.values())
    def counts(lst):
        return dict(collections.Counter(i["cls"] for i in lst))
    code_u = [i for i in u if i["source"] == "code"]
    script_u = [i for i in u if i["source"] == "script"]
    hours_sql = sum(EFFORT_HOURS.get(i["cls"], 0) for i in u)
    hours_cfg = sum({"easy": 0.5, "medium": 4, "hard": 16}.get(c["cls"], 0) for c in inv["code"])
    rules = collections.Counter(r for i in u for r in i["rules"])
    mods = collections.defaultdict(collections.Counter)
    for i in u:
        mods[(i["app"], i["module"])][i["cls"]] += 1
    def size(c):
        h = c.get("easy", 0) * 0.1 + c.get("medium", 0) * 1 + c.get("hard", 0) * 8
        return "Easy" if h < 4 and not c.get("hard") else ("Hard" if c.get("hard", 0) >= 3 or h > 40 else "Medium")
    return {"by_kind": dict(collections.Counter(i["kind"] for i in inv["items"])),
            "statements_found": len(work), "unique": len(u),
            "code": counts(code_u), "scripts": counts(script_u), "by_cls": counts(u),
            "plsql_units": sum(1 for i in u if i["kind"] == "plsql"),
            "hours": round(hours_sql + hours_cfg, 1), "hours_sql": round(hours_sql, 1), "hours_config": round(hours_cfg, 1),
            "rules": rules.most_common(), "rule_titles": title,
            "modules": {f"{a}/{m}": dict(c, size=size(c)) for (a, m), c in mods.items()},
            "auto_converted": sum(1 for i in u if i.get("rewrite")),
            "runtime_matched": sum(1 for i in u if i.get("runtime"))}


def report(inv, s):
    L = [f"# Application compatibility: {inv['name']}", "",
         f"Scanned {inv['files']:,} files in {inv['seconds']} s ({', '.join(os.path.basename(r) for r in inv['roots'])}). "
         f"Read-only; no code left the machine.", "",
         "## Summary", "",
         "| | Application code | SQL scripts | Effort basis |", "|---|---|---|---|"]
    for c, label, basis in (("ok", "Compatible as is", "none"), ("easy", "Easy", "mechanical rewrite, auto-converted, review only"),
                            ("medium", "Medium", "semantics differ: AI/template conversion, proven on both databases"),
                            ("hard", "Hard", "redesign, usually moved into the application")):
        L.append(f"| **{label}** | {s['code'].get(c, 0):,} | {s['scripts'].get(c, 0):,} | {basis} |")
    L += ["", f"- Distinct SQL statements to review: **{s['unique']:,}** ({s['statements_found']:,} occurrences; "
          f"{s['by_kind'].get('ddl', 0):,} schema statements go to `mm convert`, {s['by_kind'].get('data', 0):,} seed-data inserts go with the data load)",
          f"- PL/SQL routines: **{s['plsql_units']:,}** (each is at least Medium)",
          f"- **Auto-converted now:** {s['auto_converted']:,} Easy statements have a ready rewrite",
          f"- Matched to SQL Oracle actually ran: {s['runtime_matched']:,}" + (" (run with --collector to rank by real usage)" if not s['runtime_matched'] else ""),
          f"- **Estimated effort: {s['hours']:,} hours** = SQL {s['hours_sql']:,} h (Easy 0.1 h, Medium 1 h, Hard 8 h per distinct statement) "
          f"+ drivers/config {s['hours_config']:,} h", "",
          "## Oracle constructs found", "", "| Rule | Construct | Class | Statements |", "|---|---|---|---|"]
    from rules import RULES
    cls_of = {r["id"]: r["cls"] for r in RULES}
    for rid, n in s["rules"][:25]:
        L.append(f"| {rid} | {s['rule_titles'].get(rid, rid)} | {cls_of.get(rid)} | {n:,} |")
    L += ["", "## Driver and configuration changes", "", "| Rule | Finding | Class | Files | Change |", "|---|---|---|---|---|"]
    agg = collections.defaultdict(list)
    for c in inv["code"]:
        agg[(c["rule"], c["title"], c["cls"], c["fix"])].append(c)
    for (rid, t, cls, fix), lst in sorted(agg.items()):
        L.append(f"| {rid} | {t} | {cls} | {len(lst):,} | {fix} |")
    if not any(c["rule"] == "A11" for c in inv["code"]) and s["unique"]:
        L.append("| A11 | **no retry handling for 40001 found** | decision | - | use READ COMMITTED on CockroachDB (Oracle's default), or add retries |")
    L += ["", "## Modules (largest effort first)", "", "| Module | OK | Easy | Medium | Hard | Size |", "|---|---|---|---|---|---|"]
    def mh(c):
        return c.get("easy", 0) * 0.1 + c.get("medium", 0) + c.get("hard", 0) * 8
    for m, c in sorted(s["modules"].items(), key=lambda kv: -mh(kv[1]))[:30]:
        L.append(f"| {m} | {c.get('ok', 0)} | {c.get('easy', 0)} | {c.get('medium', 0)} | {c.get('hard', 0)} | **{c['size']}** |")
    hot = sorted([i for i in inv["items"] if i.get("runtime")], key=lambda i: -(i["runtime"].get("elapsed_ms") or 0))[:15]
    if hot:
        L += ["", "## Hot statements (matched to Oracle's runtime statistics)", "", "| Executions | Elapsed ms | Class | File | SQL |", "|---|---|---|---|---|"]
        for i in hot:
            L.append(f"| {i['runtime']['executions']:,} | {i['runtime']['elapsed_ms']:,} | {i['cls']} | {i['file']}:{i['line']} | `{i['sql'][:90]}` |")
    ex = [i for i in inv["items"] if i.get("rewrite")][:8]
    if ex:
        L += ["", "## Examples of automatic rewrites (Easy)", ""]
        for i in ex:
            L += [f"- `{i['file']}:{i['line']}`", f"  - Oracle: `{i['sql'][:160]}`", f"  - CockroachDB: `{i['rewrite'][:160]}`"]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("roots", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--name")
    ap.add_argument("--collector")
    ap.add_argument("--depth", type=int, default=2, help="path components that make a module (default 2)")
    ap.add_argument("--schema-sql", help="exported schema (workspace schema/source.sql): its views are converted and proven too")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    inv = scan(a.roots, a.name or os.path.basename(os.path.abspath(a.roots[0])), a.collector, a.depth, a.schema_sql)
    s = summarize(inv)
    inv["summary"] = s
    json.dump(inv, open(os.path.join(a.out, "app-inventory.json"), "w"), indent=1)
    open(os.path.join(a.out, "app-report.md"), "w").write(report(inv, s))
    print(json.dumps({"files": inv["files"], "distinct_statements": s["unique"], "code": s["code"], "scripts": s["scripts"], "plsql_units": s["plsql_units"],
                      "ddl": s["by_kind"].get("ddl", 0), "seed_data": s["by_kind"].get("data", 0), "auto_converted": s["auto_converted"],
                      "hours": s["hours"], "seconds": inv["seconds"]}))


if __name__ == "__main__":
    main()

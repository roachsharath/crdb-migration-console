#!/usr/bin/env python3
"""mm appverify: prove application SQL works on CockroachDB.

  prove.py compile <app-inventory.json> --target URL        parse every statement (original and rewrite) with CockroachDB's
                                                            parser (SHOW SYNTAX) and check every function it calls exists
  prove.py equivalence <app-inventory.json> --source ORA --target URL --schema APP
                                                            run original on Oracle and converted on CockroachDB against the
                                                            migrated data; compare results row by row

Results are written back into the inventory (item["compile"], item["proof"]).
"""
import argparse
import collections
import csv
import io
import json
import os
import re
import subprocess
import sys
import time

KEYWORD_FUNCS = {"select", "from", "where", "and", "or", "not", "in", "exists", "values", "case", "when", "then", "else", "end", "as", "on",
                 "join", "left", "right", "inner", "outer", "full", "cross", "using", "set", "into", "returning", "over", "partition",
                 "filter", "within", "group", "order", "by", "limit", "offset", "fetch", "lateral", "any", "all", "some", "array", "row",
                 "cast", "extract", "position", "substring", "overlay", "trim", "interval", "table", "with", "recursive", "union",
                 "except", "intersect", "is", "null", "between", "like", "ilike", "similar", "if", "nullif", "coalesce", "greatest",
                 "least", "insert", "update", "delete", "upsert", "conflict", "do", "nothing", "distinct", "having", "window", "ordinality",
                 "rows", "range", "preceding", "following", "current", "unbounded", "collate", "for", "of", "asc", "desc", "nulls",
                 "first", "last", "only", "localtimestamp", "current_timestamp", "current_date", "current_user", "user", "session_user",
                 "char", "varchar", "numeric", "decimal", "timestamp", "date", "time", "float", "int", "integer", "bigint", "smallint",
                 "string", "bytes", "boolean", "jsonb", "uuid", "text", "double", "precision", "real", "bit", "zone", "at", "materialized"}


def cockroach(url, sql):
    r = subprocess.run(["cockroach", "sql", "--url", url, "--format=csv", "-e", sql], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def to_crdb_binds(sql):
    """Oracle/JDBC/Python placeholders -> $n so CockroachDB can parse; format-string holes -> a name."""
    n = [0]
    def ph(_):
        n[0] += 1
        return f"${n[0]}"
    s = re.sub(r"\{[a-z_][a-z_0-9]*\}", "t_placeholder", sql, flags=re.I)          # python f-string/format holes
    s = re.sub(r"&&?(\w+)\.(?=\.?\w)", r"\1", s)                                    # SQL*Plus &schema..table -> schema.table
    s = re.sub(r"(?<![:\w]):[a-zA-Z_]\w*|(?<![:\w]):\d+|\?|%\(\w+\)s|%s|&&?\w+", ph, s)   # incl. SQL*Plus &substitution
    return s


def builtin_functions(url):
    rc, out, err = cockroach(url, "SELECT DISTINCT lower(proname) FROM pg_catalog.pg_proc")
    if rc:
        sys.exit("can't read CockroachDB's function list: " + err[-200:])
    return {l.strip() for l in out.splitlines()[1:] if l.strip()}


def called_functions(sql):
    """Functions a statement calls. A name followed by '(' is a call unless it's a table or column list
    (INSERT INTO t (...), JOIN t (...)); for schema.function(...) the function name is reported."""
    s = re.sub(r"'(?:''|[^'])*'", "''", sql)
    s = re.sub(r'"[^"]*"', '""', s)
    names = set()
    for m in re.finditer(r"\b((?:[a-zA-Z_][\w$]*\.)*)([a-zA-Z_][\w$]*)\s*\(", s):
        before = (s[:m.start()].rstrip().split() or [""])[-1].upper()
        if before in ("INTO", "TABLE", "JOIN", "UPDATE", "FROM", "REFERENCES", "ON", "INDEX", "VIEW"):
            continue
        depth, k = 0, m.end() - 1           # name (cols) AS ( ... ) defines a CTE, it isn't a call
        while k < len(s):
            depth += {"(": 1, ")": -1}.get(s[k], 0)
            if depth == 0:
                break
            k += 1
        if re.match(r"\s*AS\s*(NOT\s+)?(MATERIALIZED\s*)?\(", s[k + 1:], re.I):
            continue
        names.add(m.group(2).lower())
    return names - KEYWORD_FUNCS


def compile_check(inv_path, url, batch=150):
    inv = json.load(open(inv_path))
    funcs = builtin_functions(url)
    todo = []
    for it in inv["items"]:
        if it["kind"] in ("ddl", "data", "plsql"):
            continue
        for which in ("sql", "rewrite", "ai"):
            text = (it.get("ai") or {}).get("sql") if which == "ai" else it.get(which)
            if text:
                todo.append((it, which, to_crdb_binds(text)))
    for k in range(0, len(todo), batch):
        chunk = todo[k:k + batch]
        stmts = []
        for j, (_, _, sql) in enumerate(chunk):
            stmts.append(f"SELECT 'MARK{j}' AS field, '' AS message; SHOW SYNTAX '{sql.replace(chr(39), chr(39) * 2)}'")
        rc, out, err = cockroach(url, "; ".join(stmts))
        res, cur = {}, None
        for row in csv.reader(io.StringIO(out)):
            if not row or row[0] == "field":
                continue
            if row[0].startswith("MARK"):
                cur = int(row[0][4:]); res[cur] = []
            elif cur is not None:
                res[cur].append(row)
        for j, (it, which, sql) in enumerate(chunk):
            rows = res.get(j)
            if rows is None:            # the batch failed somewhere: check this one alone
                rc1, out1, _ = cockroach(url, f"SHOW SYNTAX '{sql.replace(chr(39), chr(39) * 2)}'")
                rows = [r for r in csv.reader(io.StringIO(out1)) if r and r[0] != "field"]
            err_msg = next((r[1] for r in rows if r and r[0] == "error"), None)
            text = (it.get("ai") or {}).get("sql") if which == "ai" else it[which]
            missing = sorted(f for f in called_functions(text) if f not in funcs)
            c = it.setdefault("compile", {})
            c[which] = {"parses": err_msg is None, "error": err_msg, "missing_functions": missing,
                        "ok": err_msg is None and not missing}
    # what the original needs, in one word: compatible / converted / needs work. Parsing only proves a statement
    # is valid SQL: Oracle-specific ones often parse with a different meaning (DECODE, TRUNC, ROWNUM as a column),
    # so "runs as is" is only given to statements no rule flagged.
    for it in inv["items"]:
        c = it.get("compile")
        if not c:
            continue
        if c.get("sql", {}).get("ok") and it["cls"] == "ok":
            c["verdict"] = "runs as is"
        elif c.get("rewrite", {}).get("ok"):
            c["verdict"] = "auto-converted, compiles"
        elif c.get("ai", {}).get("ok"):
            c["verdict"] = "AI-converted, compiles"
        elif (it.get("ai") or {}).get("manual"):
            c["verdict"] = "manual (AI: must move to the application)"
        elif c.get("sql", {}).get("ok"):
            c["verdict"] = "parses as is, meaning may differ"
        else:
            c["verdict"] = "needs conversion"
    json.dump(inv, open(inv_path, "w"), indent=1)
    return inv


def compile_summary(inv):
    import collections
    work = {}
    for it in inv["items"]:
        if it.get("compile"):
            work.setdefault((it["source"], it["fingerprint"]), it)
    by = collections.Counter((it["cls"], it["compile"]["verdict"]) for it in work.values())
    rw = [it for it in work.values() if it.get("rewrite")]
    return {"checked": len(work), "by_class_verdict": {f"{a}|{b}": n for (a, b), n in sorted(by.items())},
            "rewrites": len(rw), "rewrites_compile": sum(1 for it in rw if it["compile"].get("rewrite", {}).get("ok")),
            "ai_answers": sum(1 for it in work.values() if (it.get("ai") or {}).get("sql")),
            "ai_compile": sum(1 for it in work.values() if it["compile"].get("ai", {}).get("ok")),
            "ai_manual": sum(1 for it in work.values() if (it.get("ai") or {}).get("manual")),
            "ok_class_but_fails": sum(1 for it in work.values() if it["cls"] == "ok" and not it["compile"].get("sql", {}).get("ok"))}


# ---------------------------------------------------------------------------------------------------------------
# equivalence: same data, same binds, original on Oracle vs converted on CockroachDB
# ---------------------------------------------------------------------------------------------------------------
BIND = re.compile(r"(?<![:\w]):[a-zA-Z_]\w*|(?<![:\w]):\d+|\?|%\(\w+\)s|%s")
LIT = re.compile(r"'(?:''|[^'])*'")
MAX_ROWS = 250000


APP_CHANGE_RULES = {"M16": "ROWID has no CockroachDB equivalent: the application must fetch and pass the primary key instead"}


def candidate(it):
    """The CockroachDB statement the application would run, and where it came from. Statements whose conversion
    changes what the application passes in (ROWID -> primary key) are application changes whatever the AI says."""
    if any(r in APP_CHANGE_RULES for r in it.get("rules", [])):
        return None, None
    if re.search(r"\bRETURNING\b.+\bINTO\s*:", it["sql"], re.I | re.S):
        return None, None
    comp = it.get("compile") or {}
    if it["cls"] == "ok" and (not comp or comp.get("sql", {}).get("ok", True)):
        return it["sql"], "original"
    if it.get("rewrite") and it.get("compile", {}).get("rewrite", {}).get("ok"):
        return it["rewrite"], "rule rewrite"
    ai = it.get("ai") or {}
    if ai.get("sql") and not ai.get("manual") and it.get("compile", {}).get("ai", {}).get("ok"):
        return ai["sql"], "AI"
    return None, None


def binds_in(sql):
    """[(start, end, token)] for placeholders outside string literals."""
    masked = LIT.sub(lambda m: "x" * len(m.group(0)), sql)
    return [(m.start(), m.end(), m.group(0)) for m in BIND.finditer(masked)]


def bind_columns(sql):
    """Best guess of the column each placeholder stands for, from its context."""
    masked = LIT.sub(lambda m: "x" * len(m.group(0)), sql)
    out = []
    ins = re.search(r"INSERT\s+INTO\s+[\w.]+\s*\(([^)]*)\)\s*VALUES\s*\((.*)\)", masked, re.I | re.S)
    ins_cols, ins_vals = [], []
    if ins:
        ins_cols = [c.strip().lower() for c in ins.group(1).split(",")]
        depth, start, vals = 0, ins.start(2), []
        for k in range(ins.start(2), ins.end(2)):
            ch = masked[k]
            depth += ch == "("; depth -= ch == ")"
            if ch == "," and depth == 0:
                vals.append((start, k)); start = k + 1
        vals.append((start, ins.end(2)))
        ins_vals = vals
    for s, e, tok in binds_in(sql):
        col = None
        for j, (vs, ve) in enumerate(ins_vals):
            if vs <= s < ve and j < len(ins_cols):
                col = ins_cols[j]
        before, after = masked[:s].rstrip(), masked[e:]
        m = re.search(r"([\w.]+)\s*(=|<>|!=|<=|>=|<|>|\bLIKE)\s*$", before, re.I)
        if not col and m and not re.search(r"ROWNUM$", m.group(1), re.I):
            col = m.group(1).split(".")[-1].lower()
        m = re.match(r"\s*AS\s+(\w+)", after, re.I)
        if not col and m:
            col = m.group(1).lower()
        if not col and re.search(r"(ROWNUM\s*<=?|LIMIT|FETCH\s+FIRST)\s*$", before, re.I):
            col = "#limit"
        if not col and tok.startswith(":") and not tok[1:].isdigit():
            col = tok[1:].lower()
        out.append(col)
    return out


class Sampler:
    """Bind values taken from the migrated data, so a query finds rows on both sides."""
    def __init__(self, pg, schema):
        self.pg, self.schema, self.cache = pg, schema, {}
        cur = pg.cursor()
        cur.execute("SELECT table_name, column_name, data_type FROM information_schema.columns WHERE table_schema = %s", (schema,))
        self.cols = collections.defaultdict(list)
        for t, c, d in cur.fetchall():
            self.cols[c.lower()].append((t, d))

    def value(self, col, sql, n=0):
        if col == "#limit":
            return 10
        if (col, n) in self.cache:
            return self.cache[(col, n)]
        tables = self.cols.get(col or "", [])
        named = [t for t in tables if re.search(r"\b" + t[0] + r"\b", sql, re.I)] or tables
        v = 10 if col in ("n", "limit") else 1
        if named:
            t, dtype = named[0]
            cur = self.pg.cursor()
            try:
                cur.execute(f'SELECT count(DISTINCT "{col}") FROM "{self.schema}"."{t}"')
                cnt = cur.fetchone()[0] or 0
                if cnt:
                    off = [cnt // 2, cnt // 10, (cnt * 9) // 10][n % 3]
                    cur.execute(f'SELECT DISTINCT "{col}" FROM "{self.schema}"."{t}" WHERE "{col}" IS NOT NULL ORDER BY 1 LIMIT 1 OFFSET {off}')
                    r = cur.fetchone()
                    v = r[0] if r else v
            except Exception:
                self.pg.rollback()
            if isinstance(v, bool):
                v = int(v)
        self.cache[(col, n)] = v
        return v


def norm(v):
    import datetime
    import decimal
    if v is None:
        return None
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, decimal.Decimal):
        return format(v.normalize(), "f") if v == v else "NaN"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        return format(decimal.Decimal(repr(v)).normalize(), "f")
    if isinstance(v, datetime.datetime):
        if v.tzinfo:
            v = v.astimezone(datetime.timezone.utc).replace(tzinfo=None)
        return v.isoformat()
    if isinstance(v, datetime.date):
        return datetime.datetime(v.year, v.month, v.day).isoformat()
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v).hex()
    if isinstance(v, str):
        return v.rstrip(" ")
    return str(v)


def is_write(sql):
    return bool(re.match(r"\s*(INSERT|UPDATE|DELETE|MERGE|UPSERT)\b", sql, re.I))


def top_level_order_by(sql):
    masked = LIT.sub("''", sql)
    depth, last = 0, -1
    for m in re.finditer(r"\(|\)|\bORDER\s+BY\b", masked, re.I):
        if m.group(0) == "(":
            depth += 1
        elif m.group(0) == ")":
            depth -= 1
        elif depth == 0:
            last = m.start()
    return last >= 0


def run_oracle(ora, schema, sql, cols, sampler, n):
    names = {}
    out, pos = [], 0
    for k, ((s, e, _), col) in enumerate(zip(binds_in(sql), cols)):
        out.append(sql[pos:s] + f":b{k}"); pos = e
        names[f"b{k}"] = sampler.value(col, sql, n)
    text = "".join(out) + sql[pos:]
    cur = ora.cursor()
    try:
        t0 = time.perf_counter()
        cur.execute(text, names)
        if is_write(sql):
            return {"rowcount": cur.rowcount, "ms": (time.perf_counter() - t0) * 1000}
        rows = cur.fetchmany(MAX_ROWS + 1)
        ms = (time.perf_counter() - t0) * 1000
        return {"rows": [[norm(v) for v in r] for r in rows], "cols": len(cur.description or []), "ms": ms,
                "names": [d[0] for d in cur.description or []]}
    finally:
        ora.rollback()


def run_crdb(pg, sql, cols, sampler, n):
    vals, out, pos = [], [], 0
    for (s, e, _), col in zip(binds_in(sql), cols):
        out.append(sql[pos:s].replace("%", "%%") + "%s"); pos = e
        vals.append(sampler.value(col, sql, n))
    text = "".join(out) + sql[pos:].replace("%", "%%") if vals else sql
    cur = pg.cursor()
    try:
        t0 = time.perf_counter()
        cur.execute(text, vals or None)
        if is_write(sql):
            return {"rowcount": cur.rowcount, "ms": (time.perf_counter() - t0) * 1000}
        rows = cur.fetchmany(MAX_ROWS + 1)
        ms = (time.perf_counter() - t0) * 1000
        return {"rows": [[norm(v) for v in r] for r in rows], "cols": len(cur.description or []), "ms": ms,
                "names": [d.name for d in cur.description or []]}
    finally:
        pg.rollback()


EVIDENCE_ROWS, EVIDENCE_COLS, EVIDENCE_CHARS = 5, 20, 80


def show_sql(sql, cols, sampler, n):
    """The statement as it ran, with the sampled bind values written in as literals (for display only)."""
    import datetime
    out, pos = [], 0
    for (s, e, _), col in zip(binds_in(sql), cols):
        v = sampler.value(col, sql, n)
        if v is None:
            lit = "NULL"
        elif isinstance(v, datetime.datetime):
            lit = f"TIMESTAMP '{v.replace(tzinfo=None).isoformat(' ')}'"
        elif isinstance(v, datetime.date):
            lit = f"DATE '{v.isoformat()}'"
        elif isinstance(v, (int, float)) or type(v).__name__ == "Decimal":
            lit = norm(v)
        else:
            lit = "'" + str(v).replace("'", "''") + "'"
        out.append(sql[pos:s] + lit); pos = e
    return "".join(out) + sql[pos:]


def evidence_side(r, sql, other=None):
    """A small record of one side's first run: what ran, how long it took, the first rows. r is a run result or an error."""
    cut = lambda v: v[:EVIDENCE_CHARS - 1] + "\u2026" if isinstance(v, str) and len(v) > EVIDENCE_CHARS else v
    side = {"sql": sql[:4000]}
    if isinstance(r, str):
        side["error"] = r
        return side
    side["ms"] = round(r["ms"], 2)
    if "rowcount" in r:
        side["rowcount"] = r["rowcount"]
        return side
    rows = r["rows"]
    side.update({"columns": [cut(c) for c in r.get("names", [])][:EVIDENCE_COLS], "ncols": r["cols"],
                 "row_count": min(len(rows), MAX_ROWS), "more": len(rows) > MAX_ROWS,
                 "rows": [[cut(v) for v in row[:EVIDENCE_COLS]] for row in rows[:EVIDENCE_ROWS]]})
    if other is not None and "rows" in other:   # which of the rows shown aren't on the other side at all
        theirs = collections.Counter(map(tuple, other["rows"]))
        side["differs"] = [k for k, row in enumerate(rows[:EVIDENCE_ROWS]) if not theirs[tuple(row)]]
    return side


def compare(a, b, ordered, original=""):
    if re.search(r"\.\s*NEXTVAL\b", original, re.I) and "rows" in a and len(a["rows"]) == 1 == len(b.get("rows", [])):
        o, c = int(a["rows"][0][0]), int(b["rows"][0][0])   # each side hands out its own next value
        return ("match", f"sequence value CockroachDB {c} >= Oracle {o}: no key collision after cut-over") if c >= o \
            else ("mismatch", f"sequence behind Oracle (CockroachDB {c} < Oracle {o}): new keys would collide; re-run finalize")
    if re.search(r"\bROWNUM\b", original, re.I) and not top_level_order_by(original) and "rows" in a:
        n, m = len(a["rows"]), len(b.get("rows", []))
        return ("match", f"{n} row(s) on both; which rows is arbitrary in Oracle too (ROWNUM without ORDER BY): add ORDER BY for stable results") \
            if n == m else ("mismatch", f"rows: Oracle {n}, CockroachDB {m}")
    if "rowcount" in a:
        return ("match", f"{a['rowcount']} row(s) changed on both, rolled back") if a["rowcount"] == b.get("rowcount") \
            else ("mismatch", f"rows changed: Oracle {a['rowcount']}, CockroachDB {b.get('rowcount')}")
    ra, rb = a["rows"], b.get("rows", [])
    if a["cols"] != b.get("cols"):
        return "mismatch", f"columns: Oracle {a['cols']}, CockroachDB {b.get('cols')}"
    if len(ra) > MAX_ROWS or len(rb) > MAX_ROWS:
        if ordered and ra[:MAX_ROWS] == rb[:MAX_ROWS]:
            return "match", f"first {MAX_ROWS:,} rows identical in order"
        return "too large", f"more than {MAX_ROWS:,} rows and no full ordering: not compared; prove on a filtered query"
    if ra == rb:
        return "match", f"{len(ra):,} row(s) identical"
    ca, cb = collections.Counter(map(tuple, ra)), collections.Counter(map(tuple, rb))
    if ca == cb:
        return ("match", f"{len(ra):,} row(s) identical; tied rows in a different order") if ordered \
            else ("match", f"{len(ra):,} row(s) identical (compared as a set)")
    only_a, only_b = list((ca - cb).elements()), list((cb - ca).elements())
    return "mismatch", (f"rows: Oracle {len(ra):,}, CockroachDB {len(rb):,}; " if len(ra) != len(rb) else "") + \
        f"{len(only_a):,} only in Oracle, e.g. {list(only_a[0]) if only_a else '-'}; {len(only_b):,} only in CockroachDB, e.g. {list(only_b[0]) if only_b else '-'}"


def equivalence(inv_path, source, target, schema, samples=3):
    import oracledb
    import psycopg
    from urllib.parse import unquote, urlparse
    u = urlparse(source)
    oracledb.defaults.fetch_decimals = True
    oracledb.defaults.fetch_lobs = False
    ora = oracledb.connect(user=unquote(u.username), password=unquote(u.password or ""), dsn=f"{u.hostname}:{u.port or 1521}/{u.path.lstrip('/')}")
    ora.cursor().execute(f"ALTER SESSION SET CURRENT_SCHEMA = {schema.upper()}")
    pg = psycopg.connect(target)
    pg.execute(f"SET search_path = {schema.lower()}, public")
    pg.commit()
    sampler = Sampler(pg, schema.lower())
    inv = json.load(open(inv_path))
    done = {}
    views_pending = {it["object"] for it in inv["items"] if it["kind"] == "view" and not it.get("applied")}
    lo_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(inv_path))), "leftovers", "leftovers.json")
    leftover_objs = {x["object"].split(".")[-1].upper(): x["kind"].replace("mview", "materialized view")
                     for x in (json.load(open(lo_path))["leftovers"] if os.path.exists(lo_path) else []) if "." in x["object"]}
    for it in inv["items"]:
        if it["kind"] not in ("dml", "view"):
            continue
        fp = (it["source"], it["fingerprint"])
        if fp in done:
            it["proof"] = done[fp]
            continue
        cand, origin = candidate(it)
        if not cand:
            ai = it.get("ai") or {}
            why = next((APP_CHANGE_RULES[r] for r in it.get("rules", []) if r in APP_CHANGE_RULES), None)
            if not why and re.search(r"\bRETURNING\b.+\bINTO\s*:", it["sql"], re.I | re.S):
                why = "RETURNING ... INTO :out is a driver out-bind: on CockroachDB the application reads the returned row instead"
            comp = (it.get("compile") or {}).get("sql") or {}
            if not why and not ai.get("sql") and it["cls"] == "ok" and comp and not comp.get("ok", True):
                p = {"status": "unconverted", "detail": "doesn't run as is: " + (comp.get("error") or
                     "unknown function " + ", ".join(comp.get("missing_functions") or [])) + " (no conversion yet)"}
            elif why or ai.get("manual"):
                p = {"status": "manual", "detail": why or ai.get("notes")}
            else:   # nobody has said it can't be SQL: it just hasn't been converted (no AI here, or no answer that compiles)
                p = {"status": "unconverted", "detail": ("AI answer doesn't compile: " + (ai.get("notes") or "")) if ai.get("sql")
                     else "not converted yet (run mm appconvert with AI access, or convert by hand)"}
        else:
            ocols, ccols = bind_columns(it["sql"]), bind_columns(cand)
            if len(ocols) != len(ccols):
                p = {"status": "manual", "detail": f"placeholders differ ({len(ocols)} vs {len(ccols)}): review bind order", "converted": origin}
            else:
                runs, status, evidence = [], "match", None
                shown = lambda n: (show_sql(it["sql"], ocols, sampler, n), show_sql(cand, ccols, sampler, n))
                ordered = top_level_order_by(it["sql"]) and it["kind"] != "view"
                for n in range(samples if ocols and not is_write(it["sql"]) else 1):
                    try:
                        a = run_oracle(ora, schema, it["sql"], ocols, sampler, n)
                    except Exception as e:
                        msg = str(e).split("\n")[0][:200]
                        if re.search(r"ORA-(01031|41900)\b", msg):   # privileges (23ai reports ORA-41900): can't prove it with this user
                            runs.append({"status": "skipped", "detail": "the Oracle user lacks the privilege to run this; set MM_APP_SOURCE_URL "
                                         "to the schema owner (writes run in a rolled-back transaction)"}); status = "skipped"; break
                        runs.append({"status": "source error", "detail": msg}); status = "source error"
                        if n == 0:
                            evidence = {"oracle": evidence_side(msg, shown(0)[0])}
                        break
                    try:
                        b = run_crdb(pg, cand, ccols, sampler, n)
                    except Exception as e:
                        msg = str(e).split("\n")[0][:200]
                        m = re.search(r'relation "(\w+)" does not exist', msg)
                        if m and m.group(1).upper() in views_pending:   # reads a view that isn't converted yet
                            runs.append({"status": "unconverted", "detail": f"reads view {m.group(1)}, which isn't converted yet"})
                            status = "unconverted"; break
                        if m and m.group(1).upper() in leftover_objs:   # reads an object on the leftover list (e.g. a materialized view)
                            runs.append({"status": "unconverted", "detail": f"reads {leftover_objs[m.group(1).upper()]} {m.group(1)}, "
                                         "which is on the leftover list (created by hand after the load)"})
                            status = "unconverted"; break
                        runs.append({"status": "fails", "detail": msg}); status = "fails"
                        if n == 0:
                            evidence = {"oracle": evidence_side(a, shown(0)[0]), "cockroachdb": evidence_side(msg, shown(0)[1])}
                        break
                    st, detail = compare(a, b, ordered, it["sql"])
                    if n == 0:
                        evidence = {"oracle": evidence_side(a, shown(0)[0], b if st != "match" else None),
                                    "cockroachdb": evidence_side(b, shown(0)[1], a if st != "match" else None), "ordered": bool(ordered)}
                    runs.append({"status": st, "detail": detail, "binds": [sampler.value(c, it["sql"], n) for c in ocols]})
                    if st != "match":
                        status = st
                        break
                p = {"status": status, "converted": origin, "runs": runs, "detail": runs[-1]["detail"] if runs else ""}
                if evidence:
                    p["evidence"] = evidence
        it["proof"] = done[fp] = json.loads(json.dumps(p, default=str))
    json.dump(inv, open(inv_path, "w"), indent=1)
    return inv


def apply_views(inv_path, target, schema):
    """Create the views whose conversion was proven equivalent; leave the rest on the leftover list."""
    import psycopg
    inv = json.load(open(inv_path))
    pg = psycopg.connect(target, autocommit=True)
    pg.execute(f"SET search_path = {schema.lower()}, public")
    out = []
    for it in inv["items"]:
        if it["kind"] != "view":
            continue
        cand, origin = candidate(it)
        if (it.get("proof") or {}).get("status") != "match" or not cand:
            out.append({"view": it["object"], "created": False, "why": (it.get("proof") or {}).get("detail", "not proven")})
            continue
        cols = f" ({', '.join(it['columns'])})" if it.get("columns") else ""
        ddl = f"CREATE OR REPLACE VIEW {schema.lower()}.{it['object'].lower()}{cols} AS {cand}"
        try:
            pg.execute(ddl)
            it["applied"] = {"ddl": ddl, "converted": origin}
            out.append({"view": it["object"], "created": True, "converted": origin})
        except Exception as e:
            out.append({"view": it["object"], "created": False, "why": str(e).split("\n")[0][:200]})
    json.dump(inv, open(inv_path, "w"), indent=1)
    return out


def proof_summary(inv):
    work = {}
    for it in inv["items"]:
        if it.get("proof"):
            work.setdefault((it["source"], it["fingerprint"]), it)
    by = collections.Counter((it["cls"], it["proof"]["status"], it["proof"].get("converted") or "-") for it in work.values())
    return {"statements": len(work), "proven_equivalent": sum(1 for it in work.values() if it["proof"]["status"] == "match"),
            "by": {f"{a}|{b}|{c}": n for (a, b, c), n in sorted(by.items())},
            "not_equivalent": [{"at": f"{it['file']}:{it['line']}", "status": it["proof"]["status"], "detail": it["proof"]["detail"]}
                               for it in work.values() if it["proof"]["status"] not in ("match", "manual", "skipped", "unconverted")]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["compile", "equivalence", "apply-views"])
    ap.add_argument("inventory")
    ap.add_argument("--target", required=True)
    ap.add_argument("--source", help="oracle://user:password@host:port/service (a non-production copy holding the migrated data)")
    ap.add_argument("--schema", help="Oracle schema / CockroachDB schema holding the application tables")
    ap.add_argument("--samples", type=int, default=3, help="bind-value sets per read statement (default 3)")
    a = ap.parse_args()
    if a.stage == "compile":
        inv = compile_check(a.inventory, a.target)
        print(json.dumps(compile_summary(inv), indent=1))
    elif a.stage == "apply-views":
        print(json.dumps(apply_views(a.inventory, a.target, a.schema or "public"), indent=1))
    else:
        if not (a.source and a.schema):
            sys.exit("equivalence needs --source and --schema")
        inv = equivalence(a.inventory, a.source, a.target, a.schema, a.samples)
        print(json.dumps(proof_summary(inv), indent=1))


if __name__ == "__main__":
    main()

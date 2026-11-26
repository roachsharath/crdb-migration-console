#!/usr/bin/env python3
"""mm plsql: convert the schema's PL/SQL to CockroachDB PL/pgSQL, compile it, and prove it.

  plsql.py extract <workspace>              every package / procedure / function / trigger of the schema, packages split
                                            into their functions and procedures, each classified easy / medium / hard and
                                            scored with an ora2pg-style cost estimate (units, days, migration level A/B/C)
  plsql.py translate <workspace> [--unit ID]  rule-based conversion (no AI, see plsql_rules.py) of every unit whose
                                            constructs all have a faithful CockroachDB rewrite; the rest is left for AI
  plsql.py convert <workspace> [--unit ID]  AI conversion to CockroachDB PL/pgSQL (needs AI; MM_AI_OFF=1 turns it off)
  plsql.py compile <workspace> [--keep]     create every conversion in a scratch database (mm_plsql_<task>) holding the
                                            target schema (schema/target.sql) and a copy of the migrated data
  plsql.py prove   <workspace> [--keep]     compile, then run the original on Oracle and the conversion on CockroachDB with
                                            sampled arguments and compare (functions: return values / result sets;
                                            procedures: table changes inside a rolled-back transaction on both sides)
  plsql.py all     <workspace>              extract + translate + convert (AI, when on) + prove
  plsql.py cleanup <workspace>              drop the scratch database

Workspace: <workspace>/.mm.env gives MM_APP_SOURCE_URL (or MM_SOURCE_URL) and MM_TARGET_URL (the environment wins,
as with mm); <workspace>/mm-state.json gives the schema. Output: <workspace>/x-plsql/plsql.json, plsql-report.md and
converted.sql (every conversion that compiled, for review before it is applied to the target).

Mapping: a package becomes functions/procedures in the target schema named <package>_<unit> (LOAN_PKG.MONTHLY_PAYMENT ->
acme_loans.loan_pkg_monthly_payment); a standalone routine keeps its name; a trigger becomes a trigger function
<trigger>_fn() and a CREATE TRIGGER on the same table.

Safety: the proof runs on Oracle only inside a transaction that is rolled back, and never runs a routine that could
make changes outside it (autonomous transaction, COMMIT/ROLLBACK, dynamic SQL, DBMS_*/UTL_* side effects).
Nothing is created in the target database; the scratch database is dropped afterwards unless --keep.
"""
import argparse
import collections
import datetime
import decimal
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import rules       # noqa: E402
import aiconvert   # noqa: E402
import plsql_rules  # noqa: E402

URL_KEYS = ("MM_SOURCE_URL", "MM_APP_SOURCE_URL", "MM_TARGET_URL")
NO_LOGIN = "no application login"   # proof reason when nobody that can run the schema's code is configured
SAMPLES = 12               # sampled argument sets per routine (plus edge cases for scalar functions)
SNAP_MAX = 100000          # tables up to this size are compared row by row in procedure proofs
COPY_MAX = int(os.environ.get("MM_PLSQL_COPY_MAX_ROWS", "2000000"))
SCALAR = {"NUMBER", "INTEGER", "FLOAT", "BINARY_INTEGER", "PLS_INTEGER", "BINARY_FLOAT", "BINARY_DOUBLE", "NATURAL",
          "POSITIVE", "SIMPLE_INTEGER", "VARCHAR2", "VARCHAR", "CHAR", "NVARCHAR2", "NCHAR", "DATE", "TIMESTAMP", "LONG"}
NUMERIC = {"NUMBER", "INTEGER", "FLOAT", "BINARY_INTEGER", "PLS_INTEGER", "BINARY_FLOAT", "BINARY_DOUBLE", "NATURAL",
           "POSITIVE", "SIMPLE_INTEGER"}

# PL/SQL constructs on top of rules.RULES (which are written for single SQL statements)
PLSQL_RULES = [
    dict(id="P03", cls="medium", title="SQLCODE / SQLERRM / bare RAISE in a handler", pattern=r"\bSQLCODE\b|\bSQLERRM\b|\bRAISE\s*;",
         fix="CockroachDB PL/pgSQL has no SQLSTATE/SQLERRM variables and no bare RAISE: let the error propagate or RAISE EXCEPTION '...'"),
    dict(id="P04", cls="medium", title="SQL%ROWCOUNT / %FOUND", pattern=r"\bSQL\s*%\s*(ROWCOUNT|FOUND|NOTFOUND|ISOPEN)\b|%\s*(NOTFOUND|FOUND|ROWCOUNT)\b",
         fix="no GET DIAGNOSTICS / FOUND on CockroachDB: count with WITH u AS (UPDATE ... RETURNING 1) SELECT count(*) INTO n FROM u"),
    dict(id="P05", cls="medium", title="COMMIT / ROLLBACK inside the routine", pattern=r"^\s*(COMMIT|ROLLBACK)\b",
         fix="transaction control belongs to the caller; CockroachDB procedures commit with the calling transaction"),
    dict(id="P06", cls="easy", title="DBMS_OUTPUT", pattern=r"\bDBMS_OUTPUT\.", fix="RAISE NOTICE"),
    dict(id="P07", cls="medium", title="%TYPE / %ROWTYPE anchors", pattern=r"%\s*(ROW)?TYPE\b", fix="explicit column types / RECORD"),
    dict(id="P08", cls="medium", title="cursor loops / explicit cursors", pattern=r"\bCURSOR\s+\w+\s+IS\b|\bFETCH\s+\w+\s+INTO\b|\bOPEN\s+\w+\s*;",
         fix="FOR rec IN SELECT ... LOOP, or set-based SQL"),
]
for r in PLSQL_RULES:
    r["rx"] = re.compile(r["pattern"], re.I | re.M | re.S)

UNSAFE_ON_SOURCE = re.compile(r"\bAUTONOMOUS_TRANSACTION\b|^\s*(COMMIT|ROLLBACK)\b|\bEXECUTE\s+IMMEDIATE\b|\bDBMS_SQL\b|\bUTL_\w+|"
                              r"\bDBMS_(?!OUTPUT|ASSERT|RANDOM|UTILITY)\w+|\b\w+@\w+", re.I | re.M)
NONDETERMINISTIC = re.compile(r"\bDBMS_RANDOM\b|\bSYS_GUID\b|\b\w+\.NEXTVAL\b", re.I)

PROMPT = """You convert Oracle PL/SQL into CockroachDB v26.2 PL/pgSQL (or LANGUAGE sql when that is simpler).
Return ONLY a JSON array, one object per unit below, in the same order:
  {{"id": "<id>", "sql": "<complete CREATE OR REPLACE FUNCTION/PROCEDURE statement(s)>", "manual": true|false, "confidence": "high|medium|low", "notes": "<one or two short sentences>"}}

Names (fixed; calls between units must use them):
{mapping}

Target database (already migrated): tables are in schema {schema} (lower case, unquoted); always schema-qualify the routine name
as given above and refer to tables as {schema}.<table>. Oracle DATE columns are TIMESTAMP(0); NUMBER key columns are INT8.
{ddl}
Rules:
- Same signature order. Parameter names: keep them. Oracle NUMBER parameters/results -> NUMERIC (exact decimal; never FLOAT),
  unless the value is a key column typed INT8 on the target; VARCHAR2 -> STRING; DATE -> TIMESTAMP; DEFAULT values keep.
- Preserve Oracle semantics exactly: '' is NULL; NVL -> COALESCE; DECODE matches NULL = NULL; SYSDATE -> localtimestamp;
  SYSTIMESTAMP -> current_timestamp; POWER/ROUND/TRUNC on NUMERIC stay numeric; integer division does not exist in Oracle.
- PROCEDURE -> CREATE OR REPLACE PROCEDURE ... LANGUAGE plpgsql; FUNCTION -> CREATE OR REPLACE FUNCTION ... RETURNS <type>.
- A function returning SYS_REFCURSOR -> RETURNS TABLE(<columns of the query, same order, lower case>) with RETURN QUERY
  (or LANGUAGE sql); CONNECT BY -> WITH RECURSIVE (LEVEL and SYS_CONNECT_BY_PATH as columns); ROWNUM -> LIMIT.
- A trigger -> CREATE OR REPLACE FUNCTION <name given>() RETURNS TRIGGER LANGUAGE plpgsql ... then CREATE TRIGGER (same
  timing/events/table, FOR EACH ROW EXECUTE FUNCTION ...), both in "sql" separated by ";". :NEW/:OLD -> NEW/OLD; in
  expressions write fields as (NEW).col; assignments NEW.col := ... work; return NEW (or NULL for AFTER triggers).
- CockroachDB v26.2 PL/pgSQL limits (verified on this cluster; do NOT use these): EXECUTE (dynamic SQL), GET DIAGNOSTICS,
  FOUND, PERFORM, SQLSTATE / SQLERRM variables, bare RAISE; inside EXCEPTION, PRAGMA, package variables, %TYPE/%ROWTYPE anchors,
  nested subprograms, FOR rec IN SELECT / FOR rec IN cursor, RECORD variables, cursor parameters, the CASE statement (use
  IF/ELSIF), FOREACH, ASSERT, trigger column lists (UPDATE OF), statement-level and INSTEAD OF triggers.
  Row loops: OPEN c FOR SELECT true, <cols> ...; LOOP m := NULL; FETCH c INTO m, <vars>; EXIT WHEN m IS NULL; ... END LOOP;
  CLOSE c; (c REFCURSOR, m BOOL). A variable of a table's row type is declared as <schema>.<table>; read fields as (r).col.
  Supported: DECLARE, IF/ELSIF, LOOP/WHILE/FOR i IN a..b, SELECT ... INTO,
  INSERT/UPDATE/DELETE ... RETURNING ... INTO, RAISE NOTICE/EXCEPTION 'fmt %', args, EXCEPTION WHEN OTHERS THEN <statements>,
  OUT parameters, DEFAULT arguments, RETURN QUERY, calling other functions/procedures (CALL p(...)).
  No implicit FLOAT/INT/NUMERIC mixing in arithmetic: random() * 199 fails; write random() * 199.0, or cast (x::NUMERIC).
  Row counts: WITH u AS (UPDATE ... RETURNING 1) SELECT count(*) INTO n FROM u.
- Things that cannot be expressed faithfully (autonomous transactions, package state that must survive between calls,
  dynamic SQL, DBMS_*/UTL_* with no equivalent, database links): set "manual": true, still give the closest version that
  compiles (e.g. without the autonomous logging, or with the table name validated against a fixed list) and say in
  "notes" exactly what behaviour changed and what the application must do instead. DBMS_RANDOM.VALUE(a,b) -> a + random()*(b-a).
- No comments outside the statement; no psql meta-commands; the "sql" must run as is.

- A view the unit uses: use it if it is in the target DDL above (or listed as on the target); otherwise inline its query,
  converted, as a sub-select or CTE and say so in "notes".
{views}{decisions}
Package context (spec and package-level declarations, for reference):
{context}

Units:
{units}
"""


# ------------------------------------------------------------------ workspace
def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def load_ws(ws):
    ws = os.path.abspath(os.path.expanduser(ws))
    if not os.path.exists(os.path.join(ws, "mm-state.json")):
        sys.exit(f"{ws}: not a migration workspace (no mm-state.json)")
    env = {}
    f = os.path.join(ws, ".mm.env")
    if os.path.exists(f):
        for line in open(f):
            m = re.match(r"\s*(?:export\s+)?(MM_[A-Z_]+)=['\"]?(.*?)['\"]?\s*$", line)
            if m and m.group(2):
                env[m.group(1)] = m.group(2)
    for k in URL_KEYS + ("MM_SOURCE_SCHEMA",):
        if os.environ.get(k):
            env[k] = os.environ[k]
    st = json.load(open(os.path.join(ws, "mm-state.json")))
    schema = (st.get("schema") or env.get("MM_SOURCE_SCHEMA") or "").upper()
    if not schema:
        sys.exit("no schema in mm-state.json")
    return ws, env, schema


def out_dir(ws):
    d = os.path.join(ws, "x-plsql")
    os.makedirs(d, exist_ok=True)
    return d


def json_path(ws):
    return os.path.join(out_dir(ws), "plsql.json")


def load_data(ws):
    p = json_path(ws)
    return json.load(open(p)) if os.path.exists(p) else None


def save_data(ws, data):
    for u in data["units"]:
        u["status"] = status(u)
    data["summary"] = summary(data)
    data["updated"] = now()
    p = json_path(ws)
    tmp = p + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f, indent=1, default=str)
    os.replace(tmp, p)
    write_report(ws, data)


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def ora_connect(url):
    import oracledb
    u = urllib.parse.urlparse(url)
    q = urllib.parse.unquote
    return oracledb.connect(user=q(u.username), password=q(u.password or ""), dsn=f"{u.hostname}:{u.port or 1521}/{u.path.lstrip('/')}")


def source_url(env):
    url = env.get("MM_APP_SOURCE_URL") or env.get("MM_SOURCE_URL")
    if not url:
        sys.exit("set MM_APP_SOURCE_URL or MM_SOURCE_URL (environment or <workspace>/.mm.env)")
    return url


def target_url(env):
    if not env.get("MM_TARGET_URL"):
        sys.exit("set MM_TARGET_URL (environment or <workspace>/.mm.env)")
    return env["MM_TARGET_URL"]


def with_db(url, db):
    u = urllib.parse.urlparse(url)
    return urllib.parse.urlunparse(u._replace(path="/" + db))


def db_of(url):
    return urllib.parse.urlparse(url).path.lstrip("/") or "defaultdb"


def scratch_name(ws):
    return "mm_plsql_" + re.sub(r"[^a-z0-9]+", "_", os.path.basename(ws).lower()).strip("_")


# ------------------------------------------------------------------ PL/SQL splitting
TOK = re.compile(r"--[^\n]*|/\*.*?\*/|[qQ]'\[.*?\]'|[qQ]'\{.*?\}'|[qQ]'<.*?>'|[qQ]'\(.*?\)'|[qQ]'(.).*?\1'|'(?:''|[^'])*'|"
                 r"\"[^\"]*\"|[A-Za-z_][\w$#]*|[();]|\S", re.S)


def tokens(text):
    out = []
    for m in TOK.finditer(text):
        v = m.group(0)
        if v.startswith("--") or v.startswith("/*") or v[0] in "'\"" or (len(v) > 1 and v[0] in "qQ" and v[1] == "'"):
            continue
        out.append((v.upper(), m.start(), m.end()))
    return out


def split_body(text):
    """Top-level FUNCTION/PROCEDURE bodies of a PACKAGE BODY: [(kind, name, start, end)] plus the package-level
    declaration text and whether the body has an initialization block."""
    tk = tokens(text)
    i = 0
    while i < len(tk) and tk[i][0] not in ("IS", "AS"):
        i += 1
    i += 1
    depth, stack, units, decl, decl_from, init = 0, [], [], [], tk[i][1] if i < len(tk) else len(text), False
    while i < len(tk):
        v, s, e = tk[i]
        if v in ("FUNCTION", "PROCEDURE") and (not stack or not stack[-1]["begun"]):
            j, par = i + 1, 0               # header: up to IS/AS (a body) or ';' (a forward declaration)
            while j < len(tk):
                w = tk[j][0]
                par += (w == "(") - (w == ")")
                if par == 0 and w in ("IS", "AS", ";"):
                    break
                j += 1
            name = tk[i + 1][0] if i + 1 < len(tk) else "?"
            if j < len(tk) and tk[j][0] == ";":
                i = j + 1
                continue
            if j + 1 < len(tk) and tk[j + 1][0] in ("LANGUAGE", "EXTERNAL"):
                k = j
                while k < len(tk) and tk[k][0] != ";":
                    k += 1
                if not stack:
                    decl.append(text[decl_from:s])
                    units.append((v.lower(), name, s, tk[min(k, len(tk) - 1)][2], True))
                    decl_from = tk[min(k, len(tk) - 1)][2]
                i = k + 1
                continue
            if not stack:
                decl.append(text[decl_from:s])
            stack.append({"kind": v.lower(), "name": name, "start": s, "base": depth, "begun": False})
            i = j + 1
            continue
        if v == "BEGIN":
            depth += 1
            if stack and not stack[-1]["begun"] and depth == stack[-1]["base"] + 1:
                stack[-1]["begun"] = True
            elif not stack and depth == 1:
                init = True
        elif v == "CASE" and not (i > 0 and tk[i - 1][0] == "END"):
            depth += 1
        elif v == "END":
            nxt = tk[i + 1][0] if i + 1 < len(tk) else ""
            if nxt in ("IF", "LOOP"):
                i += 2
                continue
            depth -= 1
            if nxt == "CASE":
                i += 2
                continue
            if stack and stack[-1]["begun"] and depth == stack[-1]["base"]:
                k = i + 1
                while k < len(tk) and tk[k][0] != ";":
                    k += 1
                fr = stack.pop()
                end = tk[min(k, len(tk) - 1)][2]
                if not stack:
                    units.append((fr["kind"], fr["name"], fr["start"], end, False))
                    decl_from = end
                i = k + 1
                continue
        i += 1
    decl.append(text[decl_from:])
    return units, "\n".join(decl), init


def spec_declarations(spec):
    """The spec without its subprogram declarations (variables, constants, types, exceptions)."""
    return re.sub(r"\b(FUNCTION|PROCEDURE)\b.*?;", "", re.sub(r"^.*?\b(IS|AS)\b", "", spec, count=1, flags=re.I | re.S),
                  flags=re.I | re.S)


def package_vars(decl_text):
    """Package-level variables (state) and constants from declaration text."""
    vars_, consts = [], []
    body = re.sub(r"--[^\n]*|/\*.*?\*/", "", decl_text, flags=re.S)
    for stmt in body.split(";"):
        m = re.match(r"\s*([A-Za-z_][\w$#]*)\s+(CONSTANT\s+)?([A-Za-z_][\w.$#%]*)", stmt, re.I)
        if not m:
            continue
        name, const, typ = m.group(1).upper(), m.group(2), m.group(3).upper()
        if name in ("FUNCTION", "PROCEDURE", "TYPE", "SUBTYPE", "CURSOR", "PRAGMA", "END", "PACKAGE", "BEGIN", "BODY") or typ == "EXCEPTION":
            continue
        (consts if const else vars_).append(name)
    return sorted(set(vars_)), sorted(set(consts))


# ------------------------------------------------------------------ extract
def fetch_source(ora, owner):
    cur = ora.cursor()
    src = None
    for view in ("dba_source", "all_source"):
        try:
            cur.execute(f"SELECT name, type, line, text FROM {view} WHERE owner = :o AND type IN "
                        "('PACKAGE','PACKAGE BODY','PROCEDURE','FUNCTION','TRIGGER','TYPE','TYPE BODY') ORDER BY name, type, line", o=owner)
            src = collections.OrderedDict()
            for name, typ, _line, text in cur:
                src.setdefault((name, typ), []).append(text or "")
            break
        except Exception:
            continue
    if src is None:
        sys.exit(f"can't read the PL/SQL source of {owner} (needs SELECT on ALL_SOURCE as the schema owner, or DBA_SOURCE)")
    args = collections.defaultdict(list)
    # dba_arguments first, like the source above: all_arguments only lists what this user may EXECUTE, so a
    # migration user with SELECT ANY DICTIONARY saw every unit with no parameters and no return type
    for view in ("dba_arguments", "all_arguments"):
        try:
            cur.execute("SELECT package_name, object_name, subprogram_id, position, argument_name, data_type, in_out, defaulted "
                        f"FROM {view} WHERE owner = :o AND data_level = 0 ORDER BY package_name, object_name, subprogram_id, position", o=owner)
            for pkg, obj, sub, pos, arg, dt, io, dflt in cur:
                args[(pkg, obj, sub)].append({"position": pos, "name": arg, "type": dt, "in_out": io, "default": dflt == "Y"})
            break
        except Exception:
            args.clear()
            continue
    trig = {}
    try:
        cur.execute("SELECT trigger_name, table_name, triggering_event, trigger_type, status FROM all_triggers WHERE owner = :o", o=owner)
        trig = {r[0]: {"table": r[1], "event": r[2], "timing": r[3], "enabled": r[4] == "ENABLED"} for r in cur}
    except Exception:
        pass
    views = {}
    try:
        cur.execute("SELECT view_name, text FROM all_views WHERE owner = :o", o=owner)
        views = {r[0]: r[1] for r in cur}
    except Exception:
        pass
    return {k: "".join(v) for k, v in src.items()}, args, trig, views


def signature(arglist):
    """[(name, type, in_out, default)] and return type from ALL_ARGUMENTS rows."""
    ret, params = None, []
    for a in arglist:
        if a["position"] == 0 and a["name"] is None:
            ret = a["type"]
        elif a["name"]:
            params.append({"name": a["name"].lower(), "type": a["type"], "in_out": a["in_out"], "default": a["default"]})
    return params, ret


def classify_unit(text):
    hits = []
    _, rh = rules.classify(text, "plsql")
    for h in rh:
        if h["id"] == "H01" and "@" not in text:
            continue
        hits.append(h)
    for r in PLSQL_RULES:
        if r["rx"].search(text):
            hits.append(r)
    return hits


def extract(ws):
    ws, env, owner = load_ws(ws)
    old = load_data(ws) or {}
    prev = {u["id"]: u for u in old.get("units", [])}
    log(f"reading PL/SQL of {owner} from Oracle")
    ora = ora_connect(source_url(env))
    src, args, trig, oviews = fetch_source(ora, owner)
    ora.close()
    tschema = owner.lower()
    units, packages, skipped = [], {}, []
    for (name, typ), text in src.items():
        if typ in ("TYPE", "TYPE BODY"):
            skipped.append({"name": name, "type": typ, "why": "object types are handled by the schema conversion (flattened to columns/JSONB)"})
            continue
        if typ == "PACKAGE":
            continue
        if typ == "PACKAGE BODY":
            spec = src.get((name, "PACKAGE"), "")
            parts, decl, init = split_body(text)
            pvars, pconsts = package_vars(spec_declarations(spec) + "\n" + decl)
            spec_names = {m.group(2).upper() for m in re.finditer(r"\b(FUNCTION|PROCEDURE)\s+([A-Za-z_][\w$#]*)", spec, re.I)}
            packages[name] = {"spec": "CREATE OR REPLACE " + spec.strip(), "state": pvars, "constants": pconsts,
                              "initialization": init, "declarations": decl.strip()[:4000]}
            seen = collections.Counter()
            for kind, uname, s, e, external in parts:
                seen[uname] += 1
                body = text[s:e]
                subs = sorted(k[2] for k in args if k[0] == name and k[1] == uname)
                sub = subs[seen[uname] - 1] if len(subs) >= seen[uname] else None
                params, ret = signature(args.get((name, uname, sub), []))
                uid = f"{name}.{uname}" + (f"#{seen[uname]}" if seen[uname] > 1 else "")
                units.append({"id": uid, "package": name, "name": uname, "kind": kind, "private": uname not in spec_names,
                              "external": external, "params": params, "returns": ret, "source": body.strip(),
                              "target_name": f"{tschema}.{name.lower()}_{uname.lower()}"})
            continue
        if typ in ("PROCEDURE", "FUNCTION"):
            subs = sorted(k[2] for k in args if k[0] is None and k[1] == name)
            params, ret = signature(args.get((None, name, subs[0] if subs else None), []))
            units.append({"id": name, "package": None, "name": name, "kind": typ.lower(), "private": False, "external": False,
                          "params": params, "returns": ret, "source": "CREATE OR REPLACE " + text.strip(),
                          "target_name": f"{tschema}.{name.lower()}"})
        elif typ == "TRIGGER":
            t = trig.get(name, {})
            units.append({"id": "TRIGGER " + name, "package": None, "name": name, "kind": "trigger", "private": False, "external": False,
                          "params": [], "returns": None, "source": "CREATE OR REPLACE " + text.strip(), "trigger": t,
                          "target_name": f"{tschema}.{name.lower()}_fn"})
    # package state, calls inside the package, and difficulty
    by_pkg = collections.defaultdict(list)
    for u in units:
        if u["package"]:
            by_pkg[u["package"]].append(u)
    for u in units:
        body = re.sub(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'", "", u["source"], flags=re.S)
        u["hits"] = [{"id": h["id"], "cls": h["cls"], "title": h["title"], "fix": h["fix"]} for h in classify_unit(u["source"])]
        u["calls"] = []
        if u["package"]:
            p = packages[u["package"]]
            used = [v for v in p["state"] if re.search(r"\b" + re.escape(v) + r"\b", body, re.I)]
            if used:
                u["hits"].append({"id": "P01", "cls": "hard", "title": "package state (" + ", ".join(v.lower() for v in used) + ")",
                                  "fix": "package variables don't exist on CockroachDB: keep the state in a table or in the application"})
            if p["initialization"]:
                u["hits"].append({"id": "P02", "cls": "medium", "title": "package initialization block",
                                  "fix": "run the initialization in the application, or fold it into the functions that need it"})
            for o in by_pkg[u["package"]]:
                if o is not u and o["name"] != u["name"] and re.search(r"\b(" + re.escape(u["package"]) + r"\.)?" + re.escape(o["name"]) + r"\b", body, re.I):
                    u["calls"].append(o["id"])
        if u["external"]:
            u["hits"].append({"id": "P09", "cls": "hard", "title": "external (C / Java) routine", "fix": "move into the application"})
        if u["kind"] == "trigger":
            u["hits"].append({"id": "P10", "cls": "medium", "title": "trigger", "fix": "PL/pgSQL trigger function + CREATE TRIGGER (CockroachDB v24.3+)"})
        if any(p["in_out"] != "IN" for p in u["params"]):
            u["hits"].append({"id": "P11", "cls": "medium", "title": "OUT / IN OUT parameters", "fix": "OUT parameters (procedures return them as a row)"})
    byid = {u["id"]: u for u in units}
    changed = True
    while changed:                  # a unit that calls a hard one inherits the redesign
        changed = False
        for u in units:
            for c in u["calls"]:
                callee = byid[c]
                hard = [h for h in callee["hits"] if h["cls"] == "hard" and h["id"] != "P12"]
                if hard and not any(h["id"] == "P12" and c in h["title"] for h in u["hits"]):
                    u["hits"].append({"id": "P12", "cls": "hard", "title": f"calls {c} ({hard[0]['title']})", "fix": "redesign together with the callee"})
                    changed = True
    used_views = {}
    for u in units:
        u["views"] = [v for v in oviews if re.search(r"\b" + re.escape(v) + r"\b", u["source"], re.I)]
        for v in u["views"]:
            used_views[v] = (oviews[v] or "")[:6000]
    for u in units:
        u["cls"] = max((h["cls"] for h in u["hits"]), key=lambda c: rules.ORDER[c], default="easy")
        if u["cls"] == "info":
            u["cls"] = "easy"
        u["hours"] = {"easy": 0.5, "medium": 2.0, "hard": 8.0}[u["cls"]]
        u["cost"] = plsql_rules.estimate(u["source"], u["kind"], any(h["id"] == "P01" for h in u["hits"]))
        u["source_hash"] = hashlib.sha1(u["source"].encode()).hexdigest()[:12]
        p = prev.get(u["id"])
        if p and p.get("source_hash") == u["source_hash"]:       # keep earlier work on unchanged source
            for k in ("conversion", "compile", "proof", "rules"):
                if p.get(k):
                    u[k] = p[k]
    data = {"version": 1, "schema": owner, "target_schema": tschema, "workspace": os.path.basename(ws), "extracted": now(),
            "mapping": f"Each package becomes routines in schema {tschema} named <package>_<unit> (e.g. "
                       f"{owner}.PKG.FN -> {tschema}.pkg_fn); standalone routines keep their name; a trigger becomes a "
                       f"trigger function <trigger>_fn() plus CREATE TRIGGER on the same table. Package variables have no "
                       f"equivalent (flagged hard).",
            "packages": packages, "views": used_views, "skipped": skipped, "units": units}
    save_data(ws, data)
    log(f"{len(units)} units in {len(packages)} packages and {sum(1 for u in units if not u['package'])} standalone routines/triggers")
    return data


# ------------------------------------------------------------------ translate (rules, no AI)
def rules_ctx(ws, data):
    tddl = os.path.join(ws, "schema", "target.sql")
    elog = os.path.join(ws, "schema", "edit-log.md")
    routines, seen = {}, collections.Counter()
    for u in data["units"]:
        if u["kind"] != "trigger":
            seen[(u["package"] or "", u["name"])] += 1
    for u in data["units"]:
        if u["kind"] == "trigger" or seen[(u["package"] or "", u["name"])] > 1:
            continue                                   # overloads: a call can't be resolved by name alone
        key = f"{u['package']}.{u['name']}" if u["package"] else u["name"]
        routines[key.upper()] = {"target": u["target_name"], "kind": u["kind"], "package": u["package"]}
    return plsql_rules.Ctx(data["target_schema"], plsql_rules.ddl_columns(open(tddl).read() if os.path.exists(tddl) else ""),
                           routines, data.get("packages", {}), open(elog).read() if os.path.exists(elog) else "")


def translate(ws, only=None):
    """Rule-based conversion of every unit without a conversion (or --unit ID). Units with a construct that has no faithful
    rewrite keep the reasons in u["rules"] and are left for AI (convert) or an engineer."""
    ws, env, owner = load_ws(ws)
    data = load_data(ws) or extract(ws)
    ctx = rules_ctx(ws, data)
    done = manual = left = 0
    for u in data["units"]:
        if only and u["id"] != only:
            continue
        if not only and (u.get("conversion") or {}).get("sql"):
            continue                                   # AI or an earlier run already converted it: compile/prove decide
        r = plsql_rules.translate(u, ctx)
        u["rules"] = {"applied": r["applied"], "residual": r["residual"], "at": now()}
        if r["sql"]:
            u["conversion"] = {"sql": r["sql"], "manual": False, "confidence": "high", "model": "rules", "at": now(),
                               "notes": "rule-based: " + ("; ".join(r["applied"]) or "no rewrite needed") + ("; " + "; ".join(r["notes"]) if r["notes"] else ""),
                               "attempt": ((u.get("conversion") or {}).get("attempt") or 0) + 1}
            u.pop("compile", None); u.pop("proof", None)
            done += 1
        elif any(x.startswith("already replaced by the schema conversion") for x in r["residual"]):
            u["conversion"] = {"sql": "", "manual": True, "confidence": "high", "model": "rules", "at": now(), "notes": r["residual"][0]}
            manual += 1
        else:
            left += 1
    save_data(ws, data)
    log(f"rules translated {done} unit(s); {manual} already replaced by the schema conversion; "
        f"{left} left for AI / an engineer (reasons in the report)")
    return {"translated": done, "manual": manual, "left": left}


# ------------------------------------------------------------------ convert
def convert(ws, only=None, limit=200, batch_chars=14000):
    ws, env, owner = load_ws(ws)
    data = load_data(ws) or extract(ws)
    cfg = aiconvert.config()
    if cfg["provider"] == "off":
        sys.exit("AI is off (" + cfg.get("why", "turned off") + "): conversion needs a model; extract, compile and prove don't")
    def needs(u):
        conv = u.get("conversion") or {}
        if not conv:
            return True
        if not conv.get("sql"):
            return False                  # the model said manual: asking again gives the same answer (use --unit)
        return (u.get("compile") or {}).get("ok") is False or (u.get("proof") or {}).get("status") == "differs"
    todo = [u for u in data["units"] if (u["id"] == only if only else needs(u))]
    todo = todo[:limit]
    if not todo:
        log("nothing to convert (every unit has a conversion, none failed to compile or differs; --unit ID to redo one)")
        return {"asked": 0, "answered": 0}
    ddl = aiconvert.schema_context(os.path.join(ws, "schema", "target.sql"))
    tviews = set()
    try:
        c = pg_connect(target_url(env))
        tviews = {r[0] for r in c.execute("SELECT table_name FROM information_schema.views WHERE table_schema = %s", (data["target_schema"],)).fetchall()}
        c.close()
    except Exception:
        pass
    model = os.environ.get("MM_PLSQL_AI_LABEL") or aiconvert.describe(cfg)
    groups = collections.OrderedDict()
    for u in todo:
        groups.setdefault(u["package"] or "", []).append(u)
    byid = {u["id"]: u for u in data["units"]}
    answered = 0
    for pkg, us in groups.items():
        chunks, cur, size = [], [], 0
        for u in us:
            if cur and size + len(u["source"]) > batch_chars:
                chunks.append(cur); cur, size = [], 0
            cur.append(u); size += len(u["source"])
        if cur:
            chunks.append(cur)
        for chunk in chunks:
            names = {c for u in chunk for c in u["calls"]} | {u["id"] for u in chunk}
            mapping = "\n".join(f"  {byid[i]['id'].split('#')[0]} ({byid[i]['kind']}) -> {byid[i]['target_name']}"
                                + (f" on table {data['target_schema']}.{(byid[i].get('trigger') or {}).get('table', '?').lower()}" if byid[i]["kind"] == "trigger" else "")
                                for i in sorted(names))
            ctx = data["packages"].get(pkg, {})
            context = (ctx.get("spec", "") + ("\n-- package-level declarations in the body:\n" + ctx["declarations"] if ctx.get("declarations") else "")) if pkg else "(standalone)"
            masked = {u["id"]: mask(u["source"][:20000]) for u in chunk}
            units_txt = "\n\n".join(f"--- id={u['id']} kind={u['kind']}{' (private to the package)' if u['private'] else ''}"
                                    f"{' trigger ' + json.dumps(u.get('trigger')) if u['kind'] == 'trigger' else ''}\n{masked[u['id']][0]}"
                                    + retry_note(u) for u in chunk)
            vs = sorted({v for u in chunk for v in u.get("views", [])})
            vtxt = "".join(f"Oracle view {v}" + (" (on the target)" if v.lower() in tviews else " (NOT on the target yet)")
                           + f": {data.get('views', {}).get(v, '')}\n" for v in vs)
            prompt = PROMPT.format(mapping=mapping, schema=data["target_schema"], ddl=ddl, context=mask(context)[0][:8000],
                                   units=units_txt, views=vtxt, decisions=decisions_for(ws, chunk, data))
            log(f"asking the model for {len(chunk)} unit(s) of {pkg or 'standalone routines'} ({model})")
            try:
                ans = {a.get("id"): a for a in aiconvert.parse(aiconvert.ask(prompt, cfg))}
            except Exception as e:
                log(f"  model call failed: {str(e)[:300]}")
                continue
            for u in chunk:
                a = ans.get(u["id"])
                if not a:
                    continue
                sql = aiconvert.unmask((a.get("sql") or "").strip(), masked[u["id"]][1])
                u["conversion"] = {"sql": sql, "manual": bool(a.get("manual")), "confidence": a.get("confidence"),
                                   "notes": a.get("notes"), "model": model, "at": now(),
                                   "attempt": ((u.get("conversion") or {}).get("attempt") or 0) + 1}
                u.pop("compile", None); u.pop("proof", None)
                answered += 1
            save_data(ws, data)
    log(f"converted {answered}/{len(todo)}")
    return {"asked": len(todo), "answered": answered}


DATA_LIT = re.compile(r"'((?:''|[^'])*)'")


def mask(code):
    """Mask string literals that look like personal data (emails, long digit runs). Unlike application SQL, long literals in
    PL/SQL are usually code (dynamic SQL fragments, messages) that the conversion needs, so they stay."""
    found = []
    def sub(m):
        v = m.group(1)
        if "@" in v and re.search(r"\w@\w+\.\w", v) or re.search(r"\d{6,}", v):
            found.append(m.group(0))
            return f"'__mm_lit_{len(found)}__'"
        return m.group(0)
    return DATA_LIT.sub(sub, code), found


def retry_note(u):
    comp, conv = u.get("compile") or {}, u.get("conversion") or {}
    if comp.get("ok") is False and conv.get("sql"):
        return (f"\n(The previous conversion failed to compile on CockroachDB with: {comp.get('error')}\n"
                f"Previous conversion:\n{conv['sql'][:6000]}\nFix it.)")
    p = u.get("proof") or {}
    if p.get("status") == "differs":
        bad = next((x for x in p.get("samples") or [] if not x.get("match")), {})
        return (f"\n(The previous conversion compiled but returned different results than Oracle: args {bad.get('args')}, "
                f"oracle {bad.get('oracle')}, cockroachdb {bad.get('crdb')} {bad.get('first_difference') or ''}\n"
                f"Previous conversion:\n{conv.get('sql', '')[:6000]}\nFix it.)")
    return ""


def decisions_for(ws, chunk, data):
    """Schema-conversion decisions (schema/edit-log.md) that mention these units or their tables, e.g. a trigger that was
    already replaced by a column DEFAULT."""
    f = os.path.join(ws, "schema", "edit-log.md")
    if not os.path.exists(f):
        return ""
    keys = {u["name"].lower() for u in chunk} | {((u.get("trigger") or {}).get("table") or "").lower() for u in chunk if u["kind"] == "trigger"}
    keys.discard("")
    lines = [ln.strip() for ln in open(f) if any(re.search(r"\b" + re.escape(k) + r"\b", ln, re.I) for k in keys)]
    if not lines:
        return ""
    return ("Schema conversion decisions already applied to the target (if one makes a unit unnecessary, return manual true, "
            "sql empty, and say why):\n" + "\n".join(lines[:20]) + "\n")


# ------------------------------------------------------------------ compile
def pg_connect(url, schema=None, autocommit=True):
    import psycopg
    c = psycopg.connect(url, autocommit=True, connect_timeout=15)
    if schema:
        c.execute(f"SET search_path = {schema}, public")
    c.autocommit = autocommit
    return c


def build_scratch(ws, env, data):
    """Fresh scratch database: target schema from schema/target.sql + a copy of the migrated rows (same cluster)."""
    tgt = target_url(env)
    name = scratch_name(ws)
    surl = with_db(tgt, name)
    tschema = data["target_schema"]
    admin = pg_connect(tgt)
    admin.execute(f"DROP DATABASE IF EXISTS {name} CASCADE")
    admin.execute(f"CREATE DATABASE {name}")
    ddl = os.path.join(ws, "schema", "target.sql")
    notes = []
    if os.path.exists(ddl):
        r = subprocess.run(["cockroach", "sql", "--url", surl, "-f", ddl], capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError("schema/target.sql didn't apply to the scratch database: " + r.stderr.strip()[-300:])
    else:
        notes.append("no schema/target.sql: tables copied by structure from the target")
    sc = pg_connect(surl)
    sc.execute(f"CREATE SCHEMA IF NOT EXISTS {tschema}")
    tdb = db_of(tgt)
    tables = [r[0] for r in admin.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_type = 'BASE TABLE'",
                                          (tschema,)).fetchall()]
    have = {r[0] for r in sc.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", (tschema,)).fetchall()}
    copied, partial = {}, []
    for t in tables:
        if t not in have:
            sc.execute(f'CREATE TABLE {tschema}."{t}" (LIKE {tdb}.{tschema}."{t}" INCLUDING ALL)')
        cols = [r[0] for r in sc.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
                                         "AND is_hidden = 'NO' AND coalesce(generation_expression, '') = '' ORDER BY ordinal_position",
                                         (tschema, t)).fetchall()]
        n = admin.execute(f'SELECT count(*) FROM {tschema}."{t}"').fetchone()[0]
        if n > COPY_MAX:
            partial.append(t)
            continue
        cl = ", ".join(f'"{c}"' for c in cols)
        sc.execute(f'INSERT INTO {tschema}."{t}" ({cl}) SELECT {cl} FROM {tdb}.{tschema}."{t}"')
        copied[t] = n
    views = admin.execute("SELECT table_name, view_definition FROM information_schema.views WHERE table_schema = %s", (tschema,)).fetchall()
    pending = list(views)
    for _ in range(len(views) + 1):           # views on views: retry until no progress
        left = []
        for v, body in pending:
            body = re.sub(r'"?\b' + re.escape(tdb) + r'\b"?\.', "", body or "")    # point it at the scratch copy, not the target
            try:
                sc.execute(f'CREATE VIEW {tschema}."{v}" AS {body}')
            except Exception:
                left.append((v, body))
        if len(left) == len(pending):
            break
        pending = left
    if pending:
        notes.append("views not recreated on the scratch copy: " + ", ".join(v for v, _ in pending))
    if partial:
        notes.append(f"tables over {COPY_MAX} rows not copied (proofs touching them are skipped): {', '.join(partial)}")
    admin.close(); sc.close()
    return surl, {"database": name, "copied": copied, "not_copied": partial, "notes": notes}


def split_sql(sql):
    """Statements of a conversion, splitting on ';' outside quotes and $$ bodies."""
    out, cur, i, n = [], [], 0, len(sql)
    while i < n:
        ch = sql[i]
        if ch == "$":
            m = re.match(r"\$[A-Za-z_]*\$", sql[i:])
            if m:
                tag = m.group(0)
                j = sql.find(tag, i + len(tag))
                j = n if j < 0 else j + len(tag)
                cur.append(sql[i:j]); i = j
                continue
        if ch == "'":
            j = i + 1
            while j < n:
                if sql[j] == "'" and (j + 1 >= n or sql[j + 1] != "'"):
                    break
                j += 2 if sql[j] == "'" else 1
            cur.append(sql[i:j + 1]); i = j + 1
            continue
        if ch == "-" and sql[i:i + 2] == "--":
            j = sql.find("\n", i)
            j = n if j < 0 else j
            i = j
            continue
        if ch == ";":
            s = "".join(cur).strip()
            if s:
                out.append(s)
            cur = []
        else:
            cur.append(ch)
        i += 1
    s = "".join(cur).strip()
    if s:
        out.append(s)
    return out


def compile_all(ws, keep=False, quiet=False):
    ws, env, owner = load_ws(ws)
    data = load_data(ws) or extract(ws)
    todo = [u for u in data["units"] if (u.get("conversion") or {}).get("sql")]
    if not todo:
        log("nothing to compile: no conversions yet (plsql.py convert)")
        return data, None
    log(f"building scratch database {scratch_name(ws)} (target schema + copy of the migrated data)")
    surl, info = build_scratch(ws, env, data)
    data["scratch"] = dict(info, built=now())
    conn = pg_connect(surl, data["target_schema"])
    pending, errors = list(todo), {}
    for _ in range(len(todo) + 1):            # retry in rounds: a routine can only be created after the ones it calls
        progress, left = False, []
        for u in pending:
            try:
                for stmt in split_sql(u["conversion"]["sql"]):
                    conn.execute(stmt)
                u["compile"] = {"ok": True, "error": None, "at": now()}
                progress = True
            except Exception as e:
                errors[u["id"]] = str(e).strip().splitlines()[0][:400] if str(e).strip() else type(e).__name__
                left.append(u)
        pending = left
        if not pending or not progress:
            break
    for u in pending:
        u["compile"] = {"ok": False, "error": errors.get(u["id"]), "at": now()}
    conn.close()
    ok = [u for u in todo if u["compile"]["ok"]]
    with open(os.path.join(out_dir(ws), "converted.sql"), "w") as f:
        f.write(f"-- PL/SQL of {owner} converted to CockroachDB (compiled on a scratch copy {now()}); review before applying.\n"
                f"-- {data['mapping']}\nSET search_path = {data['target_schema']}, public;\n\n")
        for u in ok:
            f.write(f"-- {u['id']} ({u['kind']}, {u['cls']}){' MANUAL: ' + (u['conversion'].get('notes') or '') if u['conversion'].get('manual') else ''}\n")
            f.write(u["conversion"]["sql"].rstrip().rstrip(";") + ";\n\n")
    log(f"compiled {len(ok)}/{len(todo)}")
    save_data(ws, data)
    if not keep and not quiet:
        drop_scratch(ws, env)
    return data, surl


def drop_scratch(ws, env):
    try:
        c = pg_connect(target_url(env))
        c.execute(f"DROP DATABASE IF EXISTS {scratch_name(ws)} CASCADE")
        c.close()
    except Exception as e:
        log(f"couldn't drop {scratch_name(ws)}: {e}")


# ------------------------------------------------------------------ prove
def norm(v):
    from prove import norm as _n
    return _n(v)


def num_close(a, b):
    try:
        x, y = decimal.Decimal(a), decimal.Decimal(b)
    except Exception:
        return False
    if x == y:
        return True
    return abs(x - y) <= max(abs(x), abs(y)) * decimal.Decimal("1e-12")


class Sampler:
    """Arguments for a routine: rows of the migrated table whose columns best match the parameter names
    (p_principal, p_rate_pct, p_months -> loans.principal, rate_pct, term_months), else simple values by type."""
    def __init__(self, ora, owner):
        self.ora, self.owner = ora, owner
        cur = ora.cursor()
        cur.execute("SELECT table_name, column_name, data_type FROM all_tab_columns WHERE owner = :o", o=owner)
        self.cols = collections.defaultdict(dict)
        for t, c, d in cur:
            self.cols[t][c.lower()] = d
        cur.execute("SELECT table_name, num_rows FROM all_tables WHERE owner = :o", o=owner)
        self.rows = {t: n for t, n in cur}

    @staticmethod
    def base(pname):
        n = pname.lower()
        n = re.sub(r"^(p|pi|i|in|v|a|par|arg)_", "", n)
        return re.sub(r"_(in|p)$", "", n)

    def match(self, params):
        """[(table, {param: column})] of the best-scoring tables (ties: all of them, larger first)."""
        scored = []
        for t, cols in self.cols.items():
            score, m = 0, {}
            for p in params:
                b = self.base(p["name"])
                cand = []
                for c in cols:
                    s = 3 if (c == b and len(b) >= 2) else 2 if (c.endswith("_" + b) or b.endswith("_" + c)) else 1 if (len(b) >= 4 and b in c) else 0
                    if s:
                        cand.append((s, c))
                if cand:
                    s, c = max(cand)
                    score += s; m[p["name"]] = c
            if score:
                scored.append((score, self.rows.get(t) or 0, t, m))
        if not scored:
            return []
        top = max(x[0] for x in scored)
        return [(t, m) for sc, _, t, m in sorted(scored, key=lambda x: (-x[0], -x[1], x[2])) if sc == top]

    def sample(self, params, n):
        """Argument rows; with several equally good tables (loans.loan_id, loan_schedules.loan_id) samples come from each."""
        best = self.match(params)[:3]
        rows, used = [], []
        for table, m in best:
            cols = list(dict.fromkeys(m.values()))
            cur = self.ora.cursor()
            cl = ", ".join(f'"{c.upper()}"' for c in cols)
            nn = " AND ".join(f'"{c.upper()}" IS NOT NULL' for c in cols)
            want = max(1, n // len(best))
            cur.execute(f'SELECT DISTINCT {cl}, ORA_HASH({cl.replace(", ", " || ")}) h FROM "{self.owner}"."{table}" WHERE {nn} '
                        f'ORDER BY h FETCH FIRST {int(want + len(rows))} ROWS ONLY')
            got = 0
            for r in cur.fetchall():
                if got >= want:
                    break
                d = dict(zip(cols, r))
                row = [d.get(m.get(p["name"])) if p["name"] in m else self.simple(p, len(rows)) for p in params]
                if row not in rows:
                    rows.append(row); got += 1
            if got:
                used.append(f"{table.lower()}(" + ", ".join(f"{k}={v}" for k, v in m.items()) + ")")
        if not rows:
            return [[self.simple(p, k) for p in params] for k in range(min(n, 6))], "simple values by type"
        return rows, " + ".join(used)

    @staticmethod
    def simple(p, k):
        t = (p["type"] or "").upper()
        if t in NUMERIC:
            return [1, 12, 100, 7, 3, 250][k % 6]
        if t in ("DATE", "TIMESTAMP"):
            return datetime.datetime(2024, 1 + k % 12, 15, 10, 30, 0)
        return ["A", "abc", "Test value", "X1", "zz", "M"][k % 6]


def pg_types(conn, target_name, nargs):
    sch, fn = target_name.split(".", 1)
    rows = conn.execute("SELECT p.proargtypes::oid[]::regtype[]::text[], p.proretset, p.prokind, format_type(p.prorettype, NULL) "
                        "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = %s AND p.proname = %s",
                        (sch, fn)).fetchall()
    for types, retset, kind, rett in rows:
        types = types or []
        if len(types) >= nargs:
            return {"types": list(types), "retset": retset, "kind": kind, "returns": rett}
    return None


def to_pg(v):
    if isinstance(v, float):
        return decimal.Decimal(repr(v))
    return v


def mask_now(v, ref):
    if isinstance(v, datetime.datetime):
        x = v.astimezone(datetime.timezone.utc).replace(tzinfo=None) if v.tzinfo else v
        if abs((x - ref).total_seconds()) < 26 * 3600:
            return "<now>"
    return norm(v)


def call_oracle(ora, u, owner, args, mode):
    import oracledb
    cur = ora.cursor()
    q = f'"{owner}"."{u["package"]}"."{u["name"]}"' if u["package"] else f'"{owner}"."{u["name"]}"'
    binds = {f"a{k}": v for k, v in enumerate(args)}
    call = f"{q}({', '.join(':a' + str(k) for k in range(len(args)))})" if args else q
    try:
        if mode == "scalar":
            rt = (u["returns"] or "").upper()
            r = cur.var(decimal.Decimal if rt in NUMERIC else datetime.datetime if rt in ("DATE", "TIMESTAMP") else str)
            cur.execute(f"BEGIN :r := {call}; END;", r=r, **binds)
            return {"value": norm(r.getvalue())}
        if mode == "resultset":
            r = cur.var(oracledb.DB_TYPE_CURSOR)
            cur.execute(f"BEGIN :r := {call}; END;", r=r, **binds)
            rc = r.getvalue()
            rows = rc.fetchmany(5001)
            return {"rows": sorted([[norm(v) for v in row] for row in rows], key=lambda x: json.dumps(x, default=str)), "cols": len(rc.description or [])}
        cur.execute(f"BEGIN {call}; END;", **binds)
        return {"ok": True}
    except oracledb.Error as e:
        return {"error": str(e).splitlines()[0][:200]}


def call_crdb(conn, u, sig, args, mode):
    holes = ", ".join(f"%s::{t}" for t in sig["types"][:len(args)])
    try:
        if mode == "scalar":
            v = conn.execute(f"SELECT {u['target_name']}({holes})", [to_pg(a) for a in args]).fetchone()[0]
            return {"value": norm(v)}
        if mode == "resultset":
            cur = conn.execute(f"SELECT * FROM {u['target_name']}({holes})", [to_pg(a) for a in args])
            rows = cur.fetchmany(5001)
            return {"rows": sorted([[norm(v) for v in row] for row in rows], key=lambda x: json.dumps(x, default=str)), "cols": len(cur.description or [])}
        conn.execute(f"CALL {u['target_name']}({holes})", [to_pg(a) for a in args])
        return {"ok": True}
    except Exception as e:
        return {"error": (str(e).strip().splitlines() or [type(e).__name__])[0][:200]}


def written_tables(text):
    t = re.sub(r"--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'", "", text, flags=re.S)
    names = re.findall(r"\b(?:INSERT\s+INTO|UPDATE|DELETE\s+FROM|DELETE|MERGE\s+INTO)\s+(?:\w+\.)?(\w+)", t, re.I)
    return sorted({n.lower() for n in names if n.upper() not in ("SET", "FROM", "WHERE")})


def snapshot(side, conn, owner, tschema, table, cols, where=None):
    cl = ", ".join(f'"{c.upper()}"' if side == "ora" else f'"{c}"' for c in cols)
    w = ""
    params = []
    if where:
        col, val = where
        w = f' WHERE "{col.upper()}" = :w' if side == "ora" else f' WHERE "{col}" = %s'
        params = {"w": val} if side == "ora" else [to_pg(val)]
    if side == "ora":
        cur = conn.cursor()
        cur.execute(f'SELECT {cl} FROM "{owner}"."{table.upper()}"{w}', params or {})
        rows = cur.fetchall()
    else:
        rows = conn.execute(f'SELECT {cl} FROM {tschema}."{table}"{w}', params or None).fetchall()
    return rows


def prove_procedure(u, ora, pg, owner, tschema, sig, cases, byid, cols_of, sizes, pmatch):
    tables = written_tables(u["source"] + "".join(byid[c]["source"] for c in u["calls"]))
    tables = [t for t in tables if t in cols_of]
    if not tables:
        return None, "writes no table of the schema that the proof can compare"
    results = []
    for args in cases:
        ref = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
        filt = {}
        for t in tables:
            if sizes.get(t, 0) > SNAP_MAX:
                col = next((pmatch[p["name"]] for p, a in zip(u["params"], args) if pmatch.get(p["name"]) in cols_of[t]), None)
                k = next((i for i, p in enumerate(u["params"]) if pmatch.get(p["name"]) == col), None)
                filt[t] = (col, args[k]) if col else "counts"
        side = {}
        for name, conn in (("ora", ora), ("crdb", pg)):
            try:
                before = {t: snapshot(name, conn, owner, tschema, t, cols_of[t], filt.get(t) if filt.get(t) != "counts" else None)
                          for t in tables if filt.get(t) != "counts"}
                cnt0 = {t: count(name, conn, owner, tschema, t) for t in tables}
                r = call_oracle(conn, u, owner, args, "procedure") if name == "ora" else call_crdb(conn, u, sig, args, "procedure")
                if "error" in r:
                    side[name] = {"error": r["error"]}
                else:
                    after = {t: snapshot(name, conn, owner, tschema, t, cols_of[t], filt.get(t) if filt.get(t) != "counts" else None)
                             for t in before}
                    cnt1 = {t: count(name, conn, owner, tschema, t) for t in tables}
                    diff = {}
                    for t in before:
                        b = collections.Counter(tuple(mask_now(v, ref) for v in row) for row in before[t])
                        a = collections.Counter(tuple(mask_now(v, ref) for v in row) for row in after[t])
                        diff[t] = {"removed": sorted(map(list, (b - a).elements())), "added": sorted(map(list, (a - b).elements()))}
                    side[name] = {"rows": {t: cnt1[t] - cnt0[t] for t in tables}, "diff": diff,
                                  "changed": {t: max(len(diff[t]["added"]), len(diff[t]["removed"])) for t in diff}}
            except Exception as e:
                side[name] = {"error": (str(e).strip().splitlines() or [type(e).__name__])[0][:200]}
            finally:
                conn.rollback()
        o, c = side["ora"], side["crdb"]
        if "error" in o or "error" in c:
            match = "error" in o and "error" in c
        else:
            match = o["rows"] == c["rows"] and o["diff"] == c["diff"]
        results.append({"args": [norm(a) for a in args], "match": match,
                        "oracle": short_side(o), "crdb": short_side(c),
                        "first_difference": None if match else first_diff(o, c)})
    scope = ", ".join(f"{t} ({'counts only' if filt.get(t) == 'counts' else 'rows where ' + filt[t][0] + ' = arg' if t in filt else 'all rows'})" for t in tables)
    return results, f"compared table changes in a rolled-back transaction: {scope}"


def count(side, conn, owner, tschema, t):
    if side == "ora":
        cur = conn.cursor(); cur.execute(f'SELECT count(*) FROM "{owner}"."{t.upper()}"')
        return int(cur.fetchone()[0])
    return int(conn.execute(f'SELECT count(*) FROM {tschema}."{t}"').fetchone()[0])


def short_side(s):
    if "error" in s:
        return {"error": s["error"]}
    return {"row_count_change": s["rows"], "rows_changed": s["changed"]}


def first_diff(o, c):
    if "error" in o or "error" in c:
        return f"oracle: {o.get('error') or 'ok'}; cockroachdb: {c.get('error') or 'ok'}"
    for t in o["diff"]:
        for k in ("removed", "added"):
            a, b = o["diff"][t][k], c["diff"].get(t, {}).get(k, [])
            if a != b:
                x = next((r for r in a if r not in b), None)
                y = next((r for r in b if r not in a), None)
                return f"{t} {k}: oracle {x} vs cockroachdb {y} ({len(a)} vs {len(b)} rows)"
    return f"row count change oracle {o['rows']} vs cockroachdb {c['rows']}"


def blockers(u, byid):
    """Why the original must not / can't be run for the proof (None if it can)."""
    texts = [u["source"]] + [byid[c]["source"] for c in u["calls"]]
    for t in texts:
        m = UNSAFE_ON_SOURCE.search(t)
        if m:
            return f"not run on Oracle: {m.group(0).strip()} could make changes outside the rolled-back transaction"
    for t in texts:
        m = NONDETERMINISTIC.search(t)
        if m:
            return f"not comparable: {m.group(0)} gives different values on every run"
    return None


def prove(ws, keep=False, samples=SAMPLES, only=None):
    ws, env, owner = load_ws(ws)
    data, surl = compile_all(ws, keep=True, quiet=True)
    if not surl:
        return data
    try:
        ora = ora_connect(source_url(env))
        import oracledb
        oracledb.defaults.fetch_decimals = True
        pg = pg_connect(surl, data["target_schema"], autocommit=False)
        sampler = Sampler(ora, owner)
        no_login = not env.get("MM_APP_SOURCE_URL") and not can_execute(ora, owner)
        if no_login:
            log(f"no application login: the migration user can't run {owner}'s code, so units compile but aren't proven. "
                f"Add an Oracle login that can (usually the schema owner {owner}): in the console, the task's PL/SQL tab > "
                f"Test and save; or MM_APP_SOURCE_URL=oracle://<user>:<password>@<host>:<port>/<service> in {ws}/.mm.env")
        tschema = data["target_schema"]
        byid = {u["id"]: u for u in data["units"]}
        cols_of = collections.defaultdict(list)
        for t, c in pg.execute("SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = %s AND is_hidden = 'NO' "
                               "ORDER BY table_name, ordinal_position", (tschema,)).fetchall():
            cols_of[t].append(c)
        pg.rollback()
        sizes = dict(data.get("scratch", {}).get("copied", {}))
        for t in data.get("scratch", {}).get("not_copied", []):
            sizes[t] = 10 ** 12
        for u in data["units"]:
            if only and u["id"] != only:
                continue
            if not (u.get("compile") or {}).get("ok"):
                continue
            log(f"proving {u['id']}")
            u["proof"] = prove_unit(u, ora, pg, owner, tschema, sampler, byid, cols_of, sizes, samples, data, no_login)
            save_data(ws, data)
        ora.close(); pg.close()
    finally:
        if not keep:
            drop_scratch(ws, env)
            data["scratch"]["dropped"] = now()
        save_data(ws, data)
    s = data["summary"]
    log(f"proven identical {s['proven']}, differs {s['differs']}, compiles not proven {s['compiles']}, compile failed {s['compile_failed']}")
    return data


def can_execute(ora, owner):
    """True when the Oracle session can call the schema's routines (owner, EXECUTE grants or EXECUTE ANY PROCEDURE)."""
    cur = ora.cursor()
    if cur.execute("SELECT USER FROM dual").fetchone()[0] == owner:
        return True
    n = cur.execute("SELECT COUNT(*) FROM all_procedures WHERE owner = :o AND object_type IN ('PACKAGE', 'PROCEDURE', 'FUNCTION')",
                    o=owner).fetchone()[0]
    return n > 0 or cur.execute("SELECT COUNT(*) FROM session_privs WHERE privilege = 'EXECUTE ANY PROCEDURE'").fetchone()[0] > 0


def prove_unit(u, ora, pg, owner, tschema, sampler, byid, cols_of, sizes, samples, data, no_login=False):
    base = {"at": now(), "cases": 0, "matched": 0}
    if u["kind"] == "trigger":
        return dict(base, status="not_proven", reason="trigger: fires on table writes; compiled, not exercised by the proof")
    if u["private"]:
        return dict(base, status="not_proven", reason="private to the package: Oracle can't call it from outside; exercised through its callers")
    params = u["params"]
    if any(p["in_out"] != "IN" for p in params) or any((p["type"] or "").upper() not in SCALAR for p in params):
        return dict(base, status="not_proven", reason="non-scalar or OUT parameters: compiles, not proven")
    if u["kind"] == "function":
        rt = (u["returns"] or "").upper()
        mode = "scalar" if rt in SCALAR else "resultset" if rt in ("REF CURSOR", "SYS_REFCURSOR") else None
        if not mode:
            return dict(base, status="not_proven", reason=f"returns {u['returns']}: compiles, not proven")
    else:
        mode = "procedure"
    b = blockers(u, byid)
    if b:
        return dict(base, status="not_proven", reason=b)
    big = [t for t in data.get("scratch", {}).get("not_copied", []) if re.search(r"\b" + re.escape(t) + r"\b", u["source"], re.I)]
    if big and mode != "procedure":
        return dict(base, status="not_proven", reason=f"uses {', '.join(big)}, too large to copy to the scratch database")
    if no_login:
        return dict(base, status="not_proven", reason=NO_LOGIN)
    sig = pg_types(pg, u["target_name"], len(params))
    pg.rollback()
    if not sig:
        return dict(base, status="error", reason=f"{u['target_name']} with {len(params)} arguments not found on the scratch database")
    rows, source = sampler.sample(params, samples if mode != "procedure" else min(samples, 8))
    cases = [list(r) for r in rows]
    if mode == "scalar" and rows:            # edge cases: each numeric argument at 0, and a NULL first argument
        for k, p in enumerate(params):
            if (p["type"] or "").upper() in NUMERIC:
                c = list(rows[0]); c[k] = 0; cases.append(c)
        if params:
            c = list(rows[0]); c[0] = None; cases.append(c)
    if mode == "procedure":
        pm = dict((sampler.match(params) or [(None, {})])[0][1])
        res, how = prove_procedure(u, ora, pg, owner, tschema, sig, cases, byid, cols_of, sizes, pm)
        if res is None:
            return dict(base, status="not_proven", reason=how)
    else:
        res, how = [], ("return values compared" if mode == "scalar" else "result sets compared as multisets (order ignored)")
        for args in cases:
            o = call_oracle(ora, u, owner, args, mode); ora.rollback()
            c = call_crdb(pg, u, sig, args, mode); pg.rollback()
            approx = False
            if "error" in o or "error" in c:
                match = "error" in o and "error" in c
            elif mode == "scalar":
                match = o["value"] == c["value"]
                if not match and o["value"] is not None and c["value"] is not None and num_close(o["value"], c["value"]):
                    match = approx = True
            else:
                match = o["cols"] == c["cols"] and o["rows"] == c["rows"]
            item = {"args": [norm(a) for a in args], "match": match, "approx": approx}
            if mode == "scalar":
                item.update(oracle=o.get("value", {"error": o.get("error")}) if "error" not in o else {"error": o["error"]},
                            crdb=c.get("value") if "error" not in c else {"error": c["error"]})
            else:
                item.update(oracle={"rows": len(o["rows"]), "cols": o["cols"]} if "rows" in o else o,
                            crdb={"rows": len(c["rows"]), "cols": c["cols"]} if "rows" in c else c)
                if not match and "rows" in o and "rows" in c:
                    x = next((r for r in o["rows"] if r not in c["rows"]), None)
                    y = next((r for r in c["rows"] if r not in o["rows"]), None)
                    item["first_difference"] = f"oracle row {x} vs cockroachdb row {y}"
            res.append(item)
    matched = sum(1 for r in res if r["match"])
    errors_both = sum(1 for r in res if r["match"] and isinstance(r.get("oracle"), dict) and "error" in r["oracle"])
    ok_runs = len(res) - errors_both
    if not res:
        return dict(base, status="not_proven", reason="no arguments to try")
    if ok_runs == 0:
        return dict(base, status="not_proven", cases=len(res), matched=matched, samples=res[:20], method=how, arguments=source,
                    reason="every call raised an error on both databases: nothing compared")
    st = "match" if matched == len(res) else "differs"
    return dict(base, status=st, cases=len(res), matched=matched, approx=sum(1 for r in res if r.get("approx")),
                both_errored=errors_both, method=how, arguments=source, samples=res[:20],
                reason=None if st == "match" else f"{len(res) - matched} of {len(res)} cases differ")


# ------------------------------------------------------------------ status, summary, report
def status(u):
    conv, comp, proof = u.get("conversion") or {}, u.get("compile") or {}, u.get("proof") or {}
    if not conv:
        return "not converted"
    if conv.get("manual") and not conv.get("sql"):
        return "manual"
    if comp.get("ok") is False:
        return "compile failed"
    if comp.get("ok"):
        if proof.get("status") == "match":
            return "proven identical" if not conv.get("manual") else "manual"
        if proof.get("status") == "differs":
            return "differs"
        return "manual" if conv.get("manual") else "compiles"
    return "manual" if conv.get("manual") else "converted"


def summary(data):
    c = collections.Counter(u["status"] for u in data["units"])
    out = {"units": len(data["units"]), "easy": sum(1 for u in data["units"] if u["cls"] == "easy"),
           "medium": sum(1 for u in data["units"] if u["cls"] == "medium"), "hard": sum(1 for u in data["units"] if u["cls"] == "hard"),
           "converted": sum(1 for u in data["units"] if (u.get("conversion") or {}).get("sql")),
           "by_rules": sum(1 for u in data["units"] if (u.get("conversion") or {}).get("model") == "rules" and u["conversion"].get("sql")),
           "proven": c["proven identical"], "differs": c["differs"], "compiles": c["compiles"], "manual": c["manual"],
           "compile_failed": c["compile failed"], "not_converted": c["not converted"],
           "no_login": sum(1 for u in data["units"] if u["status"] == "compiles" and (u.get("proof") or {}).get("reason") == NO_LOGIN),
           "hours": round(sum(u["hours"] for u in data["units"]), 1)}
    costed = [u for u in data["units"] if u.get("cost")]
    if costed:                                     # ora2pg-style: cost units, person-days, migration level
        out.update({"cost_" + k: v for k, v in plsql_rules.level(costed).items()})
    return out


def write_report(ws, data):
    s = data["summary"]
    L = [f"# PL/SQL conversion: {data['schema']} -> CockroachDB", "",
         f"Updated {data.get('updated')}. {s['units']} units (easy {s['easy']}, medium {s['medium']}, hard {s['hard']}; "
         f"estimate {s['hours']} h before AI).", "",
         f"**Proven identical {s['proven']}** · differs {s['differs']} · compiles, not proven {s['compiles']} · manual {s['manual']} · "
         f"compile failed {s['compile_failed']} · not converted {s['not_converted']}", ""]
    if s.get("no_login"):
        L += [f"**{s['no_login']} unit(s) not proven: no application login.** Add an Oracle login that can run {data['schema']}'s code "
              "(usually the schema owner) and prove again.", ""]
    L += [
         f"Converted by rules (no AI): {s.get('by_rules', 0)}." + (f" ora2pg-style estimate: {s['cost_units']} cost units, "
         f"{s['cost_days']} person-day(s) at {s['cost_minutes_per_unit']} minutes per unit, migration level {s['cost_level']} "
         f"(A: mechanical, B: code to rewrite, C: B and more than 5 days)." if s.get("cost_level") else ""), "",
         f"Mapping: {data['mapping']}", "",
         "Proof: functions with scalar arguments are called on Oracle and on CockroachDB (a scratch database with the target "
         "schema and a copy of the migrated data) with arguments sampled from the migrated rows plus edge cases (0, NULL); return "
         "values must be identical. Functions returning a REF CURSOR are compared as result sets. Procedures run inside a "
         "transaction that is rolled back on both sides; the rows they change must be the same (timestamps within a day of now "
         "compare as <now>, for SYSDATE). Units that could change Oracle outside that transaction are not run.", "",
         "| Unit | Kind | Class | Status | Detail |", "|---|---|---|---|---|"]
    for u in data["units"]:
        p = u.get("proof") or {}
        d = ""
        if p.get("status") in ("match", "differs"):
            d = f"{p['matched']}/{p['cases']} cases identical" + (f" ({p['approx']} within 1e-12)" if p.get("approx") else "") + (f"; {p.get('reason')}" if p.get("reason") else "")
        elif p.get("reason"):
            d = p["reason"]
        elif (u.get("compile") or {}).get("error"):
            d = u["compile"]["error"]
        hard = [h["title"] for h in u["hits"] if h["cls"] == "hard"]
        if hard:
            d = (d + "; " if d else "") + "hard: " + ", ".join(hard)
        L.append(f"| {u['id']}{' (private)' if u['private'] else ''} | {u['kind']} | {u['cls']} | {u['status']} | {d.replace('|', '/')} |")
    L += ["", "## Units", ""]
    for u in data["units"]:
        conv = u.get("conversion") or {}
        L += [f"### {u['id']} -> `{u['target_name']}`", "",
              f"{u['kind']}, {u['cls']}, status **{u['status']}**"
              + (f"; rules: {conv.get('notes')}" if conv.get("model") == "rules" else
                 f"; AI ({conv.get('model')}, confidence {conv.get('confidence')}): {conv.get('notes')}" if conv else "")
              + (f"; cost {u['cost']['units']} units" if u.get("cost") else ""), ""]
        if (u.get("rules") or {}).get("residual") and conv.get("model") != "rules":
            L.append("- not translated by rules: " + "; ".join(u["rules"]["residual"]))
        for h in u["hits"]:
            L.append(f"- {h['cls']}: {h['title']} -> {h['fix']}")
        p = u.get("proof") or {}
        if p:
            L += ["", f"Proof: {p.get('status')}" + (f", {p.get('matched')}/{p.get('cases')} cases" if p.get("cases") else "")
                  + (f"; {p.get('method')}" if p.get("method") else "") + (f"; arguments from {p.get('arguments')}" if p.get("arguments") else "")
                  + (f"; {p.get('reason')}" if p.get("reason") else "")]
            for r in (p.get("samples") or [])[:5]:
                L.append(f"- args {r['args']}: oracle {r.get('oracle')} / cockroachdb {r.get('crdb')} -> {'identical' if r['match'] else 'DIFFERENT'}"
                         + (f" ({r['first_difference']})" if r.get("first_difference") else ""))
        L += ["", "```sql", u["source"], "```"]
        if conv.get("sql"):
            L += ["", "```sql", conv["sql"], "```"]
        L.append("")
    if data.get("skipped"):
        L += ["## Not converted here", ""] + [f"- {x['type']} {x['name']}: {x['why']}" for x in data["skipped"]]
    with open(os.path.join(out_dir(ws), "plsql-report.md"), "w") as f:
        f.write("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["extract", "translate", "convert", "compile", "prove", "all", "cleanup"])
    ap.add_argument("workspace", nargs="?", default=os.environ.get("MM_WORKSPACE"))
    ap.add_argument("--unit", help="only this unit id (convert / prove)")
    ap.add_argument("--samples", type=int, default=SAMPLES)
    ap.add_argument("--keep", action="store_true", help="keep the scratch database")
    a = ap.parse_args()
    if not a.workspace:
        sys.exit("which workspace? plsql.py <cmd> <workspace> (or MM_WORKSPACE)")
    if a.cmd == "extract":
        data = extract(a.workspace)
    elif a.cmd == "translate":
        translate(a.workspace, only=a.unit)
        data = load_data(load_ws(a.workspace)[0])
    elif a.cmd == "convert":
        convert(a.workspace, only=a.unit)
        data = load_data(load_ws(a.workspace)[0])
    elif a.cmd == "compile":
        data, _ = compile_all(a.workspace, keep=a.keep)
    elif a.cmd == "prove":
        data = prove(a.workspace, keep=a.keep, samples=a.samples, only=a.unit)
    elif a.cmd == "all":
        extract(a.workspace)
        translate(a.workspace)
        if aiconvert.config()["provider"] != "off":
            convert(a.workspace)
        else:
            log("AI is off: only the rule-based translations are compiled and proven")
        data = prove(a.workspace, keep=a.keep, samples=a.samples)
    else:
        ws, env, _ = load_ws(a.workspace)
        drop_scratch(ws, env)
        print(json.dumps({"dropped": scratch_name(ws)}))
        return
    print(json.dumps(dict(data["summary"], json=json_path(load_ws(a.workspace)[0]))))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Rule-based Oracle PL/SQL -> CockroachDB PL/pgSQL translation (no AI), and an ora2pg-style cost estimate.

The rewrites follow what ora2pg does for PostgreSQL (re-implemented here, not copied), retargeted at what CockroachDB
v26.2 PL/pgSQL accepts and corrected where ora2pg changes behaviour:

  DECODE        CASE WHEN e IS NOT DISTINCT FROM s ... (Oracle DECODE matches NULL = NULL; ora2pg's e = s does not)
  ||            concat(...) (Oracle ignores NULL operands; CockroachDB || returns NULL), NULLIF(..., '') when every
                operand can be NULL, since '' is NULL in Oracle
  ''            NULL
  SELECT INTO   SELECT INTO STRICT (NO_DATA_FOUND / TOO_MANY_ROWS still fire)
  ADD_MONTHS    keeps Oracle's end-of-month rule (Jan 31 + 1 -> Feb 29 -> Mar 31)
  TRUNC         date_trunc only when the argument is a date (ora2pg always assumes a date)
  GREATEST/LEAST NULL when any argument is NULL, as in Oracle
  cursor loops  FOR r IN (SELECT ...) / FOR r IN c / OPEN-FETCH-EXIT WHEN %NOTFOUND become explicit cursors with a
                sentinel column (CockroachDB has no FOR r IN SELECT, RECORD variables or FOUND)
  SQL%ROWCOUNT  WITH d AS (<dml> RETURNING 1) SELECT count(*) INTO ... (no GET DIAGNOSTICS on CockroachDB)
  CASE stmt     IF / ELSIF chain, ELSE raises case_not_found as Oracle does (no CASE statement on CockroachDB)
  FOR REVERSE   bounds swapped (Oracle REVERSE a..b counts b down to a; PL/pgSQL wants b..a)
  (+) joins     FROM a CROSS JOIN b LEFT JOIN x ON (<x's (+) conditions>); the other conditions stay in WHERE
  CONNECT BY    WITH RECURSIVE over the table's columns (LEVEL, SYS_CONNECT_BY_PATH, CONNECT_BY_ROOT, CONNECT_BY_ISLEAF,
                PRIOR, ORDER SIBLINGS BY), depth-first order, stops at cycles; LEVEL <= n on DUAL -> generate_series
  ROWNUM        LIMIT, only where that's the same rows (no ORDER BY / GROUP BY / aggregate at that level); the top-N
                form SELECT ... FROM (SELECT ... ORDER BY x) WHERE ROWNUM <= n keeps the order; UPDATE / DELETE ... LIMIT
  ORDER BY      NULLS LAST ascending / NULLS FIRST descending, as Oracle sorts

A unit is translated only if every construct in it has a faithful rewrite. Anything else (dynamic SQL, autonomous
transactions, package state, collections, SQLCODE/SQLERRM, ...) leaves the unit untranslated with
the reasons listed, for the AI path or an engineer. Every translation still goes through compile and prove in plsql.py.

  translate(unit, ctx) -> {"sql": str|None, "residual": [reason], "applied": [rule], "notes": [str]}
  estimate(text, kind) -> ora2pg-style cost units for one unit; level(units) -> migration level (A/B/C) and days
"""
import re
import zlib

I = re.I | re.S

# ------------------------------------------------------------------ masking
# String literals and comments are replaced by placeholders so that regexes never match inside them.
_LIT = re.compile(r"[qQ]'\[(.*?)\]'|[qQ]'\{(.*?)\}'|[qQ]'<(.*?)>'|[qQ]'\((.*?)\)'|[qQ]'(.)(.*?)\5'|'((?:''|[^'])*)'|"
                  r"(--[^\n]*|/\*.*?\*/)|(\"[^\"]*\")", re.S)
_PH = re.compile(r"\x01(\d+)\x02")


class Masked:
    def __init__(self, text):
        self.lits = []
        self.text = _LIT.sub(self._sub, text)

    def _sub(self, m):
        if m.group(8) is not None or m.group(9) is not None:          # comment, quoted identifier: keep verbatim
            return self._ph(m.group(0))
        for g in (1, 2, 3, 4, 6):                                     # q'[...]' -> '...'
            if m.group(g) is not None:
                return self._ph("'" + m.group(g).replace("'", "''") + "'")
        v = m.group(7)
        if v == "":
            return "NULL"                                             # '' is NULL in Oracle
        return self._ph("'" + v + "'")

    def _ph(self, v):
        self.lits.append(v)
        return f"\x01{len(self.lits) - 1}\x02"

    def lit(self, s):
        """The literal behind a placeholder token, or None."""
        m = re.fullmatch(r"\s*\x01(\d+)\x02\s*", s)
        return self.lits[int(m.group(1))] if m else None

    def unmask(self, s):
        while _PH.search(s):
            s = _PH.sub(lambda m: self.lits[int(m.group(1))], s)
        return s

    def add(self, v):
        return self._ph(v)


def strip_comments(s):
    return re.sub(r"--[^\n]*|/\*.*?\*/", " ", s, flags=re.S)


# ------------------------------------------------------------------ scanning helpers (on masked text)
def close_paren(s, i):
    """Index of the ')' matching the '(' at s[i], or -1."""
    d = 0
    for k in range(i, len(s)):
        if s[k] == "(":
            d += 1
        elif s[k] == ")":
            d -= 1
            if d == 0:
                return k
    return -1


def split_top(s, sep=","):
    out, d, cur = [], 0, []
    for ch in s:
        if ch == "(":
            d += 1
        elif ch == ")":
            d -= 1
        if ch == sep and d == 0:
            out.append("".join(cur)); cur = []
            continue
        cur.append(ch)
    out.append("".join(cur))
    return out


def depth_at(s, pos):
    return s.count("(", 0, pos) - s.count(")", 0, pos)


def rewrite_calls(s, name, fn):
    """Replace every NAME(args) call with fn(args) -> str (None leaves it). Arguments are rewritten first."""
    pat = re.compile(r"(?<![\w$#.])" + name + r"\s*\(", re.I)
    out, i = [], 0
    while True:
        m = pat.search(s, i)
        if not m:
            out.append(s[i:])
            return "".join(out)
        o = m.end() - 1
        c = close_paren(s, o)
        if c < 0:
            out.append(s[i:])
            return "".join(out)
        args = [rewrite_calls(a, name, fn).strip() for a in split_top(s[o + 1:c])] if s[o + 1:c].strip() else []
        rep = fn(args)
        out.append(s[i:m.start()])
        out.append(rep if rep is not None else s[m.start():o + 1] + ", ".join(args) + ")")
        i = c + 1


def word(s, w):
    return re.search(r"(?<![\w$#])" + w + r"(?![\w$#])", s, re.I) is not None


# ------------------------------------------------------------------ types
INT_TYPES = {"INTEGER", "INT", "PLS_INTEGER", "BINARY_INTEGER", "NATURAL", "NATURALN", "POSITIVE", "POSITIVEN",
             "SIMPLE_INTEGER", "SMALLINT", "SIGNTYPE"}


def map_type(t, ctx, where="var"):
    """Oracle type text -> CockroachDB type, or raise Residual."""
    raw = re.sub(r"\s+", " ", t.strip())
    u = raw.upper()
    m = re.fullmatch(r"([\w$#]+)\.([\w$#]+)\s*%\s*TYPE", raw, re.I)
    if m:
        ct = ctx.column_type(m.group(1), m.group(2))
        if not ct:
            raise Residual(f"{raw}: column not found in the target schema")
        return ct
    m = re.fullmatch(r"([\w$#]+)\s*%\s*ROWTYPE", raw, re.I)
    if m:
        if m.group(1).lower() in ctx.columns:
            return f"{ctx.schema}.{m.group(1).lower()}"
        raise Residual(f"{raw}: only %ROWTYPE of a table is translated")
    if "%" in u:
        raise Residual(f"{raw}: %TYPE of a variable")
    m = re.fullmatch(r"(NUMBER|NUMERIC|DECIMAL|DEC)\s*(?:\(\s*(\*|\d+)\s*(?:,\s*(-?\d+)\s*)?\))?", u)
    if m:
        p, s = m.group(2), m.group(3)
        if where == "param" or p is None or p == "*":
            return "NUMERIC" if not (p == "*" and s) else f"NUMERIC(38,{s})"
        if s is None or s == "0":
            return f"NUMERIC({p},0)" if where == "var" else "NUMERIC"
        if int(s) < 0:
            raise Residual(f"{raw}: negative scale")
        return f"NUMERIC({p},{s})"
    base = re.match(r"[A-Z_0-9]+", u).group(0) if re.match(r"[A-Z_0-9]+", u) else u
    if base in INT_TYPES:
        return "INT8"
    if base in ("FLOAT", "BINARY_DOUBLE", "DOUBLE", "REAL"):
        return "FLOAT8" if base != "REAL" else "FLOAT4"
    if base == "BINARY_FLOAT":
        return "FLOAT4"
    if base in ("VARCHAR2", "VARCHAR", "NVARCHAR2", "STRING"):
        m = re.search(r"\(\s*(\d+)", u)
        return f"VARCHAR({m.group(1)})" if m and where == "var" else "STRING"
    if base in ("CHAR", "NCHAR", "CHARACTER"):
        m = re.search(r"\(\s*(\d+)", u)
        return f"CHAR({m.group(1) if m else 1})" if where == "var" else "STRING"
    if base in ("CLOB", "NCLOB", "LONG") and "RAW" not in u:
        return "STRING"
    if base in ("BLOB", "RAW", "BFILE") or u.startswith("LONG RAW"):
        return "BYTES"
    if base == "DATE":
        return "TIMESTAMP"
    if base == "TIMESTAMP":
        return "TIMESTAMPTZ" if "TIME ZONE" in u else "TIMESTAMP"
    if base == "BOOLEAN":
        return "BOOL"
    if base in ("SYS_REFCURSOR",) or u == "REF CURSOR":
        return "REFCURSOR"
    if base == "INTERVAL":
        return "INTERVAL"
    raise Residual(f"type {raw} has no translation")


def kind_of(t):
    """'num', 'date', 'str', 'bool' or None for a CockroachDB type."""
    u = (t or "").upper()
    if re.match(r"NUMERIC|DECIMAL|INT|FLOAT|REAL|DOUBLE", u):
        return "num"
    if u.startswith("TIMESTAMP") or u == "DATE":
        return "date"
    if re.match(r"STRING|VARCHAR|CHAR|TEXT", u):
        return "str"
    if u.startswith("BOOL"):
        return "bool"
    return None


class Residual(Exception):
    pass


# ------------------------------------------------------------------ context
def ddl_columns(text):
    """{table: {column: type}} from target.sql (CREATE TABLE statements)."""
    out = {}
    if not text:
        return out
    for m in re.finditer(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([\w$#.\"]+)\s*\(", text, re.I):
        o = m.end() - 1
        c = close_paren(text, o)
        if c < 0:
            continue
        name = m.group(1).replace('"', "").split(".")[-1].lower()
        cols = {}
        for el in split_top(text[o + 1:c]):
            el = el.strip()
            mm = re.match(r"(\"[^\"]+\"|[\w$#]+)\s+(.+)", el, re.S)
            if not mm or mm.group(1).upper() in ("CONSTRAINT", "PRIMARY", "UNIQUE", "FOREIGN", "CHECK", "INDEX", "FAMILY"):
                continue
            typ = re.split(r"\s+(?:NOT\s+NULL|NULL|DEFAULT|PRIMARY|UNIQUE|CHECK|REFERENCES|CONSTRAINT|AS|COLLATE|ON\s+UPDATE|"
                           r"FAMILY|CREATE|VISIBLE|NOT\s+VISIBLE)\b", mm.group(2).strip(), maxsplit=1, flags=re.I)[0].strip()
            cols[mm.group(1).replace('"', "").lower()] = typ.upper()
        out[name] = cols
    return out


class Ctx:
    """What the translator knows about the target: schema, table columns, routine names, package declarations."""
    def __init__(self, schema, columns=None, routines=None, packages=None, edit_log=""):
        self.schema = schema
        self.columns = columns or {}
        self.routines = routines or {}        # "PKG.NAME" / "NAME" (upper) -> {"target", "kind", "package", "params"}
        self.packages = packages or {}        # name -> {"declarations", "spec", "state", ...}
        self.edit_log = edit_log or ""
        self._pkg_cache = {}

    def column_type(self, table, col):
        return self.columns.get(table.lower(), {}).get(col.lower())

    def package_decls(self, pkg):
        """Constants (name -> literal SQL text) and exceptions (name -> SQLSTATE) declared at package level."""
        if not pkg:
            return {}, {}
        if pkg in self._pkg_cache:
            return self._pkg_cache[pkg]
        p = self.packages.get(pkg, {})
        text = re.sub(r"^.*?\b(IS|AS)\b", "", p.get("spec", ""), count=1, flags=I) + "\n" + p.get("declarations", "")
        consts, excs = declared_constants_exceptions(text, pkg)
        self._pkg_cache[pkg] = (consts, excs)
        return consts, excs


ORA_ERR = {1: "23505", 1400: "23502", 1403: "P0002", 100: "P0002", 1422: "P0003", 1476: "22012", 1722: "22P02",
           2291: "23503", 2292: "23503", 2290: "23514", 54: "55P03", 6502: "22000", 1438: "22003", 12899: "22001"}


def rae_code(n):
    """RAISE_APPLICATION_ERROR / EXCEPTION_INIT number -> SQLSTATE (ora2pg's convention: -20NNN -> 45NNN)."""
    n = abs(int(n))
    if 20000 <= n <= 20999:
        return f"45{n - 20000:03d}"
    return ORA_ERR.get(n)


def user_exc_code(scope, name):
    """A stable SQLSTATE for a user-declared exception (same code wherever the package raises or catches it)."""
    n, out = zlib.crc32(f"{scope}.{name}".upper().encode()) % (36 ** 4), ""
    for _ in range(4):
        n, r = divmod(n, 36)
        out = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"[r] + out
    return "U" + out


def declared_constants_exceptions(text, scope):
    mk = Masked(text)
    body = strip_comments(mk.text)
    consts, excs = {}, {}
    for stmt in split_top(body, ";"):
        m = re.match(r"\s*([A-Za-z_][\w$#]*)\s+CONSTANT\s+[\w$#.%() ,]+?\s*(?::=|\bDEFAULT\b)\s*(.+?)\s*$", stmt, I)
        if m and re.fullmatch(r"-?\d+(\.\d+)?|\x01\d+\x02|NULL|TRUE|FALSE", m.group(2).strip(), re.I):
            consts[m.group(1).upper()] = mk.unmask(m.group(2).strip())
            continue
        m = re.match(r"\s*([A-Za-z_][\w$#]*)\s+EXCEPTION\s*$", stmt, I)
        if m:
            excs[m.group(1).upper()] = user_exc_code(scope, m.group(1))
    for m in re.finditer(r"PRAGMA\s+EXCEPTION_INIT\s*\(\s*([\w$#]+)\s*,\s*(-?\d+)\s*\)", body, re.I):
        code = rae_code(m.group(2))
        if code:
            excs[m.group(1).upper()] = code
    return consts, excs


# ------------------------------------------------------------------ translation
EXC_MAP = {"NO_DATA_FOUND": "no_data_found", "TOO_MANY_ROWS": "too_many_rows", "DUP_VAL_ON_INDEX": "unique_violation",
           "ZERO_DIVIDE": "division_by_zero", "INVALID_NUMBER": "invalid_text_representation", "VALUE_ERROR": "data_exception",
           "CURSOR_ALREADY_OPEN": "duplicate_cursor", "INVALID_CURSOR": "invalid_cursor_state",
           "TIMEOUT_ON_RESOURCE": "lock_not_available", "CASE_NOT_FOUND": "case_not_found", "OTHERS": "OTHERS"}
EXC_SQLSTATE = {"NO_DATA_FOUND": "P0002", "TOO_MANY_ROWS": "P0003", "DUP_VAL_ON_INDEX": "23505", "ZERO_DIVIDE": "22012",
                "INVALID_NUMBER": "22P02", "VALUE_ERROR": "22000", "CASE_NOT_FOUND": "20000"}

# constructs with no faithful CockroachDB translation (reason shown in the report)
RESIDUAL = [
    (r"\bEXECUTE\s+IMMEDIATE\b|\bDBMS_SQL\b|\bOPEN\s+\w+\s+FOR\b(?!\s*(?:SELECT\b|WITH\b|\())", "dynamic SQL (CockroachDB PL/pgSQL has no EXECUTE)"),
    (r"\bAUTONOMOUS_TRANSACTION\b", "autonomous transaction"),
    (r"\bGOTO\b", "GOTO"),
    (r"\bFORALL\b|\bBULK\s+COLLECT\b", "bulk collections (FORALL / BULK COLLECT)"),
    (r"\bPIPE\s+ROW\b|\bPIPELINED\b", "pipelined function"),
    (r"%\s*ISOPEN\b|\b(?!SQL\b)\w+\s*%\s*ROWCOUNT\b", "cursor attribute %ISOPEN / cursor%ROWCOUNT"),
    (r"\bSQLCODE\b|\bSQLERRM\b|\bDBMS_UTILITY\.FORMAT_ERROR", "SQLCODE / SQLERRM (no error variables in CockroachDB PL/pgSQL)"),
    (r"\bRAISE\s*;", "re-raise (bare RAISE is not supported by CockroachDB PL/pgSQL)"),
    (r"\b\w+@\w+", "database link"),
    (r"\bMERGE\s+INTO\b", "MERGE"),
    (r"\bTABLE\s*\(|\.\s*(EXTEND|COUNT|FIRST|LAST|DELETE|EXISTS|PRIOR|NEXT)\b(?!\s*\()|\.\s*(EXTEND|DELETE|EXISTS|PRIOR|NEXT)\s*\(",
     "collections"),
    (r"\bIS\s+(TABLE|VARRAY|VARYING\s+ARRAY|RECORD|REF\s+CURSOR)\b", "PL/SQL type declaration (collection / record)"),
    (r"\bSAVEPOINT\b|\bROLLBACK\s+TO\b", "savepoints"),
    (r"\bUPDATING\s*\(|\bINSERTING\s*\(|\bDELETING\s*\(", "UPDATING('column')"),
    (r"=>", "named-notation call (not supported by CockroachDB)"),
    (r"\bSYS_GUID\b|\bUID\b|\bUSERENV\b|\bLNNVL\b|\bNANVL\b|\bMONTHS_BETWEEN\b|\bNEXT_DAY\b|\bREGEXP_INSTR\b|\bREGEXP_COUNT\b|"
     r"\bNEW_TIME\b|\bFROM_TZ\b|\bTO_DSINTERVAL\b|\bTO_YMINTERVAL\b|\bXMLTYPE\b|\bXMLELEMENT\b|\bROWID\b|\bORA_ROWSCN\b",
     "Oracle function with no exact CockroachDB equivalent"),
    (r"\bEXCEPTION_INIT\b", None),       # handled when the number maps to a SQLSTATE (checked separately)
]
RESIDUAL = [(re.compile(p, re.I), why) for p, why in RESIDUAL if why]
SAFE_PKG_CALLS = re.compile(r"\bDBMS_OUTPUT\.\w+|\bDBMS_RANDOM\.VALUE\b|\bDBMS_STANDARD\.RAISE_APPLICATION_ERROR\b", re.I)
STMT_START = {"", ";", "THEN", "ELSE", "LOOP", "BEGIN", "EXCEPTION", "DECLARE", ">>"}
KW_STOP = {"AND", "OR", "NOT", "THEN", "ELSE", "ELSIF", "WHEN", "END", "IS", "IN", "LIKE", "BETWEEN", "INTO", "FROM",
           "WHERE", "SELECT", "VALUES", "SET", "RETURN", "RETURNING", "AS", "LOOP", "USING", "ORDER", "GROUP", "HAVING",
           "BY", "ON", "JOIN", "UNION", "EXCEPT", "INTERSECT", "MINUS", "CASE", "IF", "DESC", "ASC", "NULLS", "FOR",
           "WHILE", "EXIT", "CONTINUE", "BEGIN", "DECLARE", "LIMIT", "OFFSET", "FETCH", "OPEN", "CLOSE", "DISTINCT",
           "UPDATE", "DELETE", "INSERT", "WITH", "OVER", "PARTITION", "ESCAPE"}


class Unit:
    """Translation state for one routine/trigger."""
    def __init__(self, u, ctx):
        self.u, self.ctx = u, ctx
        self.applied, self.notes = [], []
        self.vars = {}           # lower name -> CockroachDB type (params, locals, generated)
        self.extra_decl = []     # generated declarations
        self.excs = {}
        self.consts = {}
        self.n = 0
        self.ctes = {}           # generated CTE name -> {column: type}

    def use(self, rule):
        if rule not in self.applied:
            self.applied.append(rule)

    def tmp(self, base):
        self.n += 1
        return f"_mm_{base}{self.n}"


def translate(u, ctx):
    """Translate one unit from plsql.py's extract (dict with kind, source, target_name, package, params, trigger)."""
    t = Unit(u, ctx)
    try:
        if u.get("external"):
            raise Residual("external (C / Java) routine")
        if u["kind"] == "trigger":
            sql = _trigger(t)
        else:
            sql = _routine(t)
        if sql is None:
            return {"sql": None, "residual": t.notes or ["no translation"], "applied": t.applied, "notes": []}
        return {"sql": sql, "residual": [], "applied": t.applied, "notes": t.notes}
    except Residual as e:
        return {"sql": None, "residual": [str(e)], "applied": t.applied, "notes": []}


def check_residual(text, t):
    body = strip_comments(text)
    why = []
    for rx, reason in RESIDUAL:
        if rx.search(body) and reason not in why:
            why.append(reason)
    for m in re.finditer(r"\b((?:DBMS|UTL|OWA|HTP|HTF|CTX|APEX)_?\w*)\.\w+", body, re.I):
        if not SAFE_PKG_CALLS.match(m.group(0)):
            r = f"{m.group(1).upper()} package call"
            if r not in why:
                why.append(r)
    for m in re.finditer(r"PRAGMA\s+EXCEPTION_INIT\s*\(\s*\w+\s*,\s*(-?\d+)\s*\)", body, re.I):
        if not rae_code(m.group(1)):
            why.append(f"PRAGMA EXCEPTION_INIT with Oracle error {m.group(1)} (no matching SQLSTATE)")
    pkg = t.u.get("package")
    if pkg:
        state = [v for v in (t.ctx.packages.get(pkg, {}).get("state") or []) if word(body, re.escape(v))]
        if state:
            why.append("package state (" + ", ".join(v.lower() for v in state) + ")")
    if why:
        raise Residual("; ".join(why))


# ---------------------------------------------------------------- routines
def _routine(t):
    u, ctx = t.u, t.ctx
    mk = Masked(u["source"])
    code = mk.text
    check_residual(code, t)
    t.mk = mk
    m = re.match(r"\s*(?:CREATE\s+(?:OR\s+REPLACE\s+)?)?(?:(?:NON)?EDITIONABLE\s+)?(FUNCTION|PROCEDURE)\s+([\w$#\".]+)\s*", code, I)
    if not m:
        raise Residual("can't read the routine header")
    kind = m.group(1).upper()
    i = m.end()
    params_txt = ""
    if i < len(code) and code[i] == "(":
        c = close_paren(code, i)
        params_txt, i = code[i + 1:c], c + 1
    rest = code[i:]
    ret = None
    if kind == "FUNCTION":
        mr = re.match(r"\s*RETURN\s+(.+?)\s*(?=\b(?:IS|AS|DETERMINISTIC|PIPELINED|PARALLEL_ENABLE|RESULT_CACHE|AUTHID|ACCESSIBLE)\b)", rest, I)
        if not mr:
            raise Residual("can't read the RETURN type")
        ret, rest = mr.group(1), rest[mr.end():]
    mi = re.search(r"\b(IS|AS)\b", rest, re.I)
    if not mi:
        raise Residual("can't find IS/AS")
    if re.search(r"\b(LANGUAGE|EXTERNAL)\b", rest[mi.end():mi.end() + 40], re.I):
        raise Residual("external (C / Java) routine")
    decl_body = rest[mi.end():]
    mb = re.search(r"(?<![\w$#])BEGIN(?![\w$#])", decl_body, re.I)
    if not mb:
        raise Residual("no BEGIN")
    decl, body = decl_body[:mb.start()], decl_body[mb.end():]
    me = re.search(r"\bEND\b\s*(?:[\w$#\"]+\s*)?;?\s*/?\s*$", body, re.I)
    if not me:
        raise Residual("can't find the final END")
    body = body[:me.start()]
    if re.search(r"(?<![\w$#])(FUNCTION|PROCEDURE)(?![\w$#])", strip_comments(decl), re.I):
        raise Residual("nested function/procedure (not supported by CockroachDB PL/pgSQL)")

    t.consts, t.excs = ctx.package_decls(u.get("package"))
    t.consts = dict(t.consts)
    t.excs = dict(t.excs)
    params = _params(t, params_txt)
    rtype = None
    if kind == "FUNCTION":
        rtype = map_type(strip_comments(ret), ctx, "param")
    decls = _declarations(t, decl)
    body = _body(t, body)
    returns = ""
    if kind == "FUNCTION":
        if rtype == "REFCURSOR":
            body, returns = _refcursor_to_table(t, body, decls)
        else:
            returns = f" RETURNS {rtype}"
    decl_lines = [d for d in decls if d] + t.extra_decl
    head = f"CREATE OR REPLACE {kind} {u['target_name']}({', '.join(params)}){returns} LANGUAGE plpgsql AS "
    text = (("DECLARE\n" + "\n".join("  " + d for d in decl_lines) + "\n") if decl_lines else "") + "BEGIN" + body.rstrip() + "\nEND\n"
    text = mk.unmask(text)
    q = "$$" if "$$" not in text else "$mm$"
    return head + q + "\n" + text + q


def _params(t, txt):
    out = []
    if not txt.strip():
        return out
    for p in split_top(strip_comments(txt)):
        m = re.match(r"\s*([\w$#]+)\s+(?:(IN\s+OUT|IN|OUT)\s+)?(?:NOCOPY\s+)?(.+?)\s*(?:(?::=|\bDEFAULT\b)\s*(.+?))?\s*$", p, I)
        if not m:
            raise Residual(f"can't read parameter {p.strip()}")
        name, mode, typ, dflt = m.group(1).lower(), (m.group(2) or "IN").upper(), m.group(3), m.group(4)
        ct = map_type(typ, t.ctx, "param")
        t.vars[name] = ct
        mode = {"IN": "", "OUT": "OUT ", "IN OUT": "INOUT "}[re.sub(r"\s+", " ", mode)]
        s = f"{mode}{name} {ct}"
        if dflt is not None:
            s += " DEFAULT " + _expr(t, dflt.strip())
        out.append(s)
    seen_default = False
    for p in out:                                   # CockroachDB, like PostgreSQL, needs defaults to be trailing
        if " DEFAULT " in p:
            seen_default = True
        elif seen_default and not p.startswith("OUT "):
            raise Residual("a parameter without a default follows one with a default")
    return out


def _declarations(t, decl):
    out = []
    t.cursors = {}
    for stmt in split_top(decl, ";"):
        s = stmt.strip()
        lead = re.match(r"((?:\x01\d+\x02\s*)*)", s).group(1)     # comments before the declaration
        s = s[len(lead):].strip()
        if not s:
            continue
        m = re.match(r"CURSOR\s+([\w$#]+)\s*(\((.*?)\))?\s*(?:RETURN\s+[\w$#.%]+\s*)?IS\s+(.+)$", s, I)
        if m:
            cparams = []
            if m.group(3):
                for cp in split_top(m.group(3)):
                    mm = re.match(r"\s*([\w$#]+)\s+(?:IN\s+)?(.+?)\s*(?:(?::=|\bDEFAULT\b)\s*(.+?))?\s*$", cp, I)
                    if not mm:
                        raise Residual(f"can't read cursor parameter {cp.strip()}")
                    cparams.append((mm.group(1).lower(), mm.group(3)))
            t.cursors[m.group(1).lower()] = {"params": cparams, "query": _sql(t, m.group(4).strip())}
            continue
        if re.match(r"PRAGMA\s+EXCEPTION_INIT\b", s, re.I):
            mm = re.match(r"PRAGMA\s+EXCEPTION_INIT\s*\(\s*([\w$#]+)\s*,\s*(-?\d+)\s*\)", s, re.I)
            t.excs[mm.group(1).upper()] = rae_code(mm.group(2))
            continue
        if re.match(r"PRAGMA\b", s, re.I):
            continue
        m = re.match(r"([\w$#]+)\s+EXCEPTION$", s, re.I)
        if m:
            t.excs.setdefault(m.group(1).upper(), user_exc_code(t.u.get("package") or t.u["id"], m.group(1)))
            continue
        m = re.match(r"(?:SUB)?TYPE\b", s, re.I)
        if m:
            raise Residual("PL/SQL type declaration")
        m = re.match(r"([\w$#]+)\s+(CONSTANT\s+)?(.+?)(\s+NOT\s+NULL)?\s*(?:(?::=|\bDEFAULT\b)\s*(.+))?$", s, I)
        if not m:
            raise Residual(f"can't read declaration {s[:60]}")
        name, const, typ, nn, init = m.group(1).lower(), m.group(2), m.group(3), m.group(4), m.group(5)
        ct = map_type(typ, t.ctx, "var")
        t.vars[name] = ct
        line = (lead.strip() + " " if lead.strip() else "") + f"{name} {'CONSTANT ' if const else ''}{ct}{' NOT NULL' if nn else ''}"
        if init is not None:
            line += " := " + _expr(t, init.strip())
        out.append(line + ";")
    return out


# ---------------------------------------------------------------- expressions
def _expr(t, s):
    """Expression-level rewrites (also applied to SQL inside the body)."""
    s = _inline_consts(t, s)
    s = _functions(t, s)
    s = _concat(t, s)
    s = re.sub(r"\^=|~=|¬=", "<>", s)
    s = _order_nulls(t, s)
    return s


def _inline_consts(t, s):
    pkg = t.u.get("package")
    for name, val in t.consts.items():
        pat = (r"(?<![\w$#.])(?:" + re.escape(pkg) + r"\.)?" if pkg else r"(?<![\w$#.])") + re.escape(name) + r"(?![\w$#(])"
        if re.search(pat, s, re.I):
            s = re.sub(pat, lambda _m: val if not val.startswith("'") else t.mk.add(val), s, flags=re.I)
            t.use("package constant inlined")
    return s


def _is_date(t, e):
    e = e.strip()
    if re.fullmatch(r"localtimestamp|current_timestamp|SYSDATE|SYSTIMESTAMP|CURRENT_DATE", e, re.I):
        return True
    if re.match(r"(to_timestamp|date_trunc|to_date)\s*\(", e, re.I) or re.search(r"::TIMESTAMP\s*$", e, re.I):
        return True
    return kind_of(_ident_type(t, e)) == "date"


def _is_num(t, e):
    e = e.strip()
    if re.fullmatch(r"-?\d+(\.\d+)?", e):
        return True
    return kind_of(_ident_type(t, e)) == "num"


def _ident_type(t, e):
    e = e.strip()
    while e.startswith("(") and close_paren(e, 0) == len(e) - 1:
        e = e[1:-1].strip()
    m = re.fullmatch(r"(?::?NEW|:?OLD)\s*\.\s*([\w$#]+)|\(\s*(?:NEW|OLD)\s*\)\s*\.\s*([\w$#]+)", e, re.I)
    if m and getattr(t, "table", None):
        return t.ctx.column_type(t.table, m.group(1) or m.group(2))
    if re.fullmatch(r"[\w$#]+", e):
        return t.vars.get(e.lower())
    m = re.fullmatch(r"([\w$#]+)\.([\w$#]+)", e)
    if m:
        rt = t.vars.get(m.group(1).lower())            # row variable of a table type, or a loop field
        if rt and rt.startswith(t.ctx.schema + "."):
            return t.ctx.column_type(rt.split(".", 1)[1], m.group(2))
        return t.vars.get(f"{m.group(1).lower()}__{m.group(2).lower()}")
    return None


DATE_UNITS = {"YYYY": "year", "SYYYY": "year", "YEAR": "year", "SYEAR": "year", "YYY": "year", "YY": "year", "Y": "year",
              "Q": "quarter", "MONTH": "month", "MON": "month", "MM": "month", "RM": "month", "IW": "week",
              "DDD": "day", "DD": "day", "J": "day", "HH": "hour", "HH12": "hour", "HH24": "hour", "MI": "minute"}
FMT_OK = re.compile(r"^(?:YYYY|YYY|YY|Y|RRRR|RR|MM|MONTH|MON|Month|Mon|DD|DDD|DY|DAY|Day|Dy|HH24|HH12|HH|MI|SS|FF[1-6]?|AM|PM|A\.M\.|P\.M\.|"
                    r"Q|WW|IW|D|FM|FX|TH|[\s\-/:,.;T]|\"[^\"]*\")+$", re.I)


def _date_fmt(t, lit):
    """Oracle datetime format literal -> CockroachDB one, or None when it uses a mask we don't translate."""
    if lit is None:
        return None
    v = lit[1:-1]
    if not FMT_OK.match(v):
        return None
    v = re.sub(r"RRRR", "YYYY", v, flags=re.I)
    v = re.sub(r"RR", "YY", v, flags=re.I)
    v = re.sub(r"FF[1-3]", "MS", v, flags=re.I)
    v = re.sub(r"FF[4-6]?", "US", v, flags=re.I)
    return t.mk.add("'" + v + "'")


def _functions(t, s):
    ctx = t.ctx
    if re.search(r"\bSYSDATE\b", s, re.I):
        s = re.sub(r"\bSYSDATE\b(\s*\(\s*\))?", "localtimestamp", s, flags=re.I); t.use("SYSDATE -> localtimestamp")
    if re.search(r"\bSYSTIMESTAMP\b", s, re.I):
        s = re.sub(r"\bSYSTIMESTAMP\b", "current_timestamp", s, flags=re.I); t.use("SYSTIMESTAMP -> current_timestamp")
    if re.search(r"\bCURRENT_DATE\b", s, re.I):
        s = re.sub(r"\bCURRENT_DATE\b", "localtimestamp", s, flags=re.I); t.use("CURRENT_DATE -> localtimestamp")
    if re.search(r"(?<![\w$#.:])USER(?![\w$#(.])", s):
        s = re.sub(r"(?<![\w$#.:])USER(?![\w$#(.])", "current_user", s); t.use("USER -> current_user")
    if re.search(r"\s+FROM\s+(SYS\.)?DUAL\b", s, re.I):
        def dual(m):
            nxt = re.match(r"\s*([A-Za-z_]\w*|.?)", s[m.end():]).group(1).upper()
            return "" if nxt in ("WHERE", "ORDER", "GROUP", "UNION", "MINUS", "INTERSECT", "EXCEPT", "FOR", ")", ";", "", "INTO") else m.group(0)
        s = re.sub(r"\s+FROM\s+(SYS\.)?DUAL\b", dual, s, flags=re.I); t.use("FROM DUAL dropped")
    if re.search(r"\b\w+\.(NEXTVAL|CURRVAL)\b", s, re.I):
        s = re.sub(r"\b(?:[\w$#]+\.)?([\w$#]+)\.(NEXTVAL|CURRVAL)\b", lambda m: f"{m.group(2).lower()}('{ctx.schema}.{m.group(1).lower()}')", s, flags=re.I)
        t.use("seq.NEXTVAL -> nextval('seq')")
    s = re.sub(r"\bSELECT\s+UNIQUE\b", "SELECT DISTINCT", s, flags=re.I)
    if re.search(r"\bMINUS\b", s, re.I):
        s = re.sub(r"\bMINUS\b", "EXCEPT", s, flags=re.I); t.use("MINUS -> EXCEPT")

    def nvl(a):
        t.use("NVL -> COALESCE")
        return f"COALESCE({a[0]}, {a[1]})" if len(a) == 2 else None
    s = rewrite_calls(s, "NVL", nvl)
    s = rewrite_calls(s, "NVL2", lambda a: (t.use("NVL2 -> CASE"), f"(CASE WHEN {a[0]} IS NOT NULL THEN {a[1]} ELSE {a[2]} END)")[1] if len(a) == 3 else None)

    def decode(a):
        if len(a) < 3:
            return None
        t.use("DECODE -> CASE (NULL matches NULL)")
        e, rest = a[0], a[1:]
        whens = " ".join(f"WHEN {e} IS NOT DISTINCT FROM {rest[k]} THEN {rest[k + 1]}" for k in range(0, len(rest) - 1, 2))
        return f"(CASE {whens}{' ELSE ' + rest[-1] if len(rest) % 2 else ''} END)"
    s = rewrite_calls(s, "DECODE", decode)

    def gl(fn):
        def f(a):
            t.use(f"{fn.upper()} -> NULL if any argument is NULL")
            nullable = [x for x in a if not re.fullmatch(r"-?\d+(\.\d+)?|\x01\d+\x02", x.strip())]
            if not nullable:
                return f"{fn}({', '.join(a)})"
            return f"(CASE WHEN {' OR '.join(x + ' IS NULL' for x in nullable)} THEN NULL ELSE {fn}({', '.join(a)}) END)"
        return f
    s = rewrite_calls(s, "GREATEST", gl("greatest"))
    s = rewrite_calls(s, "LEAST", gl("least"))

    def instr(a):
        if len(a) == 2 or (len(a) == 3 and a[2].strip() == "1"):
            t.use("INSTR -> strpos")
            return f"strpos({a[0]}, {a[1]})"
        raise Residual("INSTR with a start position / occurrence")
    s = rewrite_calls(s, "INSTR", instr)

    def substr(a):
        if len(a) not in (2, 3):
            return None
        t.use("SUBSTR with Oracle start/NULL rules")
        ln = f", {a[2]}" if len(a) == 3 else ""
        p = a[1].strip()
        if re.fullmatch(r"\d+", p):
            inner = f"substr({a[0]}, {max(int(p), 1)}{ln})"
        elif re.fullmatch(r"-\d+", p):
            n = int(p[1:])
            inner = f"(CASE WHEN length({a[0]}) >= {n} THEN substr({a[0]}, length({a[0]}) - {n - 1}{ln}) END)"
        else:
            inner = (f"(CASE WHEN {p} > 0 THEN substr({a[0]}, {p}{ln}) WHEN {p} = 0 THEN substr({a[0]}, 1{ln}) "
                     f"WHEN length({a[0]}) >= -({p}) THEN substr({a[0]}, length({a[0]}) + ({p}) + 1{ln}) END)")
        return f"NULLIF({inner}, '')"
    s = rewrite_calls(s, "SUBSTR", substr)

    def to_number(a):
        t.use("TO_NUMBER -> ::NUMERIC")
        if len(a) == 1:
            return f"({a[0]})::NUMERIC"
        if len(a) == 2:
            return f"to_number({a[0]}, {a[1]})"
        raise Residual("TO_NUMBER with NLS parameters")
    s = rewrite_calls(s, "TO_NUMBER", to_number)

    def to_date(a):
        if len(a) == 1:
            raise Residual("TO_DATE without a format (depends on NLS_DATE_FORMAT)")
        f = _date_fmt(t, t.mk.lit(a[1]))
        if len(a) > 2 or not f:
            raise Residual("TO_DATE with a format mask or NLS argument that isn't translated")
        t.use("TO_DATE -> to_timestamp(...)::TIMESTAMP")
        return f"to_timestamp({a[0]}, {f})::TIMESTAMP"
    s = rewrite_calls(s, "TO_DATE", to_date)
    s = rewrite_calls(s, "TO_TIMESTAMP", lambda a: to_date(a))

    def to_char(a):
        if len(a) == 1 and _num_operand(t, a[0]):
            t.use("TO_CHAR(number) -> Oracle number text")
            return _ora_num_text(a[0])
        if len(a) == 1:
            t.use("TO_CHAR(x) -> x::STRING")
            t.notes.append("TO_CHAR without a format: CockroachDB's text form of numbers and dates can differ from Oracle's NLS defaults")
            return f"({a[0]})::STRING"
        if len(a) == 2:
            lit = t.mk.lit(a[1])
            if lit is not None and re.search(r"[YMDHS]{2}|MON|DY|DAY", lit, re.I):
                f = _date_fmt(t, lit)
                if not f:
                    raise Residual("TO_CHAR date format mask that isn't translated")
                t.use("TO_CHAR date format")
                return f"to_char({a[0]}, {f})"
            return f"to_char({a[0]}, {a[1]})"
        raise Residual("TO_CHAR with NLS parameters")
    s = rewrite_calls(s, "TO_CHAR", to_char)

    def trunc(a):
        if len(a) == 2:
            lit = t.mk.lit(a[1])
            if lit is not None:
                unit = DATE_UNITS.get(lit.strip("'").upper())
                if not unit:
                    raise Residual(f"TRUNC(date, {lit})")
                t.use("TRUNC(date, fmt) -> date_trunc")
                return f"date_trunc('{unit}', {a[0]})"
            if _is_num(t, a[0]):
                return f"trunc({a[0]}, {a[1]})"
            raise Residual("TRUNC with an argument whose type isn't known")
        if len(a) == 1:
            if _is_date(t, a[0]):
                t.use("TRUNC(date) -> date_trunc('day')")
                return f"date_trunc('day', {a[0]})"
            if _is_num(t, a[0]) or re.search(r"[*/+-]|\bround\b|\babs\b", a[0], re.I):
                return f"trunc({a[0]})"
            raise Residual("TRUNC with an argument whose type isn't known (date or number)")
        return None
    s = rewrite_calls(s, "TRUNC", trunc)

    def add_months(a):
        if len(a) != 2:
            return None
        t.use("ADD_MONTHS with Oracle end-of-month rule")
        d, n = a
        eom = f"date_trunc('month', {d}) + INTERVAL '1 month' - INTERVAL '1 day'"
        return (f"(CASE WHEN date_trunc('day', {d}) = {eom} THEN date_trunc('month', {d}) + (trunc(({n})::DECIMAL)::INT8 + 1) * INTERVAL '1 month' "
                f"- INTERVAL '1 day' + ({d} - date_trunc('day', {d})) ELSE {d} + trunc(({n})::DECIMAL)::INT8 * INTERVAL '1 month' END)")
    s = rewrite_calls(s, "ADD_MONTHS", add_months)
    s = rewrite_calls(s, "LAST_DAY", lambda a: (t.use("LAST_DAY"), f"(date_trunc('month', {a[0]}) + INTERVAL '1 month' - INTERVAL '1 day' + ({a[0]} - date_trunc('day', {a[0]})))")[1] if len(a) == 1 else None)

    def regexp_like(a):
        flags = t.mk.lit(a[2]).strip("'") if len(a) == 3 and t.mk.lit(a[2]) else ""
        if len(a) > 3 or (len(a) == 3 and not t.mk.lit(a[2])) or set(flags) - set("ic"):
            raise Residual("REGEXP_LIKE match parameter")
        t.use("REGEXP_LIKE -> ~")
        op = "~*" if flags.endswith("i") else "~"
        return f"({a[0]} {op} {a[1]})"
    s = rewrite_calls(s, "REGEXP_LIKE", regexp_like)

    def regexp_replace(a):
        if len(a) == 2:
            a = a + ["NULL"]
        if len(a) != 3:
            raise Residual("REGEXP_REPLACE with position / occurrence / flags")
        t.use("REGEXP_REPLACE -> regexp_replace(..., 'g')")
        return f"COALESCE(regexp_replace({a[0]}, {a[1]}, COALESCE({a[2]}, ''), 'g'), NULL)" if a[2] == "NULL" else f"regexp_replace({a[0]}, {a[1]}, {a[2]}, 'g')"
    s = rewrite_calls(s, "REGEXP_REPLACE", regexp_replace)

    def regexp_substr(a):
        lit = t.mk.lit(a[1]) if len(a) >= 2 else None
        if len(a) != 2 or lit is None or "(" in lit:
            raise Residual("REGEXP_SUBSTR with groups / position / occurrence")
        t.use("REGEXP_SUBSTR -> substring(... FROM ...)")
        return f"NULLIF(substring({a[0]} FROM {a[1]}), '')"
    s = rewrite_calls(s, "REGEXP_SUBSTR", regexp_substr)
    s = rewrite_calls(s, "REPLACE", lambda a: f"replace({a[0]}, {a[1]}, '')" if len(a) == 2 else None)
    s = rewrite_calls(s, "BITAND", lambda a: f"({a[0]} & {a[1]})" if len(a) == 2 else None)

    def numtods(a):
        lit = t.mk.lit(a[1]) if len(a) == 2 else None
        if not lit or lit.strip("'").upper() not in ("DAY", "HOUR", "MINUTE", "SECOND"):
            raise Residual("NUMTODSINTERVAL with a non-literal unit")
        return f"({a[0]} * INTERVAL '1 {lit.strip(chr(39)).lower()}')"
    s = rewrite_calls(s, "NUMTODSINTERVAL", numtods)

    def sys_context(a):
        ns, key = (t.mk.lit(a[0]) or "").strip("'").upper(), (t.mk.lit(a[1]) or "").strip("'").upper() if len(a) > 1 else ""
        m = {"SESSION_USER": "session_user", "CURRENT_USER": "current_user", "CURRENT_SCHEMA": "current_schema()", "DB_NAME": "current_database()"}
        if ns == "USERENV" and key in m:
            return m[key]
        raise Residual(f"SYS_CONTEXT('{ns}', '{key}')")
    s = rewrite_calls(s, "SYS_CONTEXT", sys_context)

    def rnd(a):
        t.use("DBMS_RANDOM.VALUE -> random()")
        if not a:
            return "random()::NUMERIC"
        return f"({a[0]} + random()::NUMERIC * (({a[1]}) - ({a[0]})))"
    s = rewrite_calls(s, r"DBMS_RANDOM\.VALUE", rnd)
    s = re.sub(r"\bDBMS_RANDOM\.VALUE\b(?!\s*\()", "random()::NUMERIC", s, flags=re.I)

    def listagg(src):
        out, i = [], 0
        pat = re.compile(r"\bLISTAGG\s*\(", re.I)
        while True:
            m = pat.search(src, i)
            if not m:
                out.append(src[i:]); return "".join(out)
            c = close_paren(src, m.end() - 1)
            args = split_top(src[m.end():c])
            mw = re.match(r"\s*WITHIN\s+GROUP\s*\(\s*ORDER\s+BY\s+", src[c + 1:], re.I)
            if not mw:
                raise Residual("LISTAGG without WITHIN GROUP")
            o = c + 1 + mw.end()
            c2 = close_paren(src, c + 1 + src[c + 1:].index("("))
            order = src[o:c2]
            sep = args[1].strip() if len(args) > 1 else "NULL"
            t.use("LISTAGG -> string_agg")
            out.append(src[i:m.start()] + f"string_agg(({args[0].strip()})::STRING, COALESCE({sep}, '') ORDER BY {order})")
            i = c2 + 1
    if re.search(r"\bLISTAGG\b", s, re.I):
        s = listagg(s)
    s = _date_arith(t, s)
    return s


def _date_arith(t, s):
    """date +/- number -> date +/- number * INTERVAL '1 day'; date - date -> days as NUMERIC."""
    simple = r"\x01\d+\x02|\(\s*(?:NEW|OLD)\s*\)\.[\w$#]+|[\w$#]+(?:\.[\w$#]+)?(?:\s*\(\s*\))?|-?\d+(?:\.\d+)?"
    pat = re.compile(r"\s*([+-])\s*(" + simple + r")(?![\w$#(.])", re.I)
    out, i = [], 0
    for m in pat.finditer(s):
        if m.start() < i:
            continue
        ls = _left_operand(s, m.start())
        if ls is None or ls < i:
            continue
        a, op, b = s[ls:m.start()].strip(), m.group(1), m.group(2)
        rep = None
        if _is_date(t, a) and _is_num(t, b):
            rep = f"{a} {op} ({b}) * INTERVAL '1 day'"
        elif op == "-" and _is_date(t, a) and _is_date(t, b):
            rep = f"(extract(epoch FROM ({a} - {b})) / 86400)::NUMERIC"
            t.use("date - date -> days (NUMERIC)")
        elif op == "+" and _is_num(t, a) and _is_date(t, b):
            rep = f"{b} + ({a}) * INTERVAL '1 day'"
        if rep:
            t.use("date +/- days -> INTERVAL arithmetic") if "INTERVAL" in rep else None
            out.append(s[i:ls] + rep)
            i = m.end()
    out.append(s[i:])
    return "".join(out)


def _left_operand(s, k):
    """Start of the operand that ends just before s[k] (an identifier, literal, or a call / parenthesised group)."""
    j = k
    while j > 0 and s[j - 1] in " \t\n":
        j -= 1
    if j > 0 and s[j - 1] == ")":
        d, o = 0, None
        for x in range(j - 1, -1, -1):
            if s[x] == ")":
                d += 1
            elif s[x] == "(":
                d -= 1
                if d == 0:
                    o = x
                    break
        if o is None:
            return None
        w = o
        while w > 0 and (s[w - 1].isalnum() or s[w - 1] in "_$#."):
            w -= 1
        if s[w:o].upper() in KW_STOP:
            w = o
        return w
    m = re.search(r"(\x01\d+\x02|\(\s*(?:NEW|OLD)\s*\)\.[\w$#]+|[\w$#]+(?:\.[\w$#]+)?|-?\d+(?:\.\d+)?)$", s[:j], re.I)
    if not m or m.group(1).upper() in KW_STOP:
        return None
    return m.start()


def _ora_num_text(e):
    """A NUMERIC as Oracle prints it with no format: no trailing zeros after the point, no leading 0 (1000.00 -> 1000, 0.50 -> .5)."""
    return (f"regexp_replace(regexp_replace(regexp_replace(({e})::DECIMAL::STRING, '(\\.[0-9]*?)0+$', '\\1'), '\\.$', ''), "
            f"'^(-?)0\\.', '\\1.')")


def _num_operand(t, e):
    """True when e is a NUMERIC-typed variable / column (not an integer type) whose text form differs from Oracle's."""
    ty = _ident_type(t, e) or ""
    return kind_of(ty) == "num" and not ty.upper().startswith("INT") and not re.fullmatch(r"NUMERIC\(\d+,0\)", ty.upper())


def _concat(t, s):
    """a || b || c -> concat(a, b, c) (Oracle ignores NULL operands), NULLIF(..., '') unless an operand is a non-empty literal."""
    if "||" not in s:
        return s
    out, i = [], 0
    while True:
        k = s.find("||", i)
        if k < 0:
            out.append(s[i:])
            return "".join(out)
        # left operand start
        ls = _operand_start(s, k)
        if ls is None or ls < i:
            out.append(s[i:k + 2]); i = k + 2
            continue
        parts, end, ok = [s[ls:k]], k, True
        while True:
            re_ = _operand_end(s, end + 2)
            if re_ is None:
                ok = False
                break
            parts.append(s[end + 2:re_])
            nxt = re.match(r"\s*\|\|", s[re_:])
            if not nxt:
                end = re_
                break
            end = re_ + nxt.end() - 2
        if not ok or any(not p.strip() for p in parts):
            out.append(s[i:k + 2]); i = k + 2
            continue
        parts = [p.strip() for p in parts]
        parts = [_ora_num_text(p) if _num_operand(t, p) else p for p in parts]
        t.use("|| -> concat() (NULL operands ignored, as in Oracle)")
        lit = any(t.mk.lit(p) not in (None, "''") and not t.mk.lit(p).startswith(("--", "/*")) for p in parts)
        expr = f"concat({', '.join(parts)})"
        out.append(s[i:ls] + (" " if ls > 0 and s[ls - 1] not in " (\n\t" else "") + (expr if lit else f"NULLIF({expr}, '')"))
        i = end
    return s


def _operand_start(s, k):
    j, d = k - 1, 0
    while j >= 0 and s[j] in " \t\n":
        j -= 1
    start = None
    while j >= 0:
        ch = s[j]
        if ch == ")":
            d += 1
        elif ch == "(":
            if d == 0:
                break
            d -= 1
        elif d == 0:
            if ch in ",;=<>!:" or ch == "|":
                break
            if ch.isalpha() or ch == "_":
                w = j
                while w > 0 and (s[w - 1].isalnum() or s[w - 1] in "_$#"):
                    w -= 1
                if s[w:j + 1].upper() in KW_STOP:
                    break
                j = w
        start = j
        j -= 1
    if start is None:
        return None
    while start < k and s[start] in " \t\n":
        start += 1
    seg = s[start:k]
    if re.search(r"(?<![\w$#])CASE(?![\w$#])", seg, re.I) and depth_at(seg, len(seg)) == 0 and not re.search(r"\bEND\b", seg, re.I):
        return None
    return start


def _operand_end(s, k):
    j, d, n = k, 0, len(s)
    while j < n and s[j] in " \t\n":
        j += 1
    last = None
    while j < n:
        ch = s[j]
        if ch == "(":
            d += 1
        elif ch == ")":
            if d == 0:
                break
            d -= 1
        elif d == 0:
            if ch in ",;=<>!:" or s.startswith("||", j):
                break
            if ch.isalpha() or ch == "_":
                w = j
                while w + 1 < n and (s[w + 1].isalnum() or s[w + 1] in "_$#"):
                    w += 1
                tok = s[j:w + 1].upper()
                if tok in KW_STOP:
                    if tok == "CASE":
                        return None
                    break
                j = w
        last = j
        j += 1
    return None if last is None else last + 1


# ---------------------------------------------------------------- SQL rewrites: (+) joins, CONNECT BY, ROWNUM
SETOP_RX = re.compile(r"(?<![\w$#])(UNION|INTERSECT|MINUS|EXCEPT)(?![\w$#])", re.I)
CLAUSE_RX = re.compile(r"(?<![\w$#])(SELECT|INTO|FROM|WHERE|START\s+WITH|CONNECT\s+BY(?:\s+NOCYCLE)?|GROUP\s+BY|HAVING|"
                       r"ORDER\s+SIBLINGS\s+BY|ORDER\s+BY|FOR\s+UPDATE|RETURNING|LIMIT|OFFSET|FETCH|UNION|INTERSECT|MINUS|EXCEPT|SET)(?![\w$#])", re.I)
QUERY_KW = re.compile(r"(?<![\w$#])(SELECT|UPDATE|DELETE)(?![\w$#])", re.I)


def _depths(s):
    """D[k] = parenthesis depth before s[k] (D has len(s) + 1 entries)."""
    D, d = [0], 0
    for ch in s:
        d += (ch == "(") - (ch == ")")
        D.append(d)
    return D


def block_at(b, p):
    """(start, end) of the innermost SELECT / UPDATE / DELETE query block containing position p."""
    D = _depths(b)
    d = D[p]
    for L in range(d, -1, -1):
        gs = 0
        if L > 0:
            gs = next((o + 1 for o in range(p - 1, -1, -1) if b[o] == "(" and D[o] == L - 1), None)
            if gs is None:
                break
        start = None
        for m in QUERY_KW.finditer(b, gs, p):
            if D[m.start()] == L and not (m.group(1).upper() == "UPDATE" and re.search(r"\bFOR\s*$", b[:m.start()], re.I)):
                start = m.start()
        if start is None:
            continue
        end = len(b)
        for k in range(p, len(b)):
            if D[k] == L and (b[k] in ";)" or (b[k] in "UuIiMmEe" and SETOP_RX.match(b, k) and (k == 0 or not (b[k - 1].isalnum() or b[k - 1] in "_$#")))):
                end = k
                break
        return start, end
    raise Residual("can't find the query around " + b[p:p + 30].strip())


def _clauses(blk):
    """[(KEYWORD, kw_start, kw_end)] of the top-level clauses of one query block."""
    D = _depths(blk)
    out = []
    for m in CLAUSE_RX.finditer(blk):
        if D[m.start()] == 0:
            kw = re.sub(r"\s+", " ", m.group(1).upper())
            if kw == "SET" and not (out and out[0][0] == "UPDATE"):
                continue
            out.append((kw, m.start(), m.end()))
    lead = re.match(r"\s*(UPDATE|DELETE(?:\s+FROM)?)\b", blk, re.I)
    if lead:
        out.insert(0, (lead.group(1).split()[0].upper(), lead.start(1), lead.end(1)))
    return out


def _clause_text(blk, cl, kw):
    """(start, end) of the text of clause kw (after the keyword, up to the next clause), or None."""
    for k, (w, s, e) in enumerate(cl):
        if w == kw or (kw == "CONNECT BY" and w.startswith("CONNECT BY")) or (kw == "ORDER BY" and w == "ORDER SIBLINGS BY" and False):
            nxt = cl[k + 1][1] if k + 1 < len(cl) else len(blk)
            return e, nxt
    return None


def split_and(cond):
    """Top-level AND conjuncts (BETWEEN x AND y kept together); None when there is a top-level OR."""
    D = _depths(cond)
    parts, last, between = [], 0, 0
    for m in re.finditer(r"(?<![\w$#])(AND|OR|BETWEEN)(?![\w$#])", cond, re.I):
        if D[m.start()]:
            continue
        w = m.group(1).upper()
        if w == "OR":
            return None
        if w == "BETWEEN":
            between += 1
        elif between:
            between -= 1
        else:
            parts.append(cond[last:m.start()]); last = m.end()
    parts.append(cond[last:])
    return [p.strip() for p in parts if p.strip()]


def _unwrap(c):
    c = c.strip()
    while c.startswith("(") and close_paren(c, 0) == len(c) - 1:
        c = c[1:-1].strip()
    return c


def _sql(t, s):
    """The three SQL rewrites, on any text holding queries (body, cursor query)."""
    s = _outer_joins(t, s)
    s = _connect_by(t, s)
    s = _rownum(t, s)
    for rx, why in ((r"\(\s*\+\s*\)", "(+) outer join in a shape that isn't translated"), (r"(?<![\w$#.])ROWNUM(?![\w$#])", "ROWNUM"),
                    (r"(?<![\w$#])CONNECT\s+BY(?![\w$#])", "CONNECT BY")):
        if re.search(rx, s, re.I):
            raise Residual(why)
    return s


def _from_items(t, from_txt):
    """[(alias, table_or_None, text)] of a comma FROM list; Residual on ANSI joins mixed in."""
    items = []
    for it in split_top(from_txt):
        if re.search(r"(?<![\w$#])JOIN(?![\w$#])", re.sub(r"\(.*\)", "", it, flags=re.S), re.I):
            raise Residual("(+) mixed with ANSI JOIN syntax")
        it_s = it.strip()
        m = re.fullmatch(r"\((.*)\)\s*(?:AS\s+)?([\w$#]+)", it_s, re.S)
        if m:
            items.append((m.group(2).lower(), None, it_s))
            continue
        m = re.fullmatch(r"([\w$#.\"]+)(?:\s+(?:AS\s+)?([\w$#]+))?", it_s)
        if not m:
            raise Residual(f"FROM item {it_s[:40]}")
        tn = m.group(1).replace('"', "").split(".")[-1].lower()
        items.append(((m.group(2) or tn).lower(), tn, it_s))
    return items


def _refs(t, cond, items):
    """Aliases referenced by cond: qualified alias.col, or an unqualified column of exactly one FROM table."""
    aliases = {a for a, _, _ in items}
    out = set()
    for m in re.finditer(r"(?<![\w$#.])([\w$#]+)\s*\.\s*[\w$#]+", cond):
        if m.group(1).lower() in aliases:
            out.add(m.group(1).lower())
    for m in re.finditer(r"(?<![\w$#.])([\w$#]+)(?![\w$#]*\s*[.(])", cond):
        name = m.group(1).lower()
        if name.upper() in KW_STOP or name in t.vars or name in aliases or re.fullmatch(r"\d+", name) or name in ("null", "true", "false"):
            continue
        owners = [a for a, tn, _ in items if tn and name in t.ctx.columns.get(tn, {})]
        if len(owners) > 1:
            raise Residual(f"column {name} in an outer join condition is ambiguous")
        out |= set(owners)
    return out


def _outer_joins(t, b):
    """Oracle (+) joins -> ANSI: FROM a CROSS JOIN b LEFT JOIN x ON (<the (+) conditions of x>), other conditions stay in WHERE."""
    for _ in range(100):
        m = re.search(r"\(\s*\+\s*\)", b)
        if not m:
            return b
        s, e = block_at(b, m.start())
        b = b[:s] + _oj_block(t, b[s:e]) + b[e:]
    raise Residual("too many (+) joins")


def _oj_block(t, blk):
    if not re.match(r"\s*SELECT\b", blk, re.I):
        raise Residual("(+) in UPDATE / DELETE")
    cl = _clauses(blk)
    fr, wh = _clause_text(blk, cl, "FROM"), _clause_text(blk, cl, "WHERE")
    if not fr or not wh:
        raise Residual("(+) outside a WHERE clause")
    D = _depths(blk)
    for m in re.finditer(r"\(\s*\+\s*\)", blk):
        if not (wh[0] <= m.start() < wh[1]):
            raise Residual("(+) outside the WHERE clause")
    items = _from_items(t, blk[fr[0]:fr[1]])
    conj = split_and(blk[wh[0]:wh[1]])
    if conj is None:
        raise Residual("(+) with OR in the WHERE clause")
    on, deps, keep = {}, {}, []
    for c in conj:
        if not re.search(r"\(\s*\+\s*\)", c):
            keep.append(c)
            continue
        cu = _unwrap(c)
        opt = set()
        for mm in re.finditer(r"(?:([\w$#]+)\s*\.\s*)?([\w$#]+)\s*\(\s*\+\s*\)", cu):
            if mm.group(1):
                opt.add(mm.group(1).lower())
            else:
                owners = [a for a, tn, _ in items if tn and mm.group(2).lower() in t.ctx.columns.get(tn, {})]
                if len(owners) != 1:
                    raise Residual(f"can't tell which table {mm.group(2)}(+) belongs to")
                opt.add(owners[0])
        if len(opt) != 1 or not opt <= {a for a, _, _ in items}:
            raise Residual("(+) on more than one table in one condition")
        x = opt.pop()
        cond = re.sub(r"\s*\(\s*\+\s*\)", "", cu)
        on.setdefault(x, []).append(cond)
        deps.setdefault(x, set()).update(_refs(t, cond, items) - {x})
    preserved = [it for it in items if it[0] not in on]
    if not preserved:
        raise Residual("every table is outer joined")
    placed, chain, left = set(), [], list(items)
    while left:
        pick = next((it for it in left if it[0] not in on or deps[it[0]] <= placed), None)
        if pick is None or (not chain and pick[0] in on):
            raise Residual("circular (+) joins")
        if not chain:
            chain.append(pick[2])
        elif pick[0] in on:
            chain.append(f"LEFT JOIN {pick[2]} ON ({' AND '.join(on[pick[0]])})")
        else:
            chain.append(f"CROSS JOIN {pick[2]}")
        placed.add(pick[0])
        left.remove(pick)
    t.use("(+) outer join -> LEFT JOIN")
    where = (" WHERE " + " AND ".join(keep) + " ") if keep else " "
    return blk[:fr[0]] + " " + " ".join(chain) + where + blk[wh[1]:].lstrip()


def _connect_by(t, b):
    for _ in range(20):
        m = re.search(r"(?<![\w$#])CONNECT\s+BY(?![\w$#])", b, re.I)
        if not m:
            return b
        s, e = block_at(b, m.start())
        b = b[:s] + _cb_block(t, b[s:e]) + b[e:]
    raise Residual("too many CONNECT BY queries")


def _cb_block(t, blk):
    """SELECT ... FROM t START WITH s CONNECT BY [NOCYCLE] PRIOR a = b -> WITH RECURSIVE (columns listed: CockroachDB can't
    expand t.* inside a recursive CTE), in Oracle's depth-first order, stopping at cycles."""
    if not re.match(r"\s*SELECT\b", blk, re.I):
        raise Residual("CONNECT BY outside a SELECT")
    if re.search(r"\bCONNECT_BY_ISCYCLE\b", blk, re.I):
        raise Residual("CONNECT_BY_ISCYCLE")
    cl = _clauses(blk)
    kws = [w for w, _, _ in cl]
    if "FOR UPDATE" in kws or any(w in ("UNION", "INTERSECT", "MINUS", "EXCEPT") for w in kws):
        raise Residual("CONNECT BY with FOR UPDATE / a set operation")
    txt = lambda kw: (lambda r: blk[r[0]:r[1]].strip() if r else None)(_clause_text(blk, cl, kw))
    sel_r = _clause_text(blk, cl, "SELECT")
    sel = blk[sel_r[0]:sel_r[1]].strip()
    into = txt("INTO")
    frm, where, sw, cb = txt("FROM"), txt("WHERE"), txt("START WITH"), txt("CONNECT BY")
    group, having, order, sib = txt("GROUP BY"), txt("HAVING"), txt("ORDER BY"), txt("ORDER SIBLINGS BY")
    nocycle = any(w == "CONNECT BY NOCYCLE" for w in kws)
    mfrom = re.fullmatch(r"([\w$#.\"]+)(?:\s+(?:AS\s+)?([\w$#]+))?", frm or "")
    if not mfrom:
        raise Residual("CONNECT BY over a join or a subquery")
    tn = mfrom.group(1).replace('"', "").split(".")[-1].lower()
    alias = (mfrom.group(2) or tn).lower()
    t.n += 1
    if tn in ("dual",):
        return _cb_generator(t, blk, sel, into, where, sw, cb, order)
    cols = t.ctx.columns.get(tn)
    if not cols:
        raise Residual(f"CONNECT BY over {tn}: table not in the target schema")
    cte = f"_mm_h{t.n}"
    colnames = list(cols)

    def qual(cond, plain, prior=None, level=None):
        """Qualify the table's columns with plain (PRIOR ones with prior); LEVEL -> level."""
        if prior is not None:                      # marked first so the alias rewrite below can't touch them
            cond = re.sub(r"(?<![\w$#])PRIOR\s+(?:" + re.escape(alias) + r"\s*\.\s*)?([\w$#]+)", lambda m: f"\x05{m.group(1).lower()}\x06", cond, flags=re.I)
        if level:
            cond = re.sub(r"(?<![\w$#.])LEVEL(?![\w$#])", level, cond, flags=re.I)
        cond = re.sub(r"(?<![\w$#.])" + re.escape(alias) + r"\s*\.\s*([\w$#]+)", lambda m: f"{plain}.{m.group(1).lower()}", cond, flags=re.I)
        cond = re.sub(r"(?<![\w$#.\x05])([\w$#]+)(?![\w$#]*\s*[.(\x06])",
                      lambda m: f"{plain}.{m.group(1).lower()}" if m.group(1).lower() in cols and m.group(1).lower() not in t.vars else m.group(0), cond)
        return re.sub(r"\x05([\w$#]+)\x06", lambda m: f"{prior}.{m.group(1)}", cond)

    pm = re.search(r"(?<![\w$#])PRIOR\s+(?:" + re.escape(alias) + r"\s*\.\s*)?([\w$#]+)", cb, re.I)
    if not pm or pm.group(1).lower() not in cols:
        raise Residual("CONNECT BY without PRIOR on a column")
    key = pm.group(1).lower()
    join = qual(cb, "_mm_t", "_mm_h", "(_mm_h._mm_level + 1)")
    extra_a, extra_r, ctecols = [], [], {c: cols[c] for c in colnames}
    ctecols["_mm_level"], ctecols["_mm_seen"] = "INT8", "ARRAY"

    def rw(s):
        """SYS_CONNECT_BY_PATH / CONNECT_BY_ROOT / PRIOR / CONNECT_BY_ISLEAF / LEVEL in the outer clauses."""
        if not s:
            return s
        def path(a):
            sep = t.mk.lit(a[1]) if len(a) == 2 else None
            if sep is None:
                raise Residual("SYS_CONNECT_BY_PATH with a non-literal separator")
            k = len([c for c in ctecols if c.startswith("_mm_path")]) + 1
            name = f"_mm_path{k}"
            ctecols[name] = "STRING"
            extra_a.append(f"concat({a[1]}, {qual(a[0], '_mm_t')}) AS {name}")
            extra_r.append(f"concat(_mm_h.{name}, {a[1]}, {qual(a[0], '_mm_t')})")
            return name
        s = rewrite_calls(s, "SYS_CONNECT_BY_PATH", path)

        def root(m):
            c = m.group(1).lower()
            if c not in cols:
                raise Residual("CONNECT_BY_ROOT of an expression")
            name = f"_mm_root_{c}"
            if name not in ctecols:
                ctecols[name] = cols[c]
                extra_a.append(f"_mm_t.{c} AS {name}")
                extra_r.append(f"_mm_h.{name}")
            return name
        s = re.sub(r"(?<![\w$#])CONNECT_BY_ROOT\s+(?:" + re.escape(alias) + r"\s*\.\s*)?([\w$#]+)", root, s, flags=re.I)

        def prior(m):
            c = m.group(1).lower()
            name = f"_mm_prior_{c}"
            if c not in cols:
                raise Residual("PRIOR of an expression")
            if name not in ctecols:
                ctecols[name] = cols[c]
                extra_a.append(f"NULL::{cols[c]} AS {name}")
                extra_r.append(f"_mm_h.{c}")
            return name
        s = re.sub(r"(?<![\w$#])PRIOR\s+(?:" + re.escape(alias) + r"\s*\.\s*)?([\w$#]+)", prior, s, flags=re.I)
        if re.search(r"\bCONNECT_BY_ISLEAF\b", s, re.I):
            if re.search(r"(?<![\w$#.])LEVEL(?![\w$#])", cb, re.I):
                raise Residual("CONNECT_BY_ISLEAF with LEVEL in CONNECT BY")
            s = re.sub(r"\bCONNECT_BY_ISLEAF\b", f"(CASE WHEN EXISTS (SELECT 1 FROM {t.ctx.schema}.{tn} _mm_c WHERE "
                       f"{qual(cb, '_mm_c', alias)}) THEN 0 ELSE 1 END)", s, flags=re.I)
        return re.sub(r"(?<![\w$#.])LEVEL(?![\w$#])", "_mm_level", s, flags=re.I)

    items = []
    for it in split_top(sel):
        if it.strip() == "*" or re.fullmatch(r"\s*" + re.escape(alias) + r"\s*\.\s*\*\s*", it, re.I):
            items += [f"{alias}.{c}" for c in colnames]         # Oracle's * is the table's columns, not the CTE's helpers
        else:
            items.append(rw(it.strip()))
    where, group, having = rw(where), rw(group), rw(having)
    order = rw(order)
    if sib:
        sib_items = ", ".join(qual(rw(x.strip()), "_mm_t") for x in split_top(sib))
        ord_a = f"ARRAY[row_number() OVER (ORDER BY {sib_items})]"
        ord_r = f"array_append(_mm_h._mm_ord, row_number() OVER (PARTITION BY _mm_h.{key} ORDER BY {sib_items}))"
        ctecols["_mm_ord"] = "ARRAY"
        extra_a.insert(0, f"{ord_a} AS _mm_ord"); extra_r.insert(0, ord_r)
        ordcol = "_mm_ord"
    else:
        ordcol = "_mm_seen"                                     # depth-first, siblings by key: one of Oracle's valid orders
    sw_q = (" WHERE " + qual(sw, "_mm_t")) if sw else ""
    collist = ", ".join(f"_mm_t.{c}" for c in colnames)
    anchor = (f"SELECT {collist}, 1::INT8 AS _mm_level, ARRAY[_mm_t.{key}] AS _mm_seen{''.join(', ' + x for x in extra_a)} "
              f"FROM {t.ctx.schema}.{tn} _mm_t{sw_q}")
    rec = (f"SELECT {collist}, _mm_h._mm_level + 1, array_append(_mm_h._mm_seen, _mm_t.{key}){''.join(', ' + x for x in extra_r)} "
           f"FROM {t.ctx.schema}.{tn} _mm_t JOIN {cte} _mm_h ON ({join}) WHERE NOT COALESCE(_mm_t.{key} = ANY(_mm_h._mm_seen), false)")
    t.ctes[cte] = {c: ty for c, ty in ctecols.items()}
    out = f"WITH RECURSIVE {cte} AS ({anchor} UNION ALL {rec}) SELECT {', '.join(items)}"
    out += (f" INTO {into}" if into else "") + f" FROM {cte} AS {alias}"
    out += (f" WHERE {where}" if where else "") + (f" GROUP BY {group}" if group else "") + (f" HAVING {having}" if having else "")
    aggregate = re.search(r"\b(COUNT|SUM|AVG|MIN|MAX|LISTAGG|STDDEV|VARIANCE)\s*\(", sel, re.I)
    if order:
        out += f" ORDER BY {order}"
    elif not group and not aggregate:
        out += f" ORDER BY {alias}.{ordcol}"
    t.use("CONNECT BY -> WITH RECURSIVE (depth-first order, stops at cycles)")
    if not nocycle:
        t.notes.append("CONNECT BY: a cycle in the data stops the recursion at the repeated row (Oracle raises ORA-01436 unless NOCYCLE)")
    return out + " "


def _cb_generator(t, blk, sel, into, where, sw, cb, order):
    """SELECT LEVEL FROM dual CONNECT BY LEVEL <= n -> generate_series."""
    m = re.fullmatch(r"\s*LEVEL\s*(<=|<)\s*(.+?)\s*", cb or "", re.I | re.S)
    if sw or not m:
        raise Residual("CONNECT BY on DUAL other than the LEVEL <= n row generator")
    hi = f"floor(({m.group(2)})::DECIMAL)::INT8" if m.group(1) == "<=" else f"ceil(({m.group(2)})::DECIMAL)::INT8 - 1"
    lv = lambda s: re.sub(r"(?<![\w$#.])LEVEL(?![\w$#])", "_mm_level", s, flags=re.I) if s else s
    t.ctes["_mm_g"] = {"_mm_level": "INT8"}
    t.use("CONNECT BY LEVEL <= n on DUAL -> generate_series")
    return (f"SELECT {lv(sel)}" + (f" INTO {into}" if into else "") + f" FROM generate_series(1, greatest({hi}, 1)) AS _mm_g(_mm_level)"
            + (f" WHERE {lv(where)}" if where else "")
            + (f" ORDER BY {lv(order)}" if order else "" if re.search(r"\b(COUNT|SUM|AVG|MIN|MAX|LISTAGG)\s*\(", sel, re.I) else " ORDER BY _mm_level") + " ")


def _rownum(t, b):
    for _ in range(50):
        m = re.search(r"(?<![\w$#.])ROWNUM(?![\w$#])", b, re.I)
        if not m:
            return b
        s, e = block_at(b, m.start())
        b = b[:s] + _rownum_block(t, b[s:e]) + b[e:]
    raise Residual("too many ROWNUM conditions")


def _limit_of(op, v):
    v = v.strip()
    if re.fullmatch(r"\d+(\.\d+)?", v):
        x = float(v)
        n = int(x) if op == "<=" else (int(x) - 1 if x == int(x) else int(x)) if op == "<" else (1 if x == 1 else 0)
        return str(max(n, 0))
    # NULL compares false in Oracle (no rows), but LIMIT NULL means no limit: COALESCE to 0
    if op == "<=":
        return f"COALESCE(CASE WHEN ({v}) < 1 THEN 0 ELSE floor(({v})::DECIMAL) END, 0)::INT8"
    if op == "<":
        return f"COALESCE(CASE WHEN ({v}) <= 1 THEN 0 ELSE ceil(({v})::DECIMAL) - 1 END, 0)::INT8"
    raise Residual("ROWNUM = <expression>")


def _rownum_block(t, blk):
    cl = _clauses(blk)
    kws = [w for w, _, _ in cl]
    wh = _clause_text(blk, cl, "WHERE")
    pos = [m.start() for m in re.finditer(r"(?<![\w$#.])ROWNUM(?![\w$#])", blk, re.I)]
    if not wh or any(not (wh[0] <= p < wh[1]) for p in pos):
        raise Residual("ROWNUM outside the WHERE clause (row numbers in the select list have no stable order)")
    if any(w in ("UNION", "INTERSECT", "MINUS", "EXCEPT") for w in kws):
        raise Residual("ROWNUM in a query with a set operation")
    if "GROUP BY" in kws or "HAVING" in kws or re.match(r"\s*SELECT\s+(DISTINCT|UNIQUE)\b", blk, re.I):
        raise Residual("ROWNUM with GROUP BY / DISTINCT (Oracle numbers rows before grouping)")
    sel = _clause_text(blk, cl, "SELECT")
    if sel and re.search(r"\b(COUNT|SUM|AVG|MIN|MAX|LISTAGG|STDDEV|VARIANCE)\s*\(|\bOVER\s*\(", blk[sel[0]:sel[1]], re.I):
        raise Residual("ROWNUM with aggregate / analytic functions (Oracle numbers rows before aggregating)")
    if "ORDER BY" in kws:
        raise Residual("ROWNUM and ORDER BY in the same query (Oracle numbers rows before sorting)")
    conj = split_and(blk[wh[0]:wh[1]])
    if conj is None:
        raise Residual("ROWNUM with OR")
    lim, keep = None, []
    for c in conj:
        cu = _unwrap(c)
        if not re.search(r"(?<![\w$#.])ROWNUM(?![\w$#])", cu, re.I):
            keep.append(c)
            continue
        m = re.fullmatch(r"ROWNUM\s*(<=|<|=)\s*(.+)", cu, re.I | re.S) or re.fullmatch(r"(.+?)\s*(>=|>|=)\s*ROWNUM", cu, re.I | re.S)
        if not m or lim is not None:
            raise Residual("ROWNUM condition other than ROWNUM <= / < / = n")
        if m.re.pattern.startswith("ROWNUM"):
            op, v = m.group(1), m.group(2)
        else:
            op, v = {">=": "<=", ">": "<", "=": "="}[m.group(2)], m.group(1)
        if re.search(r"(?<![\w$#.])ROWNUM(?![\w$#])", v, re.I):
            raise Residual("ROWNUM on both sides")
        lim = _limit_of(op, v)
    where = (" WHERE " + " AND ".join(keep) + " ") if keep else " "
    head, tail = blk[:wh[0] - len("WHERE")].rstrip(), blk[wh[1]:]
    head = re.sub(r"(?<![\w$#])WHERE\s*$", "", head, flags=re.I).rstrip()
    # top-N: SELECT ... FROM (SELECT ... ORDER BY x) [q] WHERE ROWNUM <= n
    fr = _clause_text(blk, cl, "FROM")
    mt = re.fullmatch(r"\s*\((.*)\)\s*(?:AS\s+)?([\w$#]+)?\s*", blk[fr[0]:fr[1]], re.S) if fr else None
    t.use("ROWNUM -> LIMIT")
    if mt:
        inner = mt.group(1)
        icl = _clauses(inner)
        ob = _clause_text(inner, icl, "ORDER BY")
        if ob:
            items = split_top(inner[ob[0]:ob[1]])
            isel = _clause_text(inner, icl, "SELECT")
            outs = set()
            star = False
            for it in split_top(inner[isel[0]:isel[1]]):
                it = it.strip()
                if it == "*" or it.endswith(".*"):
                    star = True
                ma = re.search(r"([\w$#]+)\s*$", it)
                if ma:
                    outs.add(ma.group(1).lower())
            simple = []
            for it in items:
                mi = re.fullmatch(r"\s*(?:[\w$#]+\.)?([\w$#]+)(\s+(?:ASC|DESC))?(\s+NULLS\s+(?:FIRST|LAST))?\s*", it, re.I)
                if not mi or (not star and mi.group(1).lower() not in outs):
                    simple = None
                    break
                simple.append(mi.group(1) + (mi.group(2) or "") + (mi.group(3) or ""))
            if simple:
                tail_cl = _clauses(tail)
                ins = next((s0 for w, s0, _ in tail_cl if w in ("FOR UPDATE",)), len(tail.rstrip()))
                return head + where + tail[:ins].rstrip() + f" ORDER BY {', '.join(simple)} LIMIT {lim} " + tail[ins:]
            if not keep:
                t.notes.append("top-N over an ordered subquery: LIMIT moved into the subquery; the outer query's row order isn't guaranteed")
                new_inner = inner[:ob[1]].rstrip() + f" LIMIT {lim} " + inner[ob[1]:]
                return blk[:fr[0]] + blk[fr[0]:fr[1]].replace(inner, new_inner, 1) + where + tail
            raise Residual("top-N over an ordered subquery with other conditions")
    tail_cl = _clauses(tail)
    ins = next((s0 for w, s0, _ in tail_cl if w in ("FOR UPDATE", "RETURNING")), len(tail.rstrip()))
    return head + where + tail[:ins].rstrip() + f" LIMIT {lim} " + tail[ins:]


def _order_nulls(t, s):
    """ORDER BY items get Oracle's NULL placement: NULLS LAST ascending, NULLS FIRST descending (CockroachDB sorts NULL first)."""
    out, i = [], 0
    D = _depths(s)
    for m in re.finditer(r"(?<![\w$#])ORDER\s+BY(?![\w$#])", s, re.I):
        if m.start() < i:
            continue
        d, k = D[m.end()], m.end()
        stop = re.compile(r"(?<![\w$#])(LIMIT|OFFSET|FETCH|FOR|INTO|UNION|INTERSECT|MINUS|EXCEPT|ROWS|RANGE|LOOP|THEN|WHERE|GROUP|HAVING)(?![\w$#])", re.I)
        end = len(s)
        for j in range(m.end(), len(s)):
            if D[j] == d and (s[j] in ";)" or (s[j].isalpha() and stop.match(s, j) and not (s[j - 1].isalnum() or s[j - 1] in "_$#"))):
                end = j
                break
        items = split_top(s[m.end():end])
        new = []
        for it in items:
            core = it.rstrip()
            if re.search(r"\bNULLS\s+(FIRST|LAST)\s*$", core, re.I) or not core.strip():
                new.append(it)
                continue
            desc = re.search(r"\bDESC\s*$", core, re.I)
            new.append(core + (" NULLS FIRST" if desc else " NULLS LAST") + it[len(core):])
        if new != items:
            t.use("ORDER BY NULLS placement as in Oracle")
        out.append(s[i:m.end()] + ",".join(new))
        i = end
    out.append(s[i:])
    return "".join(out)


def _strip_with(q):
    """The final SELECT of a WITH query (CTE definitions removed)."""
    m = re.match(r"\s*WITH\s+(?:RECURSIVE\s+)?", q, re.I)
    if not m:
        return q
    k = m.end()
    while True:
        mm = re.match(r"\s*[\w$#]+\s*(\([^)]*\))?\s*AS\s*\(", q[k:], re.I)
        if not mm:
            return q[k:]
        c = close_paren(q, k + mm.end() - 1)
        k = c + 1
        mc = re.match(r"\s*,", q[k:])
        if not mc:
            return q[k:]
        k += mc.end()


def _has_setop(q):
    q = _strip_with(strip_comments(q))
    D = _depths(q)
    return any(D[m.start()] == 0 for m in SETOP_RX.finditer(q))


def _prepend_true(q):
    """Insert the sentinel column 'true' as the first column of the final SELECT."""
    pre_len = len(q) - len(_strip_with(q))
    body = q[pre_len:]
    body = re.sub(r"^(\s*SELECT\s+)(DISTINCT\s+|UNIQUE\s+|ALL\s+)?", lambda m: m.group(1) + (m.group(2) or "") + "true, ", body, count=1, flags=re.I)
    return q[:pre_len] + body



# ---------------------------------------------------------------- body
def _body(t, b):
    b = _exceptions(t, b)
    b = _sql(t, b)
    b = _cursor_for_loops(t, b)
    b = _explicit_cursors(t, b)
    b = _rowcount(t, b)
    b = _case_statements(t, b)
    b = _select_into_strict(t, b)
    b = re.sub(r"\bFOR\s+([\w$#]+)\s+IN\s+REVERSE\s+(.+?)\s*\.\.\s*(.+?)\s+LOOP\b",
               lambda m: (t.use("FOR ... IN REVERSE bounds swapped"), f"FOR {m.group(1)} IN REVERSE {m.group(3)}..{m.group(2)} LOOP")[1], b, flags=I)
    b = _dbms_output(t, b)
    b = _calls(t, b)
    b = _row_fields(t, b)
    b = _qualify_tables(t, b)
    b = _expr(t, b)
    if re.search(r"^\s*(COMMIT|ROLLBACK)\b", b, re.I | re.M):
        if t.u["kind"] != "procedure":
            raise Residual("COMMIT / ROLLBACK in a function")
        t.notes.append("COMMIT/ROLLBACK kept: on CockroachDB the procedure must then be called outside an explicit transaction")
    return b


def _exceptions(t, b):
    # RAISE_APPLICATION_ERROR(n, msg [, keep])
    def rae(a):
        if len(a) < 2:
            return None
        n = a[0].strip().replace(" ", "")
        if not re.fullmatch(r"-?\d+", n):
            raise Residual("RAISE_APPLICATION_ERROR with a computed error number")
        t.use("RAISE_APPLICATION_ERROR -> RAISE EXCEPTION ... USING ERRCODE")
        return f"RAISE EXCEPTION '%', {a[1]} USING ERRCODE = '{rae_code(n) or '45000'}'"
    b = rewrite_calls(b, r"(?:DBMS_STANDARD\.)?RAISE_APPLICATION_ERROR", rae)

    def raise_named(m):
        name = m.group(1).upper()
        if name in EXC_SQLSTATE:
            t.use("RAISE <predefined exception>")
            return f"RAISE EXCEPTION '{name.lower()}' USING ERRCODE = '{EXC_SQLSTATE[name]}';"
        if name in t.excs:
            t.use("user exception -> SQLSTATE")
            return f"RAISE EXCEPTION '{name.lower()}' USING ERRCODE = '{t.excs[name]}';"
        if name == "EXCEPTION":
            return m.group(0)
        raise Residual(f"RAISE {name} (exception not declared here)")
    b = re.sub(r"(?<![\w$#])RAISE\s+(?:[\w$#]+\.)?([\w$#]+)\s*;", raise_named, b, flags=re.I)

    def when(m):
        names = [n.strip().upper() for n in re.split(r"\bOR\b", m.group(1), flags=re.I)]
        outs = []
        for n in names:
            n = n.split(".")[-1]
            if n in EXC_MAP:
                outs.append(EXC_MAP[n])
            elif n in t.excs:
                outs.append(f"SQLSTATE '{t.excs[n]}'")
            else:
                raise Residual(f"exception handler for {n}")
        t.use("exception names mapped")
        return "WHEN " + " OR ".join(outs) + " THEN"
    # only handlers: WHEN <names> THEN directly after EXCEPTION or after a handler's statements
    parts = re.split(r"(?<![\w$#])(EXCEPTION)(?![\w$#])", b, flags=re.I)
    for k in range(2, len(parts), 2):
        seg = parts[k]
        # handler section ends at the END that closes its block; WHEN x THEN at depth of the section are handlers
        parts[k] = _handlers(seg, when)
    return "".join(parts)


def _handlers(seg, when):
    """Rewrite 'WHEN <names> THEN' handler heads in an exception section (until the END closing the block)."""
    out, i, d = [], 0, 0
    toks = list(re.finditer(r"(?<![\w$#])(BEGIN|END|CASE|IF|LOOP|WHEN)(?![\w$#])", seg, re.I))
    for m in toks:
        w = m.group(1).upper()
        if w in ("BEGIN", "CASE"):
            d += 1
        elif w == "END":
            nxt = re.match(r"\s*(IF|LOOP|CASE)\b", seg[m.end():], re.I)
            if nxt and nxt.group(1).upper() in ("IF", "LOOP"):
                continue
            if d == 0:
                break
            d -= 1
        elif w == "WHEN" and d == 0:
            mh = re.match(r"WHEN\s+([\w$#.\s]+?)\s+THEN\b", seg[m.start():], re.I)
            if mh:
                out.append(seg[i:m.start()])
                out.append(when(mh))
                i = m.start() + mh.end()
    out.append(seg[i:])
    return "".join(out)


def _stmt_start_ok(b, pos):
    """True when the text before pos ends a statement (a statement can start at pos)."""
    pre = b[:pos].rstrip()
    while True:
        m = re.search(r"\x01\d+\x02$", pre)
        if not m:
            break
        pre = pre[:m.start()].rstrip()
    if not pre or pre.endswith(";") or pre.endswith(">>"):
        return True
    m = re.search(r"([\w$#]+)$", pre)
    return bool(m and m.group(1).upper() in ("THEN", "ELSE", "LOOP", "BEGIN", "EXCEPTION", "DECLARE"))


# -------------------------------------------------- cursors
def _select_columns(t, query, base_alias=None):
    """[(name, type)] for the select list of query, from the target DDL; Residual when a type can't be told."""
    q = _strip_with(strip_comments(query))
    m = re.match(r"\s*\(?\s*SELECT\s+(?:DISTINCT\s+|ALL\s+|UNIQUE\s+)?", q, re.I)
    if not m:
        raise Residual("cursor query is not a plain SELECT")
    j = m.end()
    mf = None
    for mm in re.finditer(r"(?<![\w$#])FROM(?![\w$#])", q[j:], re.I):
        if depth_at(q[j:], mm.start()) == 0:
            mf = mm
            break
    if not mf:
        raise Residual("cursor query without FROM")
    items = split_top(q[j:j + mf.start()])
    from_txt = q[j + mf.end():]
    FD = _depths(from_txt)
    end = next((mm for mm in re.finditer(r"(?<![\w$#])(WHERE|GROUP|ORDER|HAVING|UNION|INTERSECT|MINUS|EXCEPT|CONNECT|START|FOR|LIMIT)(?![\w$#])",
                                         from_txt, re.I) if FD[mm.start()] == 0), None)
    tables = {}
    for tm in split_top(from_txt[:end.start()] if end else from_txt):
        md = re.fullmatch(r"\s*\((.*)\)\s*(?:AS\s+)?([\w$#]+)?\s*", tm, re.S)
        if md:                                         # derived table: its columns come from its own select list
            t.n += 1
            name = f"_mm_dq{t.n}"
            t.ctes[name] = dict(_select_columns(t, md.group(1)))
            tables[name] = name
            if md.group(2):
                tables[md.group(2).lower()] = name
            continue
        for piece in re.split(r"(?<![\w$#])(?:(?:LEFT|RIGHT|FULL|INNER|CROSS)\s+(?:OUTER\s+)?)?JOIN(?![\w$#])", tm, flags=re.I):
            piece = re.split(r"(?<![\w$#])(?:ON|USING)(?![\w$#])", piece, flags=re.I)[0]
            mt = re.match(r"\s*([\w$#.]+)(?:\s*\([^)]*\))?(?:\s+(?:AS\s+)?([\w$#]+)(?:\s*\([^)]*\))?)?\s*$", piece)
            if mt:
                tn = mt.group(1).split(".")[-1].lower()
                tables[(mt.group(2) or tn).lower()] = tn
                tables.setdefault(tn, tn)
    cols = []
    for it in items:
        it = it.strip()
        ma = re.match(r"(.+?)\s+(?:AS\s+)?([\w$#]+)$", it, re.S)
        expr, alias = (ma.group(1).strip(), ma.group(2)) if ma and not re.fullmatch(r"[\w$#]+\.[\w$#]+", it) else (it, None)
        if expr == "*" or re.fullmatch(r"[\w$#]+\.\*", expr):
            src = [expr.split(".")[0].lower()] if "." in expr else list(dict.fromkeys(tables.values()))
            for a in src:
                tn = tables.get(a, a)
                if tn in t.ctes:
                    cols += [(c, ty) for c, ty in t.ctes[tn].items() if not c.startswith("_mm_")]
                    continue
                if tn not in t.ctx.columns:
                    raise Residual(f"SELECT * from {tn}: table not in the target schema")
                cols += list(t.ctx.columns[tn].items())
            continue
        cm = re.fullmatch(r"(?:([\w$#]+)\.)?([\w$#]+)", expr)
        typ = None
        if cm:
            cands = [tables[cm.group(1).lower()]] if cm.group(1) and cm.group(1).lower() in tables else list(dict.fromkeys(tables.values()))
            for tn in cands:
                typ = coltype(t, tn, cm.group(2))
                if typ:
                    break
            if not typ and not cm.group(1):
                typ = t.vars.get(cm.group(2).lower())
            alias = alias or cm.group(2)
        else:
            typ = _infer(t, expr, tables)
        if not alias:
            raise Residual(f"select-list expression without an alias: {expr[:40]}")
        if not typ:
            raise Residual(f"type of select-list item {alias} can't be told from the target schema")
        cols.append((alias.lower(), typ))
    return cols


def coltype(t, table, col):
    """Column type from a generated CTE or the target DDL."""
    if table in t.ctes:
        return t.ctes[table].get(col.lower())
    return t.ctx.column_type(table, col)


def _infer(t, expr, tables):
    e = expr.strip()
    if re.match(r"COUNT\s*\(", e, re.I):
        return "INT8"
    if re.match(r"(SUM|AVG)\s*\(", e, re.I) or re.fullmatch(r"-?\d+(\.\d+)?", e):
        return "NUMERIC"
    m = re.match(r"(MIN|MAX|NVL|COALESCE)\s*\(\s*(?:([\w$#]+)\.)?([\w$#]+)\s*[,)]", e, re.I)
    if m:
        for tn in ([tables.get((m.group(2) or "").lower())] if m.group(2) else list(tables.values())):
            if tn and coltype(t, tn, m.group(3)):
                return coltype(t, tn, m.group(3))
    if "||" in e or re.match(r"(UPPER|LOWER|SUBSTR|TRIM|LTRIM|RTRIM|LPAD|RPAD|TO_CHAR|REPLACE|INITCAP|CONCAT)\s*\(", e, re.I) or e.startswith("\x01"):
        return "STRING"
    if re.match(r"(ROUND|TRUNC|ABS|CEIL|FLOOR|MOD|POWER|LENGTH)\s*\(", e, re.I):
        return "NUMERIC" if not re.match(r"LENGTH", e, re.I) else "INT8"
    return None


def _decl_fields(t, rec, cols):
    names = []
    for c, typ in cols:
        v = f"{rec}__{c}"
        if v not in t.vars:
            t.vars[v] = typ
            t.extra_decl.append(f"{v} {typ};")
        names.append(v)
    return names


def _subst_fields(t, body, rec, cols):
    def f(m):
        c = m.group(1).lower()
        if c not in [x for x, _ in cols]:
            raise Residual(f"{rec}.{m.group(1)}: not a column of the loop query")
        return f"{rec}__{c}"
    return re.sub(r"(?<![\w$#.])" + re.escape(rec) + r"\s*\.\s*([\w$#]+)", f, body, flags=re.I)


def _find_loop_end(b, start):
    """Index of the 'END LOOP' closing the LOOP whose body starts at start, and the index after its ';'."""
    d = 0
    for m in re.finditer(r"(?<![\w$#])(END\s+LOOP|LOOP)(?![\w$#])", b[start:], re.I):
        if m.group(1).upper() == "LOOP":
            d += 1
        else:
            if d == 0:
                e = start + m.start()
                semi = b.index(";", start + m.end())
                return e, semi + 1
            d -= 1
    raise Residual("unbalanced LOOP / END LOOP")


def _cursor_query(t, name, args):
    cur = t.cursors.get(name.lower())
    if not cur:
        return None
    q = cur["query"]
    for k, (pn, dflt) in enumerate(cur["params"]):
        val = args[k] if k < len(args) else dflt
        if val is None:
            raise Residual(f"cursor {name}: argument {pn} missing")
        q = re.sub(r"(?<![\w$#.])" + re.escape(pn) + r"(?![\w$#])", "(" + val.strip() + ")", q, flags=re.I)
    return q


def _cursor_for_loops(t, b):
    pat = re.compile(r"(?<![\w$#])FOR\s+([\w$#]+)\s+IN\s+(?!REVERSE\b)(\(|[\w$#]+\s*(?:\(|LOOP\b))", re.I)
    i = 0
    while True:
        m = pat.search(b, i)
        if not m:
            return b
        rec = m.group(1)
        j = m.start(2)
        if b[j] == "(":
            c = close_paren(b, j)
            query = b[j + 1:c].strip()
            ml = re.match(r"\s*LOOP\b", b[c + 1:], re.I)
            if not re.match(r"(SELECT|WITH)\b", query, re.I) or not ml:
                i = m.end(); continue
            loop_body_start = c + 1 + ml.end()
        else:
            mm = re.match(r"([\w$#]+)\s*(\((.*?)\))?\s*LOOP\b", b[j:], re.I | re.S)
            if not mm or mm.group(1).lower() not in t.cursors:
                if mm and re.search(r"\.\.", b[j:j + mm.end()]):
                    i = m.end(); continue
                i = m.end(); continue
            query = _cursor_query(t, mm.group(1), split_top(mm.group(3)) if mm.group(3) else [])
            loop_body_start = j + mm.end()
        if _has_setop(query):
            raise Residual("cursor loop over a UNION / INTERSECT / MINUS query")
        cols = _select_columns(t, query)
        le, after = _find_loop_end(b, loop_body_start)
        body = _subst_fields(t, b[loop_body_start:le], rec, cols)
        fields = _decl_fields(t, rec.lower(), cols)
        cur, more = t.tmp("cur"), t.tmp("more")
        t.vars[cur], t.vars[more] = "REFCURSOR", "BOOL"
        t.extra_decl += [f"{cur} REFCURSOR;", f"{more} BOOL;"]
        q = _prepend_true(query)
        new = (f"OPEN {cur} FOR {q};\n  LOOP\n    {more} := NULL;\n    FETCH {cur} INTO {more}, {', '.join(fields)};\n"
               f"    EXIT WHEN {more} IS NULL;{body}END LOOP;\n  CLOSE {cur};")
        t.use("cursor FOR loop -> explicit cursor with sentinel column")
        b = b[:m.start()] + new + b[after:]
        i = m.start() + len(new)


def _explicit_cursors(t, b):
    for name, cur in t.cursors.items():
        if not re.search(r"(?<![\w$#])" + re.escape(name) + r"(?![\w$#])", b, re.I):
            continue
        more = f"_mm_{name}_more"
        used = False
        def opn(m):
            nonlocal used
            used = True
            args = split_top(m.group(2)) if m.group(2) else []
            q = _cursor_query(t, name, args)
            return f"OPEN {name} FOR {_prepend_true(q)};"
        b = re.sub(r"(?<![\w$#])OPEN\s+" + re.escape(name) + r"\s*(\((.*?)\))?\s*;", opn, b, flags=re.I | re.S)
        if not used:
            continue
        def fetch(m):
            tgt = [x.strip() for x in split_top(m.group(1))]
            if any(x.lower() not in t.vars for x in tgt):
                raise Residual(f"FETCH {name} INTO something that isn't a declared variable")
            return f"{more} := NULL;\n    FETCH {name} INTO {more}, {', '.join(tgt)};"
        b = re.sub(r"(?<![\w$#])FETCH\s+" + re.escape(name) + r"\s+INTO\s+(.+?)\s*;", fetch, b, flags=re.I | re.S)
        b = re.sub(re.escape(name) + r"\s*%\s*NOTFOUND", f"({more} IS NULL)", b, flags=re.I)
        b = re.sub(re.escape(name) + r"\s*%\s*FOUND", f"({more} IS NOT NULL)", b, flags=re.I)
        t.vars[name] = "REFCURSOR"
        t.vars[more] = "BOOL"
        t.extra_decl += [f"{name} REFCURSOR;", f"{more} BOOL;"]
        t.use("explicit cursor -> refcursor with sentinel column (no FOUND on CockroachDB)")
    if re.search(r"%\s*(NOTFOUND|FOUND)\b", re.sub(r"\bSQL\s*%", "", b, flags=re.I), re.I):
        raise Residual("cursor attribute on a cursor that isn't translated")
    return b


def _rowcount(t, b):
    if not re.search(r"\bSQL\s*%\s*(ROWCOUNT|FOUND|NOTFOUND)\b", b, re.I):
        return b
    stmts = []
    pos = 0
    for k, ch in enumerate(b):
        if ch == ";" and depth_at(b, k) == 0:
            stmts.append((pos, k + 1)); pos = k + 1
    out, last = [], 0
    rc = t.tmp("rowcount")
    rewritten = set()
    for idx, (s0, s1) in enumerate(stmts):
        seg = b[s0:s1]
        if not re.search(r"\bSQL\s*%\s*(ROWCOUNT|FOUND|NOTFOUND)\b", seg, re.I):
            continue
        # the DML that sets SQL%: the closest earlier statement
        if idx == 0:
            raise Residual("SQL%ROWCOUNT without a preceding statement")
        p0, p1 = stmts[idx - 1]
        prev = b[p0:p1]
        mprev = re.search(r"(?<![\w$#])(UPDATE|DELETE|INSERT)(?![\w$#])", prev, re.I)
        if not mprev or not _stmt_start_ok(b, p0 + mprev.start()) or re.search(r"\bRETURNING\b", prev, re.I):
            raise Residual("SQL%ROWCOUNT / %FOUND not directly after an INSERT / UPDATE / DELETE")
        rewritten.add(idx - 1)
    if not rewritten:
        return b
    t.vars[rc] = "INT8"
    t.extra_decl.append(f"{rc} INT8;")
    for idx, (s0, s1) in enumerate(stmts):
        seg = b[s0:s1]
        if idx in rewritten:
            m = re.search(r"(?<![\w$#])(UPDATE|DELETE|INSERT)(?![\w$#])", seg, re.I)
            dml = seg[m.start():].rstrip().rstrip(";")
            seg = seg[:m.start()] + f"WITH _mm_dml AS ({dml} RETURNING 1) SELECT count(*) INTO {rc} FROM _mm_dml;"
        seg = re.sub(r"\bSQL\s*%\s*ROWCOUNT\b", rc, seg, flags=re.I)
        seg = re.sub(r"\bSQL\s*%\s*NOTFOUND\b", f"({rc} = 0)", seg, flags=re.I)
        seg = re.sub(r"\bSQL\s*%\s*FOUND\b", f"({rc} > 0)", seg, flags=re.I)
        out.append(b[last:s0] + seg)
        last = s1
    out.append(b[last:])
    t.use("SQL%ROWCOUNT -> WITH ... RETURNING count (no GET DIAGNOSTICS on CockroachDB)")
    return "".join(out)


def _case_statements(t, b):
    """CASE ... END CASE; statements -> IF / ELSIF (CockroachDB has no CASE statement)."""
    while True:
        m = None
        for mm in re.finditer(r"(?<![\w$#])CASE(?![\w$#])", b, re.I):
            if _stmt_start_ok(b, mm.start()):
                m = mm
                break
        if not m:
            return b
        # find matching END CASE
        d, k, end = 0, m.end(), None
        for tk in re.finditer(r"(?<![\w$#])(END\s+CASE|CASE|END)(?![\w$#])", b[m.end():], re.I):
            w = re.sub(r"\s+", " ", tk.group(1).upper())
            if w == "CASE":
                d += 1
            elif w == "END CASE":
                if d == 0:
                    end = m.end() + tk.start()
                    endlen = tk.end() - tk.start()
                    break
                d -= 1
            elif w == "END" and d > 0:
                d -= 1                                      # END of a CASE expression
        if end is None:
            raise Residual("unbalanced CASE statement")
        inner = b[m.end():end]
        semi = b.index(";", end + endlen)
        sel = re.match(r"\s*(.*?)\s*(?=(?<![\w$#])WHEN(?![\w$#]))", inner, re.I | re.S)
        selector = sel.group(1).strip() if sel else ""
        rest = inner[sel.end():] if sel else inner
        # split rest into WHEN ... THEN stmts / ELSE stmts at depth 0 of nested CASE/IF
        arms, cur, depth = [], None, 0
        toks = list(re.finditer(r"(?<![\w$#])(WHEN|THEN|ELSE|CASE|END\s+CASE|END\s+IF|IF|END)(?![\w$#])", rest, re.I))
        pos = 0
        state = None
        for tk in toks:
            w = re.sub(r"\s+", " ", tk.group(1).upper())
            if w in ("CASE",) or (w == "IF" and not re.search(r"END\s*$", rest[:tk.start()], re.I)):
                depth += 1; continue
            if w in ("END CASE", "END IF", "END"):
                depth -= 1 if depth > 0 else 0; continue
            if depth:
                continue
            if w == "WHEN" and state in (None, "body"):
                if cur:
                    cur["body"] = rest[pos:tk.start()]
                    arms.append(cur)
                cur, pos, state = {"cond": None}, tk.end(), "cond"
            elif w == "THEN" and state == "cond":
                cur["cond"], pos, state = rest[pos:tk.start()].strip(), tk.end(), "body"
            elif w == "ELSE" and state == "body":
                cur["body"] = rest[pos:tk.start()]
                arms.append(cur)
                cur, pos, state = {"cond": "ELSE"}, tk.end(), "body"
        if cur:
            cur["body"] = rest[pos:]
            arms.append(cur)
        if not arms:
            raise Residual("can't read CASE statement")
        lines = []
        for k2, a in enumerate(arms):
            if a["cond"] == "ELSE":
                lines.append("ELSE" + a["body"])
            else:
                cond = f"{selector} = {a['cond']}" if selector else a["cond"]     # simple CASE compares with =, as Oracle does
                lines.append(("IF " if k2 == 0 else "ELSIF ") + cond + " THEN" + a["body"])
        if arms[-1]["cond"] != "ELSE":
            lines.append("ELSE RAISE EXCEPTION 'case not found' USING ERRCODE = '20000';\n  ")
        new = "".join(lines) + "END IF;"
        t.use("CASE statement -> IF / ELSIF")
        b = b[:m.start()] + new + b[semi + 1:]


def _select_into_strict(t, b):
    out, i = [], 0
    for m in re.finditer(r"(?<![\w$#])(SELECT|WITH)(?![\w$#])", b, re.I):
        if m.start() < i or not _stmt_start_ok(b, m.start()):
            continue
        semi = b.find(";", m.end())
        stmt = b[m.start():semi if semi >= 0 else len(b)]
        base = depth_at(b, m.start())
        for mi in re.finditer(r"(?<![\w$#])INTO(?![\w$#])", stmt, re.I):
            if depth_at(stmt, mi.start()) == 0:
                if not re.match(r"\s*STRICT\b", stmt[mi.end():], re.I):
                    out.append(b[i:m.start() + mi.end()] + " STRICT")
                    i = m.start() + mi.end()
                    t.use("SELECT INTO -> SELECT INTO STRICT (NO_DATA_FOUND / TOO_MANY_ROWS as in Oracle)")
                break
    out.append(b[i:])
    return "".join(out)


def _dbms_output(t, b):
    def put(a):
        t.use("DBMS_OUTPUT -> RAISE NOTICE")
        return f"RAISE NOTICE '%', {a[0]}" if a else "RAISE NOTICE ''"
    b = rewrite_calls(b, r"DBMS_OUTPUT\.PUT(?:_LINE)?", put)
    b = re.sub(r"\bDBMS_OUTPUT\.(?:ENABLE|DISABLE|NEW_LINE)\s*(\([^;]*\))?\s*;", "NULL;", b, flags=re.I)
    return b


def _calls(t, b):
    """Calls to routines of this schema -> their target names; a procedure call statement -> CALL."""
    pkg = t.u.get("package")
    keys = sorted(t.ctx.routines, key=len, reverse=True)
    for key in keys:
        r = t.ctx.routines[key]
        if "." in key:
            p, n = key.split(".", 1)
            pats = [re.escape(p) + r"\s*\.\s*" + re.escape(n)]
            if pkg and p == pkg.upper():
                pats.append(re.escape(n))
        else:
            pats = [re.escape(key)]
        for pat in pats:
            rx = re.compile(r"(?<![\w$#.])" + pat + r"(?![\w$#])(?!\s*:=)(?!\s*\.)", re.I)
            def f(m):
                if r["kind"] == "procedure" and _stmt_start_ok(b_ref[0], m.start()):
                    rest = b_ref[0][m.end():]
                    tail = "()" if re.match(r"\s*;", rest) else ""
                    t.use("procedure call -> CALL")
                    return f"CALL {r['target']}{tail}"
                if r["kind"] == "function":
                    rest = b_ref[0][m.end():]
                    t.use("calls renamed to target routines")
                    return r["target"] + ("" if re.match(r"\s*\(", rest) else "()")
                return m.group(0)
            b_ref = [b]
            out, last = [], 0
            for m in rx.finditer(b):
                if t.vars.get(m.group(0).lower()):
                    continue                                 # a local variable with the routine's name
                out.append(b[last:m.start()] + f(m))
                last = m.end()
            out.append(b[last:])
            b = "".join(out)
    return b


def _qualify_tables(t, b):
    """Tables of the target schema referenced after FROM / JOIN / UPDATE / INTO / DELETE [FROM] -> schema.table."""
    names = sorted(t.ctx.columns, key=len, reverse=True)
    if not names:
        return b
    rx = re.compile(r"(?<![\w$#])(FROM|JOIN|UPDATE|INTO|DELETE(?:\s+FROM)?|,)(\s+)(" + "|".join(re.escape(n) for n in names) + r")(?![\w$#.(])", re.I)

    def f(m):
        if m.group(1) == ",":                          # FROM a, b: only inside a FROM list
            pre = b[:m.start()]
            last = list(re.finditer(r"(?<![\w$#])(FROM|WHERE|SELECT|SET|VALUES|ORDER|GROUP|INTO)(?![\w$#])", pre, re.I))
            if not last or last[-1].group(1).upper() != "FROM":
                return m.group(0)
        if m.group(1).upper() == "INTO" and t.vars.get(m.group(3).lower()):
            return m.group(0)                          # SELECT ... INTO a variable that has a table's name
        t.use("tables schema-qualified")
        return f"{m.group(1)}{m.group(2)}{t.ctx.schema}.{m.group(3).lower()}"
    return rx.sub(f, b)


def _row_fields(t, b):
    """r.col on a table-typed row variable -> (r).col in expressions (CockroachDB needs the parentheses)."""
    rows = [v for v, ty in t.vars.items() if ty.startswith(t.ctx.schema + ".")]
    for v in rows:
        b = re.sub(r"(?<![\w$#.(])" + re.escape(v) + r"\s*\.\s*([\w$#]+)(?!\s*:=)", lambda m: f"({v}).{m.group(1).lower()}", b, flags=re.I)
    return b


def _refcursor_to_table(t, body, decls):
    """OPEN c FOR <select>; RETURN c;  ->  RETURN QUERY <select> with RETURNS TABLE(...)."""
    m = re.fullmatch(r"\s*OPEN\s+([\w$#]+)\s+FOR\s+(.+?);\s*RETURN\s+\1\s*;\s*", body, I)
    if not m or [d for d in decls if not re.match(r"[\w$#]+ REFCURSOR;$", d)]:
        raise Residual("function returning SYS_REFCURSOR: only 'OPEN c FOR SELECT ...; RETURN c;' is translated")
    q = m.group(2)
    if _has_setop(q):
        raise Residual("REF CURSOR over a set operation")
    cols = _select_columns(t, q)
    decls.clear()
    t.use("SYS_REFCURSOR -> RETURNS TABLE + RETURN QUERY")
    t.notes.append("returns rows (RETURNS TABLE) instead of a REF CURSOR: callers read it with SELECT * FROM fn(...)")
    out = ", ".join(f"{c} {ty}" for c, ty in cols)
    return f"\n  RETURN QUERY {q};\n", f" RETURNS TABLE({out})"


# ---------------------------------------------------------------- triggers
def _trigger(t):
    u, ctx = t.u, t.ctx
    mk = Masked(u["source"])
    t.mk = mk
    code = mk.text
    check_residual(code, t)
    m = re.match(r"\s*(?:CREATE\s+(?:OR\s+REPLACE\s+)?)?(?:(?:NON)?EDITIONABLE\s+)?TRIGGER\s+([\w$#\".]+)\s+(BEFORE|AFTER|INSTEAD\s+OF|FOR)\s+(.+?)\s+ON\s+([\w$#\".]+)\s*", code, I)
    if not m:
        raise Residual("can't read the trigger header")
    timing = m.group(2).upper()
    if timing.startswith("INSTEAD"):
        raise Residual("INSTEAD OF trigger (not supported by CockroachDB)")
    if timing == "FOR" or re.search(r"\bCOMPOUND\s+TRIGGER\b", code, re.I):
        raise Residual("compound trigger")
    table = m.group(4).replace('"', "").split(".")[-1].lower()
    t.table = table
    events_txt = m.group(3)
    rest = code[m.end():]
    mref = re.match(r"REFERENCING\s+(.+?)(?=\bFOR\b|\bWHEN\b|\bDECLARE\b|\bBEGIN\b)", rest, I)
    if mref:
        for kind, alias in re.findall(r"\b(NEW|OLD)\s+AS\s+([\w$#]+)", mref.group(1), re.I):
            if alias.upper() != kind.upper():
                rest = re.sub(r"(?<![\w$#]):?" + re.escape(alias) + r"\s*\.", f":{kind.upper()}.", rest, flags=re.I)
        rest = rest[mref.end():] if mref else rest
        rest = re.sub(r"^REFERENCING\s+.+?(?=\bFOR\b|\bWHEN\b|\bDECLARE\b|\bBEGIN\b)", "", rest, flags=I)
    row = re.match(r"\s*FOR\s+EACH\s+ROW\b", rest, re.I)
    if not row:
        raise Residual("statement-level trigger (not supported by CockroachDB)")
    rest = rest[row.end():]
    when = None
    mw = re.match(r"\s*WHEN\s*\(", rest, re.I)
    if mw:
        c = close_paren(rest, mw.end() - 1)
        when = rest[mw.end():c]
        rest = rest[c + 1:]
    events, cols = [], []
    for ev in re.split(r"\bOR\b", events_txt, flags=re.I):
        ev = ev.strip()
        me = re.match(r"(INSERT|UPDATE|DELETE)(?:\s+OF\s+(.+))?$", ev, I)
        if not me:
            raise Residual(f"trigger event {ev}")
        events.append(me.group(1).upper())
        if me.group(2):
            cols += [c.strip().lower() for c in me.group(2).split(",")]
    decl, body = "", rest
    md = re.match(r"\s*DECLARE\b(.*?)(?<![\w$#])BEGIN(?![\w$#])", rest, I)
    if md:
        decl, body = md.group(1), rest[md.end():]
    else:
        mb = re.match(r"\s*BEGIN(?![\w$#])", rest, re.I)
        if not mb:
            raise Residual("trigger body is not a PL/SQL block (CALL ...)")
        body = rest[mb.end():]
    me = re.search(r"\bEND\b\s*(?:[\w$#\"]+\s*)?;?\s*/?\s*$", body, re.I)
    if not me:
        raise Residual("can't find the trigger's final END")
    body = body[:me.start()]

    # a key filled from a sequence that the schema conversion already turned into a column DEFAULT
    seqfill = re.fullmatch(r"\s*:NEW\s*\.\s*([\w$#]+)\s*:=\s*(?:[\w$#]+\.)?([\w$#]+)\.NEXTVAL\s*;\s*", strip_comments(body), re.I)
    if seqfill and re.search(re.escape(f"{table}.{seqfill.group(1).lower()}") + r"\s*\|\s*DEFAULT nextval", ctx.edit_log, re.I):
        raise Residual(f"already replaced by the schema conversion: {table}.{seqfill.group(1).lower()} DEFAULT "
                       f"nextval('{seqfill.group(2).lower()}') (nothing to migrate)")

    if re.search(r"\b(INSERTING|UPDATING|DELETING)\b", body, re.I):
        body = re.sub(r"\bINSERTING\b", "(TG_OP = 'INSERT')", body, flags=re.I)
        body = re.sub(r"\bUPDATING\b", "(TG_OP = 'UPDATE')", body, flags=re.I)
        body = re.sub(r"\bDELETING\b", "(TG_OP = 'DELETE')", body, flags=re.I)
        t.use("INSERTING/UPDATING/DELETING -> TG_OP")
    # :NEW.col := x stays an assignment; reads become (NEW).col
    body = re.sub(r":(NEW|OLD)\s*\.\s*([\w$#]+)(?=\s*:=)", lambda mm: f"{mm.group(1).upper()}.{mm.group(2).lower()}", body, flags=re.I)
    body = re.sub(r":(NEW|OLD)\s*\.\s*([\w$#]+)", lambda mm: f"({mm.group(1).upper()}).{mm.group(2).lower()}", body, flags=re.I)
    if re.search(r":(NEW|OLD)\b", body, re.I):
        raise Residual(":NEW / :OLD used as a whole row")
    t.excs = {}
    t.consts = {}
    decls = _declarations(t, decl)
    if re.search(r"(?<![\w$#])RETURN\s*;", body, re.I):
        raise Residual("RETURN inside a trigger body")
    body = _body(t, body)
    ret = ("IF TG_OP = 'DELETE' THEN RETURN OLD; END IF;\n  RETURN NEW;" if timing == "BEFORE" else "RETURN NULL;")
    if cols and "UPDATE" in events:
        guard = " OR ".join(f"(OLD).{c} IS DISTINCT FROM (NEW).{c}" for c in cols)
        body = f"\n  IF TG_OP = 'UPDATE' AND NOT ({guard}) THEN\n    {ret.replace(chr(10) + '  ', ' ')}\n  END IF;\n  BEGIN{body}END;\n"
        t.use("UPDATE OF columns -> guard in the trigger function")
        t.notes.append(f"UPDATE OF {', '.join(cols)}: CockroachDB triggers have no column list, so the function returns early unless one of "
                       f"these columns changed; Oracle also fires when a listed column is SET to its current value")
    else:
        body = f"\n  BEGIN{body}END;\n"
    if when is not None:
        when = re.sub(r"(?<![\w$#.:])(NEW|OLD)\s*\.\s*([\w$#]+)", lambda mm: f"({mm.group(1).upper()}).{mm.group(2).lower()}", when, flags=re.I)
        when = _expr(t, when)
    fn = u["target_name"]
    decl_lines = [d for d in decls if d] + t.extra_decl
    text = ("DECLARE\n" + "\n".join("  " + d for d in decl_lines) + "\n" if decl_lines else "") + "BEGIN" + body + "  " + ret + "\nEND\n"
    text = mk.unmask(text)
    q = "$$" if "$$" not in text else "$mm$"
    tname = re.sub(r"_fn$", "", fn.split(".")[-1])
    trig = (f"CREATE OR REPLACE TRIGGER {tname} {timing} {' OR '.join(dict.fromkeys(events))} ON {ctx.schema}.{table} FOR EACH ROW"
            + (f" WHEN ({mk.unmask(when)})" if when else "") + f" EXECUTE FUNCTION {fn}()")
    t.use("trigger -> trigger function + CREATE TRIGGER")
    return f"CREATE OR REPLACE FUNCTION {fn}() RETURNS TRIGGER LANGUAGE plpgsql AS {q}\n{text}{q};\n{trig}"


# ------------------------------------------------------------------ ora2pg-style cost estimate
# ora2pg scores each routine as 2 (test) + 1 per 1000 characters + weighted counts of constructs that need work, at 5 minutes per
# unit. Same model here, re-weighted for CockroachDB: what has no CockroachDB equivalent (dynamic SQL, package state,
# autonomous transactions, collections, error variables) weighs more than in ora2pg, rewrites that are mechanical here weigh less.
COST = [
    ("dynamic SQL", r"\bEXECUTE\s+IMMEDIATE\b|\bDBMS_SQL\b", 6),
    ("autonomous transaction", r"\bAUTONOMOUS_TRANSACTION\b", 8),
    ("WHEN OTHERS", r"\bWHEN\s+OTHERS\b", 3),
    ("SQLCODE / SQLERRM", r"\bSQLCODE\b|\bSQLERRM\b", 3),
    ("bare RAISE", r"\bRAISE\s*;", 2),
    ("BULK COLLECT", r"\bBULK\s+COLLECT\b", 5),
    ("FORALL", r"\bFORALL\b", 4),
    ("collection type", r"\bIS\s+(TABLE|VARRAY)\s+OF\b|\bIS\s+RECORD\b", 4),
    ("CONNECT BY", r"\bCONNECT\s+BY\b", 3),
    ("(+) outer join", r"\(\s*\+\s*\)", 2),
    ("MERGE", r"\bMERGE\s+INTO\b", 3),
    ("DBMS_ / UTL_ package", r"\b(?!DBMS_OUTPUT\b|DBMS_RANDOM\b)(DBMS|UTL)_\w+\.", 3),
    ("database link", r"\b\w+@\w+", 3),
    ("GOTO", r"\bGOTO\b", 2),
    ("ROWID", r"\bU?ROWID\b", 2),
    ("XML / JSON", r"\bXMLTYPE\b|\bXMLELEMENT\b|\bIS\s+(NOT\s+)?JSON\b|\bJSON_\w+", 3),
    ("PIPE ROW", r"\bPIPE\s+ROW\b", 2),
    ("SAVEPOINT", r"\bSAVEPOINT\b", 2),
    ("COMMIT / ROLLBACK", r"^\s*(COMMIT|ROLLBACK)\b", 1),
    ("REF CURSOR", r"\bSYS_REFCURSOR\b|\bREF\s+CURSOR\b", 1),
    ("cursor", r"\bCURSOR\s+\w+", 1),
    ("%NOTFOUND / %ROWCOUNT", r"%\s*(NOTFOUND|FOUND|ROWCOUNT|ISOPEN)\b", 1),
    ("ROWNUM", r"\bROWNUM\b", 1),
    ("MONTHS_BETWEEN / NEXT_DAY", r"\bMONTHS_BETWEEN\b|\bNEXT_DAY\b", 1),
    ("REGEXP_INSTR / SUBSTR / COUNT", r"\bREGEXP_(INSTR|SUBSTR|COUNT)\b", 1),
    ("TO_DATE / TO_CHAR / TRUNC / ADD_MONTHS", r"\b(TO_DATE|TO_CHAR|TRUNC|ADD_MONTHS|LAST_DAY)\s*\(", 0.1),
    ("concatenation", r"\|\|", 0.1),
]
COST = [(k, re.compile(p, re.I | re.M), w) for k, p, w in COST]
UNIT_MINUTES = 5          # ora2pg's COST_UNIT_VALUE
DAY_MINUTES = 420         # a 7-hour day, as in ora2pg


def estimate(text, kind="function", package_state=False):
    body = strip_comments(Masked(text).text)
    detail = {"test": 2, "size": max(1, len(text) // 1000)}
    for key, rx, w in COST:
        n = len(rx.findall(body))
        if n:
            detail[key] = round(n * w, 1)
    if package_state:
        detail["package state"] = 6
    if kind == "trigger":
        detail["trigger"] = 1
    return {"units": round(sum(detail.values()), 1), "detail": detail}


def level(units):
    """ora2pg's migration level for a set of units: A (mechanical), B (code needs rewriting), C (B and more than 5 days).
    units: [{"kind", "cost": {"units", "detail"}}]."""
    total = round(sum(u["cost"]["units"] for u in units), 1)
    days = max(1, -(-int(total * UNIT_MINUTES) // DAY_MINUTES)) if total else 0
    coded = any(set(u["cost"]["detail"]) - {"test", "size", "trigger"} for u in units)
    lvl = "A" if not coded else ("C" if days > 5 else "B")
    return {"units": total, "days": days, "level": f"{lvl}-{days}", "minutes_per_unit": UNIT_MINUTES}

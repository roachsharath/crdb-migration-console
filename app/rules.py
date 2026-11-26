"""Oracle -> CockroachDB application-SQL rules: what each construct means on CockroachDB,
how hard it is to change (easy / medium / hard), and a deterministic rewrite where one is safe.

  easy    the rewrite below is mechanical and safe; auto-converted, a human only reviews
  medium  semantics differ; converted by AI (or a template) and then *proven* on both databases
  hard    needs redesign (often moved into the application); AI drafts, an engineer decides

Each rule: id, cls, title, pattern (regex, case-insensitive, applied to one SQL statement),
fix (what to do), and optionally rewrite(sql) -> sql for easy rules.
"""
import re

I = re.IGNORECASE | re.DOTALL


def _args(s, start):
    """Split the argument list of a call whose '(' is at s[start]; return (args, end_index)."""
    depth, cur, args, q = 0, [], [], False
    for k in range(start, len(s)):
        ch = s[k]
        if ch == "'" and (k == 0 or s[k - 1] != "\\"):
            q = not q
        if not q:
            if ch == "(":
                depth += 1
                if depth == 1:
                    continue
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    args.append("".join(cur).strip())
                    return args, k
            elif ch == "," and depth == 1:
                args.append("".join(cur).strip()); cur = []
                continue
        cur.append(ch)
    return None, None


def _rewrite_calls(sql, name, fn):
    """Replace every NAME(args...) call using fn(args) -> str|None (None = leave as is)."""
    out, i = [], 0
    pat = re.compile(r"\b" + name + r"\s*\(", re.I)
    while True:
        m = pat.search(sql, i)
        if not m:
            out.append(sql[i:]); break
        args, end = _args(sql, m.end() - 1)
        rep = fn(args) if args is not None else None
        if rep is None:
            out.append(sql[i:m.end()]); i = m.end(); continue
        out.append(sql[i:m.start()]); out.append(rep); i = end + 1
    return "".join(out)


def rw_decode(sql):
    def f(a):
        if len(a) < 3 or any(x.strip().upper() == "NULL" for x in a[1::2][: (len(a) - 1) // 2]):
            return None   # DECODE treats NULL = NULL as a match; CASE doesn't: leave for the medium rule
        expr, rest = a[0], a[1:]
        parts = [f"WHEN {rest[k]} THEN {rest[k + 1]}" for k in range(0, len(rest) - 1, 2)]
        default = f" ELSE {rest[-1]}" if len(rest) % 2 else ""
        return f"CASE {expr} {' '.join(parts)}{default} END"
    return _rewrite_calls(sql, "DECODE", f)


def rw_nvl2(sql):
    return _rewrite_calls(sql, "NVL2", lambda a: f"CASE WHEN {a[0]} IS NOT NULL THEN {a[1]} ELSE {a[2]} END" if len(a) == 3 else None)


def rw_rownum(sql):
    # only the simple, safe form: WHERE ROWNUM <= n / < n, no ORDER BY, no sub-select (Oracle applies ROWNUM before ORDER BY)
    if re.search(r"\bORDER\s+BY\b", sql, re.I) or len(re.findall(r"\bSELECT\b", sql, re.I)) > 1:
        return sql
    m = re.search(r"\bROWNUM\s*(<=|<)\s*(\d+)", sql, re.I)
    if not m:
        return sql
    n = int(m.group(2)) - (1 if m.group(1) == "<" else 0)
    s = sql[:m.start()] + "TRUE" + sql[m.end():]
    s = re.sub(r"\bWHERE\s+TRUE\s+AND\s+", "WHERE ", s, flags=re.I)
    s = re.sub(r"\s+AND\s+TRUE\b", "", s, flags=re.I)
    s = re.sub(r"\s+WHERE\s+TRUE\b", "", s, flags=re.I)
    return s.rstrip().rstrip(";") + f" LIMIT {n}"


_AFTER_DUAL_OK = {"WHERE", "ORDER", "GROUP", "CONNECT", "START", "UNION", "MINUS", "INTERSECT", "EXCEPT", "FOR", "FETCH", "OFFSET", "LIMIT", ")", ";", ""}


def rw_dual(sql):
    """Drop FROM DUAL unless DUAL has an alias that the query uses (FROM dual d ... d.dummy)."""
    def f(m):
        nxt = sql[m.end():].lstrip()
        tok = re.match(r"[A-Za-z_]\w*|.?", nxt).group(0).upper()
        if tok not in _AFTER_DUAL_OK:
            return m.group(0)        # an alias follows: leave it for the medium path
        return ""
    return re.sub(r"\s+FROM\s+(SYS\.)?DUAL\b", f, sql, flags=re.I)


RULES = [
    # ---------------- easy: mechanical, auto-converted
    dict(id="E01", cls="easy", title="NVL()", pattern=r"\bNVL\s*\(", fix="COALESCE()",
         rewrite=lambda s: re.sub(r"\bNVL\s*\(", "COALESCE(", s, flags=re.I)),
    dict(id="E02", cls="easy", title="NVL2()", pattern=r"\bNVL2\s*\(", fix="CASE WHEN x IS NOT NULL THEN a ELSE b END", rewrite=rw_nvl2),
    dict(id="E03", cls="easy", title="SYSDATE", pattern=r"\bSYSDATE\b", fix="localtimestamp (Oracle SYSDATE has no time zone)",
         rewrite=lambda s: re.sub(r"\bSYSDATE\b", "localtimestamp", s, flags=re.I)),
    dict(id="E04", cls="easy", title="SYSTIMESTAMP", pattern=r"\bSYSTIMESTAMP\b", fix="current_timestamp",
         rewrite=lambda s: re.sub(r"\bSYSTIMESTAMP\b", "current_timestamp", s, flags=re.I)),
    dict(id="E05", cls="easy", title="FROM DUAL", pattern=r"\bFROM\s+(SYS\.)?DUAL\b", fix="drop it: CockroachDB allows SELECT without FROM",
         rewrite=lambda s: rw_dual(s)),
    dict(id="E06", cls="easy", title="sequence.NEXTVAL / CURRVAL", pattern=r"\b\w+\.(NEXTVAL|CURRVAL)\b", fix="nextval('seq') / currval('seq')",
         rewrite=lambda s: re.sub(r"\b(?:(\w+)\.)?(\w+)\.(NEXTVAL|CURRVAL)\b",
                                  lambda m: f"{m.group(3).lower()}('{(m.group(1) + '.' if m.group(1) else '').lower()}{m.group(2).lower()}')", s, flags=re.I)),
    dict(id="E07", cls="easy", title="DECODE()", pattern=r"\bDECODE\s*\(", fix="CASE expr WHEN ... THEN ... ELSE ... END", rewrite=rw_decode),
    dict(id="E08", cls="easy", title="optimizer hints", pattern=r"/\*\+.*?\*/", fix="remove (CockroachDB uses its own hints, e.g. table@index)",
         rewrite=lambda s: re.sub(r"/\*\+.*?\*/\s*", "", s, flags=re.S)),
    dict(id="E09", cls="easy", title="MINUS", pattern=r"\bMINUS\b", fix="EXCEPT",
         rewrite=lambda s: re.sub(r"\bMINUS\b", "EXCEPT", s, flags=re.I)),
    dict(id="E10", cls="easy", title="ROWNUM <= n (no ORDER BY)", pattern=r"\bROWNUM\s*<=?\s*\d+", fix="LIMIT n", rewrite=rw_rownum,
         only_if=lambda s: not re.search(r"\bORDER\s+BY\b", s, re.I) and len(re.findall(r"\bSELECT\b", s, re.I)) == 1),
    dict(id="E11", cls="easy", title="LENGTHB / SUBSTRB", pattern=r"\b(LENGTHB|SUBSTRB)\s*\(", fix="octet_length() / substring on bytes",
         rewrite=lambda s: re.sub(r"\bLENGTHB\s*\(", "octet_length(", s, flags=re.I)),

    dict(id="E13", cls="easy", title="RAWTOHEX / HEXTORAW", pattern=r"\b(RAWTOHEX|HEXTORAW)\s*\(", fix="upper(encode(x, 'hex')) / decode(x, 'hex')",
         rewrite=lambda s: _rewrite_calls(_rewrite_calls(s, "RAWTOHEX", lambda a: f"upper(encode({a[0]}, 'hex'))" if len(a) == 1 else None),
                                          "HEXTORAW", lambda a: f"decode({a[0]}, 'hex')" if len(a) == 1 else None)),

    dict(id="E12", cls="easy", title="LOB helpers (TO_CLOB / EMPTY_CLOB / EMPTY_BLOB)", pattern=r"\b(TO_N?CLOB|EMPTY_N?CLOB|EMPTY_BLOB)\s*\(",
         fix="x::STRING / '' / ''::BYTES",
         rewrite=lambda s: re.sub(r"\bEMPTY_BLOB\s*\(\s*\)", "''::BYTES", re.sub(r"\bEMPTY_N?CLOB\s*\(\s*\)", "''",
                                  _rewrite_calls(s, "TO_N?CLOB", lambda a: f"({a[0]})::STRING" if len(a) == 1 else None)), flags=re.I)),

    # ---------------- medium: semantics differ; AI/template conversion, then proven on both databases
    dict(id="M19", cls="medium", title="Oracle session context (SYS_CONTEXT / USERENV / SYS_GUID)", pattern=r"\b(SYS_CONTEXT|USERENV|SYS_GUID|ORA_\w+)\s*\(",
         fix="current_user / current_database() / inet_server_addr() / gen_random_uuid(); application context moves to session variables"),
    dict(id="M01", cls="medium", title="(+) outer join", pattern=r"\(\s*\+\s*\)", fix="rewrite as ANSI LEFT/RIGHT JOIN"),
    dict(id="M02", cls="medium", title="CONNECT BY hierarchy", pattern=r"\bCONNECT\s+BY\b|\bSTART\s+WITH\b|\bSYS_CONNECT_BY_PATH\b|\bCONNECT_BY_ROOT\b",
         fix="WITH RECURSIVE common table expression"),
    dict(id="M03", cls="medium", title="MERGE INTO", pattern=r"\bMERGE\s+INTO\b", fix="INSERT ... ON CONFLICT DO UPDATE (or UPSERT)"),
    dict(id="M04", cls="medium", title="RETURNING ... INTO", pattern=r"\bRETURNING\b.+\bINTO\b", fix="RETURNING (read the result set)"),
    dict(id="M05", cls="medium", title="ROWNUM with ORDER BY / paging", pattern=r"\bROWNUM\b", fix="LIMIT/OFFSET or row_number() OVER (...)",
         only_if=lambda s: bool(re.search(r"\bORDER\s+BY\b", s, re.I)) or len(re.findall(r"\bSELECT\b", s, re.I)) > 1 or not re.search(r"\bROWNUM\s*<=?\s*\d+", s, re.I)),
    dict(id="M06", cls="medium", title="Oracle date formats", pattern=r"\bTO_(DATE|TIMESTAMP)\s*\(|\bTO_CHAR\s*\([^)]*'[^']*(YYYY|MON|HH24|DD)", fix="check format masks (to_timestamp/to_char masks differ)"),
    dict(id="M07", cls="medium", title="date arithmetic", pattern=r"\b(ADD_MONTHS|MONTHS_BETWEEN|LAST_DAY|NEXT_DAY)\s*\(|\b(SYSDATE|SYSTIMESTAMP)\s*[-+]\s*\d", fix="interval arithmetic"),
    dict(id="M08", cls="medium", title="TRUNC() of a date", pattern=r"\bTRUNC\s*\(", fix="date_trunc('day', x) for dates; trunc() for numbers"),
    dict(id="M09", cls="medium", title="empty string compared", pattern=r"(=|<>|!=)\s*''", fix="Oracle treats '' as NULL: use IS NULL / IS NOT NULL"),
    dict(id="M10", cls="medium", title="LISTAGG", pattern=r"\bLISTAGG\s*\(", fix="string_agg(x, sep ORDER BY ...)"),
    dict(id="M11", cls="medium", title="regex / INSTR", pattern=r"\bREGEXP_(LIKE|SUBSTR|INSTR|REPLACE|COUNT)\s*\(|\bINSTR\s*\(", fix="~ / regexp_*() / strpos()"),
    dict(id="M12", cls="medium", title="PIVOT / UNPIVOT", pattern=r"\b(UN)?PIVOT\s*\(", fix="CASE aggregation / LATERAL VALUES"),
    dict(id="M13", cls="medium", title="KEEP (DENSE_RANK FIRST/LAST)", pattern=r"\bKEEP\s*\(\s*DENSE_RANK", fix="window functions with first_value/last_value"),
    dict(id="M14", cls="medium", title="stored procedure call from the app", pattern=r"\{\s*\??=?\s*call\b|^\s*CALL\s+\w|^\s*BEGIN\b(?!\s+TRANSACTION)", fix="call the converted procedure/UDF, or move the logic into the app"),
    dict(id="M15", cls="medium", title="REF CURSOR / SYS_REFCURSOR", pattern=r"\bSYS_REFCURSOR\b|\bREF\s+CURSOR\b", fix="return a result set (UDF RETURNS SETOF / query)"),
    dict(id="M16", cls="medium", title="ROWID", pattern=r"\bROWID\b", fix="use the primary key"),
    dict(id="M17", cls="medium", title="bulk PL/SQL (BULK COLLECT / FORALL)", pattern=r"\bBULK\s+COLLECT\b|\bFORALL\b", fix="set-based SQL or batched statements"),
    dict(id="M18", cls="medium", title="Oracle collection / TABLE() unnesting", pattern=r"\bTABLE\s*\(\s*CAST\b|\bMULTISET\b|\bMEMBER\s+OF\b", fix="arrays + unnest()"),

    dict(id="M20", cls="medium", title="Oracle SQL/JSON functions", pattern=r"\bJSON_(VALUE|QUERY|EXISTS|TABLE|TEXTCONTAINS|SERIALIZE|TRANSFORM|MERGEPATCH)\s*\(|\bIS\s+(NOT\s+)?JSON\b|\bPRETTY\b",
         fix="JSONB operators (->, ->>, @>, jsonb_path_*) and json functions"),
    dict(id="M21", cls="medium", title="Oracle dictionary / dynamic views", pattern=r"\b(V\$|GV\$)\w+|\b(DBA|ALL|USER)_(TABLES|TAB_COLUMNS|TAB_COLS|OBJECTS|INDEXES|IND_COLUMNS|CONSTRAINTS|CONS_COLUMNS|USERS|SEQUENCES|VIEWS|SOURCE|SEGMENTS|TRIGGERS|PROCEDURES|SYNONYMS|DEPENDENCIES|ERRORS|TAB_PRIVS|ROLE_PRIVS|SYS_PRIVS|JOBS|SCHEDULER_JOBS|LOBS|PART_TABLES|TAB_PARTITIONS|MVIEWS|TYPES|DIRECTORIES|DB_LINKS|QUEUES|EXTERNAL_TABLES|ARGUMENTS|TAB_STATISTICS|TAB_COMMENTS|COL_COMMENTS|TABLESPACES|DATA_FILES)\b",
         fix="pg_catalog / information_schema / SHOW statements (monitoring code)"),
    dict(id="M22", cls="medium", title="identifiers with # or $", pattern=r"\b[A-Za-z_]\w*[#$]\w*\b", fix="quote or rename (statistic# -> \"statistic#\")",
         only_if=lambda s: not re.search(r"\b(V|GV)\$", s, re.I)),
    dict(id="M23", cls="medium", title="Oracle DUMP() / vector functions", pattern=r"\bDUMP\s*\(|\bVECTOR_(DISTANCE|EMBEDDING|DIMENSION_COUNT)\s*\(|\bTO_VECTOR\s*\(",
         fix="encode()/length() for DUMP; CockroachDB VECTOR type with <-> / <=> operators"),

    # ---------------- hard: redesign
    dict(id="H09", cls="hard", title="Oracle Machine Learning in SQL", pattern=r"\bPREDICTION(_PROBABILITY|_DETAILS|_COST|_SET|_BOUNDS)?\s*\(|\bCLUSTER_(ID|PROBABILITY|SET|DETAILS)\s*\(|\bFEATURE_(ID|VALUE|SET|DETAILS)\s*\(",
         fix="score in the application or an ML service; no in-database equivalent"),
    dict(id="H01", cls="hard", title="database link", pattern=r"\b\w+@\w+(\.\w+)*\b(?!\.\w+\s*\()", fix="no DB links: integrate in the app or via changefeeds",
         only_if=lambda s: bool(re.search(r"\bFROM\b|\bINTO\b|\bUPDATE\b", s, re.I)) and not re.search(r"\w+@\w+\.(com|org|net|io)\b", s, re.I)),
    dict(id="H02", cls="hard", title="Oracle packages (DBMS_* / UTL_*)", pattern=r"\b(DBMS_(?!OUTPUT)\w+|UTL_\w+)\.", fix="replace with app code or CockroachDB features (TTL, changefeeds, cron)"),
    dict(id="H03", cls="hard", title="autonomous transaction", pattern=r"\bAUTONOMOUS_TRANSACTION\b", fix="separate transaction in the app"),
    dict(id="H04", cls="hard", title="dynamic SQL in PL/SQL", pattern=r"\bEXECUTE\s+IMMEDIATE\b|\bDBMS_SQL\b", fix="build SQL in the app, or PL/pgSQL EXECUTE (limited)"),
    dict(id="H05", cls="hard", title="XML DB", pattern=r"\bXMLTYPE\b|\bXMLQUERY\b|\bXMLTABLE\b|\bEXTRACTVALUE\b|\bXMLELEMENT\b|\bXMLAGG\b", fix="store as STRING/JSONB; XML handling in the app"),
    dict(id="H06", cls="hard", title="Oracle Text / Spatial", pattern=r"\bCONTAINS\s*\(\s*\w+\s*,|\bSDO_\w+|\bMATCHES\s*\(|\bCATSEARCH\s*\(|\bSCORE\s*\(\s*\d+\s*\)", fix="full-text (tsvector) / spatial types with different functions"),
    dict(id="H07", cls="hard", title="Oracle objects / PL/SQL types in SQL", pattern=r"\bCREATE\s+(OR\s+REPLACE\s+)?TYPE\b|\bTREAT\s*\(", fix="flatten to columns or JSONB"),
    dict(id="H08", cls="hard", title="Advanced Queuing", pattern=r"\bDBMS_AQ\w*\b", fix="changefeed to Kafka / queue service"),
]
for r in RULES:
    r["rx"] = re.compile(r["pattern"], I | re.MULTILINE)

# application / driver level findings (whole files, not single statements)
CODE_RULES = [
    dict(id="A01", cls="easy", title="Oracle JDBC URL", pattern=r"jdbc:oracle:(thin|oci)", fix="jdbc:postgresql://host:26257/db?sslmode=verify-full"),
    dict(id="A02", cls="easy", title="Oracle JDBC driver dependency", pattern=r"ojdbc\d+|oracle\.jdbc\.(driver\.)?OracleDriver", fix="PostgreSQL JDBC driver (org.postgresql:postgresql)"),
    dict(id="A03", cls="medium", title="Oracle-specific JDBC API", pattern=r"\boracle\.(jdbc|sql)\.\w+|OracleTypes\.|OraclePreparedStatement|OracleConnection|OracleResultSet|\bSTRUCT\b|oracle\.sql\.ARRAY",
         fix="standard JDBC (java.sql) equivalents"),
    dict(id="A04", cls="easy", title="Hibernate/JPA Oracle dialect", pattern=r"Oracle\d*[a-z]*Dialect", fix="CockroachDialect"),
    dict(id="A05", cls="medium", title="Python Oracle driver", pattern=r"^\s*(import|from)\s+(cx_Oracle|oracledb)\b", fix="psycopg (CockroachDB speaks the PostgreSQL protocol); bind style :name -> %(name)s"),
    dict(id="A06", cls="medium", title=".NET Oracle provider", pattern=r"Oracle\.(ManagedDataAccess|DataAccess)", fix="Npgsql"),
    dict(id="A07", cls="medium", title="Node.js Oracle driver", pattern=r"require\(\s*['\"]oracledb['\"]\s*\)|from\s+['\"]oracledb['\"]", fix="pg (node-postgres)"),
    dict(id="A08", cls="hard", title="Pro*C / OCI embedded SQL", pattern=r"\bEXEC\s+SQL\b|\bOCIStmt\w+", fix="rewrite data access with a PostgreSQL driver"),
    dict(id="A09", cls="medium", title="transaction isolation set in code", pattern=r"TRANSACTION_SERIALIZABLE|TRANSACTION_READ_COMMITTED|isolation\s*[:=]\s*['\"]?\w+", fix="match CockroachDB isolation (READ COMMITTED recommended for Oracle apps)"),
    dict(id="A10", cls="info", title="connection pool settings", pattern=r"maximumPoolSize|maxPoolSize|max_pool_size|poolMax|pool_size|maxActive|Max Pool Size", fix="size the pool for CockroachDB (about 4 x total vCPUs)"),
    dict(id="A11", cls="info", title="retry handling for 40001", pattern=r"40001|SQLSTATE.*40001|SerializationFailure|TransientDataAccess|RetryableException", fix="good: retries exist (needed for SERIALIZABLE)"),
]
for r in CODE_RULES:
    r["rx"] = re.compile(r["pattern"], re.IGNORECASE | re.MULTILINE)

EFFORT_HOURS = {"easy": 0.1, "medium": 1.0, "hard": 8.0, "info": 0.0}
ORDER = {"info": 0, "easy": 1, "medium": 2, "hard": 3}


def classify(sql, kind="dml"):
    """Return (class, [rule hits]) for one SQL statement. A PL/SQL routine is at least medium:
    it has to be rewritten (PL/pgSQL or application code) whatever constructs it uses."""
    hits = []
    for r in RULES:
        if kind == "plsql" and r["id"] == "M14":
            continue                       # "procedure call from the app" doesn't apply to the routine itself
        if r["rx"].search(sql) and (not r.get("only_if") or r["only_if"](sql)):
            hits.append(r)
    cls = max((h["cls"] for h in hits), key=lambda c: ORDER[c], default="ok")
    if kind == "plsql" and ORDER.get(cls, 0) < ORDER["medium"]:
        cls = "medium"
    return cls, hits


def auto_rewrite(sql, hits):
    """Apply the easy rewrites when a statement has only easy hits; None if it needs more than that."""
    if any(h["cls"] != "easy" for h in hits):
        return None
    out = sql
    for h in hits:
        if h.get("rewrite"):
            out = h["rewrite"](out)
    return out

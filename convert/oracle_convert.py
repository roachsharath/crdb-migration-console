#!/usr/bin/env python3
"""Oracle -> CockroachDB schema conversion around `molt convert oracle`.

MOLT's Oracle converter (preview, v1.4.x) fails on DDL exactly as
DBMS_METADATA emits it (NOKEEP/NOSCALE on sequences and identities,
DATE DEFAULT SYSDATE, USING INDEX ENABLE, BITMAP, object types, ...), and one
failed table cascades into every FK and index that references it. This script
makes that predictable:

  pre   clean the Oracle DDL into the subset MOLT converts reliably and apply
        the Migration Method type decisions (rules R-ORA-040..045)
  molt  run `molt convert oracle` (caller does this; see mm convert)
  post  read MOLT's annotated output, fix what it still gets wrong, and split
        into target.sql (tables + PKs, applied before Load) and finalize.sql
        (sequences setval, secondary indexes, FKs, applied after Load)

Every change is written to edit-log.md with the reason and rule id.

  oracle_convert.py pre  <source.sql> <clean.sql> <edit-log.md>
  oracle_convert.py post <molt-target.sql> <outdir> <edit-log.md> [--collector collector-output.json] [--defaults clean.sql.defaults.json] [--schema APP]
"""
import json
import re
import sys

INT8_MAX = 9223372036854775807


class Log:
    def __init__(self, path, mode):
        self.f = open(path, mode)
        if mode == "w":
            self.f.write("# Schema conversion edit log\n\nEvery automatic change made to the Oracle DDL, and why.\n\n"
                         "| Object | Change | Reason |\n|---|---|---|\n")

    def add(self, obj, change, reason):
        self.f.write(f"| {obj} | {change} | {reason} |\n")


def statements(sql):
    """Split DBMS_METADATA output on ';' at end of line, keeping section markers."""
    out, buf, section = [], [], None
    for line in sql.splitlines():
        m = re.match(r"--\s*MM:SECTION\s+(\w+)", line.strip())
        if m:
            section = m.group(1)
            continue
        if not line.strip() and not buf:
            continue
        buf.append(line)
        if line.rstrip().endswith(";"):
            out.append((section, "\n".join(buf).strip()))
            buf = []
    if "".join(buf).strip():
        out.append((section, "\n".join(buf).strip()))
    return out


def split_top(body):
    """Split a parenthesised column list on top-level commas."""
    parts, depth, cur, q = [], 0, [], False
    for ch in body:
        if ch == "'":
            q = not q
        if not q:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif ch == "," and depth == 0:
                parts.append("".join(cur))
                cur = []
                continue
        cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return parts


def table_parts(stmt):
    """CREATE TABLE "X" ( ... ) tail;  ->  (name, [elements], tail)"""
    m = re.match(r'\s*CREATE\s+TABLE\s+"?([\w$#]+)"?\s*\(', stmt, re.I | re.S)
    if not m:
        return None
    start = m.end() - 1
    depth = 0
    for i in range(start, len(stmt)):
        if stmt[i] == "(":
            depth += 1
        elif stmt[i] == ")":
            depth -= 1
            if depth == 0:
                return m.group(1), split_top(stmt[start + 1:i]), stmt[i + 1:]
    return None


def key_columns(elements):
    cols = set()
    for e in elements:
        m = re.search(r"(PRIMARY\s+KEY|FOREIGN\s+KEY)\s*\(([^)]*)\)", e, re.I)
        if m:
            cols.update(c.strip().strip('"').upper() for c in m.group(2).split(","))
    return cols


# ---------------------------------------------------------------- pre
def parents_first(stmts):
    """DBMS_METADATA lists tables alphabetically, and molt convert applies statements in order: a table whose
    FK points at a later one fails ("relation does not exist") and drags its dependants with it. Put referenced
    tables first (self-references don't count); everything else keeps its place after the tables."""
    tables, other = [], []
    for st in stmts:
        m = re.match(r'\s*CREATE\s+TABLE\s+"?([\w$#]+)"?', st, re.I)
        (tables if m else other).append((m.group(1).upper() if m else None, st))
    names = {n for n, _ in tables}
    deps = {n: {r.upper() for r in re.findall(r'REFERENCES\s+(?:"?\w+"?\.)?"?([\w$#]+)"?', st, re.I)} & names - {n} for n, st in tables}
    done, order = set(), []
    def visit(n, path=()):
        if n in done or n in path:   # a cycle can't be ordered; the FKs go to finalize anyway
            return
        for d in sorted(deps[n]):
            visit(d, path + (n,))
        done.add(n); order.append(n)
    for n, _ in tables:
        visit(n)
    by = dict(tables)
    seq = [st for st in stmts if not re.match(r'\s*CREATE\s+TABLE', st, re.I) and re.match(r'\s*CREATE\s+SEQUENCE', st, re.I)]
    rest = [st for _, st in other if st not in seq]
    return seq + [by[n] for n in order] + rest


def pre(src, dst, logpath):
    log = Log(logpath, "w")
    out, defaults = [], []
    for section, st in statements(open(src).read()):
        if section == "views" or re.match(r"\s*CREATE\s+(OR\s+REPLACE\s+)?(FORCE\s+)?(EDITIONABLE\s+)?VIEW", st, re.I):
            name = re.search(r'VIEW\s+"?([\w$#]+)"?', st, re.I).group(1)
            log.add(name, "moved to the leftover list (views/)", "Oracle view SQL (NVL, (+) joins, DECODE) needs a rewrite: mm appverify converts it, proves it returns the same rows and only then creates it")
            continue
        if re.match(r"\s*CREATE\s+SEQUENCE", st, re.I):
            name = re.search(r'SEQUENCE\s+"?([\w$#]+)"?', st, re.I).group(1)
            start = re.search(r"START\s+WITH\s+(\d+)", st, re.I)
            inc = re.search(r"INCREMENT\s+BY\s+(-?\d+)", st, re.I)
            cache = re.search(r"\bCACHE\s+(\d+)", st, re.I)
            new = f'CREATE SEQUENCE "{name}" START WITH {start.group(1) if start else 1} INCREMENT BY {inc.group(1) if inc else 1}' \
                  f'{" CACHE " + cache.group(1) if cache else ""};'
            log.add(name, "sequence rebuilt with START/INCREMENT/CACHE only", "NOKEEP/NOSCALE/GLOBAL don't parse; MAXVALUE 1e28 exceeds INT8. START is re-set from the live value in Finalize (R-ALL-070)")
            out.append(new)
            continue
        if re.match(r"\s*CREATE\s+TABLE", st, re.I):
            parts = table_parts(st)
            name, elements, tail = parts
            keys = key_columns(elements)
            new_el = []
            for e in elements:
                e0 = e
                cm = re.match(r'\s*"([\w$#]+)"\s+(.*)', e, re.S)
                if cm and not re.match(r"\s*(CONSTRAINT|PRIMARY|FOREIGN|UNIQUE|CHECK)\b", e, re.I):
                    col, rest = cm.group(1), cm.group(2)
                    # identity options MOLT can't parse
                    if re.search(r"GENERATED\s+(BY\s+DEFAULT|ALWAYS)(\s+ON\s+NULL)?\s+AS\s+IDENTITY", rest, re.I):
                        rest = re.sub(r"(AS\s+IDENTITY)\s+MINVALUE.*?(NOSCALE|SCALE)\s*", r"\1 ", rest, flags=re.I | re.S)
                        rest = re.sub(r"GENERATED\s+ALWAYS", "GENERATED BY DEFAULT", rest, flags=re.I)
                        log.add(f"{name}.{col}", "identity options removed; ALWAYS -> BY DEFAULT", "MOLT can't parse NOKEEP/NOSCALE; BY DEFAULT lets Fetch and failback write explicit ids")
                    # NUMBER without precision on a key column -> integer
                    if re.match(r"NUMBER(\s|,|$)", rest) and col.upper() in keys:
                        rest = re.sub(r"^NUMBER", "NUMBER(18,0)", rest)   # molt maps precision <= 18 to INT8
                        log.add(f"{name}.{col}", "NUMBER -> INT8", "key column holding integers; DECIMAL keys are slower to index and join (R-ORA-042)")
                    # DATE carries a time in Oracle
                    if re.match(r"DATE\b", rest, re.I):
                        rest = re.sub(r"^DATE", "TIMESTAMP (0)", rest, flags=re.I)
                        log.add(f"{name}.{col}", "DATE -> TIMESTAMP(0)", "Oracle DATE includes the time of day (R-ORA-043)")
                    if re.match(r"RAW\s*\(", rest, re.I):
                        guid = re.search(r"DEFAULT\s+SYS_GUID\(\)", rest, re.I)
                        rest = re.sub(r"^RAW\s*\(\s*\d+\s*\)", "BLOB", rest, flags=re.I)
                        rest = re.sub(r"\s*DEFAULT\s+SYS_GUID\(\)", "", rest, flags=re.I)
                        if guid:
                            defaults.append((name.lower(), col.lower(), "uuid_v4()"))
                        log.add(f"{name}.{col}", "RAW -> BYTES" + (", SYS_GUID() -> uuid_v4()" if guid else ""),
                                "MOLT doesn't map RAW; uuid_v4() returns the same 16 random bytes as SYS_GUID()")
                    if re.search(r"DEFAULT\s+SYSDATE", rest, re.I):
                        rest = re.sub(r"DEFAULT\s+SYSDATE", "DEFAULT SYSTIMESTAMP", rest, flags=re.I)
                    # types with no CockroachDB equivalent
                    tm = re.match(r'"?([\w$#]+)"?', rest)
                    tname = tm.group(1).upper() if tm else ""
                    if tname == "XMLTYPE":
                        rest = re.sub(r'^"?XMLTYPE"?', "CLOB", rest, flags=re.I)
                        log.add(f"{name}.{col}", "XMLTYPE -> STRING", "no XML type in CockroachDB; XPath logic moves to the app (R-ALL-030)")
                    elif tname in ("ROWID", "UROWID", "BFILE"):
                        rest = re.sub(r'^"?\w+"?', "VARCHAR2(4000)", rest)
                        log.add(f"{name}.{col}", f"{tname} -> STRING", "physical pointer, meaningless after migration (R-ORA-040)")
                    elif tname in ("LONG",):
                        rest = re.sub(r"^LONG", "CLOB", rest)
                        log.add(f"{name}.{col}", "LONG -> STRING", "LONG is deprecated in Oracle and has no equivalent")
                    elif tm and tm.group(0).startswith('"') and tname not in ("NUMBER",):
                        rest = re.sub(r'^"[\w$#]+"', "CLOB", rest)
                        log.add(f"{name}.{col}", f"object type {tname} -> STRING", "object types aren't supported by CockroachDB or MOLT Fetch; load through a staging view that serialises the column (e.g. JSON_OBJECT), see recipes/oracle.md (R-ORA-041)")
                    e = f'\t"{col}" {rest}'
                e = re.sub(r"\s+USING\s+INDEX\s+ENABLE", "", e, flags=re.I)
                if re.search(r"DEFERRABLE", e, re.I):
                    e = re.sub(r"\s+DEFERRABLE(\s+INITIALLY\s+(DEFERRED|IMMEDIATE))?", "", e, flags=re.I)
                    log.add(name, "DEFERRABLE removed from FK", "deferrable constraints aren't supported; the FK is created after Load")
                e = re.sub(r"\)\s+ENABLE\s*$", ")", e.rstrip(), flags=re.I)
                e = re.sub(r"\s+ENABLE\s*$", "", e.rstrip(), flags=re.I)
                new_el.append(e)
            tail = re.sub(r"ENABLE\s+ROW\s+MOVEMENT", "", tail, flags=re.I)
            out.append(f'CREATE TABLE "{name}"\n(' + ",\n".join(x.rstrip() for x in new_el) + "\n)" + tail.rstrip())
            continue
        if re.match(r"\s*CREATE\s+BITMAP\s+INDEX", st, re.I):
            name = re.search(r'INDEX\s+"?([\w$#]+)"?', st, re.I).group(1)
            st = re.sub(r"BITMAP\s+INDEX", "INDEX", st, flags=re.I)
            log.add(name, "BITMAP index -> regular index", "no bitmap indexes; a low-cardinality column alone is rarely worth indexing; review in Finalize")
        out.append(st)
    out = parents_first(out)
    # Oracle names are upper case; unquote and lower-case them so expressions such as
    # UPPER("EMAIL") resolve on CockroachDB, where unquoted names fold to lower case.
    text = re.sub(r'"([A-Z][A-Z0-9_$#]*)"', lambda m: m.group(1).lower(), "\n\n".join(out))
    open(dst, "w").write(text + "\n")
    # column defaults MOLT drops; post() restores them in finalize.sql
    json.dump(defaults, open(dst + ".defaults.json", "w"))


# ---------------------------------------------------------------- post
def molt_blocks(text):
    """Yield (status, errors, target_sql) per statement from MOLT's annotated output."""
    for blk in re.split(r"\n--\s*statement:\s*\d+\s*\n", "\n" + text)[1:]:
        status = (re.search(r"--\s*status:\s*(.+)", blk) or [None, ""])[1].strip()
        errs = [m.strip() for m in re.findall(r"--\s*(?:error|detail):\s*(.+)", blk)]
        tgt = blk.split("-- target:", 1)[1] if "-- target:" in blk else ""
        sql = "\n".join(l for l in tgt.splitlines() if not l.lstrip().startswith("--")).strip()
        yield status, errs, sql


def post(molt_out, outdir, logpath, collector=None, defaults_file=None, schema="public"):
    log = Log(logpath, "a")
    restore = json.load(open(defaults_file)) if defaults_file else []
    seq_last, trig_defaults = {}, []
    if collector:
        c = json.load(open(collector))
        # the collector covers the whole database: only this schema's objects belong in its finalize.sql
        mine = (lambda o: o.upper().startswith(schema.upper() + ".")) if schema and schema != "public" else (lambda o: True)
        # PK filled by a BEFORE INSERT trigger from a sequence -> column DEFAULT nextval() (the trigger isn't migrated)
        pkcols = {p["object"]: p["column_name"] for p in (c.get("C03_pk_types") or {}).get("pk_leading_columns") or []
                  if p.get("key_kind") == "sequence_trigger" and mine(p["object"])}
        for u in (c.get("C06_sequences") or {}).get("usage") or []:
            if u.get("via") == "trigger" and u["object"] in pkcols:
                trig_defaults.append((u["object"].split(".")[-1].lower(), pkcols[u["object"]].lower(), u["sequence"].split(".")[-1].lower()))
        for s in (c.get("C06_sequences") or {}).get("sequences") or []:
            if mine(s["object"]):
                seq_last[s["object"].split(".")[-1].lower()] = (s.get("last_number"), s.get("cache_size") or 0)
    tables, finalize, problems = [], [], []
    for status, errs, sql in molt_blocks(open(molt_out).read()):
        if not sql:
            continue
        sql = sql.rstrip().rstrip(";")
        # MOLT drops the sequence/identity DEFAULT on nothing; fix leftovers it still gets wrong
        sql = re.sub(r"DEFAULT\s+sysdate\b", "DEFAULT current_timestamp()", sql, flags=re.I)
        sql = re.sub(r"\bDATE\s+DEFAULT\s+current_timestamp", "TIMESTAMP DEFAULT current_timestamp", sql)
        if re.match(r"CREATE\s+SEQUENCE", sql, re.I):
            name = re.search(r'SEQUENCE\s+"?(\w+)"?', sql, re.I).group(1).lower()
            tables.append(sql.replace(f'"{name.upper()}"', name) + ";")
            if name in seq_last and seq_last[name][0]:
                last, cache = seq_last[name]
                finalize.append(f"-- re-read {name} last_number on the source just before cut-over and use it here\n"
                                f"SELECT setval('{name}', {int(last) + int(cache)}, false);")
            continue
        if re.match(r"CREATE\s+TABLE", sql, re.I):
            m = re.match(r"(CREATE\s+TABLE\s+\S+\s*\()(.*)(\)\s*)$", sql, re.S | re.I)
            tname = re.match(r"CREATE\s+TABLE\s+(\S+)", sql, re.I).group(1).strip('"').lower()
            keep, fks = [], []
            for el in split_top(m.group(2)):
                if re.search(r"\bFOREIGN\s+KEY\b", el, re.I):
                    fks.append(el.strip())
                else:
                    keep.append(el.strip())
            tables.append(m.group(1) + "\n\t" + ",\n\t".join(keep) + "\n);")
            for i, fk in enumerate(fks, 1):
                if not re.match(r"CONSTRAINT\b", fk, re.I):
                    fk = f"CONSTRAINT {tname}_fk{i} " + fk
                finalize.append(f"ALTER TABLE {tname} ADD {fk} NOT VALID;")
                cname = fk.split()[1]
                finalize.append(f"ALTER TABLE {tname} VALIDATE CONSTRAINT {cname};")
                log.add(tname, f"FK {cname} moved to finalize.sql", "FKs slow the bulk load and break table-parallel loading; added NOT VALID then VALIDATEd after Load")
            if status not in ("ok", ""):
                problems.append((tname, status, errs))
            continue
        if re.match(r"CREATE\s+(UNIQUE\s+)?INDEX", sql, re.I):
            finalize.insert(0, sql + ";")
            continue
        problems.append(("statement", status, errs))
        finalize.append("-- MM: needs review (MOLT status: " + status + ")\n-- " + sql.replace("\n", "\n-- "))
    # indexes first, then FKs (FK validation is faster with the index in place)
    for tname, col, seq in trig_defaults:
        finalize.append(f"ALTER TABLE {tname} ALTER COLUMN {col} SET DEFAULT nextval('{seq}');")
        log.add(f"{tname}.{col}", f"DEFAULT nextval('{seq}')", "replaces the Oracle BEFORE INSERT trigger that filled the key from the sequence")
    for tname, col, expr in restore:
        finalize.append(f"ALTER TABLE {tname} ALTER COLUMN {col} SET DEFAULT {expr};")
    idx = [f for f in finalize if re.match(r"CREATE\s+(UNIQUE\s+)?INDEX", f, re.I)]
    rest = [f for f in finalize if f not in idx]
    # MOLT Fetch/Verify/Replicator match the target schema by the Oracle schema name
    head = f"CREATE SCHEMA IF NOT EXISTS {schema};\nSET search_path = {schema};\n\n"
    open(f"{outdir}/target.sql", "w").write("-- Tables and primary keys. Apply before Load (mm prepare).\n" + head + "\n\n".join(tables) + "\n")
    open(f"{outdir}/finalize.sql", "w").write("-- Apply after Load and before Verify (mm finalize).\n" + head + "\n\n".join(idx + rest) + "\n")
    for p in problems:
        log.add(p[0], "MOLT reported: " + p[1], "; ".join(p[2])[:300] or "see molt output")
    return problems


if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "pre":
        pre(sys.argv[2], sys.argv[3], sys.argv[4])
    elif len(sys.argv) >= 5 and sys.argv[1] == "post":
        col = sys.argv[sys.argv.index("--collector") + 1] if "--collector" in sys.argv else None
        dfl = sys.argv[sys.argv.index("--defaults") + 1] if "--defaults" in sys.argv else None
        sch = sys.argv[sys.argv.index("--schema") + 1].lower() if "--schema" in sys.argv else "public"
        probs = post(sys.argv[2], sys.argv[3], sys.argv[4], col, dfl, sch)
        print(json.dumps({"problems": len(probs)}))
    else:
        sys.exit(__doc__)

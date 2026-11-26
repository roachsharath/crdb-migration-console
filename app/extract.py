"""Find SQL in application source trees. Read-only; source code never leaves the machine.

extract(path) yields dicts: file, line, lang, kind (dml | plsql | ddl), sql
  dml    queries and DML the application sends (the application layer)
  plsql  PL/SQL routines and anonymous blocks
  ddl    schema scripts (CREATE TABLE ...): handled by mm convert, reported separately
"""
import os
import re

SKIP_DIRS = {".git", "node_modules", "target", "build", "dist", ".venv", "venv", "__pycache__", ".idea", ".gradle", "bin", "obj"}
CODE_EXT = {".java": "java", ".kt": "kotlin", ".scala": "scala", ".cs": "csharp", ".go": "go", ".js": "javascript",
            ".ts": "typescript", ".mjs": "javascript", ".py": "python", ".groovy": "groovy", ".php": "php", ".rb": "ruby"}
SQL_EXT = {".sql", ".pls", ".pks", ".pkb", ".pkg", ".prc", ".fnc", ".trg", ".plsql"}
XML_EXT = {".xml"}
CONFIG_EXT = {".properties", ".yml", ".yaml", ".json", ".config", ".conf", ".ini", ".env", ".gradle", ".toml", ".csproj", ".txt", ".cfg"}
MAX_FILE = 2_000_000

SQL_START = re.compile(r"^\s*(\(?\s*SELECT|INSERT\s+INTO|UPDATE\s+\w|DELETE\s+(FROM\s+)?\w|MERGE\s+INTO|WITH\s+\w+\s+AS|BEGIN\b|DECLARE\b|CALL\s+\w|\{\s*\??=?\s*call|CREATE\s|ALTER\s|DROP\s|TRUNCATE\s|LOCK\s+TABLE|COMMENT\s+ON|GRANT\s)", re.I)
SQL_SHAPE = re.compile(r"\bSELECT\b.+\bFROM\b|\bINSERT\s+INTO\b|\bUPDATE\b.+\bSET\b|\bDELETE\s+FROM\b|\bMERGE\s+INTO\b|\bBEGIN\b.+\bEND\b|\{\s*\??=?\s*call", re.I | re.S)
PLSQL_UNIT = re.compile(r"^\s*(CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?(PACKAGE|PROCEDURE|FUNCTION|TRIGGER|TYPE)\b|DECLARE\b|BEGIN\b)", re.I)
DDL = re.compile(r"^\s*(CREATE|ALTER|DROP|TRUNCATE|COMMENT\s+ON|GRANT|REVOKE)\b", re.I)

# string literal tokenizers per language family (order matters: longest delimiters first)
STR_C = re.compile(r'"""(.*?)"""|@"((?:[^"]|"")*)"|"((?:\\.|[^"\\\n])*)"|`((?:\\.|[^`\\])*)`', re.S)          # Java/C#/Go/JS/Kotlin
STR_PY = re.compile(r'("""|\'\'\')(.*?)\1|[rRbBuUfF]{0,2}"((?:\\.|[^"\\\n])*)"|[rRbBuUfF]{0,2}\'((?:\\.|[^\'\\\n])*)\'', re.S)
STR_JS1 = re.compile(r"'((?:\\.|[^'\\\n])*)'")
CONCAT = re.compile(r'^\s*(\+|\.\.?|&)?\s*$', re.S)          # what may sit between two literals that form one string


SEED = re.compile(r"^\s*INSERT\s+INTO\s+[\w.$#\"]+\s*(\([^)]*\))?\s*VALUES\s*\(", re.I)


def kind_of(sql, script=False):
    if PLSQL_UNIT.match(sql):
        return "plsql"
    if DDL.match(sql):
        return "ddl"
    if script and SEED.match(sql) and not re.search(r"\bSELECT\b", sql, re.I):
        return "data"          # seed/reference data in a script: moved by the data load, not code to convert
    return "dml"


def _line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def _strings(text, lang):
    """(start, end, value) for each literal, with adjacent literals joined (a + b, implicit concatenation)."""
    rx = STR_PY if lang == "python" else STR_C
    toks = []
    for m in rx.finditer(text):
        val = next((g for g in m.groups()[1 if lang == "python" else 0:] if g is not None), "")
        if lang == "python" and m.group(1):
            val = m.group(2)
        toks.append([m.start(), m.end(), val])
    if lang in ("javascript", "typescript"):
        toks += [[m.start(), m.end(), m.group(1)] for m in STR_JS1.finditer(text)]
        toks.sort()
    merged = []
    for t in toks:
        if merged:
            gap = text[merged[-1][1]:t[0]]
            gap_nocomments = re.sub(r"//[^\n]*|#[^\n]*|/\*.*?\*/", "", gap, flags=re.S)
            if CONCAT.match(gap_nocomments) and ("+" in gap or lang == "python" or gap.strip() == ""):
                merged[-1][1] = t[1]; merged[-1][2] += " " + t[2]
                continue
        merged.append(t)
    return merged


def _clean(sql):
    sql = sql.replace("\\n", " ").replace("\\t", " ").replace('\\"', '"')
    return re.sub(r"\s+", " ", sql).strip()


def from_code(path, text, lang):
    for start, _, val in _strings(text, lang):
        v = _clean(val)
        if len(v) >= 12 and SQL_START.match(v) and (SQL_SHAPE.search(v) or (kind_of(v) != "dml" and len(v) >= 30)):
            yield dict(file=path, line=_line_of(text, start), lang=lang, kind=kind_of(v), sql=v, source="code")


XML_STMT = re.compile(r"<(select|insert|update|delete|sql|sql-query|query|named-native-query|statement)\b[^>]*>(.*?)</\1>", re.I | re.S)


def from_xml(path, text):
    if not re.search(r"mybatis|ibatis|hibernate|<mapper|<sqlMap|named-native-query|<sql-query", text, re.I):
        return
    for m in XML_STMT.finditer(text):
        body = re.sub(r"<!\[CDATA\[(.*?)\]\]>", r"\1", m.group(2), flags=re.S)
        body = re.sub(r"<[^>]+>", " ", body)                        # dynamic tags (<if>, <where>, <foreach>) dropped, text kept
        body = re.sub(r"[#$]\{[^}]*\}", "?", body)
        body = body.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")
        v = _clean(body)
        if len(v) >= 12 and SQL_SHAPE.search(v):
            yield dict(file=path, line=_line_of(text, m.start()), lang="xml", kind=kind_of(v), sql=v, source="code")


UNIT_ANYWHERE = re.compile(r"(?mi)^[ \t]*(CREATE\s+(OR\s+REPLACE\s+)?(EDITIONABLE\s+|NONEDITIONABLE\s+)?(PACKAGE|PROCEDURE|FUNCTION|TRIGGER|TYPE)\b|DECLARE\b|BEGIN\b)")
SQLPLUS = re.compile(r"(?mi)^[ \t]*(SET|SPOOL|PROMPT|REM|REMARK|WHENEVER|DEFINE|UNDEFINE|COLUMN|COL|TTITLE|BTITLE|BREAK|COMPUTE|EXEC|EXECUTE|CONNECT|CONN|SHOW|PAUSE|ACCEPT|HOST|@)\b[^\n]*$")


def from_sql_file(path, text):
    # PL/SQL units end with a line holding only '/'; plain statements end with ';'. SQL*Plus commands are ignored.
    text = re.sub(r"--[^\n]*", "", text)
    text = SQLPLUS.sub("", text)
    pos = 0
    for chunk in re.split(r"(?m)^\s*/\s*$", text):
        base = pos
        pos += len(chunk) + 2
        if not chunk.strip():
            continue
        unit = UNIT_ANYWHERE.search(chunk)
        plain, unit_text = (chunk[:unit.start()], chunk[unit.start():]) if unit else (chunk, "")
        off = 0
        for stmt in re.split(r";\s*(?:\n|$)", plain):
            st = stmt.strip()
            if len(st) >= 8 and (SQL_START.match(st) or DDL.match(st)):
                v = _clean(st)
                yield dict(file=path, line=_line_of(text, base + max(0, plain.find(stmt.lstrip(), off))), lang="sql",
                           kind=kind_of(v, script=True), sql=v, source="script")
            off += len(stmt) + 1
        if unit_text.strip():
            yield dict(file=path, line=_line_of(text, base + unit.start()), lang="sql", kind="plsql", sql=_clean(unit_text), source="script")


def walk(root):
    for d, dirs, files in os.walk(root):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS and not x.startswith(".")]
        for f in files:
            yield os.path.join(d, f)


def extract(root):
    """Yield SQL statements found under root, plus ('code', path, text) for code-level rules."""
    for p in walk(root):
        ext = os.path.splitext(p)[1].lower()
        if ext not in CODE_EXT and ext not in SQL_EXT and ext not in XML_EXT and ext not in CONFIG_EXT and os.path.basename(p) not in ("pom.xml", "build.gradle", "requirements.txt", "package.json", "Dockerfile"):
            continue
        try:
            if os.path.getsize(p) > MAX_FILE:
                continue
            text = open(p, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        rel = os.path.relpath(p, root)
        if ext in CODE_EXT:
            yield from from_code(rel, text, CODE_EXT[ext])
        elif ext in SQL_EXT:
            yield from from_sql_file(rel, text)
        elif ext in XML_EXT:
            yield from from_xml(rel, text)
        yield dict(file=rel, code=text, lang=CODE_EXT.get(ext, ext.lstrip(".")))

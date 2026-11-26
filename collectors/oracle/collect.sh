#!/usr/bin/env bash
# Oracle source collector. Read-only. Never prints the password.
# Usage: collect.sh "user/pass@//host:port/service" [outdir]
#        collect.sh "oracle://user:pass@host:port/service" [outdir]
# Env:   MM_ORACLE_AWR=1        also run *__awr.sql (requires Diagnostics Pack licence)
#        COLLECTOR_NO_SQL_TEXT=1 drop statement text from C11
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CONN="${1:?connection string required}"; OUT="${2:-./oracle-collector-$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$OUT/sections"
# Oracle client: osql (bin/osql: SQL*Plus-compatible, pure Python on python-oracledb thin mode, so no Oracle
# Instant Client; needs `pip install oracledb`, Oracle 12.1+, and TLS rather than Native Network Encryption).
# MM_SQLPLUS uses SQL*Plus instead: MM_SQLPLUS=sqlplus with a full Oracle client, or in a container
#   MM_SQLPLUS="docker run --rm -i ghcr.io/oracle/oraclelinux9-instantclient:23 sqlplus"
if [ -z "${MM_SQLPLUS:-}" ]; then
  OSQL="$(command -v osql || true)"; [ -n "$OSQL" ] || OSQL="$HERE/../../bin/osql"
  [ -f "$OSQL" ] || { echo "osql not found (it ships in bin/ next to collectors/); or set MM_SQLPLUS=sqlplus to use SQL*Plus"; exit 2; }
fi
client() { if [ -n "${MM_SQLPLUS:-}" ]; then $MM_SQLPLUS "$@"; else python3 "$OSQL" "$@"; fi; }
command -v python3 >/dev/null || { echo "python3 not found"; exit 2; }
[ -n "${MM_SQLPLUS:-}" ] || client --version >/dev/null || { client --version; exit 2; }

# oracle://user:pass@host:port/service -> user/pass@//host:port/service
if [[ "$CONN" == oracle://* ]]; then
  rest="${CONN#oracle://}"; cred="${rest%%@*}"; hostpart="${rest#*@}"
  CONN="${cred%%:*}/${cred#*:}@//${hostpart}"
fi
NO_SQL_TEXT="${COLLECTOR_NO_SQL_TEXT:-0}"

run_section() {  # $1 = sql file
  local f="$1" name; name="$(basename "$f" .sql)"
  local outj="$OUT/sections/$name.json" errf="$OUT/sections/$name.err"
  client -S -L /nolog >"$outj.raw" 2>"$errf" <<SQL
WHENEVER SQLERROR EXIT SQL.SQLCODE
WHENEVER OSERROR EXIT 9
CONNECT $CONN
SET LONG 2000000000 LONGCHUNKSIZE 32767 PAGESIZE 0 FEEDBACK OFF HEADING OFF TRIMSPOOL ON TRIMOUT ON ECHO OFF VERIFY OFF LINESIZE 32767 TERMOUT ON TAB OFF
DEFINE no_sql_text = $NO_SQL_TEXT
ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY-MM-DD HH24:MI:SS';
ALTER SESSION SET NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS';
$(cat "$f")
EXIT
SQL
  local rc=$?
  if [[ $rc -ne 0 ]] || grep -q '^ORA-\|^SP2-\|^DPY-' "$outj.raw"; then
    grep -m3 'ORA-\|SP2-\|DPY-' "$outj.raw" >>"$errf" 2>/dev/null
    rm -f "$outj.raw"; echo "  [skip] $name ($(grep -m1 -o 'ORA-[0-9]*\|SP2-[0-9]*\|DPY-[0-9]*' "$errf" || echo rc=$rc))"; return 1
  fi
  # strip blank lines and CONNECT noise, validate JSON
  python3 - "$outj.raw" "$outj" <<'PY' || { echo "  [skip] $name (invalid JSON)"; echo "invalid JSON output" >>"$errf"; rm -f "$outj"; return 1; }
import json, sys
raw = open(sys.argv[1], encoding="utf-8", errors="replace").read().strip()
start = raw.find("{"); raw = raw[start:] if start >= 0 else raw
obj = json.loads(raw, strict=False)  # SQL text can carry raw tabs/newlines
json.dump(obj, open(sys.argv[2], "w"), indent=1)
PY
  rm -f "$outj.raw" "$errf"; echo "  [ok]   $name"
}

echo "Oracle collector -> $OUT"
for f in "$HERE"/sql/C*.sql; do
  name="$(basename "$f" .sql)"
  if [[ "$name" == *__awr ]] && [[ "${MM_ORACLE_AWR:-0}" != "1" ]]; then
    echo "  [skip] $name (set MM_ORACLE_AWR=1 if Diagnostics Pack is licensed)"
    echo "skipped: MM_ORACLE_AWR not set (Diagnostics Pack licence required)" >"$OUT/sections/$name.err"; continue
  fi
  run_section "$f" || true
done
python3 "$HERE/render_report.py" "$OUT" oracle
echo "Done. Review $OUT/collector-report.md before sharing. No credentials were written."

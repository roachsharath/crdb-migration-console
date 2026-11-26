#!/usr/bin/env bash
# SQL Server source collector. Read-only. Produces <outdir>/collector-output.json and collector-report.md.
# Usage: collect.sh "mssql://user:pass@host[:port]/db" [outdir]
#    or: MSSQL_HOST=.. MSSQL_PORT=1433 MSSQL_DB=.. MSSQL_USER=.. MSSQL_PASSWORD=.. collect.sh [outdir]
# Env: COLLECTOR_NO_SQL_TEXT=1 drops statement text from C11. SQLCMD_EXTRA="-N -C" adds sqlcmd flags.
# VALIDATION STATUS: syntax-reviewed, not executed (no sqlcmd on the authoring machine).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
COLLECTOR_VERSION="0.1.0"

url=""; outdir="./collector-out"
if [[ $# -ge 1 && "$1" == mssql://* ]]; then url="$1"; shift; fi
[[ $# -ge 1 ]] && outdir="$1"

if [[ -n "$url" ]]; then
  # mssql://user:pass@host:port/db  (password may contain @ if percent-encoded)
  rest="${url#mssql://}"
  creds="${rest%%@*}"; hostpart="${rest#*@}"
  MSSQL_USER="${creds%%:*}"; MSSQL_PASSWORD="${creds#*:}"
  MSSQL_DB="${hostpart#*/}"; hp="${hostpart%%/*}"
  MSSQL_HOST="${hp%%:*}"; MSSQL_PORT="${hp#*:}"; [[ "$MSSQL_PORT" == "$hp" ]] && MSSQL_PORT=1433
  MSSQL_PASSWORD="$(python3 -c 'import sys,urllib.parse;print(urllib.parse.unquote(sys.argv[1]))' "$MSSQL_PASSWORD")"
fi
: "${MSSQL_HOST:?host required}"; : "${MSSQL_PORT:=1433}"; : "${MSSQL_DB:?database required}"
: "${MSSQL_USER:?user required}"; : "${MSSQL_PASSWORD:?password required}"

command -v sqlcmd >/dev/null || { echo "sqlcmd not found (install go-sqlcmd or mssql-tools18)"; exit 2; }
command -v python3 >/dev/null || { echo "python3 required"; exit 2; }

mkdir -p "$outdir/sections"
export SQLCMDPASSWORD="$MSSQL_PASSWORD"   # keeps the password out of the process list
unset MSSQL_PASSWORD
SQLCMD=(sqlcmd -S "${MSSQL_HOST},${MSSQL_PORT}" -d "$MSSQL_DB" -U "$MSSQL_USER" -C -b -h -1 -W -y 0 -Y 0 -w 65535 -r 1 ${SQLCMD_EXTRA:-})

echo "collector: sqlserver ${MSSQL_HOST}:${MSSQL_PORT}/${MSSQL_DB} as ${MSSQL_USER} -> ${outdir}"
"${SQLCMD[@]}" -Q "SET NOCOUNT ON; SELECT 1" >/dev/null 2>"$outdir/sections/_connect.err" \
  || { echo "connection failed:"; cat "$outdir/sections/_connect.err"; exit 3; }

ok=0; failed=0
for f in "$HERE"/sql/C*.sql; do
  name="$(basename "$f" .sql)"
  out="$outdir/sections/$name.json"; err="$outdir/sections/$name.err"
  src="$f"
  if [[ "${COLLECTOR_NO_SQL_TEXT:-0}" == "1" && "$name" == C11_workload__* ]]; then
    src="$(mktemp)"; sed 's/DECLARE @notext bit = 0;/DECLARE @notext bit = 1;/' "$f" > "$src"
  fi
  if "${SQLCMD[@]}" -i "$src" 2>"$err" | tr -d '\r' | sed '/^[[:space:]]*$/d' > "$out" && [[ -s "$out" ]] \
     && python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$out" 2>>"$err"; then
    rm -f "$err"; ok=$((ok+1)); printf '  %-40s ok\n' "$name"
  else
    rm -f "$out"; failed=$((failed+1)); printf '  %-40s SKIPPED (%s)\n' "$name" "$(head -c 120 "$err" 2>/dev/null | tr '\n' ' ')"
  fi
  [[ "$src" != "$f" ]] && rm -f "$src"
done
unset SQLCMDPASSWORD

python3 "$HERE/render_report.py" "$outdir" sqlserver "$COLLECTOR_VERSION"
echo "sections ok=$ok skipped=$failed"
echo "wrote $outdir/collector-output.json and $outdir/collector-report.md"

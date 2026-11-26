#!/usr/bin/env bash
# CockroachDB source collector (CRDB-to-CRDB migrations: self-hosted <-> Cloud, cluster-to-cluster).
# Usage: ./collect.sh "<cockroachdb-connection-url>" [outdir]
# Read-only. Never prints or stores the connection URL. Uses psql if present, else the cockroach binary.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="${1:?usage: collect.sh <connection-url> [outdir]}"
OUT="${2:-./collector-output-$(date +%Y%m%d-%H%M%S)}"
NOSQL="${COLLECTOR_NO_SQL_TEXT:-0}"
COLLECTOR_VERSION="0.1.0"
command -v python3 >/dev/null 2>&1 || { echo "missing required tool: python3" >&2; exit 2; }
mkdir -p "$OUT/sections"

if command -v psql >/dev/null 2>&1; then CLIENT=psql
elif command -v cockroach >/dev/null 2>&1; then CLIENT=cockroach
else echo "need psql or cockroach on PATH" >&2; exit 2; fi

# q <sql>  -> single value ; runfile <file> -> single JSON value (variables pre-substituted for cockroach)
q() {
  if [ "$CLIENT" = psql ]; then
    psql "$URL" -X -q -A -t --no-psqlrc -v ON_ERROR_STOP=1 -c "$1" 2>&1
  else
    cockroach sql --url "$URL" --format=raw -e "$1" 2>&1 | grep -v '^#' | sed '/^$/d'
  fi
}
runfile() {
  local f="$1"
  if [ "$CLIENT" = psql ]; then
    psql "$URL" -X -q -A -t --no-psqlrc -v ON_ERROR_STOP=1 -v DB="$DB" -v NOSQL="$NOSQL" ${UNSAFE_PSQL:+-c "SET allow_unsafe_internals = true"} -c "SET application_name = 'crdb_collector'" -f "$f"
  else
    local tmp; tmp="$(mktemp)"
    { [ -n "${UNSAFE_PSQL:-}" ] && echo "SET allow_unsafe_internals = true;"; echo "SET application_name = 'crdb_collector';"
      sed -e "s/:\"DB\"/\"$DB\"/g" -e "s/:NOSQL/$NOSQL/g" "$f"; } > "$tmp"
    cockroach sql --url "$URL" --format=raw -f "$tmp" 2>&1 | grep -E '^[\[{]' | tail -1
    local rc=${PIPESTATUS[0]}; rm -f "$tmp"; return $rc
  fi
}

if ! q "SELECT 1" >/dev/null; then echo "cannot connect to the source cluster (check URL, certs, network, privileges)" >&2; exit 3; fi
DB="$(q "SELECT current_database()" | head -1)"
UNSAFE_PSQL=""
if q "SHOW allow_unsafe_internals" >/dev/null 2>&1; then UNSAFE_PSQL=1; fi
[ "$NOSQL" = 1 ] && NOSQL=true || NOSQL=false

echo "collector v$COLLECTOR_VERSION  engine=cockroachdb  client=$CLIENT  database=$DB  unsafe_internals_flag=${UNSAFE_PSQL:-0}  out=$OUT"
failures=0
for f in "$HERE"/sql/C*.sql; do
  name="$(basename "$f" .sql)"
  printf '  %-45s' "$name"
  if out="$(runfile "$f" 2>"$OUT/sections/$name.err")" && [ -n "$out" ]; then
    printf '%s\n' "$out" > "$OUT/sections/$name.json"; rm -f "$OUT/sections/$name.err"
    echo "ok ($(wc -c <"$OUT/sections/$name.json" | tr -d ' ') bytes)"
  else
    failures=$((failures+1)); rm -f "$OUT/sections/$name.json"
    [ -s "$OUT/sections/$name.err" ] || echo "empty result" > "$OUT/sections/$name.err"
    echo "skipped: $(head -c 160 "$OUT/sections/$name.err" | tr '\n' ' ')"
  fi
done
python3 "$HERE/../render_report.py" "$OUT" cockroachdb "$COLLECTOR_VERSION" || exit 4
echo; echo "done. sections skipped: $failures"; echo "  $OUT/collector-output.json"; echo "  $OUT/collector-report.md"

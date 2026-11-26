#!/usr/bin/env bash
# PostgreSQL source collector for CockroachDB migration assessment.
# Usage: ./collect.sh "<postgres-connection-url>" [outdir]
# Read-only. Never prints or stores the connection URL.
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="${1:?usage: collect.sh <connection-url> [outdir]}"
OUT="${2:-./collector-output-$(date +%Y%m%d-%H%M%S)}"
NOSQL="${COLLECTOR_NO_SQL_TEXT:-0}"
COLLECTOR_VERSION="0.1.0"

for bin in psql python3; do
  command -v "$bin" >/dev/null 2>&1 || { echo "missing required tool: $bin" >&2; exit 2; }
done
mkdir -p "$OUT/sections"

PSQL=(psql "$URL" -X -q -A -t --no-psqlrc -v ON_ERROR_STOP=1 -v statement_timeout=600000)

run_sql() { "${PSQL[@]}" "$@" 2>&1; }

if ! run_sql -c "SELECT 1" >/dev/null; then
  echo "cannot connect to the source database (check URL, network, TLS, privileges)" >&2
  exit 3
fi

# Preflight: pg_stat_statements location, so C11 can reference it schema-qualified.
PSS_SCHEMA="$(run_sql -c "SELECT n.nspname FROM pg_extension e JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='pg_stat_statements'" | head -1)"
if [ -n "$PSS_SCHEMA" ]; then HAS_PSS=1; else HAS_PSS=0; PSS_SCHEMA=public; fi
VER="$(run_sql -c "SHOW server_version_num" | head -1)"

echo "collector v$COLLECTOR_VERSION  engine=postgresql  server_version_num=$VER  pg_stat_statements=$HAS_PSS  out=$OUT"

failures=0
for f in "$HERE"/sql/C*.sql; do
  name="$(basename "$f" .sql)"
  printf '  %-45s' "$name"
  if out="$("${PSQL[@]}" -v HAS_PSS="$HAS_PSS" -v PSS_SCHEMA="$PSS_SCHEMA" -v NOSQL="$NOSQL" -v VER="$VER" \
               -c "SET statement_timeout = '600s'" -c "SET lock_timeout = '5s'" -c "SET search_path = pg_catalog, public" -f "$f" 2>"$OUT/sections/$name.err")"; then
    printf '%s\n' "$out" > "$OUT/sections/$name.json"
    rm -f "$OUT/sections/$name.err"
    echo "ok ($(wc -c <"$OUT/sections/$name.json" | tr -d ' ') bytes)"
  else
    failures=$((failures+1))
    rm -f "$OUT/sections/$name.json"
    echo "skipped: $(head -c 160 "$OUT/sections/$name.err" | tr '\n' ' ')"
  fi
done

python3 "$HERE/../render_report.py" "$OUT" postgresql "$COLLECTOR_VERSION" || exit 4
echo
echo "done. sections skipped: $failures"
echo "  $OUT/collector-output.json"
echo "  $OUT/collector-report.md"
echo "review both files, then share the directory with your Cockroach Labs team."

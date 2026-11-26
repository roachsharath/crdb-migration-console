#!/usr/bin/env bash
# End-to-end regression: collector -> normalize -> assess for every engine whose server is reachable locally.
# Saves collector-output.json, normalized.json, assessment.md/json under e2e/<engine>/ for diffing.
# PostgreSQL: local server on the default socket (Homebrew postgresql@18); loads collectors/postgres/test/fixture_schema.sql.
# CockroachDB: starts a throwaway single node on port 26299 unless CRDB_URL is set; loads collectors/cockroachdb/test/fixture_schema.sql.
# MySQL / Oracle / SQL Server: skipped unless MYSQL_URL / ORACLE_CONN / MSSQL_URL are set (no local server here).
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MM="$(cd "$HERE/../.." && pwd)"
INTAKE="${INTAKE:-$MM/assess/sample/intake.sample.yaml}"
KEEP_PG_DB="${KEEP_PG_DB:-0}"

run_assess() {  # engine outdir
  local eng="$1" out="$2"
  python3 "$MM/assess/assess.py" --collector "$out/collector-output.json" --intake "$INTAKE" \
      --out-dir "$HERE/$eng" --dump-normalized "$HERE/$eng/normalized.json" || true
  cp "$out/collector-output.json" "$HERE/$eng/collector-output.json"
  echo "  -> $HERE/$eng/assessment.md"
}

echo "== postgresql"
if command -v psql >/dev/null && pg_isready -q 2>/dev/null; then
  DB=molt_collector_test
  if ! psql -d postgres -Atc "select 1 from pg_database where datname='$DB'" | grep -q 1; then
    createdb "$DB" && psql -q -d "$DB" -f "$MM/collectors/postgres/test/fixture_schema.sql" >/dev/null 2>&1
  fi
  OUT="$(mktemp -d)"; "$MM/collectors/postgres/collect.sh" "postgresql:///$DB" "$OUT" >/dev/null && run_assess postgresql "$OUT"
  rm -rf "$OUT"; [[ "$KEEP_PG_DB" = 1 ]] || dropdb --if-exists "$DB"
else
  echo "  skipped: no local PostgreSQL (pg_isready)"
fi

echo "== cockroachdb"
STARTED=0
if [[ -z "${CRDB_URL:-}" ]] && command -v cockroach >/dev/null; then
  STORE="$(mktemp -d)"
  cockroach start-single-node --insecure --listen-addr=localhost:26299 --http-addr=localhost:8099 --store="$STORE" --pid-file="$STORE/pid" --background >/dev/null 2>&1 && STARTED=1
  for i in $(seq 1 20); do psql "postgresql://root@localhost:26299/defaultdb?sslmode=disable" -Atc "select 1" >/dev/null 2>&1 && break; sleep 1; done
  CRDB_URL="postgresql://root@localhost:26299/molt_crdb_test?sslmode=disable"
  psql "postgresql://root@localhost:26299/defaultdb?sslmode=disable" -q -f "$MM/collectors/cockroachdb/test/fixture_schema.sql" >/dev/null 2>&1
fi
if [[ -n "${CRDB_URL:-}" ]]; then
  OUT="$(mktemp -d)"; "$MM/collectors/cockroachdb/collect.sh" "$CRDB_URL" "$OUT" >/dev/null && run_assess cockroachdb "$OUT"; rm -rf "$OUT"
else
  echo "  skipped: no cockroach binary and CRDB_URL unset"
fi
if [[ $STARTED = 1 ]]; then kill "$(cat "$STORE/pid" 2>/dev/null)" 2>/dev/null || pkill -f "cockroach start-single-node.*26299" || true; sleep 2; rm -rf "$STORE"; fi

for pair in "mysql:MYSQL_URL" "oracle:ORACLE_CONN" "sqlserver:MSSQL_URL"; do
  eng="${pair%%:*}"; var="${pair##*:}"; url="${!var:-}"
  echo "== $eng"
  if [[ -n "$url" ]]; then
    OUT="$(mktemp -d)"; "$MM/collectors/$eng/collect.sh" "$url" "$OUT" >/dev/null && mkdir -p "$HERE/$eng" && run_assess "$eng" "$OUT"; rm -rf "$OUT"
  else
    echo "  skipped: $var unset (collector is syntax-reviewed, not executed)"
  fi
done
echo "done. diff the e2e/<engine>/ files against git to spot regressions."

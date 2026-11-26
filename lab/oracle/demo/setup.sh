#!/usr/bin/env bash
# Acme Financial demo estate: 10 Oracle schemas (~10M rows at full scale) for the end-to-end demo.
#
#   demo/setup.sh rds   [--scale-k 1000]    Amazon RDS for Oracle (rds.sh credentials), full scale by default
#   demo/setup.sh local [--scale-k 5]       the local 23ai lab (lab.sh), small scale for testing the scripts
#   demo/setup.sh <rds|local> --drop        remove the 10 schemas
#
# scale-k multiplies the base sizes (customers = 500 x scale-k): 1000 gives ~10.8M rows. Schema owners use the
# lab's APP password (~/.mm-lab/secrets), so `rds.sh app-url ACME_X` / `lab.sh app-url ACME_X` can run app SQL.
# PAYMENTS and ORDERS get REPLICATOR_SENTINEL (online path); the rest go offline.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; LAB="$HERE/.."
TARGET="${1:?rds or local}"; shift
SCALE=""; DROP=0
while [ $# -gt 0 ]; do case "$1" in --scale-k) SCALE="$2"; shift 2;; --drop) DROP=1; shift;; *) echo "unknown option $1"; exit 2;; esac; done
SCHEMAS="CRM ACCOUNTS PAYMENTS LOANS CARDS ORDERS INVENTORY HR AUDIT REPORTING"
. ~/.mm-lab/secrets
case "$TARGET" in
  rds)   SCALE="${SCALE:-1000}"; MIG=MIGRATOR; dba() { "$LAB/rds.sh" master "$1"; }; as() { "$LAB/rds.sh" schema-sql "$1" "$2"; };;
  local) SCALE="${SCALE:-5}";    MIG=C##MIGRATION_USER; dba() { "$LAB/lab.sh" dba "$1"; };    as() { "$LAB/lab.sh" --schema "$1" app-sql "$2"; };;
  *) echo "target: rds or local"; exit 2;;
esac
PDB=FREEPDB1; [ "${MM_LAB_INSTANCE:-free23}" = xe21 ] && PDB=XEPDB1
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT

{ echo "ALTER SESSION SET CONTAINER = $PDB;"
  echo "BEGIN FOR u IN (SELECT username FROM dba_users WHERE username LIKE 'ACME\_%' ESCAPE '\\') LOOP"
  echo "  FOR j IN (SELECT job_name FROM dba_scheduler_jobs WHERE owner = u.username) LOOP DBMS_SCHEDULER.DROP_JOB(u.username || '.' || j.job_name, force => TRUE); END LOOP;"
  echo "  EXECUTE IMMEDIATE 'DROP USER ' || u.username || ' CASCADE'; END LOOP; END;"
  echo "/"
  if [ "$DROP" = 0 ]; then for s in $SCHEMAS; do
    echo "CREATE USER ACME_$s IDENTIFIED BY \"$APP_PW\" DEFAULT TABLESPACE users QUOTA UNLIMITED ON users;"
    echo "GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE SEQUENCE, CREATE PROCEDURE, CREATE TRIGGER, CREATE MATERIALIZED VIEW TO ACME_$s;"
  done; fi; } > "$T/users.sql"
echo "== schemas: $([ $DROP = 1 ] && echo drop || echo create) (scale-k $SCALE)"
dba "$T/users.sql" | grep -E "ORA-|SP2-" && exit 1 || true
[ "$DROP" = 1 ] && { echo "dropped"; exit 0; }

for s in $SCHEMAS; do
  t0=$(date +%s); f="$(echo "$s" | tr 'A-Z' 'a-z').sql"
  { echo "SET DEFINE ON FEEDBACK OFF"; echo "DEFINE scale_k = $SCALE"; echo "DEFINE mig_user = \"$MIG\""; cat "$HERE/sql/00_gen.sql" "$HERE/sql/$f"
    echo "DROP VIEW gen1k;"   # the row generator is ours, not part of the estate
    echo "EXEC DBMS_STATS.GATHER_SCHEMA_STATS(USER)"
    echo "SELECT 'ROWS ' || USER || ' ' || SUM(num_rows) FROM user_tables;"; } > "$T/$f"
  out=$(as "ACME_$s" "$T/$f" 2>&1) || { echo "$out" | grep -E "ORA-|SP2-|PLS-" | head -5; echo "FAILED in ACME_$s"; exit 1; }
  echo "$out" | grep -E "ORA-|SP2-|PLS-|Warning" && { echo "FAILED in ACME_$s"; exit 1; }
  echo "   $(echo "$out" | grep -o 'ROWS .*' | tail -1)   $(( $(date +%s) - t0 ))s"
done
echo "== done"

#!/usr/bin/env bash
# Amazon RDS for Oracle as a lab source (runs on the demo EC2; the RDS instance is private).
#
#   rds.sh setup [--customers N]     create APP + MIGRATOR on RDS as the master user and seed APP
#   rds.sh env                       export lines for mm (MM_SOURCE_URL ..., MM_SOURCE_FLAVOR=rds)
#   rds.sh master <file.sql>         run a script as the RDS master user (e.g. the rdsadmin script mm prepare wrote)
#   rds.sh workload start [light|heavy] | stop
#   rds.sh status
#
# Reads ~/.mm-lab/rds.env: RDS_HOST, RDS_PORT, RDS_DB, RDS_MASTER, RDS_PW. Passwords for APP/MIGRATOR
# reuse the lab's ~/.mm-lab/secrets. Scripts run through osql (bin/osql, python-oracledb thin mode, no Oracle
# client); MM_SQLPLUS="podman run --rm -i --network host mm-toolbox:latest sqlplus" uses SQL*Plus instead.
#
# RDS licence-included Oracle is Standard Edition 2: no Partitioning, no bitmap indexes. The APP schema
# is created without those two features here (21c XE in the lab covers them).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. ~/.mm-lab/rds.env
. ~/.mm-lab/secrets
CONN="//${RDS_HOST}:${RDS_PORT:-1521}/${RDS_DB:-ORCL}"
ora_client() { if [ -n "${MM_SQLPLUS:-}" ]; then $MM_SQLPLUS "$@"; else python3 "$HERE/../../bin/osql" "$@"; fi; }
sp() { ora_client -S -L "$1@$CONN"; }   # $1 = user/password
master() { sp "${RDS_MASTER}/${RDS_PW}"; }
app() { sp "app/${APP_PW}"; }

se2_schema() {
  # drop the EE-only features from the lab schema: interval partitioning and bitmap indexes
  python3 - "$HERE/sql/03_app_schema.sql" <<'PY'
import re, sys
s = open(sys.argv[1]).read()
s = re.sub(r"\)\s*\nPARTITION BY RANGE \(order_date\) INTERVAL \(NUMTOYMINTERVAL\(1,'MONTH'\)\)\s*\n\(PARTITION p_initial VALUES LESS THAN \(DATE '2025-01-01'\)\)\s*\nENABLE ROW MOVEMENT;",
           ")\n-- SE2: no partitioning\nENABLE ROW MOVEMENT;", s)
s = s.replace("CREATE BITMAP INDEX customers_status_bix", "CREATE INDEX customers_status_bix")
assert "PARTITION BY" not in s and "BITMAP" not in s.split("-- function-based index")[1].split(";")[1], "SE2 transform failed"
print(s)
PY
}

case "${1:-}" in
  setup)
    customers=50000; [ "${2:-}" = "--customers" ] && customers="$3"
    echo "== users (as master ${RDS_MASTER})"
    master <<SQL | grep -E "ORA-|created|Grant" | sort | uniq -c
WHENEVER SQLERROR CONTINUE
BEGIN FOR j IN (SELECT job_name FROM dba_scheduler_jobs WHERE owner = 'APP') LOOP DBMS_SCHEDULER.DROP_JOB('APP.' || j.job_name, force => TRUE); END LOOP; END;
/
DROP USER app CASCADE;
CREATE USER app IDENTIFIED BY "${APP_PW}" DEFAULT TABLESPACE users QUOTA UNLIMITED ON users;
GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE SEQUENCE, CREATE PROCEDURE, CREATE TRIGGER, CREATE TYPE,
      CREATE SYNONYM, CREATE MATERIALIZED VIEW, CREATE JOB TO app;
CREATE USER migrator IDENTIFIED BY "${MOLT_PW}";
GRANT CREATE SESSION, SELECT ANY TABLE, FLASHBACK ANY TABLE, SELECT ANY TRANSACTION, SELECT ANY DICTIONARY TO migrator;
GRANT SELECT_CATALOG_ROLE, EXECUTE_CATALOG_ROLE TO migrator;
EXIT
SQL
    echo "== APP schema (SE2 variant)"
    { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; se2_schema; } | app | grep -E "ORA-|created" | sort | uniq -c
    echo "== data ($customers customers) and workload job"
    { echo "DEFINE customers = $customers"; cat "$HERE/sql/04_data_and_workload.sql"; } | app | grep -E "ORA-|customers="
    ;;
  env)
    u=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1],safe=''))" "$MOLT_PW")
    cat <<EOF
export MM_SOURCE_URL='oracle://migrator:${u}@${RDS_HOST}:${RDS_PORT:-1521}/${RDS_DB:-ORCL}'
export MM_TARGET_URL='postgresql://root@localhost:26300/appdb?sslmode=disable'
export MM_SOURCE_FLAVOR='rds'
EOF
    ;;
  app-sql) [ -f "${2:-}" ] || { echo "usage: rds.sh app-sql <file.sql>"; exit 2; }
    { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; cat "$2"; echo "EXIT"; } | app;;
  app-url) u="${2:-app}"; echo "oracle://${u}:${APP_PW}@${RDS_HOST}:${RDS_PORT:-1521}/${RDS_DB:-ORCL}";;   # schema owner, for mm appverify
  schema-sql) [[ "${2:-}" =~ ^(APP|ACME_[A-Z_]+)$ ]] && [ -f "${3:-}" ] || { echo "usage: rds.sh schema-sql APP|ACME_<name> <file.sql>"; exit 2; }
    { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; cat "$3"; echo "EXIT"; } | sp "${2}/${APP_PW}";;
  master) [ -f "${2:-}" ] || { echo "usage: rds.sh master <file.sql>"; exit 2; }
    { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; grep -v '^ALTER SESSION SET CONTAINER' "$2"; echo "EXIT"; } | master;;
  workload)
    case "${2:-}" in
      start) job=MM_LAB_WORKLOAD; [ "${3:-light}" = heavy ] && job=MM_LAB_WORKLOAD_HEAVY
             [ "$job" = MM_LAB_WORKLOAD_HEAVY ] && app <"$HERE/sql/06_heavy_workload.sql" >/dev/null 2>&1 || true
             app <<<"EXEC DBMS_SCHEDULER.SET_ATTRIBUTE('$job', 'start_date', SYSTIMESTAMP); DBMS_SCHEDULER.ENABLE('$job')" | grep -E "ORA-" || echo "workload started (${3:-light})";;
      stop)  for j in MM_LAB_WORKLOAD MM_LAB_WORKLOAD_HEAVY; do
               app <<<"BEGIN DBMS_SCHEDULER.DISABLE('$j', force => TRUE); DBMS_SCHEDULER.STOP_JOB('$j', force => TRUE); EXCEPTION WHEN OTHERS THEN NULL; END;
/" >/dev/null; done; echo "workload stopped";;
      *) echo "usage: rds.sh workload start [light|heavy] | stop"; exit 2;;
    esac;;
  status)
    app <<'SQL'
SET HEADING OFF FEEDBACK OFF
SELECT 'rds oracle  ' || (SELECT version_full FROM v$instance) || '  customers=' || (SELECT COUNT(*) FROM customers) ||
       ' orders=' || (SELECT COUNT(*) FROM orders) || ' items=' || (SELECT COUNT(*) FROM order_items) FROM dual;
SQL
    ;;
  *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2;;
esac

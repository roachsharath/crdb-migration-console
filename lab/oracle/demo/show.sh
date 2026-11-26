#!/usr/bin/env bash
# Read-only views for the demo, run on the demo host:
#
#   demo/show.sh app                 the Python application: layout, a sample of its SQL, a run of every read path
#   demo/show.sh oracle              the Oracle 19c source: version, the 10 schemas with sizes, objects, sample rows
#   demo/show.sh cockroach [db]      the CockroachDB target: version, databases; with a database, its tables and rows
#
# Oracle is read as the migration user (MIGRATOR) and CockroachDB as root on the lab node; nothing is changed.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
. ~/.mm-lab/secrets
RDS_HOST=$(grep RDS_HOST ~/.mm-lab/rds.env | cut -d= -f2 | tr -d '"')
# osql (bin/osql, python-oracledb thin mode); MM_SQLPLUS=<sqlplus command> uses SQL*Plus instead
ora_client() { if [ -n "${MM_SQLPLUS:-}" ]; then $MM_SQLPLUS "$@"; else python3 "$HERE/../../../bin/osql" "$@"; fi; }
ora() { ora_client -S -L "MIGRATOR/${MOLT_PW}@//${RDS_HOST}:1521/ORCL"; }
crdb() { cockroach sql --insecure --port 26300 "$@"; }
hdr() { printf '\n\033[1m== %s\033[0m\n' "$*"; }

case "${1:-}" in
  app)
    A="$HERE/acme-app"
    hdr "Acme Financial: a Python service, one package per schema, raw SQL through python-oracledb"
    (cd "$A" && find acme -name '*.py' | sort | sed 's/^/  /')
    hdr "A sample of its SQL (acme/payments/repository.py)"
    grep -nE '"(SELECT|INSERT|UPDATE|MERGE)' "$A/acme/payments/repository.py" | head -8 | cut -c1-160 | sed 's/^/  /'
    hdr "Running it against Oracle 19c (python -m acme report)"
    (cd "$A" && ACME_DB="$RDS_HOST:1521/ORCL" ACME_PASSWORD="$APP_PW" ~/.mm-lab/venv/bin/python -m acme report | cut -c1-150 | sed 's/^/  /');;
  oracle)
    ora <<'SQL'
SET PAGESIZE 100 LINESIZE 200 FEEDBACK OFF HEADING ON
COLUMN banner FORMAT A80
COLUMN schema FORMAT A16
COLUMN tables FORMAT 999
COLUMN est_rows FORMAT 999,999,999
COLUMN mb FORMAT 99,999
COLUMN object_type FORMAT A20
PROMPT
PROMPT == Source: Amazon RDS for Oracle
SELECT banner FROM v$version WHERE ROWNUM = 1;
SELECT log_mode, force_logging, supplemental_log_data_min AS supp_min, supplemental_log_data_pk AS supp_pk FROM v$database;
PROMPT
PROMPT == The 10 Acme schemas
SELECT t.owner AS schema, COUNT(*) AS tables, SUM(t.num_rows) AS est_rows,
       ROUND((SELECT SUM(bytes) FROM dba_segments s WHERE s.owner = t.owner) / 1048576) AS mb
FROM dba_tables t WHERE t.owner LIKE 'ACME\_%' ESCAPE '\' GROUP BY t.owner ORDER BY t.owner;
PROMPT
PROMPT == Objects besides tables (what MOLT won't move on its own)
SELECT object_type, COUNT(*) AS objects FROM dba_objects WHERE owner LIKE 'ACME\_%' ESCAPE '\'
  AND object_type NOT IN ('TABLE', 'INDEX', 'LOB') GROUP BY object_type ORDER BY 2 DESC;
PROMPT
PROMPT == Sample rows: ACME_PAYMENTS.PAYMENTS (note the DATE with a time of day)
COLUMN created FORMAT A20
COLUMN status FORMAT A8
SELECT payment_id, account_id, method_code, amount, status, TO_CHAR(created_at, 'YYYY-MM-DD HH24:MI:SS') AS created
FROM acme_payments.payments WHERE payment_id <= 5 ORDER BY payment_id;
PROMPT
PROMPT == Live: newest payments (the app's traffic lands here)
SELECT COUNT(*) AS payments, TO_CHAR(MAX(created_at), 'YYYY-MM-DD HH24:MI:SS') AS newest FROM acme_payments.payments;
SQL
    ;;
  cockroach)
    hdr "Target: CockroachDB"
    crdb --format=table -e "SELECT version()" | sed -n 3p | cut -c1-120
    if [ -n "${2:-}" ]; then
      hdr "Tables in $2"
      crdb --format=table -e "SELECT s.schema_name AS schema, s.table_name AS \"table\", s.estimated_row_count AS est_rows
        FROM [SHOW TABLES FROM $2] s WHERE s.schema_name LIKE 'acme%' ORDER BY 1, 2" 2>&1 | head -60
    else
      hdr "Databases (each console user has an sbx_<name> database)"
      crdb --format=table -e "SHOW DATABASES" | cut -c1-60
    fi;;
  *) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 2;;
esac

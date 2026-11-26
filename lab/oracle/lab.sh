#!/usr/bin/env bash
# Oracle -> CockroachDB test lab. Everything runs on this machine:
#   Oracle Free 23ai in podman/docker (container mm-oracle, port 1521)
#   CockroachDB single node, native binary (port 26300, UI 8300)
#
#   lab.sh up [--customers N]   start both, seed the APP schema, enable LogMiner prereqs
#   lab.sh env                  print the export lines for mm (source/target URLs)
#   lab.sh workload start [light|heavy] | stop   live writes on Oracle (light ~1 order/s, heavy ~10/s + updates/deletes)
#   lab.sh schema-create MM_NAME [--customers N] / schema-drop MM_NAME   per-user copy of the APP schema
#   (add --schema NAME to workload/status to act on a per-user schema)
#   lab.sh bulk [--customers N] add lots of data to every table (default 200,000 customers, ~3.5M rows)
#   lab.sh status               containers, row counts, workload state
#   lab.sh sql-oracle [user]    SQL*Plus (in the Oracle container) into the PDB (app | mm_collect | sys)
#   lab.sh sql-crdb             cockroach sql into the target
#   lab.sh dba <file.sql>       play the customer DBA: run a script mm wrote (e.g. schema/source-dba.sql) as SYSDBA
#   lab.sh reset-target         empty the CockroachDB target (appdb, replication staging) for a fresh run
#   lab.sh down                 stop and remove everything (asks first)
#
# Passwords are generated once and kept in ~/.mm-lab/secrets (chmod 600).
#
# Remote mode (the app image, where there is no container runtime): MM_LAB_ORACLE_URL=oracle://host:1521 points at a
# lab Oracle started elsewhere (compose --profile lab, or lab.sh up on another machine), the passwords come from
# MM_LAB_SYS_PW / MM_LAB_APP_PW / MM_LAB_COLLECT_PW / MM_LAB_MOLT_PW, and osql connects over the network.
# up/down/sql-oracle are not available in remote mode.
#
# Oracle client: osql (bin/osql, python-oracledb thin mode; no Oracle client on this machine). Setting MM_SQLPLUS
# to a SQL*Plus command uses that instead. SYSDBA work on the local lab (up: SHUTDOWN/STARTUP, OS authentication)
# and the interactive sql-oracle shell use the SQL*Plus inside the Oracle container.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STATE="${MM_LAB_HOME:-$HOME/.mm-lab}"
# MM_LAB_INSTANCE picks which Oracle the lab runs; several can run side by side (one CockroachDB target)
#   free23 (default)  Oracle 23ai Free   container mm-oracle       port 1521  PDB FREEPDB1 / CDB FREE
#   xe21              Oracle 21c XE      container mm-oracle-xe21  port 1522  PDB XEPDB1  / CDB XE   (MOLT-supported version)
INSTANCE="${MM_LAB_INSTANCE:-free23}"
case "$INSTANCE" in
  xe21) DEF_IMAGE=docker.io/gvenzl/oracle-xe:21-slim-faststart; ORA=mm-oracle-xe21; DEF_PORT=1522; PDB=XEPDB1; CDB=XE;;
  *)    DEF_IMAGE=docker.io/gvenzl/oracle-free:23-slim-faststart; ORA=mm-oracle; DEF_PORT=1521; PDB=FREEPDB1; CDB=FREE;;
esac
IMAGE="${MM_LAB_ORACLE_IMAGE:-$DEF_IMAGE}"
ORA_PORT="${MM_LAB_ORACLE_PORT:-$DEF_PORT}"
CRDB_PORT="${MM_LAB_CRDB_PORT:-26300}"; CRDB_HTTP="${MM_LAB_CRDB_HTTP:-8300}"
ORA_HOST=localhost
REMOTE=""
if [ -n "${MM_LAB_ORACLE_URL:-}" ]; then
  REMOTE=1
  hp="${MM_LAB_ORACLE_URL#*://}"; hp="${hp%%/*}"; hp="${hp##*@}"
  ORA_HOST="${hp%%:*}"; [ "$hp" != "$ORA_HOST" ] && ORA_PORT="${hp##*:}" || ORA_PORT=1521
fi
CT="$(command -v podman || command -v docker || true)"
[ -n "$CT" ] || [ -n "$REMOTE" ] || { echo "need podman or docker (or MM_LAB_ORACLE_URL for a lab running elsewhere)"; exit 2; }
mkdir -p "$STATE"; chmod 700 "$STATE"

secrets() {
  if [ -n "$REMOTE" ]; then
    SYS_PW="${MM_LAB_SYS_PW:?MM_LAB_SYS_PW is required with MM_LAB_ORACLE_URL}"; APP_PW="${MM_LAB_APP_PW:?MM_LAB_APP_PW is required}"
    COLLECT_PW="${MM_LAB_COLLECT_PW:-}"; MOLT_PW="${MM_LAB_MOLT_PW:-}"
    return
  fi
  if [ ! -f "$STATE/secrets" ]; then
    umask 077
    gen() { LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 16; }
    { echo "SYS_PW=Mm$(gen)"; echo "APP_PW=Mm$(gen)"; echo "COLLECT_PW=Mm$(gen)"; echo "MOLT_PW=Mm$(gen)"; } >"$STATE/secrets"
  fi
  # shellcheck disable=SC1091
  . "$STATE/secrets"
}

# LAB_SCHEMA picks which lab schema app_sql connects as (APP by default; per-user copies via --schema)
OSQL="$HERE/../../bin/osql"
ora_client() { if [ -n "${MM_SQLPLUS:-}" ]; then $MM_SQLPLUS "$@"; else python3 "$OSQL" "$@"; fi; }
if [ -n "$REMOTE" ]; then
  sys_sql()  { secrets; ora_client -S -L "sys/${SYS_PW}@//${ORA_HOST}:${ORA_PORT}/$CDB as sysdba" "$@"; }
  app_sql()  { secrets; ora_client -S -L "${LAB_SCHEMA:-app}/${APP_PW}@//${ORA_HOST}:${ORA_PORT}/$PDB" "$@"; }
else
  sys_sql()  { "$CT" exec -i "$ORA" sqlplus -S -L / as sysdba "$@"; }
  if [ -n "${MM_SQLPLUS:-}" ] || python3 "$OSQL" --version >/dev/null 2>&1; then
    app_sql()  { ora_client -S -L "${LAB_SCHEMA:-app}/${APP_PW}@//localhost:${ORA_PORT}/$PDB" "$@"; }
  else   # no python-oracledb here yet: the Oracle container's own SQL*Plus
    app_sql()  { "$CT" exec -i "$ORA" sqlplus -S -L "${LAB_SCHEMA:-app}/${APP_PW}@//localhost:1521/$PDB" "$@"; }
  fi
fi

# per-user copies of the APP schema, so several people can run online migrations at once
cmd_schema_create() {
  local name="${1:?schema name}" customers=5000
  [ "${2:-}" = "--customers" ] && customers="$3"
  [[ "$name" =~ ^[A-Z][A-Z0-9_]{1,29}$ ]] || { echo "schema name: upper case, letters/digits/_, max 30 (LogMiner limit)"; exit 2; }
  secrets
  # a per-user schema left behind (console state reset, earlier sign-up) is disposable: start it over
  if [[ "$name" =~ ^MM_ ]] && [[ "$(sys_sql <<<"ALTER SESSION SET CONTAINER = $PDB;
SELECT 'EXISTS' FROM dba_users WHERE username = '$name';")" == *EXISTS* ]]; then cmd_schema_drop "$name" >/dev/null; fi
  sys_sql <<SQL | grep -E "ORA-|created" | head -3
WHENEVER SQLERROR EXIT SQL.SQLCODE
ALTER SESSION SET CONTAINER = $PDB;
CREATE USER $name IDENTIFIED BY "$APP_PW" DEFAULT TABLESPACE users QUOTA UNLIMITED ON users;
GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE SEQUENCE, CREATE PROCEDURE, CREATE TRIGGER, CREATE TYPE,
      CREATE SYNONYM, CREATE MATERIALIZED VIEW, CREATE DATABASE LINK, CREATE JOB TO $name;
EXIT
SQL
  LAB_SCHEMA=$name app_sql <"$HERE/sql/03_app_schema.sql" | grep -E "ORA-|Warning" || true
  { echo "DEFINE customers = $customers"; cat "$HERE/sql/04_data_and_workload.sql"; } | LAB_SCHEMA=$name app_sql | grep -E "ORA-|customers=" || true
  echo "schema $name ready"
}

cmd_schema_drop() {
  local name="${1:?schema name}"
  [[ "$name" =~ ^MM_[A-Z0-9_]+$ ]] || { echo "only per-user MM_* schemas can be dropped"; exit 2; }
  secrets
  sys_sql <<SQL | grep -E "ORA-|dropped"
ALTER SESSION SET CONTAINER = $PDB;
BEGIN FOR j IN (SELECT job_name FROM dba_scheduler_jobs WHERE owner = '$name') LOOP
  DBMS_SCHEDULER.DROP_JOB('$name.' || j.job_name, force => TRUE); END LOOP; END;
/
DROP USER $name CASCADE;
EXIT
SQL
}

wait_oracle() {
  echo -n "waiting for Oracle "
  for _ in $(seq 1 120); do
    if "$CT" logs "$ORA" 2>&1 | grep -c 'DATABASE IS READY TO USE' >/dev/null; then echo " ready"; return 0; fi
    echo -n "."; sleep 2
  done
  echo " timeout"; "$CT" logs --tail 30 "$ORA"; exit 1
}

crdb_up() {
  if cockroach sql --insecure --port "$CRDB_PORT" -e 'select 1' >/dev/null 2>&1; then echo "CockroachDB already up on $CRDB_PORT"; return; fi
  cockroach start-single-node --insecure --store="$STATE/crdb" \
    --listen-addr="localhost:$CRDB_PORT" --http-addr="localhost:$CRDB_HTTP" \
    --background --pid-file="$STATE/crdb.pid" >"$STATE/crdb.log" 2>&1
  cockroach sql --insecure --port "$CRDB_PORT" -e "CREATE DATABASE IF NOT EXISTS appdb;" >/dev/null
  echo "CockroachDB up: localhost:$CRDB_PORT (UI http://localhost:$CRDB_HTTP)"
}

cmd_up() {
  local customers=5000
  [ "${1:-}" = "--customers" ] && customers="$2"
  secrets
  if [[ $'\n'"$("$CT" ps -a --format '{{.Names}}')"$'\n' == *$'\n'"$ORA"$'\n'* ]]; then
    echo "$ORA exists; starting it"; "$CT" start "$ORA" >/dev/null; wait_oracle
  else
    "$CT" run -d --name "$ORA" -p "$ORA_PORT:1521" -e ORACLE_PASSWORD="$SYS_PW" --shm-size=1g "$IMAGE" >/dev/null
    wait_oracle
    echo "== LogMiner prerequisites (ARCHIVELOG, supplemental logging)"
    sys_sql <"$HERE/sql/01_cdc_setup.sql" | tail -3
    echo "== users"
    sys_sql <<EOF
DEFINE app_pw = $APP_PW
DEFINE collect_pw = $COLLECT_PW
DEFINE molt_pw = $MOLT_PW
DEFINE pdb = $PDB
$(cat "$HERE/sql/02_users.sql")
EOF
    echo "== APP schema"
    app_sql <"$HERE/sql/03_app_schema.sql" | grep -v '^$' || true
    echo "== data ($customers customers) and workload job"
    { echo "DEFINE customers = $customers"; cat "$HERE/sql/04_data_and_workload.sql"; } | app_sql | grep -v '^$'
  fi
  crdb_up
  cmd_env
}

cmd_env() {
  secrets
  cat <<EOF
# --- paste into your shell (or: eval "\$($HERE/lab.sh env)") ---
export MM_SOURCE_URL='oracle://c%23%23migration_user:${MOLT_PW}@${ORA_HOST}:${ORA_PORT}/$PDB'
export MM_SOURCE_CDB_URL='oracle://c%23%23migration_user:${MOLT_PW}@${ORA_HOST}:${ORA_PORT}/$CDB'
export MM_COLLECT_URL='mm_collect/${COLLECT_PW}@//${ORA_HOST}:${ORA_PORT}/$PDB'
export MM_TARGET_URL='postgresql://root@localhost:${CRDB_PORT}/appdb?sslmode=disable'
export MM_SOURCE_SCHEMA='APP'
export MM_ORACLE_CONTAINER='${ORA}'
export MM_LAB_INSTANCE='${INSTANCE}'
EOF
}

cmd_workload() {
  secrets
  local level="${2:-light}"
  case "${1:-}" in
    start)
      cmd_workload stop >/dev/null   # one level at a time
      if [ "$level" = heavy ]; then
        # capture first: grep -q exits early, SIGPIPE + pipefail would then re-create a job that exists
        local have; have=$(app_sql <<<"SET HEADING OFF FEEDBACK OFF
SELECT COUNT(*) FROM user_scheduler_jobs WHERE job_name='MM_LAB_WORKLOAD_HEAVY';")
        grep -q '^[[:space:]]*1' <<<"$have" || app_sql <"$HERE/sql/06_heavy_workload.sql" >/dev/null
        # a forced stop can leave next_run_date in the past, and ENABLE alone then never fires it: restart the schedule now
        app_sql <<<"EXEC DBMS_SCHEDULER.SET_ATTRIBUTE('MM_LAB_WORKLOAD_HEAVY', 'start_date', SYSTIMESTAMP); DBMS_SCHEDULER.ENABLE('MM_LAB_WORKLOAD_HEAVY')" >/dev/null
        echo "workload started: heavy (~10 orders/s plus updates and deletes)"
      else
        app_sql <<<"EXEC DBMS_SCHEDULER.SET_ATTRIBUTE('MM_LAB_WORKLOAD', 'start_date', SYSTIMESTAMP); DBMS_SCHEDULER.ENABLE('MM_LAB_WORKLOAD')" >/dev/null; echo "workload started: light (~1 order/s)"
      fi;;
    stop)
      for j in MM_LAB_WORKLOAD MM_LAB_WORKLOAD_HEAVY; do
        app_sql <<<"BEGIN DBMS_SCHEDULER.DISABLE('$j', force => TRUE); EXCEPTION WHEN OTHERS THEN NULL; END;
/
BEGIN DBMS_SCHEDULER.STOP_JOB('$j', force => TRUE); EXCEPTION WHEN OTHERS THEN NULL; END;
/" >/dev/null
      done
      echo "workload stopped";;
    *) echo "usage: lab.sh workload start [light|heavy] | stop"; exit 2;;
  esac
}

cmd_bulk() {
  local customers=200000
  [ "${1:-}" = "--customers" ] && customers="$2"
  secrets
  echo "adding $customers customers (~$((customers * 6)) orders, ~$((customers * 15)) items) plus LOB/XML, object-type and audit rows..."
  { echo "DEFINE customers = $customers"; cat "$HERE/sql/05_bulk_data.sql"; } | app_sql | grep -v '^$'
}

cmd_status() {
  secrets
  if [ -n "$REMOTE" ]; then echo "oracle  remote lab at ${ORA_HOST}:${ORA_PORT}"; else
  "$CT" ps -a --filter name="$ORA" --format '{{.Names}}  {{.Status}}  {{.Ports}}'; fi
  app_sql <<'EOF' 2>/dev/null || echo "Oracle not reachable"
SET HEADING OFF FEEDBACK OFF LINESIZE 400
SELECT 'oracle  customers='||(SELECT COUNT(*) FROM customers)||' orders='||(SELECT COUNT(*) FROM orders)||
       ' items='||(SELECT COUNT(*) FROM order_items)||' audit='||(SELECT COUNT(*) FROM audit_log)||
       ' workload='||(SELECT CASE WHEN COUNT(*) > 0 THEN 'true' ELSE 'false' END FROM user_scheduler_jobs WHERE job_name LIKE 'MM_LAB_WORKLOAD%' AND enabled='TRUE')||
       ' level='||(SELECT NVL(MAX(CASE job_name WHEN 'MM_LAB_WORKLOAD_HEAVY' THEN 'heavy' ELSE 'light' END), 'off') FROM user_scheduler_jobs WHERE job_name LIKE 'MM_LAB_WORKLOAD%' AND enabled='TRUE') FROM dual;
EOF
  if cockroach sql --insecure --port "$CRDB_PORT" -e 'select 1' >/dev/null 2>&1; then
    echo "crdb    up on $CRDB_PORT; tables in appdb: $(cockroach sql --insecure --port "$CRDB_PORT" -d appdb --format=tsv -e \
      "SELECT count(*) FROM [SHOW TABLES] WHERE schema_name NOT LIKE '\_%'" | tail -1)"
  else echo "crdb    down"; fi
}

cmd_down() {
  if [ "$INSTANCE" != free23 ]; then   # extra instances share the CockroachDB target: remove only their Oracle
    read -r -p "Remove container $ORA? [y/N] " a; [ "$a" = y ] || { echo "aborted"; exit 1; }
    "$CT" rm -f "$ORA" >/dev/null 2>&1 || true; echo "$ORA removed"; return
  fi
  read -r -p "Remove container $ORA and the CockroachDB store in $STATE/crdb? [y/N] " a
  [ "$a" = y ] || { echo "aborted"; exit 1; }
  "$CT" rm -f "$ORA" >/dev/null 2>&1 || true
  [ -f "$STATE/crdb.pid" ] && kill "$(cat "$STATE/crdb.pid")" 2>/dev/null || true
  sleep 2; rm -rf "$STATE/crdb" "$STATE/crdb.pid"
  echo "lab removed (secrets kept in $STATE/secrets)"
}

# --schema NAME anywhere on the command line: act on that lab schema instead of APP
args=(); while [ $# -gt 0 ]; do if [ "$1" = "--schema" ]; then LAB_SCHEMA="$2"; shift 2; else args+=("$1"); shift; fi; done
set -- "${args[@]+"${args[@]}"}"

if [ -n "$REMOTE" ]; then case "${1:-}" in up|down|sql-oracle|reset-target)
  echo "lab.sh $1 isn't available against a remote lab (MM_LAB_ORACLE_URL); run it where the lab Oracle runs"; exit 2;; esac; fi
case "${1:-}" in
  up) shift; cmd_up "$@";;
  schema-create) shift; cmd_schema_create "$@";;
  schema-drop) shift; cmd_schema_drop "$@";;
  app-sql) [ -f "${2:-}" ] || { echo "usage: lab.sh app-sql <file.sql> [--schema NAME]"; exit 2; }
       secrets; { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; cat "$2"; echo "EXIT"; } | app_sql;;
  app-url) [[ "${2:-}" =~ ^(APP|MM_[A-Z0-9_]+|ACME_[A-Z_]+)$ ]] || { echo "usage: lab.sh app-url APP|MM_<name>|ACME_<name>"; exit 2; }
       secrets; echo "oracle://${2}:${APP_PW}@${ORA_HOST}:${ORA_PORT}/${PDB}";;   # the lab schema owner, for mm appverify
  env) cmd_env;;
  workload) shift; cmd_workload "$@";;
  bulk) shift; cmd_bulk "$@";;
  status) cmd_status;;
  sql-oracle) secrets; case "${2:-app}" in
      app) "$CT" exec -it "$ORA" sqlplus -L "app/${APP_PW}@//localhost:1521/$PDB";;
      mm_collect) "$CT" exec -it "$ORA" sqlplus -L "mm_collect/${COLLECT_PW}@//localhost:1521/$PDB";;
      sys) "$CT" exec -it "$ORA" sqlplus / as sysdba;;
    esac;;
  sql-crdb) cockroach sql --insecure --port "$CRDB_PORT" -d appdb;;
  dba) [ -f "${2:-}" ] || { echo "usage: lab.sh dba <file.sql>"; exit 2; }
       { echo "WHENEVER SQLERROR EXIT SQL.SQLCODE"; cat "$2"; echo "EXIT"; } | sys_sql;;
  reset-target) "$CT" ps -a --format '{{.Names}}' | grep '^mm-repl-' | xargs -r "$CT" rm -f >/dev/null
       for d in $(cockroach sql --insecure --port "$CRDB_PORT" --format=tsv -e "SELECT database_name FROM [SHOW DATABASES] WHERE database_name LIKE '\_repl%'" 2>/dev/null | tail -n +2); do
         cockroach sql --insecure --port "$CRDB_PORT" -e "DROP DATABASE IF EXISTS $d CASCADE" >/dev/null 2>&1; done
       cockroach sql --insecure --port "$CRDB_PORT" -e "DROP DATABASE IF EXISTS appdb CASCADE; CREATE DATABASE appdb;" >/dev/null 2>&1
       echo "target emptied (appdb recreated, replication staging databases dropped, replicator containers removed)";;
  down) cmd_down;;
  *) sed -n '2,18p' "$0" | sed 's/^# \{0,1\}//'; exit 2;;
esac

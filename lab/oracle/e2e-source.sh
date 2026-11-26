#!/usr/bin/env bash
# e2e-source.sh <task> <xe21|rds>: full online migration with heavy live writes against one lab source.
export PATH=$HOME/bin:$PATH MM_YES=1
TASK=$1; SRC=$2
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; L=$HERE/lab.sh; R=$HERE/rds.sh; APP=$HERE/sample-app
case "$SRC" in
  xe21) envcmd() { MM_LAB_INSTANCE=xe21 $L env; echo "MM_APP_SOURCE_URL='$(MM_LAB_INSTANCE=xe21 $L app-url APP)'"; }
        wl() { MM_LAB_INSTANCE=xe21 $L workload "$@"; }; dba() { MM_LAB_INSTANCE=xe21 $L dba "$1"; }
        appsql() { f=$(mktemp); cat >"$f"; MM_LAB_INSTANCE=xe21 $L app-sql "$f"; rm -f "$f"; };;
  rds)  envcmd() { $R env; [ -n "$($R app-url 2>/dev/null)" ] && echo "MM_APP_SOURCE_URL='$($R app-url)'"; }
        wl() { $R workload "$@"; }; dba() { $R master "$1"; }; appsql() { f=$(mktemp); cat >"$f"; $R app-sql "$f"; rm -f "$f"; };;
esac
step(){ s=$(date +%s); echo "######## $*"; "$@" 2>&1 | sed -E "s/\x1b\[[0-9;]*m//g" | grep -E "✓|✗|!|error|Recommended|freeze|drained|rows in|ORA-"; RC=${PIPESTATUS[0]}; echo "-- rc=$RC $(( $(date +%s)-s ))s"; }
must(){ step "$@"; [ "$RC" = 0 ] || { echo "E2E-ABORTED at: $*"; wl stop >/dev/null 2>&1; exit 1; }; }
DB=$(echo "t_$TASK" | tr '-' '_')
rm -rf ~/migrations/$TASK; mm start $TASK --schema APP --downtime-minutes 5 --customer "$SRC end-to-end" >/dev/null
envcmd | sed "s|/appdb?|/$DB?|" > ~/migrations/$TASK/.mm.env
cockroach sql --insecure --port 26300 -e "DROP DATABASE IF EXISTS $DB CASCADE; CREATE DATABASE $DB" >/dev/null
cd ~/migrations/$TASK
step mm doctor; step mm diagnose; step mm decide online; step mm convert
step mm prepare
if [ -f schema/source-dba.sql ]; then echo "######## DBA script ($SRC)"; sed 's/^/    /' schema/source-dba.sql; step dba schema/source-dba.sql; step mm prepare; fi
wl start heavy
cnt() { cockroach sql --insecure --port 26300 -d $DB --format=tsv -e "SELECT count(*) FROM app.orders" | tail -1; }
must mm load --app-users APP; must mm replicate start
# a row with an exact time written while replicating: it must arrive with that time (MOLT findings #13-15)
appsql <<'SQL'
INSERT INTO orders (customer_id, order_date, amount, region) VALUES (7, TO_DATE('2026-11-02 13:45:17','YYYY-MM-DD HH24:MI:SS'), 42.42, 'e2e-date');
COMMIT;
SQL
sleep 90; step mm replicate status; must mm finalize; must mm verify
wl stop; sleep 15; echo "######## orders on target before cut-over: $(cnt)"; must mm cutover; echo "######## orders on target after cut-over: $(cnt)"
echo "######## timed row after cut-over (expect 2026-11-02 13:45:17)"
cockroach sql --insecure --port 26300 -d $DB --format=tsv -e "SELECT order_date FROM app.orders WHERE region = 'e2e-date'"
step mm app "$APP"
echo E2E-DONE

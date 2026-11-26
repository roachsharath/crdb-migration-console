#!/usr/bin/env bash
# First-start setup of the lab Oracle under docker compose (--profile lab): the same steps `lab.sh up` runs,
# executed inside the gvenzl/oracle-free container from /container-entrypoint-initdb.d (as SYSDBA, local).
# It uses that container's own SQL*Plus: OS authentication and SHUTDOWN/STARTUP need it (osql can't do either).
# Passwords come from the compose environment (MM_LAB_APP_PW, MM_LAB_COLLECT_PW, MM_LAB_MOLT_PW);
# the console reaches this database with MM_LAB_ORACLE_URL=oracle://oracle:1521 (lab.sh remote mode).
# The image's entrypoint sources init scripts, so the work runs in a subshell with its own shell options.
(
set -euo pipefail
SQL=/opt/mm-lab-sql
PDB=FREEPDB1
: "${MM_LAB_APP_PW:?}" "${MM_LAB_COLLECT_PW:?}" "${MM_LAB_MOLT_PW:?}"
sys_sql() { sqlplus -S -L / as sysdba; }
app_sql() { sqlplus -S -L "app/${MM_LAB_APP_PW}@//localhost:1521/$PDB"; }

echo "== LogMiner prerequisites (ARCHIVELOG, supplemental logging)"
sys_sql <"$SQL/01_cdc_setup.sql" | tail -3
echo "== users"
sys_sql <<EOF
DEFINE app_pw = $MM_LAB_APP_PW
DEFINE collect_pw = $MM_LAB_COLLECT_PW
DEFINE molt_pw = $MM_LAB_MOLT_PW
DEFINE pdb = $PDB
$(cat "$SQL/02_users.sql")
EOF
echo "== APP schema"
app_sql <"$SQL/03_app_schema.sql" | grep -v '^$' || true
echo "== data (${MM_LAB_CUSTOMERS:-5000} customers) and workload job"
{ echo "DEFINE customers = ${MM_LAB_CUSTOMERS:-5000}"; cat "$SQL/04_data_and_workload.sql"; } | app_sql | grep -v '^$'
echo "== lab ready"
)

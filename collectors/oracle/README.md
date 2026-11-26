# Oracle source collector

> **VALIDATION STATUS: executed 2026-10-22 against Oracle 23ai Free (lab/oracle): 15/15 sections; fixes for LONG columns, Oracle regex word boundaries, MV false positives. Not yet run on 19c/21c.** Previously: No Oracle client was available where this was written. Statements were checked against 19c DBA_/V$ view and column names. Run against a non-production copy first and send any `sections/*.err` back so the query can be fixed.

Read-only inventory and workload profile of an Oracle 19c/21c database (12.2/18c mostly work; see notes) in the shared collector contract (`../README.md`). Output feeds `/migrate assess`.

## Prerequisites

- `python3` with python-oracledb (`python3 -m pip install oracledb`). The SQL runs through `bin/osql`, a
  SQL*Plus-compatible runner on python-oracledb thin mode: no Oracle Instant Client, no SQL*Plus.
  Thin mode needs **Oracle 12.1 or later** and **can't use Native Network Encryption**: if the listener requires
  NNE, connect over TLS (TCPS), or run with SQL*Plus instead: `MM_SQLPLUS=sqlplus ./collect.sh ...`
  (or any SQL*Plus command, e.g. `MM_SQLPLUS="docker run --rm -i ghcr.io/oracle/oraclelinux9-instantclient:23 sqlplus"`).
- Network access to the listener; works with EZCONNECT or a TNS alias
- A read-only collector user (below)

## Minimum privileges

```sql
-- as SYSDBA, inside the PDB you are migrating (or CDB$ROOT for a non-CDB)
CREATE USER mm_collect IDENTIFIED BY "<strong-password>" DEFAULT TABLESPACE users QUOTA 0 ON users;
GRANT CREATE SESSION TO mm_collect;
GRANT SELECT_CATALOG_ROLE TO mm_collect;    -- DBA_*, V$, GV$ views
GRANT SELECT ANY DICTIONARY TO mm_collect;  -- covers dba_hist_* when AWR is licensed and a few SYS views SELECT_CATALOG_ROLE misses
-- optional, only if you want spatial layer counts from ALL_SDO_GEOM_METADATA:
GRANT SELECT ON mdsys.all_sdo_geom_metadata TO mm_collect;
```

Amazon RDS for Oracle (no SYSDBA):

```sql
CREATE USER mm_collect IDENTIFIED BY "<strong-password>";
GRANT CREATE SESSION TO mm_collect;
GRANT SELECT_CATALOG_ROLE TO mm_collect;
GRANT SELECT ANY DICTIONARY TO mm_collect;
EXEC rdsadmin.rdsadmin_util.grant_sys_object('V_$SESSION_CONNECT_INFO', 'MM_COLLECT', 'SELECT');
EXEC rdsadmin.rdsadmin_util.grant_sys_object('DBA_FEATURE_USAGE_STATISTICS', 'MM_COLLECT', 'SELECT');
```

Nothing is created, altered, or written. The user needs no quota and no object privileges on application schemas.

## Run

```bash
# EZCONNECT
./collect.sh "mm_collect/<password>@//db-host:1521/ORCLPDB1" ./out
# TNS alias
./collect.sh "mm_collect/<password>@PRODPDB" ./out
# URL form is also accepted
./collect.sh "oracle://mm_collect:<password>@db-host:1521/ORCLPDB1" ./out

# With AWR (Diagnostics Pack licensed): adds 7-day history to C11
MM_ORACLE_AWR=1 ./collect.sh "..." ./out
# Drop SQL text from the workload section
COLLECTOR_NO_SQL_TEXT=1 ./collect.sh "..." ./out
```

Output: `out/collector-output.json`, `out/collector-report.md`, `out/sections/` (one JSON per query, `.err` where a query failed). Review the report, then share the directory.

Expected runtime: 1 to 5 minutes. `C01` (segment sizes) and `C07` (PL/SQL line counts from `DBA_SOURCE`) dominate on databases with tens of thousands of objects. `C11__awr` adds up to a few minutes on a 7-day AWR window.

## What each file collects

| File | Content | CRDB decision it feeds |
|---|---|---|
| C00_meta | version, edition, CDB/PDB, RAC, Data Guard, ARCHIVELOG, NLS, sizes | scope, cloud flavor |
| C01..C07 | objects, PK-less tables, PK types, type histogram, collation, sequences, PL/SQL with A/B/C scoring | per-table verdicts, effort |
| C08_partitioning_special | partitioning, IOT, clusters, MViews, synonyms, db links, external tables, compression, TDE, temp tables, VPD, editions | unsupported features, flatten decisions |
| C09_constraints_indexes | FKs (deferrable, cascade, cross-schema), CHECKs, index types (bitmap, function-based, domain, reverse, invisible), virtual columns | finalize list, unsupported index types |
| C10_privileges | users, roles, system/table/column grants, proxy users | grants script |
| C11_workload | v$sqlstats top SQL, dba_tab_modifications, sysstat, sessions, redo per hour, OS stats, memory, limits (+ AWR part) | isolation level, sizing, hotspots, shadow-test list |
| C12_cdc_prereqs | supplemental logging, archive retention, SCN, identifiers > 30, LOBs, PK-less tables, GoldenGate flag | Replicate go / no-go |
| C13_open_txn_ddl | open transactions, blocking, DDL churn 7/30 days, pending 2PC | DDL freeze, replication start |
| C14_features_extensions | feature usage, Text, Java, XML, spatial, scheduler, AQ, DBMS_/UTL_ dependencies, contexts, types | app-change tracker |
| C15_network_target | host, services, protocol, encryption, wallet, timezone | Prepare phase |

## Version notes

- `DBA_USERS.ORACLE_MAINTAINED` and `JSON_OBJECT ... RETURNING CLOB` need 12.2+. On 12.1 replace the `app` CTE with a static schema list and drop `RETURNING CLOB` (output then caps at 4000 bytes per section; split large sections).
- `V$SQLSTATS.FORCE_MATCHING_SIGNATURE`, `DBA_TAB_IDENTITY_COLS` are 12.1+.
- `DBA_LOG_GROUPS`, `V$DATABASE.SUPPLEMENTAL_LOG_DATA_*` exist on all supported versions.
- `V$SESSION_CONNECT_INFO` and `V$ENCRYPTION_WALLET` may be denied to non-SYSDBA on hardened systems; those keys then fail the whole C15 section. If so, remove the two keys and rerun that file.
- On RAC, `GV$` views are only used for instance counts; workload numbers are for the connected instance.

## Data handling

Output contains object names, statement text (first 1000 chars, from the shared pool; bind variables appear as `:1`, but literals in non-bound SQL are kept, so review C11 or set `COLLECTOR_NO_SQL_TEXT=1`), usernames, and host/service names. It never contains row data, passwords, or wallet contents.

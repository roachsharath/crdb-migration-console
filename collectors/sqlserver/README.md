# SQL Server collector

**VALIDATION STATUS: syntax-reviewed, not executed.** No sqlcmd was available on the authoring machine. Every statement was checked against the 2016-2022 catalog/DMV column names; parts that depend on a version or privilege are split into `__part` files so one failure only blanks that part. Please report the first real run's `sections/*.err` files.

Output contract: see `../README.md` (same `collector-output.json` / `collector-report.md` as every engine).

## What it needs

- `sqlcmd` (go-sqlcmd or mssql-tools18) and `python3` on the machine running it. Network path to the instance.
- SQL Server 2016 through 2022, Azure SQL Managed Instance, RDS for SQL Server. Azure SQL Database works with server-scoped parts blanked (linked servers, msdb, sys.configurations, Agent).
- A read-only collector login. It never writes, creates no objects, and does not need `db_datareader`.

## Create the collector login (run as an admin)

```sql
-- server scope (skip CREATE LOGIN on Azure SQL DB contained users; see below)
CREATE LOGIN crdb_collector WITH PASSWORD = '<strong password>', CHECK_POLICY = ON;
GRANT VIEW SERVER STATE  TO crdb_collector;   -- DMVs: sessions, waits, perf counters, plan cache
GRANT VIEW ANY DEFINITION TO crdb_collector;  -- optional: login mapping across server principals
USE msdb; CREATE USER crdb_collector FOR LOGIN crdb_collector; ALTER ROLE db_datareader ADD MEMBER crdb_collector; -- optional: backups, Agent jobs

USE <your_database>;
CREATE USER crdb_collector FOR LOGIN crdb_collector;
GRANT VIEW DATABASE STATE TO crdb_collector;  -- index usage, Query Store, log space, transactions
GRANT VIEW DEFINITION    TO crdb_collector;   -- routine text for complexity scoring (no data access)
```

Azure SQL Database (no server scope):

```sql
CREATE USER crdb_collector WITH PASSWORD = '<strong password>';
GRANT VIEW DATABASE STATE TO crdb_collector;
GRANT VIEW DEFINITION    TO crdb_collector;
```

RDS for SQL Server: same as on-prem; `VIEW SERVER STATE` is grantable by the master user. msdb access is optional.

## Run

```bash
./collect.sh "mssql://crdb_collector:<password>@host:1433/your_database" ./out
# or without a URL
MSSQL_HOST=host MSSQL_PORT=1433 MSSQL_DB=your_database MSSQL_USER=crdb_collector MSSQL_PASSWORD=... ./collect.sh ./out
# drop statement text from workload sections
COLLECTOR_NO_SQL_TEXT=1 ./collect.sh "mssql://..." ./out
# trust a self-signed cert is already on (-C). Add flags with SQLCMD_EXTRA, e.g. SQLCMD_EXTRA="-N"
```

Passwords are passed through `SQLCMDPASSWORD`, never on the command line, and never written to the output.

## Runtime

Catalog sections finish in seconds. `C11_workload` (Query Store over 7 days, `dm_db_index_operational_stats`) and `C09__usage` are the slow ones: expect 1-5 minutes on databases with tens of thousands of objects. Everything is read-only and can run during business hours; Query Store reads take shared locks only on its own tables.

## Sections

| File | Content | Needs |
|---|---|---|
| C00_meta | version, edition, flavor, recovery model, isolation settings, sizes | none |
| C01-C07 | objects, heaps, PK types, type histogram, collations, sequences/identity, routines with T-SQL complexity score | VIEW DEFINITION for routine text |
| C08 (+__server, __ledger) | partitioning, temporal, in-memory, columnstore, broker, synonyms, security features; linked servers; ledger (2022) | server parts: VIEW SERVER STATE |
| C09 (+__usage) | FKs, CHECKs, function defaults, index inventory; unused indexes | VIEW DATABASE STATE |
| C10 (+__logins) | users, roles, column-level grants; login mapping and orphans | server principals visibility |
| C11 (+__querystore, __dmv, __waits) | table DML, perf counters, sessions, blocking; top statements; waits | VIEW DATABASE/SERVER STATE, Query Store on |
| C12 (+__log, __msdb) | CDC/replication readiness, LOB tables, log space; VLFs; backups and Agent | msdb read optional |
| C13 (+__msdb) | open transactions, DDL churn, DDL triggers; Agent jobs | msdb read optional |
| C14 (+__server) | CLR, cross-db and linked references, JSON/XML/full-text usage, TDE; server configuration | server part: VIEW SERVER STATE |
| C15 | connection facts, hosting, data size to move; target tier placeholder | none |

## Known limits

- Statement text from Query Store may contain literals for non-parameterized queries. Review `C11_workload` before sharing or set `COLLECTOR_NO_SQL_TEXT=1`.
- Server-scoped parts (`__server`, `__logins`, `__msdb`, `__waits`, `__dmv`) are expected to be blank on Azure SQL Database.
- `sys.dm_db_log_info` / `sys.dm_db_log_stats` need 2016 SP2 or later; the `C12__log` part is blanked below that.
- Data path for SQL Server to CockroachDB is AWS DMS / Striim / Qlik with CockroachDB as a PostgreSQL target; MOLT Fetch and Verify do not cover SQL Server. The assessment rules take this into account.

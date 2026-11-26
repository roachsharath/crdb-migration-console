# MySQL source collector

> **VALIDATION STATUS: syntax-reviewed, not executed.** No MySQL client was available where this was written. Column names were checked against the 5.7 / 8.0 / 8.4 information_schema and performance_schema references. Run it against a non-production copy first and file anything that breaks.

Read-only. Emits `collector-output.json` and `collector-report.md` per the contract in `../README.md`. No row data, no credentials, no writes.

## Supported versions

MySQL 5.7.22+ (JSON aggregation functions), 8.0, 8.4. MariaDB is not targeted. RDS, Aurora MySQL, Cloud SQL and Azure Database for MySQL are detected in `meta.flavor`.

Version-specific queries live in files named `.vMIN-MAX.` (e.g. `C09_constraints_indexes__check_constraints.v80016-99999.sql`) and are skipped automatically outside their range. Parts named `__opt_` are best-effort and never counted as redactions.

## Prerequisites

- `mysql` client 5.7+ (8.x client works against 5.7 servers)
- `python3` (stdlib only)
- Network path to the source on its port, TLS as required by the server (`MYSQL_EXTRA_ARGS="--ssl-mode=REQUIRED --ssl-ca=/path/ca.pem"`)
- `performance_schema=ON` on the server (default ON; on RDS/Aurora check the parameter group). Without it C11 workload parts are recorded as redactions and the assessment loses workload and hotspot evidence.

## Collector user (minimum privileges)

```sql
CREATE USER 'crdb_collector'@'%' IDENTIFIED BY '<strong password>';
GRANT SELECT ON performance_schema.* TO 'crdb_collector'@'%';
GRANT PROCESS, REPLICATION CLIENT ON *.* TO 'crdb_collector'@'%';
-- optional, enables the accounts list in C10 (no password hashes are read):
GRANT SELECT ON mysql.user TO 'crdb_collector'@'%';
-- optional, enables XA RECOVER in C14 on 8.0+:
GRANT XA_RECOVER_ADMIN ON *.* TO 'crdb_collector'@'%';
-- RDS/Aurora only, enables binlog retention in C12:
GRANT SELECT ON mysql.rds_configuration TO 'crdb_collector'@'%';
```

information_schema is readable by any account for the objects it can see. To see all user schemas the collector needs at least `SHOW VIEW` and `SELECT` metadata visibility, which `PROCESS` plus schema-level `SELECT` provides: `GRANT SELECT, SHOW VIEW ON <schema>.* TO 'crdb_collector'@'%'` for each application schema, or `ON *.*` if acceptable. `REPLICATION CLIENT` is what `SHOW MASTER STATUS` / `SHOW BINARY LOG STATUS` and `SHOW BINARY LOGS` need.

## Run

```bash
./collect.sh "mysql://crdb_collector:<password>@db.example.com:3306/appdb" ./out
# or with a login path so the password never touches the shell history:
mysql_config_editor set --login-path=crdb --host=db.example.com --user=crdb_collector --password
MYSQL_LOGIN_PATH=crdb ./collect.sh "" ./out
```

Options:

| Variable | Effect |
|---|---|
| `MYSQL_EXTRA_ARGS` | extra client flags (TLS, socket, timeouts) |
| `COLLECTOR_NO_SQL_TEXT=1` | drop normalized statement text from C11 |

The database in the URL only sets the default schema. All user schemas on the instance are inventoried; review `meta.user_schemas` and delete out-of-scope sections from the JSON before sharing if needed.

## Runtime

Seconds to a few minutes. information_schema.TABLES and STATISTICS on 5.7 can be slow with tens of thousands of tables; on 8.0 the wrapper sets `information_schema_stats_expiry=0` for the session so sizes and row estimates are fresh rather than cached.

## Output

```
out/
  collector-output.json   consumed by ../../assess/assess.py
  collector-report.md     human review copy
  sections/               raw per-query JSON; .err files explain redactions
```

## Section map

| Section | Source views |
|---|---|
| C00 meta | @@variables, global_status, SCHEMATA; Aurora part |
| C01-C07 | information_schema TABLES, COLUMNS, STATISTICS, KEY_COLUMN_USAGE, ROUTINES, TRIGGERS, EVENTS |
| C08 partitioning/special | PARTITIONS, VIEWS, generated columns, FULLTEXT/SPATIAL, row formats; 8.0 tablespaces part |
| C09 constraints/indexes | REFERENTIAL_CONSTRAINTS, STATISTICS; 8.0.16 CHECK part; 8.0.13 visibility/expression part |
| C10 privileges | COLUMN/TABLE/SCHEMA/USER_PRIVILEGES; opt mysql.user part |
| C11 workload | events_statements_summary_by_digest (by time, calls, mean), table_io_waits_summary_by_table, global_status |
| C12 CDC prereqs | binlog/GTID variables, retention parts per version, SHOW MASTER STATUS or SHOW BINARY LOG STATUS (8.4), SHOW BINARY LOGS, opt RDS retention |
| C13 open txn/DDL | INNODB_TRX, TABLES create/update times |
| C14 features | PLUGINS, engines, sql_mode flags, isolation, auth plugin parts, 8.0 SRIDs, opt XA RECOVER |
| C15 network | port, bind address, TLS settings, timeouts; target placeholder filled by the migrate skill |

## Known gaps

- Statement digests accumulate since server start; the report records `Uptime` as the window. For a short window, ask the DBA to `TRUNCATE performance_schema.events_statements_summary_by_digest` a day before running (this is the one write we ask for, and it is optional).
- `UPDATE_TIME` in information_schema.TABLES reflects DML, so C13 DDL frequency is a proxy.
- Temporary tables and session-level behaviour are invisible to the catalog; the long questionnaire covers them.
- C00 derives `version_num` with `CAST(SUBSTRING_INDEX(...) AS UNSIGNED)`; on 5.7 strict mode the trailing `-log` suffix raises a truncation warning only, not an error.

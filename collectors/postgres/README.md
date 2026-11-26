# PostgreSQL collector

Read-only inventory and workload profile of a PostgreSQL source (vanilla, RDS, Aurora,
Cloud SQL, AlloyDB, Azure, Neon) for a CockroachDB migration assessment.

## Run

```bash
# from a machine that can reach the database, with psql and python3 installed
./collect.sh "postgresql://USER:PASSWORD@HOST:5432/DBNAME?sslmode=require" ./out-DBNAME
```

One database per run. Run once per database you plan to migrate.

Optional:

```bash
COLLECTOR_NO_SQL_TEXT=1 ./collect.sh "<url>" ./out   # omit normalized statement text
```

Takes seconds on most databases. Catalog and statistics views only, no table scans.
Every statement runs with `statement_timeout = 600s` and `lock_timeout = 5s`.

## Recommended role

Any role that can connect works; more privilege means fewer blanks.

```sql
CREATE ROLE crdb_collector LOGIN PASSWORD '...';
GRANT CONNECT ON DATABASE mydb TO crdb_collector;
GRANT pg_read_all_stats, pg_read_all_settings TO crdb_collector;   -- or pg_monitor
GRANT USAGE ON SCHEMA app TO crdb_collector;                         -- every app schema
GRANT SELECT ON ALL SEQUENCES IN SCHEMA app TO crdb_collector;       -- sequence last_value
```

Without these:

| missing | effect |
|---|---|
| `pg_read_all_stats` | other users' statements hidden in `C11_workload.statements`, activity rows blank |
| `pg_read_all_settings` | a few restricted parameters (shared_preload_libraries) null |
| SELECT on sequences | `C06_sequences.last_value` null (`last_value_visible: false`) |
| superuser | `C01_object_inventory.large_objects` skipped (pg_largeobject) |

`pg_stat_statements` is strongly recommended. Without it, workload analysis falls back to
per-table DML counters and the section reports `available: false`.

## Output

See `../README.md` for the contract. Sections and what they answer:

| section | answers |
|---|---|
| C01 | how big, how many, where the LOB weight is |
| C02 | which tables cannot be sharded or replicated as-is |
| C03 | which primary keys will hotspot in CockroachDB |
| C04 | which column types need conversion (with the suggested target) |
| C05 | casing and collation decisions for the Schema Conversion Tool |
| C06 | sequences and identity columns to recreate in Finalize |
| C07 | routine, trigger and rule conversion effort |
| C08 | partitioning, inheritance, views, FDWs |
| C09 | constraints and indexes to drop for load and re-add in Finalize |
| C10 | roles and grants to recreate in Prepare |
| C11 | top statements, write rates, contention candidates, sizing inputs |
| C12 | whether MOLT Replicator can start today |
| C13 | long transactions, 2PC, isolation defaults |
| C14 | extensions with a compatibility note each, server parameters |
| C15 | version, TLS, flavor, placeholders for the target filled by Intake |

## Test

`test/fixture_schema.sql` creates a schema that trips every flag. Against a local server:

```bash
createdb molt_collector_test && psql -d molt_collector_test -f test/fixture_schema.sql
./collect.sh "postgresql:///molt_collector_test" /tmp/out
```

Validated on PostgreSQL 18.4 as superuser (15/15 sections) and as a plain read-only
role (14/15, large objects skipped). Version-sensitive columns are read through
`to_jsonb()` so the same files run on PostgreSQL 11 through 18 without branching, but only
18 has been executed so far.

## Known limits

- One database per run; cross-database references (dblink) are not followed.
- DDL frequency is not recorded by PostgreSQL. The collector reports DDL calls from
  `pg_stat_statements` when available and asks Intake for deploy cadence.
- Hot-range prediction is based on key type only. Actual write skew needs the workload
  window in `C11_workload.tables`.
- MOLT Fetch documents PostgreSQL 11 to 17. PostgreSQL 18 sources are flagged in C15.

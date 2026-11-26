# Recipe: MySQL -> CockroachDB

Covers MySQL 5.7-8.4, RDS/Aurora MySQL, MariaDB (best effort). Tools: `molt convert mysql`, `molt fetch`, `replicator mylogical`, `molt verify`. Same conventions as `postgres.md`; only the differences are spelled out.

```
SOURCE='mysql://migration_user:***@tcp(src-host:3306)/appdb'
TARGET='postgresql://migration_user:***@crdb-host:26257/appdb?sslmode=verify-full'
```

MySQL has one database = one schema. Fetch and Verify map it onto the CockroachDB `public` schema.

---

## Phase 4 Convert

```bash
mysqldump --no-data --skip-triggers --routines=false --events=false \
  --skip-add-drop-table --compact -u migration_user -p appdb > $BP/schema/source.sql
molt convert mysql --schema $BP/schema/source.sql \
  --url 'postgres://root@localhost:26257?sslmode=disable' --format crdb --out $BP/schema/target.sql
```

MySQL-specific edits:

| Hit | Edit |
|---|---|
| R-MY-040 UNSIGNED | `INT UNSIGNED` -> `INT8 CHECK (col >= 0)`; `BIGINT UNSIGNED` -> `DECIMAL(20,0)` |
| R-MY-041 SET | `STRING[]` or child table |
| R-MY-042 TINYINT(1) | decide BOOL or INT2 per column, add to type-map |
| R-MY-043 zero dates | remove `DEFAULT '0000-00-00'`; data fix on source: `UPDATE t SET d = NULL WHERE CAST(d AS CHAR) = '0000-00-00'` |
| R-MY-044 ON UPDATE CURRENT_TIMESTAMP | `updated_at TIMESTAMPTZ DEFAULT now() ON UPDATE now()` |
| R-MY-045 inline ENUM | `CREATE TYPE ... AS ENUM` or `STRING CHECK (col IN (...))` |
| AUTO_INCREMENT PK on hot table | `INT8 DEFAULT unique_rowid()` or UUID |
| Engine/charset clauses | delete; CockroachDB is UTF-8 |
| Indexes with prefix length `(col(20))` | expression index on `substring(col, 1, 20)` |

Type-map example:

```json
[{"table": "public.users", "column_type_map": [
   {"column": "is_active", "source_type": "tinyint(1)", "crdb_type": "BOOL"},
   {"column": "*", "source_type": "int unsigned", "crdb_type": "INT8"}]}]
```

**Gate / Blueprint writes:** as postgres.md.

---

## Phase 5 Prepare

Source (Delta migrations):

```sql
-- my.cnf / RDS parameter group; restart or parameter-group reboot
-- gtid_mode=ON, enforce_gtid_consistency=ON, binlog_format=ROW,
-- binlog_row_image=FULL, binlog_row_metadata=FULL (8.0.1+), binlog_expire_logs_seconds >= 7 days
CREATE USER 'migration_user'@'%' IDENTIFIED BY '***';
GRANT SELECT, RELOAD, REPLICATION SLAVE, REPLICATION CLIENT, SHOW VIEW ON *.* TO 'migration_user'@'%';
-- RDS: CALL mysql.rds_set_configuration('binlog retention hours', 168);
SHOW VARIABLES LIKE 'gtid_mode'; SHOW VARIABLES LIKE 'binlog_format'; SHOW MASTER STATUS;
```

Bulk-only migrations need just `SELECT`. Aurora MySQL: enable binlog in the cluster parameter group and use the writer endpoint.

Target: identical to postgres.md.

**Gate:** `molt verify --rows=false` shows the column set matches; `SHOW MASTER STATUS` returns a GTID set.

---

## Phase 6 Load

Bulk:

```bash
molt fetch --source "$SOURCE" --target "$TARGET" \
  --bucket-path "$BUCKET" \
  --table-handling truncate-if-exists \
  --export-concurrency 8 --table-concurrency 4 --row-batch-size 100000 \
  --type-map-file $BP/schema/type-map.json \
  --ignore-replication-check \
  --metrics-listen-addr 0.0.0.0:3030 --non-interactive 2>&1 | tee $BP/logs/fetch.log
```

Delta initial load: drop `--ignore-replication-check`. Fetch records the GTID set as `cdc_cursor` in its final log line, for example `"cdc_cursor":"b7f9e0fa-2753-1e1f-5d9b-2402ac810003:3-21"`. Copy it into the Blueprint; Replicator needs it.

Stats-based sharding is PostgreSQL-only; MySQL shards by PK range, so PK-less tables (R-ALL-010) load as one batch.

**Gate / Blueprint writes:** as postgres.md, plus the GTID `cdc_cursor`.

---

## Phase 7 Replicate

```bash
replicator mylogical \
  --sourceConn "$SOURCE" \
  --targetConn "$TARGET" \
  --targetSchema appdb.public \
  --defaultGTIDSet 'b7f9e0fa-2753-1e1f-5d9b-2402ac810003:3-21' \
  --stagingSchema appdb._replicator --stagingCreateSchema \
  --fetchMetadata \
  --metricsAddr :30005 --logDestination $BP/logs/replicator.log
```

`--fetchMetadata` is only needed when `binlog_row_metadata` is not FULL (5.7, early 8.0). Restart with a new GTID: `DELETE FROM appdb._replicator.memo;` then pass a new `--defaultGTIDSet`.

Lag check on source: `SHOW MASTER STATUS` (Executed_Gtid_Set) versus the applied GTID in Replicator metrics.

**Gate:** lag < 10 s for 30 min; no DDL or TRUNCATE on source during the window.

---

## Phases 8-11

Identical to postgres.md with these substitutions:

- Sequences: MySQL AUTO_INCREMENT values come from `SELECT table_name, auto_increment FROM information_schema.tables WHERE table_schema='appdb'`; if the target keeps a sequence, `setval` it with headroom.
- Verify: `molt verify --source "$SOURCE" --target "$TARGET"` compares the MySQL database to `public`. Collation `_ci` sources produce false mismatches on STRING PKs (R-MY-060); run Verify with a `--filter-path` on PK ranges if needed and spot-check.
- Failback: `replicator start --targetConn "$SOURCE" ...` with changefeed webhook path `/appdb` (no schema element for MySQL).
- Retire: nothing to drop on source besides the user; binlog retention can return to its previous value.

# Recipe: CockroachDB self-hosted -> CockroachDB self-hosted (cluster to cluster, or Cloud -> self-hosted)

Three paths. Pick in Design; the assessment sets `transfer_path` accordingly.

| Path | Granularity | Downtime | Live | Restrictions |
|---|---|---|---|---|
| **BACKUP / RESTORE** | cluster, database or table | final incremental + restore | no | version gate (same or +1 major); cluster restore needs an empty target |
| **Logical Data Replication (LDR)** | table | seconds | yes, uni- or bidirectional | self-hosted only; excluded tables: sequences, triggers, UDF references, expression indexes, multiple column families, composite-type PKs; both clusters v24.3+ (v25.x recommended) |
| **Physical Cluster Replication (PCR)** | whole virtual cluster | seconds | yes, one direction at a time | cluster virtualization; standby unreadable until failover; same-ish topology recommended |

Cloud -> self-hosted: only BACKUP/RESTORE (Cloud does not expose LDR/PCR to external clusters). Back up from Cloud with `AUTH=specified` into your bucket.

```
SRC='postgresql://root@src-lb:26257/defaultdb?sslmode=verify-full&sslrootcert=certs/ca.crt'
TGT='postgresql://root@tgt-lb:26257/defaultdb?sslmode=verify-full&sslrootcert=certs/ca.crt'
BUCKET='gs://customer-migration-bucket/crdb?AUTH=implicit'
```

---

## Phase 4 Convert (gate only)

As `crdb-to-cloud-advanced.md` Phase 4, plus for LDR:

```sql
-- tables that LDR will refuse
SELECT descriptor_name FROM crdb_internal.create_statements
WHERE database_name='appdb' AND descriptor_type='table'
  AND (create_statement ILIKE '%nextval(%' OR create_statement ILIKE '%FAMILY%,%' OR create_statement ILIKE '%CREATE TRIGGER%');
SELECT * FROM crdb_internal.create_function_statements WHERE database_name='appdb';   -- UDFs used in defaults/CHECKs
```

Those tables go to BACKUP/RESTORE inside the cutover window (a mixed plan is normal).

---

## Phase 5 Prepare

Both clusters:

```sql
SET CLUSTER SETTING kv.rangefeed.enabled = true;              -- LDR / changefeeds
CREATE EXTERNAL CONNECTION migration_bucket AS 'gs://customer-migration-bucket/crdb?AUTH=implicit';
```

LDR needs a connection from the destination to the source SQL port:

```sql
-- on DESTINATION
CREATE EXTERNAL CONNECTION source_cluster AS
  'postgresql://ldr_user:***@src-lb:26257/appdb?sslmode=verify-full&sslrootcert=<url-encoded ca.crt>';
-- on SOURCE
CREATE USER ldr_user WITH PASSWORD '***' REPLICATION;   -- REPLICATION option grants the stream privilege
```

PCR needs cluster virtualization on both clusters (`--virtualized` / `--virtualized-empty` at `cockroach start` or the documented conversion), and a `REPLICATION` user on the primary.

Users and grants: `grants.sql` from the collector (cluster-level RESTORE carries users; database/table restores and LDR do not).

**Gate:** dry-run RESTORE into `appdb_dryrun` works; for LDR `SHOW LOGICAL REPLICATION JOBS` accepts a one-table test stream; for PCR `SHOW VIRTUAL CLUSTER` on both.

---

## Phase 6 Load

### BACKUP/RESTORE

```sql
-- source
BACKUP INTO 'external://migration_bucket' AS OF SYSTEM TIME '-10s' WITH revision_history;          -- full cluster
-- or BACKUP DATABASE appdb INTO ...
BACKUP INTO LATEST IN 'external://migration_bucket' AS OF SYSTEM TIME '-10s';                       -- incrementals, hourly
-- target
RESTORE FROM LATEST IN 'external://migration_bucket';                                               -- cluster restore: target must be empty
-- or RESTORE DATABASE appdb FROM LATEST IN 'external://migration_bucket' WITH new_db_name='appdb';
```

Cluster restore brings users, grants, zone configs, cluster settings (most), jobs metadata; database restore brings the database, its tables, sequences, UDFs, views, TTL and zone configs.

### LDR (initial scan is part of the stream)

```sql
-- on DESTINATION, tables must already exist with identical schema (use SHOW CREATE TABLE from source), or let LDR create them:
CREATE LOGICALLY REPLICATED TABLE appdb.public.orders FROM TABLE appdb.public.orders
  ON 'external://source_cluster' WITH unidirectional;
-- for pre-created tables (several at once):
CREATE LOGICAL REPLICATION STREAM FROM TABLES (appdb.public.orders, appdb.public.customers)
  ON 'external://source_cluster' INTO TABLES (appdb.public.orders, appdb.public.customers)
  WITH mode = 'validated';     -- 'immediate' skips constraint checks for speed (no FKs / uniqueness on secondary indexes)
SHOW LOGICAL REPLICATION JOBS WITH DETAILS;   -- replicated_time, lag
```

Bidirectional (`WITH bidirectional ON 'external://dest_from_source'`) keeps both clusters writable during the bake period; last-write-wins by MVCC timestamp, conflicts land in per-table DLQ tables `appdb.crdb_replication.dlq_<id>_...`.

### PCR

```sql
-- on STANDBY (system virtual cluster)
CREATE VIRTUAL CLUSTER main FROM REPLICATION OF main
  ON 'postgresql://repl_user:***@src-lb:26257/?options=-ccluster%3Dsystem&sslmode=verify-full&sslrootcert=<url-encoded ca.crt>';
SHOW VIRTUAL CLUSTER main WITH REPLICATION STATUS;     -- replicated_time, replication_lag
```

**Gate:** BACKUP/RESTORE: dry-run restored and fingerprints match; LDR: `replicated_time` advancing, lag < 10 s, DLQ empty; PCR: `replication_lag` < 30 s.

---

## Phase 7 Replicate

BACKUP/RESTORE: keep incrementals running. LDR and PCR: the stream from Phase 6 continues. No DDL on replicated tables during LDR (schema changes on LDR tables must be applied on both sides identically and only some are allowed); PCR replicates DDL because it copies the whole keyspace.

---

## Phase 8 Finalize

- BACKUP/RESTORE database-level: users/grants (`grants.sql`), changefeeds, schedules, cluster settings; zone configs referencing old localities.
- LDR: create secondary indexes on the destination before starting (LDR replicates rows, indexes are maintained locally); sequences excluded by design, so recreate them and `setval` at cutover; UDFs, triggers and TTL re-created by hand.
- PCR: nothing; the standby is a byte copy. After failover, fix zone constraints for the new localities and recreate external connections/changefeed credentials if hostnames changed.

---

## Phase 9 Verify

```sql
-- both clusters, same AOST
SHOW EXPERIMENTAL_FINGERPRINTS FROM TABLE appdb.public.orders AS OF SYSTEM TIME '2026-09-24 12:00:00';
```

For LDR use the stream's `replicated_time` as the AOST on both sides. `molt verify --source "$SRC" --target "$TGT"` also works for CockroachDB-to-CockroachDB.

**Gate:** all fingerprints equal; no DLQ rows; jobs healthy.

---

## Phase 10 Cut over

- BACKUP/RESTORE: stop writes, final `BACKUP INTO LATEST`, `RESTORE`, verify, repoint. Rollback = repoint back.
- LDR unidirectional: stop writes on source, wait until `replicated_time` >= stop time, verify fingerprints, repoint. Failback = start a reverse stream first (bidirectional), or accept forward-only.
- PCR: `ALTER VIRTUAL CLUSTER main COMPLETE REPLICATION TO LATEST;` then `ALTER VIRTUAL CLUSTER main START SERVICE SHARED;` and repoint. Failback = `CREATE VIRTUAL CLUSTER ... FROM REPLICATION OF` in the reverse direction after the original primary is reset.

---

## Phase 11 Retire

`CANCEL JOB <ldr job>` / `ALTER VIRTUAL CLUSTER main STOP SERVICE; DROP VIRTUAL CLUSTER main` on the old side; drop external connections; `DROP USER ldr_user`; decommission nodes (`cockroach node decommission`) once the bake period ends.

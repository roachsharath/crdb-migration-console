# Assessment: postgres 16.4 `ma_sample`

**Status:** blocked  |  **Complexity:** C  |  **Effort:** 9.9 person-days (routines 1.6)  |  **Approach:** Phased Delta with Failback

## Table verdicts

| Verdict | Tables |
|---|---|
| MOLT-ready | 1 |
| fix-then-MOLT | 2 |
| manual | 2 |
| skip | 1 |

| Schema | Table | Rows | Size | Writes/s | Verdict | Rule hits |
|---|---|---|---|---|---|---|
| public | audit_log | 117,000,000 | 90 GB | 800 | **manual** | R-ALL-010(f), R-ALL-022(w), R-ALL-036(i), R-PG-081(b), R-PG-092(i), R-ALL-101(i), R-PG-100(f) |
| public | counters | 12 | 8 KB | 60 | **MOLT-ready** | R-ALL-023(w), R-ALL-060(w), R-ALL-122(w) |
| public | orders | 320,000,000 | 200 GB | 420 | **fix-then-MOLT** | R-ALL-020(f), R-ALL-022(w), R-PG-043(w), R-ALL-080(f), R-ALL-090(f), R-ALL-100(i), R-ALL-101(i) |
| public | room_bookings | 900,000 | 512 MB | 5 | **manual** | R-ALL-021(w), R-PG-040(f), R-PG-050(i), R-ALL-101(i), R-PG-100(f), R-PG-101(b) |
| public | customers | 12,000,000 | 8 GB | 15 | **fix-then-MOLT** | R-PG-041(f), R-PG-042(f), R-PG-045(f), R-PG-046(f), R-ALL-080(f), R-ALL-101(i), R-PG-103(f) |
| legacy | remote_prices | 5,000 | 1 MB | 0 | **skip** | - |

## Findings by severity

### BLOCKER

- **R-ALL-081** (migration) procedures with COMMIT/ROLLBACK inside: CockroachDB procedures support COMMIT/ROLLBACK only in limited PL/pgSQL forms. Rewrite transaction control into the app layer. [doc](https://docs.cockroachlabs.com/docs/stable/stored-procedures)
- **R-PG-080** (migration) non-PL/pgSQL languages: Only SQL and PL/pgSQL are supported. Rewrite or move to the app. [doc](https://docs.cockroachlabs.com/docs/stable/user-defined-functions)
- **R-PG-140** (migration) PG logical replication prerequisites: Set wal_level=logical, max_replication_slots>=1 free, max_wal_senders>=1 (restart needed); on RDS set rds.logical_replication=1. Replicator also needs REPLICA IDENTITY on PK-less tables. [doc](https://docs.cockroachlabs.com/docs/molt/molt-replicator)
- **R-PG-162** (migration) LISTEN/NOTIFY: Not supported. Replace with changefeeds (CDC to Kafka/webhook) or polling. [doc](https://docs.cockroachlabs.com/docs/stable/change-data-capture-overview)
- **R-PG-101** EXCLUDE constraints on 1 table(s): public.room_bookings. Fix: Not supported. Enforce in the app with SELECT FOR UPDATE, or a unique index over a derived key. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-081** RULEs unsupported on 1 table(s): public.audit_log. Fix: CREATE RULE is not supported. Replace with triggers, views, or app logic. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)

### FIX

- **R-ALL-070** (migration) sequences not migrated by Fetch: Create sequences on target in Convert; after final load run `SELECT setval('seq', <source last_value>+cache)` for each (Finalize checklist). Prefer unique_rowid()/UUID where possible. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-110** (migration) column-level privileges: Not supported. Expose views with the permitted columns and grant on the views. [doc](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility)
- **R-PG-163** (migration) advisory locks: Only transaction-scoped pg_advisory_xact_lock* exist; session-scoped pg_advisory_lock errors and pg_try_advisory_lock is a silent no-op. Audit call sites. [doc](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility)
- **R-ALL-020** sequential-key hotspot on 1 table(s): public.orders. Fix: High-write table with a sequential leading PK will hotspot one range. Switch to UUID / gen_random_uuid(), unique_rowid(), or a hash-sharded PK. Keep old id as a secondary column if the app needs it. [doc](https://docs.cockroachlabs.com/docs/stable/hash-sharded-indexes)
- **R-ALL-080** triggers on 2 table(s): public.orders, public.customers. Fix: Triggers exist in CockroachDB (v24.3+, PL/pgSQL) but MOLT does not convert them and they must be disabled during load. Drop, load, re-create in Finalize after review; move audit triggers to changefeeds where possible. [doc](https://docs.cockroachlabs.com/docs/stable/triggers)
- **R-ALL-090** partitioning on 1 table(s): public.orders. Fix: Load into one CockroachDB table (Fetch treats partitions as children; use table_rename_opts to merge with --use-copy). Re-partition on target only for locality or TTL reasons; CockroachDB partitioning requires Enterprise-style features on self-hosted. [doc](https://docs.cockroachlabs.com/docs/stable/partitioning)
- **R-PG-041** composite type column on 1 table(s): public.customers. Fix: CockroachDB has composite types but MOLT and drivers handle them poorly. Flatten into columns or store as JSONB (row_to_json on export). Seen in test: public.price_range failed pre-migration. [doc](https://docs.cockroachlabs.com/docs/stable/create-type)
- **R-PG-042** domain types on 1 table(s): public.customers. Fix: Inline the base type and re-add the domain CHECK as a table CHECK. Drop dependent views and generated columns first, recreate in Finalize. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-045** full text search columns on 1 table(s): public.customers. Fix: CockroachDB supports TSVECTOR/TSQUERY and inverted indexes on them, but MOLT cannot move the column. Drop the column, load, recompute with to_tsvector() as a computed column in Finalize. [doc](https://docs.cockroachlabs.com/docs/stable/full-text-search)
- **R-PG-046** citext on 1 table(s): public.customers. Fix: Use native CITEXT or STRING with lower()/ILIKE; the citext extension is a no-op. Add to type-map. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-103** row-level security on 1 table(s): public.customers. Fix: RLS is supported from v25.2; re-create policies in Finalize and confirm target version. Otherwise enforce in the app. [doc](https://docs.cockroachlabs.com/docs/stable/row-level-security)
- **R-PG-040** range types unsupported on 1 table(s): public.room_bookings. Fix: Split into two columns (lower, upper) plus optional CHECK; rewrite && / @> predicates. [doc](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility)
- **R-PG-100** GiST / SP-GiST / BRIN on 2 table(s): public.room_bookings, public.audit_log. Fix: GiST on geometry -> spatial inverted index; GiST on ranges/exclusion -> app logic; BRIN -> plain index or none. [doc](https://docs.cockroachlabs.com/docs/stable/inverted-indexes)
- **R-ALL-010** primary key required on 1 table(s): public.audit_log. Fix: MOLT Fetch shards by PK and Replicator needs one. Add a natural PK or a UUID column before migration; last resort `--skip-pk-check` (single batch, slow, no replication). [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)

### WARN

- **R-ALL-071** (migration) hot sequence: A sequence called >200/s is a contention point. Create with CACHE 256 (per-session) or replace with unique_rowid(). [doc](https://docs.cockroachlabs.com/docs/stable/create-sequence)
- **R-ALL-082** (migration) routine conversion effort: Score with ora2pg-style levels (see scoring.md). Use Continuum Migration Assistant for PL/pgSQL where available; T-SQL and PL/SQL packages are manual rewrites into PL/pgSQL or app code. [doc](https://docs.cockroachlabs.com/docs/stable/user-defined-functions)
- **R-ALL-091** (migration) materialized views: Supported but not auto-refreshed. Recreate in Finalize; schedule REFRESH MATERIALIZED VIEW externally. [doc](https://docs.cockroachlabs.com/docs/stable/views)
- **R-ALL-120** (migration) isolation level: App was built for weaker isolation. Enable READ COMMITTED on the cluster (`SET CLUSTER SETTING sql.txn.read_committed_isolation.enabled=true`) and default the app role to it, or add retry logic for SERIALIZABLE 40001 errors. Decide in Design. [doc](https://docs.cockroachlabs.com/docs/stable/read-committed)
- **R-ALL-121** (migration) long transactions: Long transactions under SERIALIZABLE raise retry and contention risk. Shorten, batch, or use READ COMMITTED; expect retries during bulk load. [doc](https://docs.cockroachlabs.com/docs/stable/transaction-retry-error-reference)
- **R-ALL-124** (migration) query patterns that behave differently: COUNT(*) is a full scan (no stats shortcut), large OFFSET pagination is slow (use keyset), SKIP LOCKED is supported but semantics differ under SERIALIZABLE. Review each. [doc](https://docs.cockroachlabs.com/docs/stable/performance-best-practices-overview)
- **R-ALL-125** (migration) connection count: Keep active connections around 4x vCPUs; add a pooler (PgBouncer/driver pool) or size the cluster up. [doc](https://docs.cockroachlabs.com/docs/stable/connection-pooling)
- **R-ALL-126** (migration) existing contention: Contention on source becomes retries on target. Identify the hot tables (R-ALL-122/123) and fix before cutover. [doc](https://docs.cockroachlabs.com/docs/stable/performance-recipes)
- **R-ALL-150** (migration) open transactions block snapshot: Long open transactions delay consistent snapshot / slot creation and bloat redo retention. Kill or finish them before starting Fetch with replication. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-151** (migration) DDL during replication: Replicator breaks on DDL. Freeze schema changes (and TRUNCATE, which is not captured) for the replication window; document the freeze in the cutover plan. [doc](https://docs.cockroachlabs.com/docs/molt/molt-replicator)
- **R-PG-161** (migration) unsupported extensions: Each needs a replacement: timescaledb/partman -> TTL + plain tables; pg_cron -> external scheduler; fdw/dblink -> app; pg_stat_statements -> SQL Activity; pgaudit -> audit logging. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-162** (migration) DDL inside transactions: Mixing DDL and DML in one transaction is restricted (schema change job model). ORMs with migration-in-transaction need autocommit_before_ddl or separate transactions. [doc](https://docs.cockroachlabs.com/docs/stable/online-schema-changes)
- **R-ALL-022** timestamp-leading index hotspot on 2 table(s): public.orders, public.audit_log. Fix: Append-only writes pile onto the last range. Use a hash-sharded secondary index (USING HASH) or prefix with a low-cardinality column. [doc](https://docs.cockroachlabs.com/docs/stable/hash-sharded-indexes)
- **R-PG-043** ENUM types on 1 table(s): public.orders. Fix: Supported. Create the ENUM types on target before tables (Fetch drop-on-target-and-recreate maps to STRING). Add to Convert step, keep label order. [doc](https://docs.cockroachlabs.com/docs/stable/enum)
- **R-ALL-021** sequential key (low write rate) on 1 table(s): public.room_bookings. Fix: Acceptable at this write rate. Still remove the sequence dependency (Fetch does not migrate sequences); consider unique_rowid() default. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)
- **R-ALL-023** single-row / counter contention on 1 table(s): public.counters. Fix: Small hot table (counters, config rows) serialises writes. Move counters to per-shard rows summed on read, or to the app cache; expect retry errors otherwise. [doc](https://docs.cockroachlabs.com/docs/stable/performance-best-practices-overview)
- **R-ALL-060** STRING PK collation mismatch on 1 table(s): public.counters. Fix: MOLT Verify and DMS validation compare PK order; non-binary source collation vs CockroachDB byte order causes false mismatches. Use COLLATE "C" on source query side or a matching COLLATE on target, or accept and spot-check. [doc](https://docs.cockroachlabs.com/docs/molt/molt-verify)
- **R-ALL-122** same-row contention on 1 table(s): public.counters. Fix: Many updates to the same rows serialise. Redesign to append rows, use SELECT FOR UPDATE to order waits, or move the counter out. Test under load before cutover. [doc](https://docs.cockroachlabs.com/docs/stable/performance-best-practices-overview)

### INFO

- **R-ALL-111** (migration) users and roles: Dumps, Fetch and BACKUP/RESTORE (database level) do not carry users. Generate a grants script in Prepare from the collector output. [doc](https://docs.cockroachlabs.com/docs/stable/grant)
- **R-ALL-123** (migration) shadow test list: Copy top_sql into the Blueprint verify section; run each on the loaded target with EXPLAIN ANALYZE and compare latency. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)
- **R-ALL-130** (migration) sizing heuristic: HEURISTIC. Node count = max(3, ceil(total_size_bytes*3 (RF) / 2.5 TB per node), ceil(peak_qps / 8000 per 8-vCPU node)). Tier: Basic if <10 GB and <500 qps and no private connectivity; Standard if <~1 TB and bursty; Advanced/self-hosted otherwise or when PCR/private link/multi-region needed. Validate with a load test. [doc](https://docs.cockroachlabs.com/docs/stable/recommended-production-settings)
- **R-PG-160** (migration) partially supported extensions: CREATE EXTENSION is a no-op; postgis/pg_trgm/pgcrypto/vector are partially built in, btree_gin/gist are not (use inverted/normal indexes). Test the specific functions used. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-161** (migration) temp tables / cursors: Temp tables supported (sql.defaults.experimental_temporary_tables.enabled); cursors partially. Test the routines that use them. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-100** FKs during load on 1 table(s): public.orders. Fix: Drop FKs before IMPORT for speed and to avoid ordering failures; re-add in Finalize (Finalize checklist). [doc](https://docs.cockroachlabs.com/docs/molt/migration-overview)
- **R-ALL-101** secondary indexes during load on 4 table(s): public.orders, public.customers, public.room_bookings, public.audit_log. Fix: Fetch drop-on-target-and-recreate creates only PK and NOT NULL. Create secondary indexes in Finalize (after load) to avoid write amplification during IMPORT. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-PG-050** INT is INT8 on 1 table(s): public.room_bookings. Fix: CockroachDB INT = INT8. Keep INT4 explicitly if the app/driver expects 32-bit, or set default_int_size=4 on the target. [doc](https://docs.cockroachlabs.com/docs/stable/int)
- **R-ALL-036** JSON becomes JSONB on 1 table(s): public.audit_log. Fix: JSON maps to JSONB (key order and whitespace not preserved, duplicate keys collapsed). Verify may flag textual mismatch; compare semantically. [doc](https://docs.cockroachlabs.com/docs/stable/jsonb)
- **R-PG-092** UNLOGGED on 1 table(s): public.audit_log. Fix: Becomes a normal replicated table. If it was a cache, consider TTL or leaving it out.

## Load time and sizing (heuristic)

- Estimated load: IMPORT INTO via bucket 0.6 h, COPY/direct-copy 1.8 h
- Nodes 3 x 8 vCPU (24 vCPU), replicated storage 1170.0 GB, recommended tier: Standard
- Connection pooler recommended (peak connections exceed 4 x vCPU)
- Validate with a load test before Design sign-off.


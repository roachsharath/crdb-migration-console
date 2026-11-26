# Assessment: postgresql PostgreSQL 18.4 (Homebrew) on aarch64-apple-darwin25.4.0, compiled by Apple clang version 21.0.0 (clang-2100.0.123.102), 64-bit `molt_collector_test`

**Status:** blocked  |  **Complexity:** C  |  **Effort:** 8.1 person-days (routines 0.3)  |  **Approach:** Phased Delta with Failback

## Table verdicts

| Verdict | Tables |
|---|---|
| MOLT-ready | 4 |
| fix-then-MOLT | 5 |
| manual | 3 |
| skip | 0 |

| Schema | Table | Rows | Size | Writes/s | Verdict | Rule hits |
|---|---|---|---|---|---|---|
| app | customers | 500 | 336 KB | 0 | **manual** | R-ALL-021(w), R-ALL-025(i), R-ALL-030(f), R-ALL-032(f), R-ALL-035(f), R-ALL-036(i), R-PG-040(f), R-PG-041(f), R-PG-042(f), R-PG-044(f), R-PG-045(f), R-PG-046(f), R-PG-047(b), R-PG-050(i), R-ALL-101(i), R-ALL-102(f), R-PG-103(f) |
| app | events | 0 | 16 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-021(w), R-ALL-025(i) |
| app | ident | 0 | 8 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-021(w), R-PG-050(i) |
| app | orders | 2,000 | 248 KB | 0 | **fix-then-MOLT** | R-ALL-021(w), R-PG-050(i), R-ALL-080(f), R-ALL-090(f), R-ALL-100(i), R-PG-102(f) |
| Legacy | Accounts | 0 | 8 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-PG-050(i), R-ALL-100(i) |
| app | child | 0 | 8 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-ALL-010(f), R-PG-050(i), R-PG-090(f) |
| app | hp | 0 | 16 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-ALL-010(f), R-PG-050(i), R-ALL-090(f) |
| app | log | 0 | 8 KB | 0 | **manual** | R-ALL-004(i), R-ALL-010(f), R-PG-081(b) |
| app | log_uniq | 0 | 16 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-ALL-011(f), R-PG-050(i) |
| app | parent | 0 | 16 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-PG-050(i), R-PG-090(f) |
| app | rooms | 0 | 24 KB | 0 | **manual** | R-ALL-004(i), R-PG-040(f), R-PG-050(i), R-ALL-101(i), R-PG-100(f), R-PG-101(b) |
| app | scratch | 0 | 16 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-PG-050(i), R-PG-092(i) |

## Findings by severity

### BLOCKER

- **R-ALL-081** (migration) procedures with COMMIT/ROLLBACK inside: CockroachDB procedures support COMMIT/ROLLBACK only in limited PL/pgSQL forms. Rewrite transaction control into the app layer. [doc](https://docs.cockroachlabs.com/docs/stable/stored-procedures)
- **R-PG-140** (migration) PG logical replication prerequisites: Set wal_level=logical, max_replication_slots>=1 free, max_wal_senders>=1 (restart needed); on RDS set rds.logical_replication=1. Replicator also needs REPLICA IDENTITY on PK-less tables. [doc](https://docs.cockroachlabs.com/docs/molt/molt-replicator)
- **R-PG-047** extension types without CockroachDB equivalent on 1 table(s): app.customers. Fix: Store as STRING and move path/cube logic to the app, or exclude the table. Manual work. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-081** RULEs unsupported on 1 table(s): app.log. Fix: CREATE RULE is not supported. Replace with triggers, views, or app logic. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-101** EXCLUDE constraints on 1 table(s): app.rooms. Fix: Not supported. Enforce in the app with SELECT FOR UPDATE, or a unique index over a derived key. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)

### FIX

- **R-ALL-070** (migration) sequences not migrated by Fetch: Create sequences on target in Convert; after final load run `SELECT setval('seq', <source last_value>+cache)` for each (Finalize checklist). Prefer unique_rowid()/UUID where possible. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-110** (migration) column-level privileges: Not supported. Expose views with the permitted columns and grant on the views. [doc](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility)
- **R-ALL-010** primary key required on 3 table(s): app.child, app.hp, app.log. Fix: MOLT Fetch shards by PK and Replicator needs one. Add a natural PK or a UUID column before migration; last resort `--skip-pk-check` (single batch, slow, no replication). [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-PG-090** table inheritance on 2 table(s): app.child, app.parent. Fix: Unsupported. Flatten: create standalone tables, load parent with `SELECT * FROM ONLY parent`, re-add FKs. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-030** XML unsupported on 1 table(s): app.customers. Fix: Store as STRING or BYTES; no XML functions in CockroachDB. Rewrite xpath usage in the app. [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-032** MONEY type on 1 table(s): app.customers. Fix: Map to DECIMAL(19,4). Add to --type-map-file. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/decimal)
- **R-ALL-035** computed columns via Fetch on 1 table(s): app.customers. Fix: Fetch cannot write to computed columns. Add a column_exclusion_opts entry with add_computed_def=true in --transformations-file, or drop and re-add the column in Finalize. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-PG-040** range types unsupported on 2 table(s): app.customers, app.rooms. Fix: Split into two columns (lower, upper) plus optional CHECK; rewrite && / @> predicates. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/postgresql-compatibility)
- **R-PG-041** composite type column on 1 table(s): app.customers. Fix: CockroachDB has composite types but MOLT and drivers handle them poorly. Flatten into columns or store as JSONB (row_to_json on export). Seen in test: public.price_range failed pre-migration. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/create-type)
- **R-PG-042** domain types on 1 table(s): app.customers. Fix: Inline the base type and re-add the domain CHECK as a table CHECK. Drop dependent views and generated columns first, recreate in Finalize. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-044** hstore on 1 table(s): app.customers. Fix: Convert to JSONB with hstore_to_jsonb() in a view or pre-processing script; rewrite -> and ? operators to JSONB equivalents. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/jsonb)
- **R-PG-045** full text search columns on 1 table(s): app.customers. Fix: CockroachDB supports TSVECTOR/TSQUERY and inverted indexes on them, but MOLT cannot move the column. Drop the column, load, recompute with to_tsvector() as a computed column in Finalize. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/full-text-search)
- **R-PG-046** citext on 1 table(s): app.customers. Fix: Use native CITEXT or STRING with lower()/ILIKE; the citext extension is a no-op. Add to type-map. NOTE (MOLT v1.4.1): column exclusion does not work for this type; read from a source-side staging view that casts the column (see recipes/postgres.md Phase 6 pre-step). [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-ALL-102** hash index on 1 table(s): app.customers. Fix: Not supported; use a normal B-tree index (or hash-sharded for hotspots). [doc](https://docs.cockroachlabs.com/docs/stable/sql-feature-support)
- **R-PG-103** row-level security on 1 table(s): app.customers. Fix: RLS is supported from v25.2; re-create policies in Finalize and confirm target version. Otherwise enforce in the app. [doc](https://docs.cockroachlabs.com/docs/stable/row-level-security)
- **R-ALL-090** partitioning on 2 table(s): app.hp, app.orders. Fix: Load into one CockroachDB table (Fetch treats partitions as children; use table_rename_opts to merge with --use-copy). Re-partition on target only for locality or TTL reasons; CockroachDB partitioning requires Enterprise-style features on self-hosted. [doc](https://docs.cockroachlabs.com/docs/stable/partitioning)
- **R-ALL-011** primary key required on 1 table(s): app.log_uniq. Fix: Promote the unique NOT NULL index to the PRIMARY KEY in the converted DDL. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)
- **R-ALL-080** triggers on 1 table(s): app.orders. Fix: Triggers exist in CockroachDB (v24.3+, PL/pgSQL) but MOLT does not convert them and they must be disabled during load. Drop, load, re-create in Finalize after review; move audit triggers to changefeeds where possible. [doc](https://docs.cockroachlabs.com/docs/stable/triggers)
- **R-PG-102** DEFERRABLE constraints on 1 table(s): app.orders. Fix: Not supported; FKs are checked at statement end. Reorder inserts in the app or drop DEFERRABLE. [doc](https://docs.cockroachlabs.com/docs/stable/foreign-key)
- **R-PG-100** GiST / SP-GiST / BRIN on 1 table(s): app.rooms. Fix: GiST on geometry -> spatial inverted index; GiST on ranges/exclusion -> app logic; BRIN -> plain index or none. [doc](https://docs.cockroachlabs.com/docs/stable/inverted-indexes)

### WARN

- **R-ALL-061** (migration) identifier casing: Mixed-case identifiers need quoting everywhere. Decide in Convert: lower-case all (and fix app SQL) or keep quotes and run Fetch/Verify with --case-sensitive. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)
- **R-ALL-082** (migration) routine conversion effort: Score with ora2pg-style levels (see scoring.md). Use Continuum Migration Assistant for PL/pgSQL where available; T-SQL and PL/SQL packages are manual rewrites into PL/pgSQL or app code. [doc](https://docs.cockroachlabs.com/docs/stable/user-defined-functions)
- **R-ALL-091** (migration) materialized views: Supported but not auto-refreshed. Recreate in Finalize; schedule REFRESH MATERIALIZED VIEW externally. [doc](https://docs.cockroachlabs.com/docs/stable/views)
- **R-ALL-120** (migration) isolation level: App was built for weaker isolation. Enable READ COMMITTED on the cluster (`SET CLUSTER SETTING sql.txn.read_committed_isolation.enabled=true`) and default the app role to it, or add retry logic for SERIALIZABLE 40001 errors. Decide in Design. [doc](https://docs.cockroachlabs.com/docs/stable/read-committed)
- **R-ALL-021** sequential key (low write rate) on 4 table(s): app.customers, app.events, app.ident, app.orders. Fix: Acceptable at this write rate. Still remove the sequence dependency (Fetch does not migrate sequences); consider unique_rowid() default. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)

### INFO

- **R-ALL-111** (migration) users and roles: Dumps, Fetch and BACKUP/RESTORE (database level) do not carry users. Generate a grants script in Prepare from the collector output. [doc](https://docs.cockroachlabs.com/docs/stable/grant)
- **R-ALL-130** (migration) sizing heuristic: HEURISTIC. Node count = max(3, ceil(total_size_bytes*3 (RF) / 2.5 TB per node), ceil(peak_qps / 8000 per 8-vCPU node)). Tier: Basic if <10 GB and <500 qps and no private connectivity; Standard if <~1 TB and bursty; Advanced/self-hosted otherwise or when PCR/private link/multi-region needed. Validate with a load test. [doc](https://docs.cockroachlabs.com/docs/stable/recommended-production-settings)
- **R-ALL-004** scope on 10 table(s): Legacy.Accounts, app.child, app.events, app.hp, app.ident, app.log, app.log_uniq, app.parent (+2 more). Fix: Empty table. Confirm whether it should be migrated or skipped.
- **R-PG-050** INT is INT8 on 10 table(s): Legacy.Accounts, app.child, app.customers, app.hp, app.ident, app.log_uniq, app.orders, app.parent (+2 more). Fix: CockroachDB INT = INT8. Keep INT4 explicitly if the app/driver expects 32-bit, or set default_int_size=4 on the target. [doc](https://docs.cockroachlabs.com/docs/stable/int)
- **R-ALL-100** FKs during load on 2 table(s): Legacy.Accounts, app.orders. Fix: Drop FKs before IMPORT for speed and to avoid ordering failures; re-add in Finalize (Finalize checklist). [doc](https://docs.cockroachlabs.com/docs/molt/migration-overview)
- **R-ALL-025** timestamp-leading index (low or unknown write rate) on 2 table(s): app.customers, app.events. Fix: A timestamp-led index writes to one range end. Fine at this write rate; if the rate is unknown (collector had no stats window) confirm in intake and consider a hash-sharded index only when inserts exceed ~50/s. [doc](https://docs.cockroachlabs.com/docs/stable/hash-sharded-indexes)
- **R-ALL-036** JSON becomes JSONB on 1 table(s): app.customers. Fix: JSON maps to JSONB (key order and whitespace not preserved, duplicate keys collapsed). Verify may flag textual mismatch; compare semantically. [doc](https://docs.cockroachlabs.com/docs/stable/jsonb)
- **R-ALL-101** secondary indexes during load on 2 table(s): app.customers, app.rooms. Fix: Fetch drop-on-target-and-recreate creates only PK and NOT NULL. Create secondary indexes in Finalize (after load) to avoid write amplification during IMPORT. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-PG-092** UNLOGGED on 1 table(s): app.scratch. Fix: Becomes a normal replicated table. If it was a cache, consider TTL or leaving it out.

## Load time and sizing (heuristic)

- Estimated load: IMPORT INTO via bucket 0.0 h, COPY/direct-copy 0.0 h
- Nodes 3 x 8 vCPU (24 vCPU), replicated storage 0.0 GB, recommended tier: Basic
- Validate with a load test before Design sign-off.

## Collector coverage notes

Facts the collector could not provide; rules depending on them did not fire.

- postgresql: 4 child partitions folded into their parents (not listed as tables)
- postgresql: max_lob_bytes not collected (toast bytes used as lob_bytes)
- postgresql: only flagged columns are listed per table (C04.flagged_columns); plain int8/text/uuid columns are not enumerated
- postgresql: per-table secondary index inventory is partial (non-btree, expression, partial and temporal-leading only)
- postgresql: pg_stat_user_tables window unknown (stats never reset); write_rate_rps left absent
- postgresql: same_row_update_ratio not derivable from pg_stat_user_tables
- postgresql: sequence calls_per_sec not collected
- postgresql: peak_connections is the value at collection time, not a peak; p99_txn_duration_s not collected
- postgresql: ddl_per_day not derivable (no DDL history in PostgreSQL)
- postgresql: listen_notify, temp_tables, cursors, ddl_in_txn, xa usage are not observable from catalogs; ask in intake
- dropped 1 non-table relation(s) referenced by other sections (views/mviews): app.mv_totals


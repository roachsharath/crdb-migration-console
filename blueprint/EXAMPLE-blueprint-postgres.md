# Migration Blueprint: EXAMPLE (PostgreSQL 16 on RDS, `ma_sample`)

Filled example based on the internal MOLT test database. Table names are representative. Connection strings are placeholders. Use this to see what a completed Blueprint looks like after Phase 4.

Blueprint ID: `BP-internal-pg16-20260924`
Owner (EA): <EA name>
Customer lead: (internal test)
Last updated: 2026-09-24 by <EA name>

---

## 1. Summary

| Field | Value |
|---|---|
| Customer | Internal MOLT test (stand-in for a mid-size PG customer) |
| Source | PostgreSQL 16.14 on AWS RDS (us-east-1) |
| Target | Cloud Advanced, AWS us-east-1, CockroachDB v26.2 |
| Scope | 1 schema (`public`), 30 tables, 20 extensions, ~18 GB |
| Approach | Delta Migration (Fetch + Replicator, short write-freeze cutover) |
| Complexity | B (fixes and some rewrite) |
| Estimated effort | 9 person-days: EA 5, customer 4 |
| Risk level | Medium |
| Go-live target | 2026-11-15 |
| Current phase | 4 (Convert complete, DDL applied clean to scratch) |

Top risks:

| # | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| 1 | 106 PL/pgSQL functions, 14 tables depend on them at write time | High | High | Class A/B via Continuum Assistant, class C rewritten in app; app team confirms call list | App lead |
| 2 | Composite-type columns (`price_range`) failed MOLT pre-migration step | Medium | Medium | Flatten to two columns before Fetch (edit log 3) | EA |
| 3 | `orders` has sequential BIGSERIAL PK, 40 percent of writes | High | Medium | Keep INT8 for compatibility, add hash-sharded secondary index on `created_at`; revisit UUID post-cutover | EA + app |

## 2. Intake answers

| ID | Answer | Unknown until | Owner |
|---|---|---|---|
| I01 | Exit RDS PG before reserved-instance renewal; done means app serves 100 percent traffic from CockroachDB with p99 under 50 ms | | |
| I02 | PostgreSQL 16.14, RDS | | |
| I03 | Cloud Advanced, AWS us-east-1, single region | | |
| I04 | 18 GB, 1 schema, 30 tables, largest `order_items` 6 GB | | |
| I05 | Under 15 minutes | | |
| I06 | Saturdays 02:00-06:00 ET, no change freeze until Dec 15 | | |
| I07 | Must be able to fail back within 4 hours, no data loss | | |
| I08 | 2026-11-15, RI renewal 2026-12-01 | | |
| I09 | `orders-api` (Go, pgx, PgBouncer), `reporting` (Python, SQLAlchemy, read-only) | | |
| I10 | Hotspot on `orders` inserts; nightly report query runs 40 s; occasional deadlocks on `inventory` | | |
| I11 | 106 functions, 3 procedures, 9 triggers, 2 rules; app calls 22 functions directly | | |
| I12 | None today; `rds.logical_replication` can be enabled in a maintenance window | | |
| I13 | Yes | | |
| I14 | DDL, counts and stats; no row data | | |
| I15 | Full MOLT Verify plus app smoke test | | |

## 3. Collector summary

Method: collector script `postgres/collect.sh v1` run on 2026-09-22.
Raw report: `reports/ma_sample-20260922.json`

| Section | Headline finding | Detail location |
|---|---|---|
| C01_object_inventory | 30 tables, 18 GB, largest `order_items` 6 GB / 41 M rows; 2 materialized views; 3 range, 1 list, 1 hash partitioned parents | report C01 |
| C02_tables_without_pk | 2 tables: `audit_log`, `staging_import` | report C02 |
| C03_pk_types | 21 BIGSERIAL/IDENTITY PKs, 5 UUID, 2 composite, 2 none; `events` has timestamp-leading index | report C03 |
| C04_type_histogram | composite type column x1, domain columns x7, hstore x1, tsvector x2, int4range x1, citext x2, ltree x1, money x1, generated column x1, ENUM x5 | report C04 |
| C05_collation | en_US.UTF-8, all identifiers lower case, no column collations | report C05 |
| C06_sequences | 21 sequences, max `orders_id_seq` = 88,412,905 | report C06 |
| C07_routines | 106 functions (PL/pgSQL 98, SQL 8), 3 procedures (1 with COMMIT), 9 triggers, 2 rules | report C07 |
| C08_partitioning_special | 5 partitioned parents (27 partitions), 1 inheritance tree (`events` -> `events_2024`, `events_2025`), 2 matviews, 1 `postgres_fdw` foreign table | report C08 |
| C09_constraints_indexes | 34 FKs (2 cross-schema, 3 DEFERRABLE), 61 btree, 2 GIN, 1 GiST, 1 hash index, 1 EXCLUDE USING gist, 2 RLS policies, 4 partial indexes | report C09 |
| C10_privileges | 3 roles, no column-level grants, password auth | report C10 |
| C11_workload | peak 1,850 tps; 4 statements over 1 s; 2 deadlocks/day on `inventory`; WAL 1.9 GB/h at peak | report C11 |
| C12_cdc_prereqs | wal_level=replica today; needs `rds.logical_replication=1` and reboot; `audit_log` needs REPLICA IDENTITY FULL | report C12 |
| C13_open_txn_ddl | longest txn 14 s; DDL 0-2/day from Flyway | report C13 |
| C14_features_extensions | 20 extensions incl. hstore, citext, ltree, pg_trgm, postgres_fdw, uuid-ossp; advisory locks used by job runner; no XA, no LISTEN/NOTIFY; 1 UNLOGGED table | report C14 |
| C15_network_target | RDS public endpoint with SSL; S3 bucket reachable from MOLT host; target Advanced cluster not yet created | report C15 |

## 4. Assessment

### 4.1 Per-table verdicts (excerpt, 30 rows in full Blueprint)

| Schema.table | Rows | Size | Verdict | Reasons (rule IDs) | Fix | Wave |
|---|---|---|---|---|---|---|
| public.customers | 2.1 M | 900 MB | fix-then-MOLT | R-PG-046, R-PG-042 | citext -> STRING + lower() index; domain `email_addr` -> TEXT + CHECK | 1 |
| public.orders | 88 M | 4.2 GB | fix-then-MOLT | R-ALL-020, PG-TRIGGER | keep INT8 PK, hash-sharded index on `created_at`; trigger `orders_audit` -> app | 2 |
| public.order_items | 41 M | 6.0 GB | MOLT-ready | | | 2 |
| public.products | 120 K | 60 MB | fix-then-MOLT | R-PG-041, R-PG-044, R-PG-045 | `price_range` composite -> `price_min`, `price_max`; `attrs` hstore -> JSONB; drop `search_tsv` + GIN, use app search | 1 |
| public.inventory | 3.4 M | 400 MB | fix-then-MOLT | PG-CONTENTION, R-PG-102 | READ COMMITTED + retries; deferrable FK -> immediate | 1 |
| public.events | 210 M | 5.1 GB | manual | PG-INHERITANCE, R-ALL-022 | flatten `events_2024/2025` into `events` with `SELECT * FROM ONLY`; hash-sharded index on `ts` | 3 |
| public.events_2024 | 90 M | | skip | folded into events | | |
| public.events_2025 | 120 M | | skip | folded into events | | |
| public.bookings | 800 K | 90 MB | fix-then-MOLT | R-PG-101, R-PG-040 | `during int4range` -> `start_at`, `end_at`; EXCLUDE -> app check + unique partial index | 1 |
| public.categories | 5 K | 2 MB | fix-then-MOLT | R-PG-047 | ltree -> STRING path + materialized parent_id | 1 |
| public.payments | 30 M | 1.1 GB | fix-then-MOLT | R-ALL-032, PG-RLS | money -> DECIMAL(19,4); RLS policies recreated on CRDB (v25.2+) | 2 |
| public.audit_log | 60 M | 900 MB | fix-then-MOLT | R-ALL-010, PG-UNLOGGED | add `id UUID DEFAULT gen_random_uuid()` PK; UNLOGGED -> regular | 3 |
| public.staging_import | 0 | 0 | skip | R-ALL-010, empty | out of scope, agreed | |
| public.remote_prices | ext | | skip | PG-FDW | foreign table; replaced by nightly job | |
| public.sales_by_day (matview) | | 40 MB | manual | PG-MATVIEW | recreate as CRDB materialized view, REFRESH via schedule | 3 |
| public.metrics (hash partitioned) | 12 M | 500 MB | fix-then-MOLT | R-ALL-090 | load as single table; no partitioning on target | 2 |
| ... 14 more MOLT-ready tables | | | MOLT-ready | | | 1-2 |

Summary: 15 MOLT-ready, 10 fix-then-MOLT, 2 manual, 3 skip.

### 4.2 Incompatibility list

| # | Object | Finding | Rule | Fix | Effort | Phase applied |
|---|---|---|---|---|---|---|
| 1 | products.price_range | composite type `public.price_range` as column; MOLT pre-migration step 3/36 failed | R-PG-041 | two DECIMAL columns | low | Convert |
| 2 | 7 columns | domains (`email_addr`, `positive_int`, ...) | R-PG-042 | inline base type + CHECK; drop dependent views and generated column first, recreate after | medium | Convert |
| 3 | products.attrs | hstore | R-PG-044 | JSONB via `hstore_to_jsonb` in transformation | low | Convert + Fetch transform |
| 4 | products.search_tsv, articles.body_tsv | tsvector + GIN/GiST FTS | R-PG-045 | drop; app-side search or pg_trgm-style LIKE on STRING with inverted index | medium | Convert + App |
| 5 | events tree | table inheritance | PG-INHERITANCE | flatten with `SELECT * FROM ONLY`, re-add FKs | medium | Convert |
| 6 | 9 triggers, 9 trigger functions | triggers | PG-TRIGGER | 6 -> app logic, 3 recreated as CRDB triggers (v24.3+) after review | high | App + Finalize |
| 7 | proc `close_month()` | procedure with COMMIT | R-ALL-081 | rewrite as app-driven batches | medium | App |
| 8 | 2 rules on `orders_view` | RULEs | PG-RULE | replace with app logic | low | App |
| 9 | inventory_sku_hash_idx | hash index | R-ALL-102 | btree | low | Convert |
| 10 | bookings.during | int4range + EXCLUDE USING gist | R-PG-040, R-PG-101 | two INT8 columns + app overlap check | medium | Convert + App |
| 11 | payments, customers | RLS policies | PG-RLS | recreate policies on CRDB | low | Finalize |
| 12 | 3 FKs | DEFERRABLE INITIALLY DEFERRED | R-PG-102 | immediate FKs; app inserts parent first | low | Convert |
| 13 | audit_log, staging_import | no PK | R-ALL-010 | UUID PK / skip | low | Convert |
| 14 | remote_prices | postgres_fdw | PG-FDW | drop, nightly job | low | Convert |
| 15 | customers.email, users.handle | citext | R-PG-046 | STRING + index on lower() | low | Convert |
| 16 | categories.path | ltree | R-PG-047 | STRING + parent_id | medium | Convert + App |
| 17 | payments.amount | money | R-ALL-032 | DECIMAL(19,4) | low | Convert |
| 18 | audit_log | UNLOGGED | PG-UNLOGGED | regular table | low | Convert |
| 19 | 2 FKs | cross-schema FKs to `archive` | R-ALL-100 | supported; ensure `archive` schema in scope | low | Convert |
| 20 | 21 sequences | not migrated by Fetch | PG-SEQUENCE | setval after load, gap 1000 | low | Finalize |
| 21 | 4 rows in bookings | data violates new CHECK after domain inline | manual finding (load-time constraint violation) | fix_data.sql on source before Fetch | low | Convert |

### 4.3 Routine conversion

| Routine | Type | Lines | Called by app | Class | Disposition |
|---|---|---|---|---|---|
| 84 lookup and formatting functions | function (SQL, PL/pgSQL) | 5-30 | 14 yes | A | convert (Continuum Assistant / molt convert) |
| 18 functions using temp tables, EXCEPTION blocks, dynamic SQL | function | 40-200 | 8 yes | B | convert with edits |
| 4 functions using advisory locks, cursors | function | 100+ | 0 | C | rewrite in app |
| close_month, rebuild_metrics, purge_old | procedure | 60-150 | yes | C | rewrite in app |
| 9 trigger functions | trigger | 10-50 | n/a | B | 3 convert, 6 to app |

### 4.4 Hotspot and contention findings

| Table or index | Pattern | Evidence | Remedy |
|---|---|---|---|
| orders (PK id BIGSERIAL) | sequential PK, 740 inserts/s peak | C03, C11 | keep INT8 for FK compatibility now; hash-sharded index on `created_at`; plan UUID PK in phase 2 |
| events_ts_idx | timestamp-leading index | C03 | `USING HASH WITH (bucket_count=16)` |
| inventory | row-level contention, 2 deadlocks/day, `SELECT ... FOR UPDATE` | C11 | READ COMMITTED on target, pgx retry, batch updates by sku range |
| daily_counters | single counter row per day | C11 | shard counter into 16 rows, sum on read |

### 4.5 Workload findings

| Item | Value | Implication |
|---|---|---|
| Peak TPS | 1,850 | 3 x 8 vCPU sufficient with headroom |
| Statements over 1 s | 4 (nightly report 40 s, 3 analytics) | shadow-test list; AS OF SYSTEM TIME for report |
| Lock waits / deadlocks per day | 2 deadlocks | READ COMMITTED + retries |
| WAL per hour at peak | 1.9 GB | Replicator lag headroom fine |
| Advisory locks | yes, job runner | replace with a `job_locks` table and lease column |

### 4.6 Target sizing

| Item | Recommendation | Basis |
|---|---|---|
| Nodes and vCPU | 3 x 8 vCPU (Advanced) | 1,850 tps, 40 percent headroom |
| Storage per node | 150 GB | 18 GB x ~0.7 compression x 3 / 3 + indexes + 40 percent |
| Regions | us-east-1 | I03 |
| Tier notes | Advanced allows IMPORT INTO from S3 and PCR later | |

### 4.7 Recommended approach

Delta Migration (Fetch with IMPORT INTO to S3 staging, then Replicator pglogical, 10-minute write freeze at cutover, failback changefeed to RDS for 7 days) because I05 is under 15 minutes, I07 requires failback, C12 can be enabled, size is small.

Customer acceptance of verdicts: (internal) 2026-09-23.

## 5. Decisions

| ID | Decision | Chosen | Rationale | Decided by / date |
|---|---|---|---|---|
| D1 | Downtime tolerance | minutes | I05 | 2026-09-23 |
| D2 | Data transfer path | molt-fetch-replicator | PG source, CDC feasible, failback needed | 2026-09-23 |
| D3 | Granularity | table waves (3) | fixes cluster in waves 1 and 3; big tables in 2 | 2026-09-23 |
| D4 | Schema transformation mode | hybrid | MOLT Convert output plus 21 recorded edits | 2026-09-23 |
| D5 | Rollback | failback-replication | I07 | 2026-09-23 |
| D6 | Validation depth | molt-verify-plus-smoke | I15 | 2026-09-23 |
| D7 | Cutover mechanism | connection-string via PgBouncer config reload | I09, no DNS control | 2026-09-23 |

| Setting | Value | Source |
|---|---|---|
| Isolation level | READ COMMITTED for orders-api, SERIALIZABLE default | C11 deadlocks |
| Retry handling | pgx driver retry on 40001, app-level for 40P01 | |
| DDL freeze | 2026-11-01 to cutover | C13, Flyway paused |
| Waves | 1: 19 small/fixed tables; 2: orders, order_items, payments, metrics; 3: events, audit_log, matviews | D3 |

## 6. Schema

### 6.1 Converted DDL

`schema/target-schema.sql` from MOLT Convert (Cloud Console) 2026-09-23, edited per 6.2, applied clean to scratch cluster `scratch-pg16` on 2026-09-24.

### 6.2 Edit log (excerpt)

| # | Object | Source | Target | Rule | Made by |
|---|---|---|---|---|---|
| 1 | products.price_range | `price_range public.price_range` | `price_min DECIMAL(12,2), price_max DECIMAL(12,2)` | R-PG-041 | EA |
| 2 | customers.email | `email email_addr` (domain) | `email STRING NOT NULL CHECK (email ~ '^[^@]+@[^@]+$')` | R-PG-042 | EA |
| 3 | products.attrs | `attrs hstore` | `attrs JSONB` | R-PG-044 | EA |
| 4 | products.search_tsv | `search_tsv tsvector` + GIN | dropped | R-PG-045 | EA |
| 5 | events | `events_2024 () INHERITS (events)` | single `events` table | PG-INHERITANCE | EA |
| 6 | inventory_sku_hash_idx | `USING hash` | `USING btree` | R-ALL-102 | EA |
| 7 | bookings.during | `int4range` + `EXCLUDE USING gist` | `start_at INT8, end_at INT8`, CHECK start_at < end_at | R-PG-040 | EA |
| 8 | 3 FKs | `DEFERRABLE INITIALLY DEFERRED` | plain FK | R-PG-102 | EA |
| 9 | audit_log | no PK, UNLOGGED | `id UUID PRIMARY KEY DEFAULT gen_random_uuid()` | R-ALL-010, PG-UNLOGGED | EA |
| 10 | payments.amount | `money` | `DECIMAL(19,4)` | R-ALL-032 | EA |
| 11 | events_ts_idx | `(ts)` | `(ts) USING HASH WITH (bucket_count=16)` | R-ALL-022 | EA |
| 12 | orders_created_idx | `(created_at)` | `(created_at) USING HASH WITH (bucket_count=16)` | R-ALL-020 | EA |

### 6.3 Type map

| Source | Target | Notes |
|---|---|---|
| serial / bigserial | INT8 with DEFAULT unique_rowid() on new tables; existing keep sequence + setval | |
| citext | STRING | index on lower() |
| hstore | JSONB | transform in Fetch |
| money | DECIMAL(19,4) | |
| int4range | two INT8 | |
| ltree | STRING | plus parent_id |
| tsvector | dropped | |
| composite | flattened | |
| domain | base type + CHECK | |
| enum | ENUM | supported |
| timestamptz | TIMESTAMPTZ | precision 6 same |
| int4 | INT4 | keep; do not widen silently |

### 6.4 Transformation rules

| Table.column | Rule | Implemented in |
|---|---|---|
| products.attrs | hstore -> JSONB | fetch-transformations-json (`hstore_to_jsonb`) |
| products.price_range | split composite | SQL pre-step on source view `products_flat`, Fetch from view |
| bookings.during | lower()/upper() | same view technique |

### 6.5 Finalize list

| Order | Item | Statement or script | Applied | Verified |
|---|---|---|---|---|
| 1 | 61 btree + 4 partial indexes | `finalize/01_indexes.sql` | | |
| 2 | 34 FKs | `finalize/02_fks.sql` | | |
| 3 | CHECKs from domains | `finalize/03_checks.sql` | | |
| 4 | 21 sequences setval = source max + 1000 | `finalize/04_sequences.sql` | | |
| 5 | hash-sharded indexes on orders.created_at, events.ts | in 01 | | |
| 6 | TTL on audit_log 400 days | `finalize/06_ttl.sql` | | |
| 7 | CREATE STATISTICS on wave-2 tables | `finalize/07_stats.sql` | | |
| 8 | 3 roles, grants | `finalize/08_grants.sql` | | |
| 9 | 2 matviews, 3 triggers, 102 converted functions | `finalize/09_routines.sql` | | |

## 7. Execution config

```yaml
prepare:
  target: { kind: advanced, cluster: cust-prod-crdb, url_env: TARGET_URL, version: v26.2 }
  staging: { kind: s3, bucket: cust-molt-staging/ma_sample, credentials_env: AWS_PROFILE }
  source: { url_env: SOURCE_URL, read_only_user: molt_reader }
  network: { molt_host: molt-runner-ec2, source_reachable: true, bucket_reachable: true }

load:
  tool: molt-fetch
  molt_fetch:
    mode: import-into
    table_handling: truncate-if-exists
    schema_filter: "^public$"
    waves:
      - { name: wave-1, tables: [customers, products, inventory, bookings, categories, ...] }
      - { name: wave-2, tables: [orders, order_items, payments, metrics] }
      - { name: wave-3, tables: [events, audit_log] }
    transformations_file: fetch/transformations.json
    parallelism: { export_concurrency: 4, table_concurrency: 4, flush_size_bytes: 268435456 }
    continuation: true
    log_dir: logs/fetch

replicate:
  enabled: true
  tool: molt-replicator
  molt_replicator:
    mode: pglogical
    slot_name: molt_slot
    publication: molt_pub
    lag_threshold_seconds: 10
    metrics_addr: ":30005"
  ddl_freeze: { from: 2026-11-01, enforced_by: platform lead }
  failback: { enabled: true, sink_url_env: SOURCE_URL, changefeed_options: [updated, "resolved=10s"] }

finalize: { script: finalize/run_all.sql, sequence_gap: 1000 }

verify:
  tool: molt-verify
  molt_verify: { table_filter: ".*", concurrency: 4, continuous: false, live: true }
  shadow_queries: verify/shadow-queries.sql
  accepted_exceptions: [products.search_tsv dropped by design]

cutover:
  mechanism: connection-string
  window_start: 2026-11-15T02:00-05:00
  window_end: 2026-11-15T06:00-05:00
  steps_owner: EA
  rollback_trigger: "error rate over 1 percent or p99 over 200 ms for 10 minutes"
  rollback_owner: customer platform lead
```

## 8. Status board

| # | Phase | Status | Started | Finished | Evidence |
|---|---|---|---|---|---|
| 0 | Intake | done | 2026-09-20 | 2026-09-20 | section 2 |
| 1 | Collect | done | 2026-09-22 | 2026-09-22 | reports/ma_sample-20260922.json |
| 2 | Assess | done | 2026-09-22 | 2026-09-23 | section 4.7 |
| 3 | Design | done | 2026-09-23 | 2026-09-23 | section 5 |
| 4 | Convert | done | 2026-09-23 | 2026-09-24 | scratch-pg16 apply log |
| 5 | Prepare | in progress | 2026-09-24 | | |
| 6-11 | | not started | | | |

## 9. Cutover and failback plan

Window steps: stop PgBouncer writes (2 min) -> confirm Replicator lag 0 (3 min) -> Verify on orders, order_items, payments, inventory (5 min) -> setval 21 sequences (1 min) -> start failback changefeed to RDS (2 min) -> PgBouncer config to CockroachDB and reload (1 min) -> smoke test 20 API calls (5 min). Target total under 15 minutes. Rollback: PgBouncer back to RDS; failback changefeed keeps RDS current for 7 days.

## 10. Post-migration report

To be completed at Retire.

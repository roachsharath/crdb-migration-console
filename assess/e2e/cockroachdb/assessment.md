# Assessment: cockroachdb CockroachDB CCL v26.2.5 (aarch64-apple-darwin21.2, built 2026/07/28 19:18:29, go1.25.5) `molt_crdb_test`

**Status:** ok  |  **Complexity:** A  |  **Effort:** 6.4 person-days (routines 0.1)  |  **Approach:** BACKUP/RESTORE (Classic Bulk Load with downtime)

## Table verdicts

| Verdict | Tables |
|---|---|
| MOLT-ready | 5 |
| fix-then-MOLT | 2 |
| manual | 0 |
| skip | 0 |

| Schema | Table | Rows | Size | Writes/s | Verdict | Rule hits |
|---|---|---|---|---|---|---|
| public | events | 0 | 270 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-021(w), R-ALL-025(i) |
| public | events_sharded | 0 | 270 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-021(w), R-ALL-101(i) |
| public | ident | 0 | 270 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-021(w) |
| public | orders | 0 | 270 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-ALL-021(w), R-ALL-080(f), R-ALL-100(i) |
| public | customers | 0 | 270 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-101(i) |
| public | log | 0 | 270 KB | 0 | **fix-then-MOLT** | R-ALL-004(i), R-ALL-010(f) |
| public | uuids | 0 | 270 KB | 0 | **MOLT-ready** | R-ALL-004(i), R-ALL-101(i) |

## Findings by severity

### FIX

- **R-ALL-070** (migration) sequences not migrated by Fetch: Create sequences on target in Convert; after final load run `SELECT setval('seq', <source last_value>+cache)` for each (Finalize checklist). Prefer unique_rowid()/UUID where possible. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-010** primary key required on 1 table(s): public.log. Fix: MOLT Fetch shards by PK and Replicator needs one. Add a natural PK or a UUID column before migration; last resort `--skip-pk-check` (single batch, slow, no replication). [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-080** triggers on 1 table(s): public.orders. Fix: Triggers exist in CockroachDB (v24.3+, PL/pgSQL) but MOLT does not convert them and they must be disabled during load. Drop, load, re-create in Finalize after review; move audit triggers to changefeeds where possible. [doc](https://docs.cockroachlabs.com/docs/stable/triggers)

### WARN

- **R-ALL-082** (migration) routine conversion effort: Score with ora2pg-style levels (see scoring.md). Use Continuum Migration Assistant for PL/pgSQL where available; T-SQL and PL/SQL packages are manual rewrites into PL/pgSQL or app code. [doc](https://docs.cockroachlabs.com/docs/stable/user-defined-functions)
- **R-ALL-091** (migration) materialized views: Supported but not auto-refreshed. Recreate in Finalize; schedule REFRESH MATERIALIZED VIEW externally. [doc](https://docs.cockroachlabs.com/docs/stable/views)
- **R-ALL-124** (migration) query patterns that behave differently: COUNT(*) is a full scan (no stats shortcut), large OFFSET pagination is slow (use keyset), SKIP LOCKED is supported but semantics differ under SERIALIZABLE. Review each. [doc](https://docs.cockroachlabs.com/docs/stable/performance-best-practices-overview)
- **R-ALL-021** sequential key (low write rate) on 4 table(s): public.events, public.events_sharded, public.ident, public.orders. Fix: Acceptable at this write rate. Still remove the sequence dependency (Fetch does not migrate sequences); consider unique_rowid() default. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)

### INFO

- **R-ALL-111** (migration) users and roles: Dumps, Fetch and BACKUP/RESTORE (database level) do not carry users. Generate a grants script in Prepare from the collector output. [doc](https://docs.cockroachlabs.com/docs/stable/grant)
- **R-ALL-123** (migration) shadow test list: Copy top_sql into the Blueprint verify section; run each on the loaded target with EXPLAIN ANALYZE and compare latency. [doc](https://docs.cockroachlabs.com/docs/molt/migration-strategy)
- **R-ALL-130** (migration) sizing heuristic: HEURISTIC. Node count = max(3, ceil(total_size_bytes*3 (RF) / 2.5 TB per node), ceil(peak_qps / 8000 per 8-vCPU node)). Tier: Basic if <10 GB and <500 qps and no private connectivity; Standard if <~1 TB and bursty; Advanced/self-hosted otherwise or when PCR/private link/multi-region needed. Validate with a load test. [doc](https://docs.cockroachlabs.com/docs/stable/recommended-production-settings)
- **R-CRDB-170** (migration) CRDB-to-CRDB path selection: No schema conversion needed. Pick transfer path by tier: Advanced <- BACKUP/RESTORE (downtime) or PCR (limited access, near-zero); Standard/Basic <- BACKUP/RESTORE; self-hosted <-> self-hosted <- BACKUP/RESTORE, LDR (table-level, live) or PCR. See recipes/crdb-*.md. [doc](https://docs.cockroachlabs.com/docs/cockroachcloud/take-and-restore-self-managed-backups)
- **R-ALL-004** scope on 7 table(s): public.customers, public.events, public.events_sharded, public.ident, public.log, public.orders, public.uuids. Fix: Empty table. Confirm whether it should be migrated or skipped.
- **R-ALL-101** secondary indexes during load on 3 table(s): public.customers, public.events_sharded, public.uuids. Fix: Fetch drop-on-target-and-recreate creates only PK and NOT NULL. Create secondary indexes in Finalize (after load) to avoid write amplification during IMPORT. [doc](https://docs.cockroachlabs.com/docs/molt/molt-fetch)
- **R-ALL-025** timestamp-leading index (low or unknown write rate) on 1 table(s): public.events. Fix: A timestamp-led index writes to one range end. Fine at this write rate; if the rate is unknown (collector had no stats window) confirm in intake and consider a hash-sharded index only when inserts exceed ~50/s. [doc](https://docs.cockroachlabs.com/docs/stable/hash-sharded-indexes)
- **R-ALL-100** FKs during load on 1 table(s): public.orders. Fix: Drop FKs before IMPORT for speed and to avoid ordering failures; re-add in Finalize (Finalize checklist). [doc](https://docs.cockroachlabs.com/docs/molt/migration-overview)

## Load time and sizing (heuristic)

- Estimated load: IMPORT INTO via bucket 0.0 h, COPY/direct-copy 0.0 h
- Nodes 3 x 8 vCPU (24 vCPU), replicated storage 0.0 GB, recommended tier: Basic
- Validate with a load test before Design sign-off.

## Collector coverage notes

Facts the collector could not provide; rules depending on them did not fire.

- cockroachdb: unique_rowid() primary keys are reported as key_kind=unique_rowid, not as sequential hotspots
- cockroachdb: change_bytes_per_hour and p99_txn_duration_s not collected; sessions = current, not peak
- dropped 3 non-table relation(s) referenced by other sections (views/mviews): public.ident_id_seq, public.mv_totals, public.order_seq


# Recipe: PostgreSQL -> CockroachDB

Covers community PostgreSQL 11-16, RDS/Aurora PostgreSQL, Cloud SQL, Azure Database for PostgreSQL. Tools: `molt convert postgres`, `molt fetch`, `replicator pglogical`, `molt verify`. Verified against molt v1.4.1 (`molt --help`) and the MOLT docs on 2026-09-24.

Conventions used in every recipe:

```
SOURCE='postgresql://migration_user:***@src-host:5432/appdb?sslmode=verify-full'
TARGET='postgresql://migration_user:***@crdb-host:26257/appdb?sslmode=verify-full'
BUCKET='s3://customer-migration-bucket/appdb'          # omit for --direct-copy
BP=./blueprint                                          # Blueprint working directory
```

Never paste credentials into the Blueprint. Reference a secret name; `molt escape-password --password '...'` URL-encodes special characters.

Every phase ends with a **Gate** (what must be true to press the next button) and **Blueprint writes** (what gets recorded).

---

## Phase 4 Convert

Input: Blueprint section 4 (assessment verdicts), source DDL.

```bash
# 1. Schema-only dump of the schemas in scope (no data, no owners/privileges)
pg_dump "$SOURCE" --schema-only --no-owner --no-privileges \
  --schema=public --schema=sales > $BP/schema/source.sql

# 2. Convert. --url points at any CockroachDB (a scratch local cluster is fine);
#    molt creates a temporary database and evaluates the output.
cockroach start-single-node --insecure --background --store=/tmp/crdb-scratch
molt convert postgres --schema $BP/schema/source.sql \
  --url 'postgres://root@localhost:26257?sslmode=disable' \
  --format crdb --out $BP/schema/target.sql
```

Alternative: Cloud Console -> Migrations -> Schema Conversion Tool (upload `source.sql`, max 4 MB). Same output; export the `.sql`.

Then edit `target.sql` by hand following the assessment hits, and record every change in the edit log. Standard edits for PostgreSQL:

| Assessment hit | Edit in target.sql |
|---|---|
| R-ALL-020 sequential PK on hot table | `id UUID DEFAULT gen_random_uuid()` or `INT8 DEFAULT unique_rowid()`; keep `legacy_id INT8` if app needs it |
| R-ALL-022 timestamp-leading index | `CREATE INDEX ... (created_at) USING HASH WITH (bucket_count=16)` |
| R-PG-041 composite column | replace with JSONB or flattened columns |
| R-PG-042 domain | base type + `CHECK` |
| R-PG-043 enum | keep `CREATE TYPE ... AS ENUM` before tables |
| R-PG-044 hstore | JSONB |
| R-PG-045 tsvector | drop column now; add `search TSVECTOR AS (to_tsvector('english', ...)) STORED` in Finalize |
| R-PG-090 inheritance | one standalone table per child |
| R-ALL-090 partitioning | single table; partition on target only if needed |
| R-ALL-080 triggers, R-PG-081 rules | remove from target.sql; park in `$BP/schema/finalize.sql` (triggers) or app backlog (rules) |
| Secondary indexes, FKs | move from target.sql to `$BP/schema/finalize.sql` |
| Sequences | keep `CREATE SEQUENCE` in target.sql; `setval` lines go to finalize.sql |

Validate:

```bash
cockroach sql --url 'postgres://root@localhost:26257?sslmode=disable' -e 'CREATE DATABASE appdb_dryrun'
cockroach sql --url 'postgres://root@localhost:26257/appdb_dryrun?sslmode=disable' -f $BP/schema/target.sql
```

**Gate:** target.sql applies without error on a scratch cluster; every edit has a row in the edit log; finalize.sql exists.
**Blueprint writes:** section 6 (target DDL path, edit log, finalize list, type-map, transformations).

Type-map file (only when Fetch creates tables with `drop-on-target-and-recreate`):

```json
[{"table": "public.customers", "column_type_map": [
   {"column": "email", "source_type": "citext", "crdb_type": "STRING"},
   {"column": "*",     "source_type": "money",  "crdb_type": "DECIMAL(19,4)"}]}]
```

Transformations file (computed columns, renames):

```json
{"transforms": [
  {"id": 1, "resource_specifier": {"schema": "public", "table": "orders"},
   "column_exclusion_opts": {"column": "total_with_tax", "add_computed_def": true}},
  {"id": 2, "resource_specifier": {"schema": "public", "table": "orders_\\d{4}"},
   "table_rename_opts": {"value": "orders"}}
]}
```

---

## Phase 5 Prepare

Source (needs a restart if wal_level changes; Delta migrations only):

```sql
-- postgresql.conf / RDS parameter group (rds.logical_replication = 1)
ALTER SYSTEM SET wal_level = 'logical';
ALTER SYSTEM SET max_replication_slots = 4;
ALTER SYSTEM SET max_wal_senders = 4;
-- migration user
CREATE ROLE migration_user LOGIN PASSWORD '***' REPLICATION;   -- RDS: GRANT rds_replication TO migration_user;
GRANT CONNECT ON DATABASE appdb TO migration_user;
GRANT USAGE ON SCHEMA public, sales TO migration_user;
GRANT SELECT ON ALL TABLES IN SCHEMA public, sales TO migration_user;
ALTER ROLE migration_user SET statement_timeout = 0;
ANALYZE;   -- needed for --use-stats-based-sharding
```

Target:

```sql
CREATE DATABASE appdb;
CREATE USER migration_user WITH PASSWORD '***';
GRANT ALL ON DATABASE appdb TO migration_user;
ALTER ROLE migration_user SET statement_timeout = '0s';
-- IMPORT INTO needs DROP on tables; COPY FROM needs admin on Cloud Standard/Basic
GRANT admin TO migration_user;   -- remove after migration
-- if the app was built on READ COMMITTED (R-ALL-120)
SET CLUSTER SETTING sql.txn.read_committed_isolation.enabled = true;
```

Apply schema and users:

```bash
cockroach sql --url "$TARGET" -f $BP/schema/target.sql
cockroach sql --url "$TARGET" -f $BP/schema/grants.sql      # generated from collector C10
```

Bucket: create it in the same region as the target; grant the MOLT host write and the CockroachDB cluster read (IAM role for `--assume-role`, workload identity for `--use-implicit-auth`, or static keys in the URL). Cloud clusters cannot reach `--local-path` servers.

Connectivity test:

```bash
psql "$SOURCE" -c 'select 1' && cockroach sql --url "$TARGET" -e 'select 1'
molt verify --source "$SOURCE" --target "$TARGET" --rows=false --schema-filter 'public' --table-filter 'customers'
```

**Gate:** both connections succeed from the MOLT host; schema-only verify reports no column mismatches; bucket write test passes.
**Blueprint writes:** section 7 (connection secret names, bucket URI, MOLT host spec), status board Prepare = done.

---

## Phase 6 pre-step: source-side staging view for extension types (REQUIRED when C04 flags them)

MOLT Fetch v1.4.1 cannot skip a column whose type it cannot register. Even with
`--transformations-file` column exclusion, Fetch still resolves the column's type
OID during post-load verification and aborts the whole run with
`array element OID not registered` (seen for money, citext, ltree, hstore,
tsvector, composite and range types). Domain columns fail earlier with
`column_type mismatch: <domain> vs int8`, and `drop-on-target-and-recreate`
aborts on the first domain with `Unknown OID to convert to type [...]`.

Do not rely on column exclusion for these types. Instead, cast every offending
column in a dedicated `molt_src` schema on the source, then load from there.

**MOLT Fetch v1.4.1 does not read from VIEWS** (source discovery is base-tables
only; a view schema matches 0 tables and Fetch prints a misleading
`success:true, tables_total:0`). So you have two working options:

- **A. Materialized staging tables (use with MOLT Fetch).** Create `molt_src` as
  real tables populated from the casting SELECTs, load them with Fetch, then drop
  them. Costs disk and a snapshot instant, but keeps Fetch, continuation tokens
  and (for domain-only tables) MOLT Verify.
- **B. Direct `\copy` from casting views (no MOLT Fetch).** Create `molt_src`
  views and `psql \copy (SELECT ... FROM molt_src.t) TO STDOUT` piped into
  `\copy public.t FROM STDIN` on the target. Simplest, no extra disk, but you
  lose Fetch's parallelism, tokens and verification. Best for small tables.

Both are read-only against application tables and add no triggers or load. Note
also that **MOLT Verify hits the same OID bug**: it reads the source base table
and dies with `array element OID not registered` on hstore/tsvector/composite/
range with no column-exclusion escape, so those tables can only be
**count-matched** (or verified via a casting view with a checksum query), not run
through `molt verify`. Domain-only tables verify normally.

```bash
# Runs on the SOURCE. Read-only against app tables. Option A materializes tables;
# option B (shown here) creates views. One entry per table that C04 flagged:
psql "$SOURCE" <<'SQL'
CREATE SCHEMA IF NOT EXISTS molt_src;
-- Option A: replace each "CREATE OR REPLACE VIEW" with
--   "CREATE UNLOGGED TABLE molt_src.<t> AS" (same SELECT), then load with Fetch.

-- money -> numeric ; citext -> text ; ltree/lquery/cube -> text
CREATE OR REPLACE VIEW molt_src.gift_cards AS
  SELECT id, code, balance::numeric(19,4) AS balance, ... FROM public.gift_cards;

-- hstore -> jsonb
CREATE OR REPLACE VIEW molt_src.customers AS
  SELECT id, email::text AS email, attributes::jsonb AS attributes, ... FROM public.customers;

-- domain -> base type (positive_integer is INT); the view strips the domain
CREATE OR REPLACE VIEW molt_src.order_items AS
  SELECT id, order_id, quantity::int AS quantity, ... FROM public.order_items;

-- tsvector -> drop the column entirely (recompute on target in Finalize)
CREATE OR REPLACE VIEW molt_src.products AS
  SELECT id, name, price::numeric(19,4) AS price /* , NO search_tsv */ FROM public.products;

-- composite -> flatten to columns or to jsonb via row_to_json
CREATE OR REPLACE VIEW molt_src.shipment_packages AS
  SELECT id, to_jsonb(dimensions) AS dimensions, ... FROM public.shipment_packages;

-- range -> two columns (view exposes lower/upper)
CREATE OR REPLACE VIEW molt_src.promo_periods AS
  SELECT id, lower(active) AS active_start, upper(active) AS active_end, ... FROM public.promo_periods;
SQL
```

Then load from `molt_src` and alias each view back to its real table name on the
target with `table_rename_opts` in the transformations file, so the target keeps
the original names:

```bash
molt fetch   --source "$SOURCE" --target "$TARGET"   --direct-copy   --schema-filter 'molt_src'   --table-filter '.*'   --table-handling none   --transformations-file $BP/schema/transformations.json   --ignore-replication-check --non-interactive   --metrics-listen-addr 127.0.0.1:3030   2>&1 | tee $BP/logs/fetch-staged.log
```

The target tables must already exist (Phase 4 built them with the corrected
column types: JSONB, DECIMAL, STRING, split range columns). Fetch with
`--table-handling none` copies into them. tsvector/generated columns dropped from
the view are recomputed by `schema/finalize.sql` in Phase 8.

Tables MOLT still cannot move even from a view: those with **no primary key**
(add a surrogate first) and **`postgres_fdw` foreign tables** (materialise or skip).

## Phase 6 Load

### Classic / Phased Bulk Load (tables offline, fastest)

```bash
molt fetch \
  --source "$SOURCE" --target "$TARGET" \
  --bucket-path "$BUCKET" \
  --schema-filter 'public|sales' \
  --table-filter '.*' \
  --table-handling truncate-if-exists \
  --export-concurrency 8 --table-concurrency 4 --row-batch-size 100000 \
  --use-stats-based-sharding \
  --ignore-replication-check \
  --metrics-listen-addr 0.0.0.0:3030 \
  --non-interactive \
  2>&1 | tee $BP/logs/fetch-wave1.log
```

Per-wave runs use `--table-filter 'orders|order_items'` and are recorded as separate rows in the status board.

Options:
- Tables must stay queryable: add `--use-copy` (COPY FROM via bucket) or replace `--bucket-path` with `--direct-copy` (no bucket, no continuation, slowest).
- Let Fetch create tables (no converted DDL): `--table-handling drop-on-target-and-recreate --type-map-file $BP/schema/type-map.json` (creates PK and NOT NULL only).
- Renames / table aliasing: `--transformations-file $BP/schema/transformations.json` (`table_rename_opts`).
- Computed and extension-type columns: exclusion in the transformations file is NOT reliable in v1.4.1 (see the staging-view pre-step above); cast in a source view instead.
- Subset by predicate: `--filter-path $BP/schema/filters.json`.
- Resume after failure: `molt fetch tokens list --conn-string "$TARGET"` then re-run with `--fetch-id <id>` (all failed tables) or `--continuation-token <token>`.

### Delta Migration initial load (creates the slot before the snapshot)

```bash
molt fetch \
  --source "$SOURCE" --target "$TARGET" \
  --bucket-path "$BUCKET" \
  --schema-filter 'public|sales' \
  --table-handling truncate-if-exists \
  --pglogical-replication-slot-name molt_slot \
  --pglogical-publication-name molt_fetch \
  --pglogical-publication-and-slot-drop-and-recreate \
  --export-concurrency 8 --table-concurrency 4 \
  --use-stats-based-sharding \
  --metrics-listen-addr 0.0.0.0:3030 --non-interactive \
  2>&1 | tee $BP/logs/fetch-initial.log
```

Fetch logs a `cdc_cursor` (the LSN) at the end. Save it to the Blueprint; Replicator resumes from the slot automatically.

Watch: `curl -s localhost:3030/metrics | grep molt_fetch_` (rows exported/imported, errors). Exceptions table on target: `SELECT * FROM _molt_fetch_exceptions;`.

**Gate:** Fetch exit code 0, every table in the wave shows `num_rows` imported equal to source count (quick check: `SELECT count(*)` both sides for the three largest tables), exceptions table empty.
**Blueprint writes:** status board per wave (start, end, rows, fetch-id, cdc_cursor), section 7 command lines actually used.

---

## Phase 7 Replicate (Delta only)

```bash
replicator pglogical \
  --sourceConn "$SOURCE" \
  --targetConn "$TARGET" \
  --targetSchema appdb.public \
  --slotName molt_slot \
  --publicationName molt_fetch \
  --stagingSchema appdb._replicator \
  --stagingCreateSchema \
  --metricsAddr :30005 \
  --logDestination $BP/logs/replicator.log
```

One `replicator` process per `--targetSchema`; if the source has several schemas run one process each with distinct `--stagingSchema` values.

Monitor lag: `curl -s localhost:30005/_/varz | grep -E 'replicator_(applied|lag)'` and on source `SELECT slot_name, confirmed_flush_lsn, pg_current_wal_lsn() - confirmed_flush_lsn AS lag_bytes FROM pg_replication_slots;`.

Rules during replication: no DDL on either side, no TRUNCATE on source (not captured), no schema changes until cutover. If Replicator stops, restart with the same flags; it resumes from the slot.

**Gate:** lag under the agreed threshold (default 10 s) for 30 consecutive minutes; no rows in `appdb._replicator` dead-letter tables.
**Blueprint writes:** replication start time, lag graph or samples, DDL freeze start.

---

## Phase 8 Finalize

Run `$BP/schema/finalize.sql` (see `finalize-checklist.md`). For Delta migrations, indexes and FKs can be created while replication runs; do it before cutover so the last delta is small.

```bash
cockroach sql --url "$TARGET" -f $BP/schema/finalize.sql
```

Sequences (after the final delta, inside the cutover window):

```sql
-- source
SELECT sequencename, last_value FROM pg_sequences WHERE schemaname='public';
-- target, per sequence, with headroom
SELECT setval('public.invoice_no_seq', <last_value> + 1000);
```

**Gate:** finalize.sql applied; `SHOW JOBS` shows no running schema changes; statistics collected (`ANALYZE` or `CREATE STATISTICS`).
**Blueprint writes:** finalize completion, sequence values used.

---

## Phase 9 Verify

```bash
molt verify \
  --source "$SOURCE" --target "$TARGET" \
  --schema-filter 'public|sales' \
  --concurrency 8 --row-batch-size 20000 \
  --transformations-file $BP/schema/transformations.json \
  --log-file $BP/logs/verify-$(date +%F-%H%M).log \
  --non-interactive
```

Read the `"type":"summary"` lines: `num_missing`, `num_mismatch`, `num_extraneous`, `num_column_mismatch` must be 0 (or documented). While replication runs expect a small `num_mismatch`; the final verify runs after writes stop.

Shadow test the top SQL from collector C11:

```bash
for f in $BP/verify/top-sql/*.sql; do
  cockroach sql --url "$TARGET" -e "EXPLAIN ANALYZE $(cat $f)" >> $BP/verify/explain-analyze.txt
done
```

**Gate:** zero missing/mismatch rows on the final run; every top SQL statement has a recorded latency and plan; no full scans on the top 10 without a signed exception.
**Blueprint writes:** section 8 verify results, exceptions list.

---

## Phase 10 Cut over

```
T-60m  freeze deploys; confirm rollback owner online
T-15m  final verify (live) shows lag < 10 s
T-0    stop application writes (maintenance page / revoke app role on source)
       SELECT pg_current_wal_lsn();  -- record
       wait until replicator applied LSN >= recorded LSN
       run sequence setval block (Finalize)
       final molt verify --rows on the hot tables (or full if time allows)
T+     switch connection strings / DNS / feature flag to CockroachDB
       smoke tests; watch SQL Activity for retries (40001) and slow queries
```

Failback (Phased Delta with Failback) starts now so the source keeps receiving CockroachDB writes:

```bash
replicator start \
  --targetConn "$SOURCE" \
  --stagingConn "$TARGET" \
  --stagingSchema appdb._replicator \
  --bindAddr :30004 \
  --tlsCertificate $BP/certs/server.crt --tlsPrivateKey $BP/certs/server.key \
  --metricsAddr :30006
```

```sql
-- on CockroachDB
SET CLUSTER SETTING kv.rangefeed.enabled = true;
CREATE CHANGEFEED FOR TABLE public.orders, public.customers
  INTO 'webhook-https://replicator-host:30004/appdb/public?insecure_tls_skip_verify=true'
  WITH updated, resolved='1s', min_checkpoint_frequency='1s',
       webhook_sink_config='{"Flush":{"Bytes":1048576,"Frequency":"1s"}}',
       webhook_client_timeout='10s';
```

Rollback = repoint the app to the source; the failback stream has kept it current. Stop the changefeed and `replicator start` once the bake period ends.

**Gate:** app healthy on CockroachDB for the agreed bake (1 h, 24 h, 7 d checkpoints); failback lag < 10 s if enabled.
**Blueprint writes:** section 9 cutover log (timestamps, LSN, verify result, who approved), failback status.

---

## Phase 11 Retire

- Cancel changefeed and stop failback replicator; drop `appdb._replicator`.
- `DROP PUBLICATION molt_fetch; SELECT pg_drop_replication_slot('molt_slot');` on source (slots left behind fill the source disk).
- Revoke `admin` from migration_user on target; delete bucket contents; rotate credentials.
- Post-migration report to Blueprint section 10; feed new rule ideas back to `assess/rules.yaml`.

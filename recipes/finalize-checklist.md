# Finalize checklist (Phase 8)

Everything that was deliberately left out of the target schema for the load, plus post-load tuning. The Convert phase writes the concrete statements into `$BP/schema/finalize.sql`; this list is the order and the gates. Run against the target after the bulk load (Delta migrations: while replication runs, before cutover).

| # | Item | How | Gate |
|---|---|---|---|
| 1 | **Schema-change hygiene** | `SHOW JOBS WHERE job_type='SCHEMA CHANGE' AND status='running'` must be empty before starting | none running |
| 2 | **Secondary indexes** | `CREATE INDEX ... ` one statement each, largest tables first; `CREATE INDEX CONCURRENTLY` is the default behaviour (online). Include `STORING (...)` for covering indexes; `USING HASH` for timestamp-leading or sequential indexes flagged R-ALL-022 | `SHOW JOBS` all succeeded |
| 3 | **Inverted / spatial / vector / trigram indexes** | `CREATE INVERTED INDEX ON t (jsonb_col)`, `CREATE INDEX ON t USING GIN (geom)` equivalents, `CREATE VECTOR INDEX`, `CREATE INDEX ... USING GIN (col gin_trgm_ops)` | as above |
| 4 | **Computed columns** | `ALTER TABLE t ADD COLUMN c <type> AS (...) STORED` (or VIRTUAL) for columns excluded during load (R-ALL-035) and for tsvector recomputation (R-PG-045) | column populated |
| 5 | **Foreign keys** | `ALTER TABLE child ADD CONSTRAINT ... FOREIGN KEY ... REFERENCES parent ... NOT VALID` then `ALTER TABLE child VALIDATE CONSTRAINT ...` on large tables; plain `ADD CONSTRAINT` on small | no validation errors |
| 6 | **CHECK / UNIQUE constraints** left out for load | `ADD CONSTRAINT ... CHECK ... NOT VALID` + `VALIDATE`, `CREATE UNIQUE INDEX` | as above |
| 7 | **Sequences** | `SELECT setval('seq', <source last_value> + headroom)` for each sequence still in use; headroom = cache size or 1000. Identity columns: `ALTER TABLE t ALTER COLUMN id RESTART WITH <n>` | next `nextval` > any existing id |
| 8 | **Triggers, UDFs, procedures** | apply reviewed PL/pgSQL bodies from `$BP/schema/routines/converted/`; triggers last | `SHOW CREATE FUNCTION` matches |
| 9 | **Views and materialized views** | `CREATE VIEW` after all tables/columns exist; `CREATE MATERIALIZED VIEW ... ` then `REFRESH MATERIALIZED VIEW` and schedule refresh externally (R-ALL-091) | select works |
| 10 | **Row-level security** | `ALTER TABLE t ENABLE ROW LEVEL SECURITY; CREATE POLICY ...` (v25.2+) for R-PG-103 tables | policies listed |
| 11 | **Hotspot mitigations** decided in Design | hash-sharded PK rewrite (`ALTER TABLE t ALTER PRIMARY KEY USING COLUMNS (id) USING HASH`), `ALTER SEQUENCE s CACHE 256`, splitting hot small tables | applied |
| 12 | **Row-level TTL** | `ALTER TABLE t SET (ttl_expiration_expression = '...', ttl_job_cron = '@hourly')` for purge jobs replaced (R-ORA-081) | TTL job scheduled |
| 13 | **Zone configs / locality** | multi-region: `ALTER DATABASE appdb SET PRIMARY REGION ...; ADD REGION ...; ALTER TABLE ... SET LOCALITY ...`; single-region: `num_replicas`, `gc.ttlseconds` (keep >= 25 h if using AOST/backups; lower to 4 h for churny tables) | `SHOW ZONE CONFIGURATIONS` matches Blueprint |
| 14 | **Grants and roles** | `$BP/schema/grants.sql` generated from collector C10; column-level grants become views (R-ALL-110); `ALTER DEFAULT PRIVILEGES` for future objects | `SHOW GRANTS ON DATABASE appdb` matches |
| 15 | **Session defaults for the app role** | `ALTER ROLE app_rw SET default_transaction_isolation = 'read committed'` (if decided), `SET application_name`, `default_int_size`, `serial_normalization = 'sql_sequence_cached'` or `unordered_rowid` per Design | `SHOW ALL` under app role |
| 16 | **Statistics** | `ANALYZE t` for each large table (or `CREATE STATISTICS`); confirm `sql.stats.automatic_collection.enabled` | `SHOW STATISTICS FOR TABLE t` fresh |
| 17 | **Changefeeds / integrations** | recreate CDC feeds, audit sinks, outbox consumers that replaced triggers or LISTEN/NOTIFY | feeds running |
| 18 | **Remove load-time privileges and settings** | `REVOKE admin FROM migration_user` (after Verify), reset `statement_timeout` on the app role, drop `_molt_fetch_exceptions` and `_replicator` schema only in Retire | done |
| 19 | **Record** | Blueprint status board Finalize = done, with job IDs and durations; sequence values used; any item deferred to post-cutover | written |

Order matters: indexes before FKs (FK validation uses them), computed columns before indexes on them, views after everything they reference, triggers last (so nothing fires during index backfills).

# Recipe: CockroachDB (self-hosted or Cloud) -> CockroachDB Cloud Standard or Basic

Standard and Basic support self-managed BACKUP and RESTORE to a customer bucket, so the primary path is the same as `crdb-to-cloud-advanced.md` minus PCR. Differences that matter:

| Topic | Standard / Basic behaviour |
|---|---|
| PCR, LDR | not available; BACKUP/RESTORE or EXPORT/IMPORT only |
| Private connectivity | Standard: PrivateLink / Private Service Connect; Basic: public with IP allowlist |
| Capacity | Standard: provisioned vCPU, scale up before RESTORE; Basic: request units, a large RESTORE burns RUs fast and can be throttled |
| Multi-region | Standard supports multi-region databases (regions chosen at cluster creation); Basic single-region only |
| Cluster settings | most `SET CLUSTER SETTING` are blocked; session defaults via `ALTER ROLE ... SET` |
| Connection string | `postgresql://user:***@host:26257/defaultdb?sslmode=verify-full` (routing id in host for some SDKs) |
| Changefeeds | supported on both tiers (Basic bills RUs per event) |
| Storage | Basic practical limit ~ hundreds of GB; larger goes to Standard |

---

## Path A: BACKUP / RESTORE (default)

Same commands as the Advanced recipe:

```sql
-- source
CREATE EXTERNAL CONNECTION migration_bucket AS 's3://bucket/crdb?AWS_ACCESS_KEY_ID=***&AWS_SECRET_ACCESS_KEY=***&AWS_REGION=us-east-1';
BACKUP DATABASE appdb INTO 'external://migration_bucket' AS OF SYSTEM TIME '-10s' WITH revision_history;
BACKUP DATABASE appdb INTO LATEST IN 'external://migration_bucket' AS OF SYSTEM TIME '-10s';   -- incrementals
-- target (Standard/Basic): AUTH=specified is required, implicit auth is not available
CREATE EXTERNAL CONNECTION migration_bucket AS 's3://bucket/crdb?AWS_ACCESS_KEY_ID=***&AWS_SECRET_ACCESS_KEY=***&AWS_REGION=us-east-1';
SHOW BACKUPS IN 'external://migration_bucket';
RESTORE DATABASE appdb FROM LATEST IN 'external://migration_bucket';
```

Constraints:
- Version gate: target must be same major or one newer (R-CRDB-141). Cloud Standard/Basic run the current production major; a source more than one major behind must upgrade first.
- Multi-region source database into Basic (single-region) is refused (R-CRDB-142). `ALTER DATABASE appdb DROP REGION ...` down to one region before the final backup, or choose Standard multi-region.
- Cluster-level RESTORE is not available on Cloud; restore database or tables. Users and grants come from `grants.sql`.
- Basic: pre-warm by restoring a dry run once so the RU burst is known; consider Standard for the migration and downgrade later if the workload fits.

Phases 7 (none), 8, 9, 10 and 11 as the Advanced recipe.

---

## Path B: EXPORT / IMPORT (table subset, cross-version, or when the bucket cannot be shared)

```sql
-- source, per table
EXPORT INTO CSV 'external://migration_bucket/orders' WITH delimiter = ',' , nullas = '\N'
  FROM SELECT * FROM appdb.public.orders AS OF SYSTEM TIME '-10s';
-- target: create the table from the source DDL
--   source: SHOW CREATE TABLE appdb.public.orders;  (strip zone configs, keep indexes for later)
IMPORT INTO appdb.public.orders (id, customer_id, status, total, created_at, meta)
  CSV DATA ('external://migration_bucket/orders/*.csv') WITH delimiter = ',', nullif = '\N';
```

IMPORT INTO takes the table offline and ignores FKs and secondary index creation cost until the end. Create secondary indexes and FKs after import (finalize-checklist.md). Sequences: `SHOW CREATE SEQUENCE` on source, recreate, then `setval` to source `last_value` + headroom. UDFs, views, triggers, TTL settings and zone configs are recreated from `SHOW CREATE` output; the collector captures all of them.

Verify: `SHOW EXPERIMENTAL_FINGERPRINTS FROM TABLE ...` on both sides at the same `AS OF SYSTEM TIME`, or `molt verify --source "$SRC" --target "$TGT"`.

---

## Path C: Live sync with changefeeds (near-zero downtime without PCR/LDR)

When the downtime for a final incremental restore is not acceptable and PCR/LDR are unavailable:

1. BACKUP/RESTORE the bulk as in Path A at time T0 (`AS OF SYSTEM TIME` recorded).
2. On the source, `CREATE CHANGEFEED FOR TABLE ... INTO 'webhook-https://replicator-host:30004/appdb/public' WITH cursor='<T0>', updated, resolved='1s', webhook_client_timeout='10s'` and run `replicator start --targetConn "$TGT" --stagingConn "$TGT" --stagingSchema appdb._replicator --bindAddr :30004 --tlsCertificate ... --tlsPrivateKey ...` so the CockroachDB target receives the deltas (Replicator's `start` mode applies changefeed webhooks to any target it supports, including CockroachDB).
3. Cut over when applied resolved timestamp is within seconds of now; reverse the direction for failback.

This path needs `kv.rangefeed.enabled = true` on the source (R-CRDB-140) and is limited to tables with primary keys. It is the recommended near-zero-downtime path for Standard/Basic targets; run a rehearsal because it involves two moving parts.

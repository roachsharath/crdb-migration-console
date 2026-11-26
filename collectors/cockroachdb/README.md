# CockroachDB collector

Read-only inventory and workload profile of a CockroachDB source cluster for a
CockroachDB-to-CockroachDB migration: self-hosted to Cloud, Cloud tier to tier, or cluster
to cluster. Same output contract as the other engines (`../README.md`) so Assess can
compare the source against the chosen target tier and pick the transfer path
(BACKUP/RESTORE, PCR, LDR, changefeed, EXPORT/IMPORT).

## Run

```bash
./collect.sh "postgresql://USER:PASSWORD@HOST:26257/DBNAME?sslmode=verify-full&sslrootcert=ca.crt" ./out-DBNAME
```

One database per run. Uses `psql` when present, otherwise the `cockroach` binary.

Optional: `COLLECTOR_NO_SQL_TEXT=1` omits statement text from the workload section.

## Privileges

Run as a member of `admin` for a complete picture. The collector reads `crdb_internal`
and sets `allow_unsafe_internals = true` for its own session on versions that require it
(v25.4+ / v26.x); it never writes. Without admin:

| section | effect |
|---|---|
| C10 users, C12 jobs/schedules, C14 cluster settings, C15 nodes | blank or partial (VIEWCLUSTERSETTING, VIEWJOB, VIEWACTIVITY system privileges restore most of it) |
| C01 sizes (SHOW RANGES) | needs ZONECONFIG or admin |
| C11 statement statistics | needs VIEWACTIVITY or VIEWACTIVITYREDACTED |

On Cloud Standard/Basic (virtual clusters) the node section (`C15.nodes`) and some
cluster settings are unavailable by design; they land in `meta.redactions`.

## What it answers

| section | for a CRDB-to-CRDB move |
|---|---|
| C01 | logical and disk size per table (from `SHOW RANGES ... WITH DETAILS`), row estimates, range count, open intents |
| C02 | tables on the implicit hidden `rowid` key (EXPORT/IMPORT regenerates them, LDR needs an explicit key) |
| C03 | sequence/identity/timestamp-led primary keys that are hotspots today; hash-sharded PKs |
| C04 | VECTOR, TSVECTOR, ENUM, collated columns that pin a minimum target version |
| C05 | quoted identifiers |
| C06 | sequences and identity columns (not carried by EXPORT/IMPORT; block LDR) |
| C07 | UDFs, procedures, triggers, user-defined types |
| C08 | zone configs, multi-region config, table localities, partitions, row-level TTL, materialized views |
| C09 | FKs, index shapes (inverted, sharded, partial, STORING, vector), unused secondary indexes |
| C10 | SQL users, admin members, grants (only a full-cluster BACKUP carries users) |
| C11 | 24h statement and transaction statistics, retries, contention, full scans, sessions per application |
| C12 | `kv.rangefeed.enabled`, running changefeeds and jobs, backup schedules, protected timestamps, version finalization; the five transfer paths and their preconditions |
| C13 | open transactions, schema-change frequency (DDL freeze planning), isolation defaults, GC TTL |
| C14 | feature usage, non-default cluster settings, license presence, tier-compatibility counters |
| C15 | version, cluster id, node count and localities, per-node capacity and connections, cluster regions |

## Test

```bash
cockroach start-single-node --insecure --listen-addr=localhost:26299 --store=/tmp/crdb-test --background
psql "postgresql://root@localhost:26299/defaultdb?sslmode=disable" -f test/fixture_schema.sql
./collect.sh "postgresql://root@localhost:26299/molt_crdb_test?sslmode=disable" /tmp/out
```

Validated on v26.2.5 single node: 15/15 sections with both the `psql` and the `cockroach`
client paths.

## Known limits

- Sizes come from `SHOW RANGES WITH DETAILS`, which scans range metadata; on clusters with
  hundreds of thousands of ranges run during a quiet period.
- Statement statistics cover the 24h window the cluster retains; transaction statistics are
  cluster-wide, not per database.
- Sequence current values are not read (needs SELECT on each sequence); capture them right
  before cutover.
- Hot ranges are inferred from key design and contention events, not from the DB Console
  hot-ranges API.

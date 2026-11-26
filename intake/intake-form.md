# Migration Intake Form (Phase 0)

Fifteen questions, answered once by the customer with the EA, before any script runs. Answers are copied into Blueprint section 2 and drive the decisions listed in the last column. Takes 20 minutes.

| ID | Question | Allowed answers | Drives |
|---|---|---|---|
| I01 | What is the business reason for the migration and what must be true for it to count as done? | Free text, 3 lines max, plus one measurable success criterion | Blueprint 1 Summary; D7 cutover mechanism |
| I02 | Source engine, exact version, and hosting | Engine: PostgreSQL / MySQL / Oracle / SQL Server / CockroachDB. Version string. Hosting: on-prem / VM / RDS / Aurora / Cloud SQL / Azure DB / OCI / other | Collector choice; per-source path in recipes; version gates (Fetch PG 11-16, MySQL 5.7-8.4, Oracle 19c/21c) |
| I03 | Target deployment | Self-hosted / Cloud Advanced (Dedicated) / Cloud Standard / Cloud Basic. Cloud provider and region(s) | Prepare phase settings (IMPORT vs COPY, staging bucket, RU limits); CRDB-to-CRDB path (BACKUP-RESTORE / PCR / EXPORT-IMPORT) |
| I04 | Rough size | Total size (GB/TB), number of databases/schemas in scope, approximate table count, largest table size | Sizing; wave planning; D3 granularity |
| I05 | Maximum tolerable downtime for the data cutover | Zero / under 15 min / under 1 hour / under 4 hours / a full maintenance window (state length) | D1 downtime tolerance; approach (Bulk / Phased Bulk / Delta / Delta with failback) |
| I06 | Cutover window constraints | Days of week, hours, blackout dates, change-freeze periods, change-approval lead time | Blueprint 9 Cutover plan; D7 |
| I07 | Rollback requirement after cutover | None / manual restore from backup acceptable / must be able to fail back to source within N hours with no data loss | D5 rollback; Replicate phase failback config (CRDB changefeed to source) |
| I08 | Target go-live date and any hard deadline behind it | Date, and the reason (contract end, license renewal, hardware EOL, compliance) | Blueprint 1 Summary; effort estimate sanity check |
| I09 | Applications and owners touching this database | List: app name, language/ORM, owner, read/write or read-only, connection pooler in use | App-change tracker; D7 cutover mechanism (DNS / conn string / LB / feature flag); retry-logic work |
| I10 | Known pain points on the source today | Multi-select: hotspot tables or keys / long-running queries / lock contention or deadlocks / replication lag / storage growth / none. Name the tables or queries if known | Assessment hotspot rules (sequential PKs, hash-sharded indexes); shadow-test query list; isolation level choice |
| I11 | Server-side code in use | Stored procedures / functions / packages / triggers / scheduled jobs / none, with rough counts and whether the app depends on them | D4 schema transform mode; routine conversion effort (A/B/C scoring) |
| I12 | Replication or CDC already configured on the source | None / native replication / Debezium / GoldenGate / DMS / other, and whether CDC prerequisites can be enabled (wal_level=logical, binlog+GTID, ARCHIVELOG + supplemental logging, CDC on SQL Server) | Replicate go / no-go; D2 transfer path |
| I13 | Can a read-only collector script be run on the source? | Yes / yes with DBA review first / no, questionnaire only | Collect phase method: collectors vs questionnaire-long |
| I14 | Data-sharing limits | What may leave the customer environment: DDL only / DDL + counts and stats / anonymized sample rows / nothing (EA works on-site or over screen share) | Collector output handling; whether Cloud Console Schema Conversion Tool or Continuum Assistant may be used |
| I15 | Validation depth the business will sign off on | Row counts only / counts + checksums on key tables / full MOLT Verify on all tables / application smoke test in addition | D6 validation depth; Verify phase config |

## How to fill it

1. EA and customer complete it live on the first call. Unknown is an acceptable answer; mark it and add an owner and date to resolve it.
2. Copy the answers verbatim into Blueprint section 2. Do not paraphrase.
3. I13 decides the next step: Yes means run the collector for the engine in I02; No means send `questionnaire-long.md`.
4. Any answer of Zero (I05), must fail back (I07), or Nothing (I14) is a flag for the EA lead, because it changes the approach or the tooling that can be used.

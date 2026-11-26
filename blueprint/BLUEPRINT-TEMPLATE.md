# Migration Blueprint

One document per migration. Created at intake, updated at every phase gate, closed at Retire. Sections 1 to 6 are the plan. Sections 7 to 10 make it executable. Machine-readable twin: `blueprint.schema.yaml`.

Blueprint ID: `BP-<customer>-<source>-<yyyymmdd>`
Owner (EA): `<name>`
Customer lead: `<name>`
Last updated: `<date>` by `<name>`

---

## 1. Summary

| Field | Value |
|---|---|
| Customer | |
| Source | `<engine> <version>` on `<hosting>` |
| Target | `<self-hosted / Advanced / Standard / Basic>` `<provider/region>` CockroachDB `<version>` |
| Scope | `<n>` schemas, `<n>` tables, `<size>` |
| Approach | Classic Bulk Load / Phased Bulk Load / Delta Migration / Phased Delta with Failback |
| Complexity | A (automatable) / B (fixes and some rewrite) / C (heavy rewrite) |
| Estimated effort | `<person-days>` split EA / customer |
| Risk level | Low / Medium / High, top 3 risks below |
| Go-live target | `<date>` |
| Current phase | `<0-11>` |

Top risks:

| # | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| 1 | | | | | |

## 2. Intake answers

Copy of `intake/intake-form.md` answers, verbatim.

| ID | Answer | Unknown until | Owner |
|---|---|---|---|
| I01 | | | |
| I02 | | | |
| I03 | | | |
| I04 | | | |
| I05 | | | |
| I06 | | | |
| I07 | | | |
| I08 | | | |
| I09 | | | |
| I10 | | | |
| I11 | | | |
| I12 | | | |
| I13 | | | |
| I14 | | | |
| I15 | | | |

## 3. Collector summary

Method: collector script `<engine>/collect.sh v<x>` run on `<date>` / long questionnaire received `<date>`.
Raw report: `<path or link>` (never embed row data here).

| Section | Headline finding | Detail location |
|---|---|---|
| C01_object_inventory | `<n>` tables, `<size>`, largest `<table>` `<size>` | |
| C02_tables_without_pk | `<n>` tables | |
| C03_pk_types | `<n>` sequential PKs, `<n>` UUID, `<n>` composite | |
| C04_type_histogram | `<top incompatible types>` | |
| C05_collation | | |
| C06_sequences | `<n>` sequences, `<n>` identity columns | |
| C07_routines | `<n>` functions, `<n>` procedures, `<n>` triggers, `<n>` jobs | |
| C08_partitioning_special | | |
| C09_constraints_indexes | `<n>` FKs, `<n>` secondary indexes, `<n>` unsupported index types | |
| C10_privileges | | |
| C11_workload | peak `<tps>` tps, `<n>` statements over 1 s, `<mb/h>` WAL or redo | |
| C12_cdc_prereqs | ready / changes needed / not possible | |
| C13_open_txn_ddl | longest txn `<s>`, DDL per day `<n>` | |
| C14_features_extensions | | |
| C15_network_target | | |

## 4. Assessment

### 4.1 Per-table verdicts

Verdict values: MOLT-ready (loads as-is), fix-then-MOLT (schema or data fix first, then loads), manual (needs a non-MOLT path or restructuring), skip (out of scope, agreed with customer).

| Schema.table | Rows | Size | Verdict | Reasons (rule IDs) | Fix | Wave |
|---|---|---|---|---|---|---|
| | | | | | | |

Summary: `<n>` MOLT-ready, `<n>` fix-then-MOLT, `<n>` manual, `<n>` skip.

### 4.2 Incompatibility list

| # | Object | Finding | Rule | Fix | Effort | Phase applied |
|---|---|---|---|---|---|---|
| | | | | | | Convert / Finalize / App |

### 4.3 Routine conversion

| Routine | Type | Lines | Called by app | Class (A/B/C) | Disposition (convert / rewrite in app / drop) |
|---|---|---|---|---|---|
| | | | | | |

### 4.4 Hotspot and contention findings

| Table or index | Pattern (sequential PK, timestamp-leading index, counter row, hot key) | Evidence (C03, C11) | Remedy (UUID, unique_rowid, hash-sharded index, batching) |
|---|---|---|---|
| | | | |

### 4.5 Workload findings

| Item | Value | Implication |
|---|---|---|
| Peak TPS | | Cluster sizing |
| Statements over 1 s | | Shadow-test list (section 9) |
| Lock waits / deadlocks per day | | Isolation level and retry handling |
| WAL or redo per hour at peak | | Replicator lag headroom |
| Advisory locks / XA / LISTEN-NOTIFY use | | App changes |

### 4.6 Target sizing

| Item | Recommendation | Basis |
|---|---|---|
| Nodes and vCPU per node | | Peak TPS, dataset size, replication factor 3 |
| Storage per node | | Source size x compression factor x 3 replicas / nodes + 40 percent headroom |
| Regions | | I03, latency needs |
| Tier-specific notes | | Basic RU estimate / Standard provisioned vCPU |

### 4.7 Recommended approach

`<Classic Bulk Load / Phased Bulk Load / Delta Migration / Phased Delta with Failback>` because `<I05, I07, C12, size>`.

Customer acceptance of verdicts: `<name, date>`.

## 5. Decisions

| ID | Decision | Options | Chosen | Rationale | Decided by / date |
|---|---|---|---|---|---|
| D1 | Downtime tolerance | zero / minutes / hours / window | | | |
| D2 | Data transfer path | MOLT Fetch / MOLT Fetch + Replicator / BACKUP-RESTORE / PCR / LDR / EXPORT-IMPORT / AWS DMS / Striim or Qlik / custom ETL / hybrid | | | |
| D3 | Granularity | big bang / table waves / by domain / strangler fig | | | |
| D4 | Schema transformation mode | automatic (MOLT Convert as-is) / manual / hybrid (auto + recorded edits) / app-layer | | | |
| D5 | Rollback | none / restore from backup / failback replication to source / dual-write | | | |
| D6 | Validation depth | counts / counts + checksums / MOLT Verify full / MOLT Verify + app smoke | | | |
| D7 | Cutover mechanism | DNS / connection string / load balancer / feature flag / proxy | | | |

Additional settings derived from decisions:

| Setting | Value | Source |
|---|---|---|
| Isolation level on target | SERIALIZABLE / READ COMMITTED | C11 lock waits, app retry capability |
| Retry handling | driver-level / app-level / none needed | Isolation choice |
| DDL freeze window | from `<date>` to cutover | C13 |
| Table waves | see 4.1 | D3 |

## 6. Schema

### 6.1 Converted DDL

Location: `<path>/target-schema.sql` produced by `<MOLT Convert via Cloud Console / molt convert / Continuum Assistant / manual>` on `<date>`. Applied clean to scratch cluster `<name>` on `<date>`.

### 6.2 Edit log

Every change from the source DDL, with the reason. No silent edits.

| # | Object | Source definition | Target definition | Reason (rule ID) | Made by |
|---|---|---|---|---|---|
| | | | | | |

### 6.3 Type map

| Source type | Target type | Notes |
|---|---|---|
| | | |

### 6.4 Transformation rules (data in flight)

| Table.column | Rule | Implemented in (Fetch transformations.json / Replicator userscript / SQL post-step) |
|---|---|---|
| | | |

### 6.5 Finalize list

Applied in Phase 8 after load and before verify. Order matters.

| Order | Item | Statement or script | Applied | Verified |
|---|---|---|---|---|
| 1 | Secondary indexes | | | |
| 2 | Foreign keys | | | |
| 3 | CHECK constraints deferred from load | | | |
| 4 | Sequences setval to source current value + gap | | | |
| 5 | Hash-sharded indexes for hotspots (4.4) | | | |
| 6 | Row-level TTL, zone configs, multi-region | | | |
| 7 | Statistics: CREATE STATISTICS or wait for auto | | | |
| 8 | Grants and roles | | | |
| 9 | Views, materialized views, UDFs, triggers | | | |

## 7. Execution config

One block per phase. Secrets are environment variable names only. The `migrate` skill renders these into commands; a human can also run them by hand.

```yaml
prepare:
  target:
    kind: self-hosted | advanced | standard | basic
    cluster: <name>
    url_env: TARGET_URL
    version: <crdb version>
  staging:
    kind: s3 | gcs | azure | local-file-server | none
    bucket: <bucket/prefix>
    credentials_env: AWS_PROFILE | GOOGLE_APPLICATION_CREDENTIALS | AZURE_STORAGE_KEY
  source:
    url_env: SOURCE_URL
    read_only_user: <user>
  network:
    molt_host: <host>
    source_reachable: true | false
    bucket_reachable: true | false

load:
  tool: molt-fetch | aws-dms | backup-restore | export-import | striim
  molt_fetch:
    mode: import-into | copy-from | direct-copy
    table_handling: none | truncate-if-exists | drop-on-target-and-recreate
    table_filter: "<regex>"
    schema_filter: "<regex>"
    waves:
      - name: wave-1
        tables: [ ]
      - name: wave-2
        tables: [ ]
    transformations_file: <path>/transformations.json
    parallelism:
      export_concurrency: 4
      table_concurrency: 4
      flush_size_bytes: 268435456
    continuation: true
    log_dir: <path>
  backup_restore:
    backup_uri: "external://<name>"
    revision_history: false
    restore_options: ["skip_localities_check"]
  aws_dms:
    replication_instance: <arn>
    source_endpoint: <arn>
    target_endpoint: <arn>   # CRDB as PostgreSQL target
    task_type: full-load | full-load-and-cdc
    premigration_assessment: disabled   # required for CRDB target

replicate:
  enabled: true | false
  tool: molt-replicator | aws-dms-cdc | changefeed | pcr | ldr
  molt_replicator:
    mode: pglogical | mylogical | oraclelogminer
    slot_name: <slot>
    publication: <pub>
    default_gtid_set: "<gtid>"
    scn: <scn>
    userscript: <path>/transform.ts
    lag_threshold_seconds: 10
    metrics_addr: ":30005"
  ddl_freeze:
    from: <date>
    enforced_by: <name>
  failback:
    enabled: true | false
    sink: <source url env>
    changefeed_options: ["updated", "resolved=10s"]

finalize:
  script: <path>/finalize.sql
  sequence_gap: 1000

verify:
  tool: molt-verify | fingerprint | checksum-script
  molt_verify:
    table_filter: "<regex>"
    concurrency: 4
    continuous: false
    live: false
  fingerprint:
    as_of_system_time: "-10s"
  shadow_queries: <path>/shadow-queries.sql
  accepted_exceptions: [ ]

cutover:
  mechanism: dns | connection-string | load-balancer | feature-flag | proxy
  window_start: <ts>
  window_end: <ts>
  steps_owner: <name>
  rollback_trigger: "<condition>"
  rollback_owner: <name>
```

## 8. Status board

| # | Phase | Gate | Owner | Started | Finished | Status | Evidence |
|---|---|---|---|---|---|---|---|
| 0 | Intake | All 15 answered or owned | | | | | link to section 2 |
| 1 | Collect | Script ran clean or questionnaire complete | | | | | raw report path |
| 2 | Assess | Customer accepts verdicts | | | | | section 4.7 sign-off |
| 3 | Design | D1 to D7 signed by customer and EA | | | | | section 5 |
| 4 | Convert | DDL applies clean to scratch cluster | | | | | apply log |
| 5 | Prepare | Connectivity test passes source, bucket, target | | | | | test output |
| 6 | Load | All waves loaded, row counts match | | | | | Fetch logs, counts |
| 7 | Replicate | Lag under threshold for N minutes | | | | | metrics screenshot |
| 8 | Finalize | Finalize list applied, verify still green | | | | | section 6.5 |
| 9 | Verify | Zero mismatches or accepted exceptions | | | | | verify report |
| 10 | Cut over | App healthy on CockroachDB | | | | | cutover log |
| 11 | Retire | Bake complete, failback stopped, source decommissioned | | | | | post-migration report |

Status values: not started, in progress, blocked, waiting approval, done.

## 9. Cutover and failback plan

Pre-window (T-7 days to T-1):

| Step | Owner | Done |
|---|---|---|
| DDL freeze in force | | |
| Final Verify green | | |
| Shadow queries from C11 run on target within latency budget | | |
| App config for CockroachDB staged (connection string, driver retry, isolation) | | |
| Rollback procedure rehearsed | | |
| Go / no-go call scheduled | | |

Window:

| Step | Command or action | Expected duration | Owner | Rollback point |
|---|---|---|---|---|
| Stop application writes | | | | yes |
| Confirm replication lag zero (or final Fetch delta) | | | | yes |
| Run Verify on hot tables | | | | yes |
| Apply sequence setval | | | | yes |
| Start failback replication (if D5) | | | | yes |
| Switch traffic (D7) | | | | last |
| Smoke test | | | | after this, roll forward only unless failback enabled |

Rollback trigger: `<condition>`. Decision maker: `<name>`. Max time to decide: `<minutes>`.

Post-window: monitor at 1 h, 24 h, 7 d for error rate, p99 latency, retry counts, contention events, hot ranges.

## 10. Post-migration report

| Item | Value |
|---|---|
| Cutover date and actual downtime | |
| Rows migrated / verified | |
| Issues during migration and resolution | |
| Performance before vs after (top 20 statements) | |
| Assessment rules that fired but were wrong, or missed | feed back to `assess/rules` |
| Collector fields that were missing | feed back to `collectors/` |
| Customer feedback | |
| Source decommission date | |

---
name: migrate
description: "One-click, phase-gated migration to CockroachDB from PostgreSQL, MySQL, Oracle, SQL Server, or another CockroachDB cluster, for any target (self-hosted, Cloud Advanced/Dedicated, Standard, Basic). Drives the Migration Blueprint through 11 phases: intake, collect, assess, design, convert, prepare, load, replicate, finalize, verify, cutover, retire. Wraps MOLT (convert/fetch/replicator/verify), cockroach BACKUP/RESTORE/PCR/LDR, and the AWS DMS path for SQL Server. Use whenever a user mentions migrating a database to CockroachDB, MOLT, schema conversion, cutover, or asks to assess a source database, even if they do not say 'migrate'."
allowed-tools: ["Bash(*)", "Read", "Write", "Edit", "AskUserQuestion"]
---

# migrate: the Migration Blueprint driver

Method root: `~/migration-console/` (call it `$MM`). Everything this skill does reads from and writes to ONE artifact per migration, the **Migration Blueprint**, stored in a workspace directory the user chooses (default `~/migrations/<name>/`):

```
~/migrations/<name>/
  blueprint.yaml          machine-readable state (schema: $MM/blueprint/blueprint.schema.yaml)
  BLUEPRINT.md            human plan, rendered from blueprint.yaml + templates
  intake.yaml             phase 0 answers
  collector/              collector-output.json, collector-report.md
  assessment/             assessment.json, assessment.md
  schema/                 source.sql, target.sql, edit-log.md, finalize.sql
  config/                 fetch.yaml, replicator.yaml, verify.yaml (secrets by env var name only)
  logs/                   one log per phase run
```

## `/migrate help` — SHORT-CIRCUIT

If invoked with `help`, `-h`, or `--help`, print ONLY this block and stop:

```
MIGRATE(1)                CockroachDB Migration Method                MIGRATE(1)

NAME
       migrate - phase-gated migration to CockroachDB from one Blueprint

SYNOPSIS
       /migrate [phase] [--workspace <dir>] [--source <engine>] [--target <tier>]

PHASES (run in order; each stops at its gate for approval)
       intake      Phase 0   15-question intake form -> intake.yaml
       collect     Phase 1   run read-only collector on source -> collector/
       assess      Phase 2   rules -> per-table verdicts, complexity, sizing
       design      Phase 3   confirm the 7 strategy decisions
       convert     Phase 4   source DDL -> CockroachDB DDL + edit log + finalize list
       prepare     Phase 5   target, network, bucket, users; connectivity test
       load        Phase 6   MOLT Fetch / DMS / BACKUP-RESTORE per recipe
       replicate   Phase 7   MOLT Replicator / changefeed / LDR (optional)
       finalize    Phase 8   indexes, FKs, sequences, stats, hotspot fixes
       verify      Phase 9   MOLT Verify / fingerprints + shadow queries
       cutover     Phase 10  stop writes, final delta, switch, start failback
       retire      Phase 11  bake, stop failback, post-migration report

OTHER
       status      show the Blueprint status board
       plan        (re)render BLUEPRINT.md from blueprint.yaml
       next        run whichever phase is next and not yet green
       help        this page

SOURCES   postgres | mysql | oracle | sqlserver | cockroachdb
TARGETS   selfhosted | advanced | standard | basic

FILES     ~/migration-console/   method, collectors, rules, recipes
          ~/migrations/<name>/          one workspace per migration
```

## Oracle: use `mm` (validated end to end)

For an Oracle source, drive the phases with the `mm` CLI instead of running MOLT by hand:
`$MM/bin/mm start|diagnose|decide|convert|prepare|load|replicate|finalize|verify|cutover|retire`.
It runs MOLT/Replicator in the `mm-toolbox` image and Oracle SQL through `bin/osql` (python-oracledb thin, no Oracle client), applies the Oracle fixes MOLT
needs (convert pre/post pass, three-pass load, freeze-time reload of unreplicable tables) and
keeps this Blueprint up to date. Guide and lab: `$MM/ORACLE-QUICKSTART.md`. Known MOLT issues
and their workarounds: `$MM/lab/oracle/MOLT-FINDINGS.md`.

## Non-negotiable rules

1. **One Blueprint.** Never keep state anywhere else. Every phase ends by updating `blueprint.yaml` (status, evidence, decisions) and re-rendering `BLUEPRINT.md`.
2. **Gates are real.** A phase does not start unless the previous phase's status is `green` or the user explicitly overrides (record the override and who approved it in the status board).
3. **Read-only on the source. Always.** Collectors, assessment, verify never write to the source. Never run DDL/DML on a source database.
4. **No secrets in artifacts.** Connection strings go in env vars (`MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_BUCKET`). Blueprint and configs reference the variable names. If the user pastes a URL with a password, use it for the session and write only the redacted form.
5. **No row data leaves the source** except through Load. Collector output is metadata, counts, and query text with literals stripped.
6. **Never invent a MOLT flag.** Confirm with `molt <cmd> --help` before running. If a flag differs from the recipe, follow `--help` and note the recipe drift in `logs/`.
7. **Destructive steps ask first**: `--table-handling drop-on-target-and-recreate` or `truncate-if-exists`, dropping target schema, stopping writes at cutover, stopping failback at retire. Use AskUserQuestion with the exact command shown.
8. **Deployment-agnostic.** Choose the path from `blueprint.target.tier` and `blueprint.source.engine` via the routing table below; never assume Cloud or self-hosted.

## Routing table (source x phase -> recipe)

| Source | Convert | Load | Replicate | Verify | Recipe |
|---|---|---|---|---|---|
| postgres | `molt convert postgres` or Cloud Console SCT | `molt fetch` | `molt replicator pglogical` (or fetch `--mode data-load-and-replication`) | `molt verify` | `$MM/recipes/postgres.md` |
| mysql | `molt convert mysql` | `molt fetch` | replicator mylogical (GTID) | `molt verify` | `$MM/recipes/mysql.md` |
| oracle | `molt convert oracle` | `molt fetch --schema-filter` | replicator oraclelogminer | `molt verify` (limited) | `$MM/recipes/oracle.md` |
| sqlserver | `molt convert mssql` | AWS DMS / Striim, CRDB as PG target | DMS CDC | row-count + checksum scripts | `$MM/recipes/sqlserver.md` |
| cockroachdb -> advanced | none (version gate) | BACKUP/RESTORE via customer bucket | PCR or changefeed | AS OF SYSTEM TIME fingerprints | `$MM/recipes/crdb-to-cloud-advanced.md` |
| cockroachdb -> standard/basic | none | EXPORT/IMPORT or BACKUP/RESTORE | changefeed | fingerprints | `$MM/recipes/crdb-to-cloud-standard-basic.md` |
| cockroachdb -> selfhosted | none | BACKUP/RESTORE or LDR | LDR / PCR | fingerprints | `$MM/recipes/crdb-cluster-to-cluster-selfhosted.md` |

Target-tier differences (IMPORT vs COPY, bucket staging, private connectivity, RU limits): `$MM/recipes/target-tiers.md`. Always read it in `prepare`.

## Phase procedures

### 0. intake
1. If `--workspace` not given, ask for a migration name; create `~/migrations/<name>/`.
2. Walk `$MM/intake/intake-form.md` (I01..I15). Ask in batches of 3-5 with AskUserQuestion; accept free text. Write `intake.yaml`.
3. `blueprint.py init <ws> --engine ... --target ... --customer ...`, then `blueprint.py import-intake <ws> <ws>/intake.yaml`, then `set-phase 0 --status done --evidence intake.yaml`.

### 1. collect
1. Determine engine from blueprint. Collector dir: `$MM/collectors/<engine>/`. Read its README for prerequisites and the minimum-privilege GRANTs; show them to the user if they still need a read-only user.
2. If the customer cannot run scripts, hand them `$MM/intake/questionnaire-long.md` and, when returned, transcribe answers into `collector/collector-output.json` using the same C01..C15 keys (mark `meta.source = questionnaire`).
3. Otherwise run: `bash $MM/collectors/<engine>/collect.sh "$MM_SOURCE_URL" <workspace>/collector/`. Check `meta.redactions` and report anything missing (no pg_stat_statements, no AWR, etc.) and what that costs the assessment.
4. Store report path as evidence. Gate: script ran clean or questionnaire complete.

### 2. assess
1. `python3 $MM/assess/assess.py --collector <ws>/collector/collector-output.json --intake <ws>/intake.yaml --rules $MM/assess/rules.yaml --out-dir <ws>/assessment/`.
2. `blueprint.py import-assessment <ws> <ws>/assessment/assessment.json --collector-report collector/collector-report.md`, then read `assessment.md` (including its "Collector coverage notes" for what the collector could not see).
3. Present to the user: blockers first, then tables by verdict, then hotspot/contention findings tied to their intake pain points (I-questions about hotspots, long-running queries). Ask whether they accept the verdicts or want tables moved (e.g. skip a table, force manual). Record acceptances. Gate: customer accepts verdicts.

### 3. design
Walk the 7 strategy decisions from `$MM/blueprint/BLUEPRINT-TEMPLATE.md` section 5, pre-filled with the assessment's recommendation: downtime tolerance, transfer path, granularity (big bang / waves / by domain), schema transform mode, rollback, validation depth, cutover mechanism. Also confirm isolation level and retry strategy from the C11 workload findings, and table waves. Write `blueprint.decisions`. Gate: customer and EA sign off (record names).

### 4. convert
1. Extract source DDL to `schema/source.sql` (pg_dump --schema-only, mysqldump --no-data, expdp/SQL Developer export, sqlpackage, or for CRDB `SHOW CREATE ALL TABLES`). Never include data.
2. Run the recipe's convert step (`molt convert <engine> --schema schema/source.sql --url $MM_TARGET_URL --out schema/target.sql`, or guide the user through the Cloud Console Schema Conversion Tool and export the .sql). For SQL Server and the Console path, the exported file is the input.
3. Apply every `fix-then-MOLT` fix from the assessment to `schema/target.sql`; log each change in `schema/edit-log.md` (what, why, rule id). Move secondary indexes, FKs, and sequence setvals to `schema/finalize.sql`.
4. Apply `target.sql` to a scratch database on the target (or `cockroach demo` locally) to prove it parses; fix until clean. Gate: clean apply.

### 5. prepare
Follow `$MM/recipes/target-tiers.md` and the source recipe's Prepare section: target cluster/database, SQL users and grants, staging bucket (required for Cloud targets, `--direct-copy` only where allowed), private connectivity or allowlists, CDC prerequisites on the source from C12 (wal_level, GTID, supplemental logging, MS-CDC). Run connectivity tests both ways with `molt fetch --dry-run`-style checks or plain `psql`/`cockroach sql`. Write `config/*.yaml` from `blueprint.decisions` (secrets by env var name). Gate: connectivity passes.

### 6. load
Run the recipe's Load step with the config, per wave. Capture per-table row counts and continuation tokens into the Blueprint status. On failure, resume with the continuation token; never restart from scratch without asking. Gate: all waves loaded.

### 7. replicate (optional, only if `decisions.transfer_path` is Delta)
Start replication per recipe; record lag every N minutes into `logs/replicate.log`; enforce the DDL freeze on the source (tell the user). Gate: lag under the threshold in `decisions` for the agreed duration.

### 8. finalize
Apply `schema/finalize.sql` and walk `$MM/recipes/finalize-checklist.md`: secondary indexes, FKs, sequences `setval` from C06 values re-read at this moment, `ANALYZE`, hash-sharded indexes for hotspot rules, TTL, zone configs/regions, grants. Gate: applied, verify still green afterward.

### 9. verify
Run recipe's Verify (`molt verify`, or fingerprints/row-count+checksum scripts). Then shadow-test: take the top statements from C11, rewrite for CRDB as needed, run `EXPLAIN ANALYZE` against the target, flag full scans and long latencies. Write results to `assessment/verify.md`. Gate: zero mismatches or documented accepted exceptions.

### 10. cutover
Render the cutover checklist from the Blueprint (pre-window, window, post) and confirm each step with the user. Stop writes only after explicit confirmation. Final delta, final verify, switch connection strings, start failback replication if `decisions.rollback` says so. Record timestamps. Gate: app healthy.

### 11. retire
After the bake period in `decisions`, confirm stopping failback and decommissioning. Write `post-migration.md`: what worked, rule hits that were false positives or missed, timings. Append lessons to `$MM/assess/FEEDBACK.md` so the rule set improves.

### status / plan / next
All Blueprint state changes go through `python3 $MM/blueprint/blueprint.py` (PyYAML required):

```
blueprint.py init <ws> --engine <postgresql|mysql|oracle|sqlserver|cockroachdb> --target <self-hosted|advanced|standard|basic> --customer "<name>"
blueprint.py import-intake <ws> <ws>/intake.yaml
blueprint.py import-assessment <ws> <ws>/assessment/assessment.json --collector-report collector/collector-report.md
blueprint.py set-phase <ws> <n> --status <in-progress|done|blocked|waiting-approval> [--evidence "..."] [--owner "..."] [--override "approver"]
blueprint.py set <ws> <dotted.key> <yaml-value>       e.g. decisions.D2_transfer_path.chosen molt-fetch-replicator
blueprint.py status <ws>                               the status board and the next phase
blueprint.py render <ws>                               re-render BLUEPRINT.md (previous copy kept as BLUEPRINT.prev.md)
```

- `status`: run `blueprint.py status <ws>`.
- `plan`: run `blueprint.py render <ws>`.
- `next`: run `blueprint.py status <ws>`, take the "next:" line, run that phase.
- `set-phase` refuses to start a phase while an earlier one is not done. Only pass `--override` after the user names who approved skipping the gate.
- At the start of every phase: `set-phase <n> --status in-progress`. At the gate: `set-phase <n> --status done --evidence "<file or fact>"`.

## When something is missing
- Collector for the engine has `VALIDATION STATUS: syntax-reviewed, not executed`: warn the user, run it anyway, and if a section fails, skip that section, record it in `meta.redactions`, and continue. Report the failure so the collector can be fixed.
- Recipe says a path is a partner path (SQL Server data, PCR limited access): say so plainly and do not pretend MOLT covers it.
- CRDB-to-CRDB across more than one major version: BACKUP/RESTORE requires same or next major; propose an intermediate upgrade and record it as a blocker.

# Assessment scoring

How `assess.py` turns collector output plus intake answers into the Assess section of the Migration Blueprint. Every number below is a starting heuristic. Adjust in `rules.yaml` (effort weights) or here (thresholds) as real migrations feed back.

## 1. Inputs

| Input | Source | Required |
|---|---|---|
| `collector-output.json` | Phase 1 collector for the engine, or the long questionnaire converted to the same JSON | yes |
| `intake.yaml` | Phase 0 intake form (downtime tolerance, target tier, cutover window, rollback need, tables that must stay online) | recommended |
| `rules.yaml` | this directory | yes |

Intake keys are merged into `C15_network_target` so rules can read them (`target_tier`, `needs_replication`, `downtime_tolerance_min`, `bucket_available`, `source_reachable`, `tables_online_during_load`, `transfer_path`, `target_regions`, `target_vcpus`, `molt_host_memory_gb`).

## 2. Per-table verdict

Rules with `scope: table` run against every table in `C01_object_inventory.tables`. The verdict is the worst severity that fired:

| Worst hit | Verdict | Meaning |
|---|---|---|
| none / info | **MOLT-ready** | Fetch with `drop-on-target-and-recreate` or converted DDL, no pre-processing |
| warn | **MOLT-ready** (with notes) | Loads as-is; notes go to Finalize or Design |
| fix | **fix-then-MOLT** | A pre-processing step (type-map, transformation, DDL edit, data fix) is needed first; the fix recipe is listed |
| blocker | **manual** | Needs redesign or a non-MOLT path for this table |
| explicit intake exclusion, or `rows == 0` and customer confirms | **skip** | Not migrated |

Migration-level rules (`scope: migration`) do not change table verdicts. A migration-level **blocker** sets `migration.status = "blocked"` and must be cleared (or accepted with a documented exception) before the Design gate.

## 3. Complexity level (ora2pg style)

Effort is the sum of `effort_min` over every rule hit (per table for table rules, once for migration rules, times occurrence count where the rule says per object, for example routine lines) plus a fixed base:

| Item | Minutes |
|---|---|
| Base per migration (plan, environment, dry run, cutover rehearsal) | 2400 (5 days) |
| Per table that is MOLT-ready | 5 |
| Per routine line (function/procedure/package/trigger body) | 2 (rule R-ALL-082) |
| Per top-SQL statement to shadow test | 10 |

`effort_days = total_minutes / 480`.

| Level | Rule | Reading |
|---|---|---|
| **A** | no `manual` tables, no migration blockers, effort_days <= 10 | Automatic: MOLT end to end, one EA can run it |
| **B** | no more than 10% of tables `manual`, routine lines <= 5000, effort_days <= 40 | Code and schema rework, team of 2 to 3 for a quarter at most |
| **C** | anything else | Heavy rewrite: application redesign, staged program |

Routine conversion is reported separately as `routine_days` so it can be moved to the application team.

## 4. Approach recommendation

Derived from intake `downtime_tolerance_min`, total size, change rate and rollback need:

| Condition | Approach |
|---|---|
| downtime tolerance >= estimated load time and no rollback requirement | **Classic Bulk Load** |
| downtime tolerance >= per-wave load time, size > 2 TB or > 200 tables, waves acceptable | **Phased Bulk Load** |
| downtime tolerance < load time, CDC prerequisites satisfiable, change rate < 50 GB/h | **Delta Migration** (Fetch + Replicator) |
| as above and intake `rollback_required = true` | **Phased Delta with Failback** |
| engine SQL Server | same decision tree but executed with AWS DMS full-load and CDC |
| engine CockroachDB | BACKUP/RESTORE (Classic), PCR (Delta with failback by reversing the stream), LDR (Delta, self-hosted only) |

Estimated load time heuristic: `total_size_bytes / (50 MB/s per 8 vCPU of target)` for IMPORT INTO via bucket; divide by 3 for COPY/direct-copy. Report both.

## 5. Sizing heuristic

Stated as a heuristic in every report. Validate with a load test before Design sign-off.

| Signal | Heuristic |
|---|---|
| Storage | `total_size_bytes * 1.3 (indexes, MVCC) * 3 (RF)` spread at <= 2.5 TB per node, <= 60% disk |
| CPU | peak QPS / 8000 per 8 vCPU node for OLTP point reads/writes; halve for wide rows or heavy JSON |
| Connections | 4 x total vCPUs active; add a pooler above that |
| Minimum | 3 nodes single region; 3 per region multi-region (9 for RF 5 survivability) |
| Tier | Basic: < 10 GB, < 500 QPS, public connectivity acceptable. Standard: < 1 TB, bursty, provisioned vCPU. Advanced or self-hosted: everything else, or when PCR, private connectivity, multi-region, or CMEK are required |

## 6. Output

`assessment.json`

```json
{
  "engine": "postgres",
  "migration": {"status": "ok|blocked", "complexity": "A|B|C", "effort_days": 12.5,
                "routine_days": 3.1, "approach": "Delta Migration",
                "load_time_hours_import": 4.2, "load_time_hours_copy": 12.6,
                "sizing": {...}},
  "tables": [{"schema": "public", "name": "orders", "verdict": "fix-then-MOLT",
              "hits": [{"id": "R-ALL-020", "severity": "fix", "topic": "...", "fix": "..."}]}],
  "migration_hits": [...],
  "counts": {"MOLT-ready": 20, "fix-then-MOLT": 6, "manual": 2, "skip": 1}
}
```

`assessment.md` is the human version pasted into Blueprint section 4: summary line, verdict table, hits grouped by severity, complexity and effort, approach, sizing, and the list of rules that fired at info level.


## Normalization (input to the rules)

Rules do not read the raw collector JSON. `normalize.py` maps each engine's collector output into the
compact model shown in `sample/collector-output.sample.json` (per-table facts plus a few doc-level keys).
Where a collector does not observe something a rule needs (for example PostgreSQL has no DDL history, so
`ddl_per_day` is absent; `pg_stat_user_tables` gives no per-row update ratio), the key is left out and the
rule simply does not fire. Those gaps are printed in the "Collector coverage notes" section of every
assessment so they can be answered from the intake or the long questionnaire instead of being silently
scored as "no problem".

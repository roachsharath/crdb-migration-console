# Capability ledger

Purpose: one row per MOLT/Replicator finding (20, from `lab/oracle/MOLT-FINDINGS.md`) and one row per capability in
STRATA-20 section 4 (19). Each row gives the symptom, where the workaround lives, upstream ticket, regression test,
proposed test, MOLT version and status. Nothing is marked retired: no workaround can be removed until an upstream
fix is confirmed and a regression test exists.

- Date: 2026-12-02
- Sources read: `lab/oracle/MOLT-FINDINGS.md` (36 lines, identical in A and B); STRATA-20 section 4 (text export of
  `reference/STRATA-20 ...docx`, the table rows only); `bin/mm` at the cited lines; `convert/oracle_convert.py:132-167`;
  `tools/container/Containerfile`, `Containerfile.app`; the test inventory in TESTS-BASELINE.
- Not read: Jira/MIG tickets (no access, none named in the repo); the Slack channel the findings doc names; the
  bodies of `app/*.py` and `assess/*.py`.
- Conventions: see QUESTIONS-FOR-KT.md. "mm" = `bin/mm`.

## Columns

- **Workaround location**: `file:function` (line). For findings without a function (images), the file.
- **Upstream ticket**: no ticket id appears anywhere in either repo [read: grep for `MIG-`, `CRDB-`, `issues/`].
  The findings doc calls them "candidates for MIG tickets / #migration-assistant-feedback" (`MOLT-FINDINGS.md:5-6`).
  All are [unknown] (Q21).
- **Regression test**: the repo has three test files, `tools/test_mm_env.py`, `tools/test_osql.py`,
  `tools/test_plsql_rules.py`, and none exercises any finding [read; see TESTS-BASELINE]. So the column is "none"
  throughout.
- **MOLT version**: where found. The findings doc's environment line is MOLT 1.4.3 / Replicator 1.5.0, CockroachDB
  v26.2.5 (`MOLT-FINDINGS.md:36`). The images pin `cockroachdb/molt:oracle-1.4.3`, which carries both binaries;
  Replicator 1.5.0 is not pinned separately anywhere [read `Containerfile:13`, `Containerfile.app:20`].
- **Status**: `workaround active` = the code path exists today; `detection only` = mm detects and refuses but does
  not fix; `documented gap` = no workaround in code.
- **SDL** = one of the five silent data-loss items (see section 3).

## 1. MOLT and Replicator findings

| id | Component | Finding (symptom) | SDL | Workaround location | Upstream ticket | Regression test | Proposed test | MOLT version | Status |
|---|---|---|---|---|---|---|---|---|---|
| F1 | molt darwin binary | Against Oracle prints only "failed to connect to the source database"; the darwin build has no Oracle driver | | `tools/container/Containerfile` (run MOLT in the Linux toolbox); `bin/mm:run` (209-245) | [unknown] | none | `mm doctor` asserts toolbox present on macOS | 1.4.x | workaround active |
| F2 | `molt:oracle-1.4.2/1.4.3` images | Do not start: `GLIBC_2.38 not found` | | `tools/container/Containerfile` (Ubuntu 24.04 base, binaries copied); `Containerfile.app:20-30` | [unknown] | none | Image build step `molt --version` already acts as a smoke check (`Containerfile:40`; `Containerfile.app:64`) | 1.4.2, 1.4.3 | workaround active |
| F3 | `molt:oracle-*` images | No Oracle Instant Client inside (DPI-1047) | | `tools/container/Containerfile` (downloads Instant Client); the app image instead copies Instant Client 21 libraries **from** the MOLT image (`Containerfile.app:36-41`) | [unknown] | none | Build-time `ldd` check exists in Containerfile.app (`:41`) | 1.4.1-1.4.3 | workaround active; the two images disagree, see DISCREPANCIES |
| F4 | molt convert oracle | 0 of 13 statements convert from raw DBMS_METADATA output (NOKEEP/NOSCALE, MAXVALUE, `DATE DEFAULT SYSDATE`, RAW, quoting, BITMAP ...) | | `convert/oracle_convert.py:pre` (132) called from `mm:cmd_convert` (661) | [unknown] | none | Golden-file test: fixture DDL through `pre` and `post` | 1.4.3 | workaround active |
| F5 | molt convert oracle | `NUMBER(19,0)` maps to DECIMAL, `<=18` to INT8 | | `convert/oracle_convert.py:pre` (167, key columns to `NUMBER(18,0)`) | [unknown] | none | Unit test of `pre` on a NUMBER key | 1.4.3 | workaround active |
| F6 | molt fetch | One PK-less table aborts the pipeline; one object-type column (ORA-21700) cancels other tables part-way | | `mm:load_plan` (825), `mm:fetch` (833), `mm:sideload` (849), from `mm:cmd_load` (982) | [unknown] | none | Characterisation test of `load_plan` grouping with a fake collector output | 1.4.3 | workaround active |
| F7 | molt verify | Object-type tables fail verification; PK-less tables skipped | | `mm:cmd_verify` (1359) row-count checks | [unknown] | none | Stubbed verify run with PK-less table list | 1.4.3 | workaround active |
| F8 | replicator oraclelogminer | Preflight needs `SUPPLEMENTAL LOG DATA (PRIMARY KEY)` and a `REPLICATOR_SENTINEL` table | | `mm:source_checks` (715), `mm:dba_script` (763), `mm:dba_script_rds` (733); `intake.yaml exclude_tables` (`mm:505`) | [unknown] | none | Unit test of `dba_script` output for each missing item | 1.5.0 | workaround active |
| F9 | replicator oraclelogminer | **Possible data loss**: FKs added on the target while replicating; child upsert fails 23503, Replicator restarts from checkpoint and the child row never arrives (1 missing row) | **yes** | `mm:cmd_finalize` (1328; defers FKs and sequences while `replicating`, 1333-1343); applied in `mm:cmd_cutover` (1424); final verify gate (1489-1492) | [unknown] | none | Test that `finalize` with `replicating=true` writes FKs only to `finalize-cutover.sql` | 1.5.0 | workaround active (rule, not a fix) |
| F10 | molt verify (live) | In-flight rows reported missing while writes continue | | `mm:cmd_verify` warning (1364-1365) | n/a (expected behaviour) | none | none needed | 1.4.3 | workaround active |
| F11 | replicator | Restart with the same `--scn` replays from that SCN, ignoring the checkpoint | | `mm:choose_start_scn` (1206), `mm:cmd_replicate` (1257: omits `--scn` when `_repl_<task>.public._oracle_checkpoint` has rows) | [unknown] | none | Unit test of the argument builder with and without a checkpoint | 1.5.0 | workaround active; doc names a different checkpoint table, see DISCREPANCIES |
| F12 | molt convert | Temporary database named after the Unix second; concurrent converts collide | | `mm:cmd_convert` (677-680, `--db _conv_<task>`) | [unknown] | none | Unit test that two task names give two databases | 1.4.3 | workaround active; doc names `<target>_mm_convert`, see DISCREPANCIES |
| F13 | molt fetch, direct copy | **Silent data loss**: Oracle DATE loses time of day (150,754 of 150,756 orders) | **yes** | `mm:date_columns` (891), `mm:date_repair` (918) after Fetch in `mm:cmd_load`; side-load formats DATE explicitly (`mm:sideload`, 849) | [unknown] | none | Characterisation test of `date_repair` SQL generation; lab E2E with a DATE-with-time fixture | 1.4.3 | workaround active |
| F14 | molt verify | **Cannot see F13**: truncated data verifies clean; repaired data shows as mismatched | (detection gap) | `mm:date_check` (958) plus mismatch acceptance rule in `mm:cmd_verify` (1385, "same day is a read artefact") | [unknown] | none | Unit test of the acceptance rule: same day + equal value check accepted, anything else fails | 1.4.3 | workaround active |
| F15 | replicator oraclelogminer | **Silent data loss**: F13 for CDC inserts and updates | **yes** | `mm:cmd_cutover` step 2d: `date_repair(..., since_scn=...)` inside the freeze (`ORA_ROWSCN > snapshot SCN`) | [unknown] | none | Test that cutover calls `date_repair` with `since_scn` before final verify | 1.5.0 | workaround active |
| F16 | molt fetch | Under heavy writes Fetch once failed with 23505 duplicates (not one consistent read) | | `mm:cmd_load` (1009: retry once when every error is 23505) | [unknown] | none | Unit test of the retry predicate | 1.4.3 | workaround active |
| F17 | replicator oraclelogminer, 19c | **Stalls, then skips rows**: RAW(16) value containing 0x5C fails 22025; after restart Replicator resumes past it and reports "caught up" (169 orders short) | **yes** | Detection only: `mm:cmd_replicate status` (1299-1301 names it); `mm:cmd_cutover` row-count drain refuses (1451-1457); final verify blocks. Documented workaround: offline path for RAW schemas on 19c | [unknown] | none | Test the log-pattern detector on a captured log line; test drain refusal on unequal counts | 1.5.0 | **detection only** |
| F18 | molt fetch | PK containing a DATE fails ORA-01861 | | `mm:load_plan` / `mm:sideload` (explicit `TO_CHAR`); `mm:cmd_verify` row count + DATE check; cutover reload inside the freeze | [unknown] | none | Unit test that a DATE-keyed table is routed to side-load | 1.4.3 | workaround active |
| F19 | replicator start (failback) | **Silent data loss in failback**: DATE time of day lost; any UPDATE re-sends and truncates; sequences not synced | **yes** | `mm:cmd_failback` `repair` (1862) using `crdb_internal_mvcc_timestamp`; `stop` runs it after draining; `schema/failback-sequences.sql` | [unknown] | none | Characterisation test of the repair SQL; lab E2E failback with DATE times | 1.5.0 | workaround active |
| F20 | molt fetch | **Feature gap**: no load as of a caller-chosen SCN | | `mm:scn_check` (1141), `mm:choose_start_scn` (1206), `replicate start --scn/--scn-time`; bulk copy done outside Fetch | [unknown] (request: `--as-of-scn` on Fetch) | none | Unit test of `scn check --json` parsing with stubbed osql | 1.4.3 | documented gap with partial workaround |

## 2. STRATA-20 section 4 capabilities

STRATA-20's own maturity column is quoted in brief; the "code check" column is what this handover found.

| id | Capability | Workaround / main location | Upstream ticket | Regression test | Proposed test | MOLT version | Status (STRATA-20 says / code check) |
|---|---|---|---|---|---|---|---|
| C1 | Phase engine and gates | `mm:gate` (157), `mm:phase` (148), `blueprint.py:cmd_set_phase` (88) | n/a | none | Characterisation tests (a)-(c) in TESTS-BASELINE | n/a | "Oracle validated" / works; **"override records approver" is true only for `blueprint.py --override`; mm never passes it** (STATE-FILES section 7) |
| C2 | Oracle to CockroachDB data movement | `mm:cmd_load`, `cmd_replicate`, `cmd_finalize`, `cmd_verify`, `cmd_cutover`, `cmd_failback` | see F-rows | none | Lab E2E per Oracle version | 1.4.3 / 1.5.0 | "lab validated, no customer" / matches code; cutover has one confirmation (MM-COMMANDS C5) |
| C3 | MOLT workaround layer | Section 1 above | see F-rows | none | Section 1 | 1.4.3 / 1.5.0 | "five findings are silent data loss" / the findings doc names only #13-15 as silent; see section 3 |
| C4 | Diagnostic collectors | `collectors/<engine>/`; mm drives only Oracle (`mm:cmd_diagnose`, 526) | n/a | none (Oracle); SQL syntax-reviewed for MySQL/SQL Server | Run each collector against the lab and diff with `assess/sample` | n/a | "Oracle executed" / consistent |
| C5 | Assessment engine | `assess/assess.py`, `rules.yaml`, `scope.py`, `leftovers.py` | n/a | `assess/e2e/run.sh` (needs local PostgreSQL and CockroachDB, not offline); expected outputs are stale | Offline golden test on `assess/sample` collector outputs | n/a | / committed expected outputs predate sizing changes (TESTS-BASELINE) |
| C6 | Blueprint | `blueprint/blueprint.py`, `blueprint.schema.yaml` | n/a | none | Round-trip test incl. unknown keys | n/a | "stable" / writes are not atomic on master (STATE-FILES) |
| C7 | Schema conversion | `convert/oracle_convert.py` (`pre` 132, `post` 234), `mm:cmd_convert` | F4, F5, F12 | none | Golden-file tests | 1.4.3 | / consistent |
| C8 | PL/SQL conversion | `app/plsql.py`, `app/plsql_rules.py`, `ext/plsql.py` | n/a | `tools/test_plsql_rules.py` (79 checks pass) | Extend to `plsql.py` | n/a | "has unit tests" / confirmed |
| C9 | Application proof | `app/appscan.py`, `prove.py`, `aiconvert.py`; `mm:cmd_appverify` (1994); `ext/proof.js` (no `.py`) | n/a | none | Unit tests of `prove.py` comparison on fixtures | n/a | "61 of 71 identical" / STRATA-20 cites `ext/proof`; only `proof.js` exists |
| C10 | Tuning and sizing | `app/tune.py`, `mm:cmd_tune` (2030); `assess/sizing.py` | n/a | none | Unit test of sizing on sample inputs | n/a | "unclear" / `tune --apply` runs automatically after cutover (Q19) |
| C11 | Failback | `mm:cmd_failback` (1729), `ext/failback.py` | F19 | none | Lab E2E | 1.5.0 | / changes cluster setting `kv.rangefeed.enabled` and never reverts |
| C12 | Program summary | `ext/program.py` | n/a | none | Route test with fake workspaces | n/a | / consistent |
| C13 | Console server and UI | `tools/console/server.py`, `index.html` | n/a | none beyond CI `/api/health` smoke | Route tests for auth and `public_ep` | n/a | "Version 0.3.2" / version comes from the image tag; v0.3.1 fix present (API-ROUTES section 4) |
| C14 | Extensions | `server.py:load_extensions` (907) | n/a | none | Loader test with a broken extension | n/a | / consistent |
| C15 | Optional AI assistant | `server.py:ai_cfg` (940), `ai_env` (958), assistant route; `app/aiconvert.py` | n/a | none | Test that `ai_env` strips keys when off | n/a | "off by default" / default is `anthropic` when the server has `ANTHROPIC_API_KEY` set (`server.py:937`) |
| C16 | Packaging and deployment | `tools/container/*`, `compose.yaml`, `tools/deploy.sh`, `install.sh`, `tools/package.sh`, `.github/workflows/image.yml` | n/a | CI smoke (health + `mm doctor | head -3`), after push | Fail CI before push | n/a | "private image ghcr.io/cockroachlabs/migration-console" / A defaults to it; B defaults to the public `ghcr.io/roachsharath/crdb-migration-console` (`compose.yaml:14` in each; ASSET-INVENTORY) |
| C17 | The migrate skill | `skill/SKILL.md` | n/a | none | n/a | n/a | / not reviewed in depth |
| C18 | Recipes and docs | `recipes/`, `docs/`, `lab/oracle/*.md` | n/a | n/a | n/a | n/a | / some docs stale (DISCREPANCIES) |
| C19 | Lab and demo infrastructure | `lab/oracle/`, `lab/crdb3/`, `tools/aws-demo*.sh` | n/a | none | n/a | n/a | "operating" / not verified (no cloud access per brief) |

## 3. The five silent data-loss items

STRATA-20 says five findings are silent data loss but does not list them. The findings doc labels only #13-15 as
"the most serious: they lose data silently" (`MOLT-FINDINGS.md:7`). Reading each row, the five that lose rows or
values without an error at the time are [inferred]:

| Finding | Why it counts | Current protection |
|---|---|---|
| F9 | Child row from the same transaction never arrives; Replicator continues | Rule: no target DDL while replicating (code defers FKs); final verify |
| F13 | DATE time of day lost on bulk load; Verify passes | `date_repair` after load; `date_check` |
| F15 | Same for CDC changes | Cutover step 2d repair since snapshot SCN; final verify |
| F17 | Rows skipped; Replicator reports "caught up" | Detection only; cutover drain refuses; offline path advised on 19c with RAW |
| F19 | DATE time of day lost in failback | `failback repair` and `stop` |

F14 is excluded because it is the detection gap that hides F13 and F15, not a loss by itself. The KT owner should
confirm this list (Q20).

## Needs confirmation from KT

- Which five items STRATA-20 counts as silent data loss (Q20); is F14 counted instead of F9 or F17?
- Upstream ticket ids for each finding, and whether any were fixed in MOLT/Replicator releases after 1.4.3 / 1.5.0 (Q21).
- Whether F13-F15 were re-validated on 19c/21c after the fixes (the doc says "not re-run yet", line 32).
- Whether the offline-only rule for RAW columns on 19c (F17) is enforced anywhere, or only advised.
- Whether the two images' Oracle client strategies (F3) should be unified.

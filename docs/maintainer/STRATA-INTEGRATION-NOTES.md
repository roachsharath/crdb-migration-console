# Strata integration notes

Purpose: check the claims STRATA-14 (mm contract shim brief) and STRATA-20 make about migration-console against
the code, and answer the questions the handover brief lists for integration: phases and statuses, `--override`,
timestamps, interactive commands, `--json`, exit codes, token-authenticated extension APIs, what `intake.yaml` and
`blueprint.yaml` need to import, and `metadata.strata`.

- Date: 2026-12-02
- Sources read: STRATA-14 text export (all sections); STRATA-20 section 4; `blueprint/blueprint.py` (full);
  `blueprint/blueprint.schema.yaml` (top-level, `decisions`, `status`); `bin/mm` (`confirm`, `gate`, `phase`,
  `cmd_start`, `cmd_decide`, `main`, every `confirm()` caller); `tools/console/server.py:565-590,1399-1489,2036-2048`;
  `assess/report_html.py:115-136`; API-ROUTES, MM-COMMANDS and STATE-FILES of this set.
- Added 2026-12-03 (section 4): STRATA-02 s11 (renderers), STRATA-17, STRATA-18 (D-20 update), STRATA-20 in full
  (text exports of the copies added to `reference/` on 2026-12-03).
- Not read in full: the Executor Service Contract and its OpenAPI file, STRATA-04, -13, -16, -19 (searched for
  migration-console references only). Contract operation names are taken from STRATA-14 and STRATA-20 s7.
- Conventions: see QUESTIONS-FOR-KT.md.

## 1. Claims checked

| # | Claim (source) | Verdict | Evidence |
|---|---|---|---|
| 1 | Twelve phases in fixed order intake ... retire (STRATA-14 s2) | **Confirmed** | `blueprint.py:24`; `bin/mm:67-68`; `schema.yaml:315-412` [read] |
| 2 | Five statuses not-started, in-progress, blocked, waiting-approval, done (s2) | **Confirmed**. Only `diagnose` uses `waiting-approval` (for design); `blocked` and `waiting-approval` bypass the ordering check in `set-phase` | `blueprint.py:26,92`; `bin/mm` grep [read] |
| 3 | mm and blueprint.py refuse to start a phase while an earlier one is not done (s2) | **Confirmed** for `in-progress` and `done` | `bin/mm:157-164`; `blueprint.py:92-93` [read] |
| 4 | `--override 'who approved'` proceeds and appends approver and time to evidence (s2) | **Confirmed for blueprint.py only**. Text appended: `[gate override approved by <who> at <YYYY-MM-DD HH:MM>]`. mm never passes `--override`, `--owner` or `--by`, so phases run through mm record no person; `last_updated_by` is always `migrate` | `blueprint.py:92-104,36-38`; `bin/mm:148-154` [read] |
| 5 | Timestamps are local time to the minute with no timezone (s2) | **Confirmed**: `now()` is `%Y-%m-%d %H:%M` local. mm's own `ts()` is local `%Y%m%d-%H%M%S`. `tasks.json created` is local; `jobs.json` uses epoch seconds | `blueprint.py:30`; `bin/mm:167-168`; `server.py:1847,1194` [read] |
| 6 | Command list (s2) | **Confirmed**, plus hidden `size --files-only` and `failback --before-cutover` | `bin/mm:2214-2262` [read] |
| 7 | Only variable names are written to files (s2) | **Partly**. mm writes `.mm.env` with values (template from `mm start`, real URLs from the console), and failback key and token files. Logs are redacted for URL userinfo only | MM-COMMANDS section 6; SECURITY-REVIEW S3 [read] |
| 8 | Known prompts: offline load and cutover, "which asks before each of its steps" (s2, s7.2, s8) | **Incorrect**. There are six prompts (prepare drop-schema, offline-load freeze, load truncate, replicate-start consistency, cutover, retire). Cutover asks **once**. So G2 ("MM_YES for one approved command") approves exactly one question for cutover, not "every step", but that one question authorises the whole cut-over | `bin/mm:815,995,1001,1217,1431,1550` [read]; MM-COMMANDS section 2 |
| 9 | Retire "asks before cleanup" (s7.2) | **Partly**. Retire asks only "Mark the migration retired?" and only when no sessions are connected; the cleanup is a script for the DBA, never run by mm | `bin/mm:1529-1553` [read] |
| 10 | `set` can write any dotted key, including new keys (s2) | **Confirmed**: `setdefault` creates intermediate dictionaries; values parsed with `yaml.safe_load` | `blueprint.py:170-177` [read] |
| 11 | Blueprint has no plan hash field (s2) | **Confirmed** | `schema.yaml` [read] |
| 12 | Console binds 127.0.0.1:8790 with local users (s2) | **Confirmed** for `server.py`; the app image binds 0.0.0.0 inside the container and the docs publish it on 127.0.0.1 | `server.py:2091-2092`; `entrypoint.sh` [read] |
| 13 | "Override records approver" (STRATA-20 s4 #1) | Same as row 4 | |
| 14 | `mm doctor` read-only? (s16) | **No for connectivity**: it opens connections to Oracle and CockroachDB when the URLs are set; it changes nothing. It is not a safe "no connection" preflight | `bin/mm:2169-2211` [read] |
| 15 | Machine-readable output of `mm verify` and `mm replicate status` (s16) | **None**. Results are written to `mm-state.json` (`verify`, `replicating`, `metrics_port`); replication progress is available from Replicator's metrics endpoint `http://localhost:<metrics_port>/_/varz` | `bin/mm:1080-1116,1290-1305,1412` [read] |
| 16 | mm executes decisions from the Blueprint (s4, s4.1) | **No**. mm reads only `status` from `blueprint.yaml`. The path comes from `mm-state.json` (`path`), set by `mm decide`. `decisions`, `execution_config` and table waves are documentation only. Rendering decisions into the Blueprint does not change what mm does | `bin/mm` grep: only `b["status"]` read (161, 2100, 2150) [read] |
| 17 | `mm decide` records D1 (implied by s4) | **Writes a non-schema key**: `decisions.D1_downtime.chosen = offline\|online`, while the schema key is `D1_downtime_tolerance` with options `zero, minutes, hours, window` | `bin/mm:655`; `schema.yaml:141-147` [read]; see DISCREPANCIES |

## 2. Answers to the brief's integration questions

| Question | Answer |
|---|---|
| Which mm commands are interactive? | Only through `confirm()`; no other `input()` call exists (`bin/mm:87`) [read]. Commands that can prompt: `prepare` (target schema exists), `load` (offline path; target already has rows), `replicate start` (`--scn` without a prior load), `cutover` (always), `retire` (when no sessions). `auto` cannot prompt for load (sets `MM_YES`) and stops before cutover. Without a terminal and without `MM_YES=1`, a prompt exits 1 with "needs confirmation: <question>" on stderr |
| Is there a `--json`? | Only `mm size --json` and `mm scn check --json`. No JSON for `status`, `verify`, `replicate status` or `blueprint.py status` (text table, `blueprint.py:77-86`) [read] |
| Exit codes | 0 success; 1 for every failure (`die()`), including locked gate, needs confirmation, blocked phase and Ctrl-C ("interrupted"); 2 for argparse usage errors [inferred]. A caller can tell them apart only by stderr text: "is locked:", "needs confirmation:", "interrupted" (`bin/mm:78,81-87,163,2274-2275`) [read]. STRATA-14 proposal C4 is not implemented |
| Can an extension serve a token-authenticated API? | **Not as written.** `route()` requires a signed-in session (`H.user()`) before any extension handler runs, and non-GET requests must pass `same_origin()` (`server.py:1478-1483,2043-2047`) [read]. An extension's `init(srv)` receives the server module and could monkeypatch `H.user` or `SSO_USER` [inferred], but that is outside the documented extension pattern. A token path needs a small core change before the session check (API-ROUTES section 1) |
| What must `intake.yaml` contain to import? | `blueprint.py import-intake` reads: keys `I01` to `I15` (string, or a dict merged into `{answer, unknown_until, owner}`), `customer`, `go_live_target`, `target_tier`, `downtime_tolerance` (into `decisions.D1_downtime_tolerance.chosen`). Everything else is ignored (`blueprint.py:109-121`) [read]. Note: `mm start` writes `downtime_tolerance_min`, `schemas`, `source_engine`, `exclude_tables`, which import-intake does not read; they are read by `assess/normalize.py` [read `bin/mm:503-505`] |
| What must `blueprint.yaml` contain to import? | There is no blueprint importer; `blueprint.py init` builds one from the schema. A Strata-rendered file must keep **every key that `cmd_render` and `set-phase` index directly**: `metadata.{blueprint_id, customer, owner_ea, created, last_updated, last_updated_by, current_phase}`, `summary.{source.{engine,version,hosting}, target.{kind,provider,crdb_version}, scope.{tables,size_gb}, approach, complexity, effort_days.{ea,customer}, risk_level, go_live_target}`, `status[12]` with `{phase, name, gate, owner, started, finished, status, evidence}`, and the `schema`, `execution_config`, `post_migration` sections render reads (`blueprint.py:186-226`) [read]. A missing key raises `KeyError` on the next `set-phase` or `set`, because both call `render`. Safest: `init` first, then `set` per key (STRATA-14 s7.1) |
| Does the schema tolerate `metadata.strata`? | **Yes in practice**: no validation exists; `load`/`save` round-trip unknown keys; `render` ignores keys it does not print; the console (`read_task`) and `report_html.py` read only `status` and `summary.customer` (`blueprint.py:32-40`; `server.py:568-576`; `report_html.py:115-136`) [read]. Extensions were not checked for blueprint reads beyond grep (only existence checks found) [read]. Not formally in the schema (C5 still useful as documentation) |
| Where can Strata put its own state? | STRATA-14 proposes `<ws>/.strata-shim/`. Nothing in mm or the console reads or deletes unknown workspace directories [inferred: no directory sweeps found]. The console's file route serves only an allow-list, so the directory would not be exposed (`server.py:2011-2022`) [read] |

## 3. Implications for the integration design

- **Gates.** mm's ordering gate is the Blueprint `status` list; a Strata go/no-go can only be recorded through `blueprint.py set-phase --override` or by setting `waiting-approval`. mm itself has no notion of "approved by".
- **Confirmations.** With one question in cutover, option G3 (approval files keyed by question id) needs only six ids. STRATA-14's statement that G2 "approves every cutover step at once" is true in effect, because the single question covers all steps.
- **Evidence.** Diffing `status` gives phase transitions to the minute, local time. `mm-state.json` carries the useful facts (path, SCN, load, verify, cutover freeze minutes) but has no schema version (STATE-FILES section 3).
- **Decisions.** Strata decisions must be turned into `mm decide` and command flags; writing them into `decisions` alone has no effect on execution (row 16).
- **Console-first (STRATA-20).** A Strata extension in the console inherits session auth and the job runner (`start_job`), and `confirmed=True` sets `MM_YES=1` for the whole command (`server.py:1229-1230`), which is the G2 behaviour STRATA-14 rejects for cutover.

## 4. Integrating from outside this repository, with no code change here

The owner's direction on 2026-12-03 is that integration happens outside this repository and, if possible, needs no
change here. STRATA-18 (D-20) and STRATA-20 s7 and s15 still place Level 1.5 and Level 2 *inside* this repository
as `ext/strata.py`, so those documents and this direction disagree [read]. This section lists what an external tool
can rely on today.

**Works as is (Level 1 file flow and an external shim)** [read unless marked]:

| Need | How, without changing this repo | Evidence |
|---|---|---|
| Create a migration from a Strata plan | `blueprint.py init`, then `set` per key, or `import-intake` with an `intake.yaml` | section 2; `blueprint.py:109-121,170-177` |
| Pin evidence to a plan | Write `metadata.strata`; it round-trips and nothing validates it | section 2 |
| Read progress | Diff `status[]` in `blueprint.yaml`; read `mm-state.json` for path, SCN, verify and cutover facts | rows 5, 15; STATE-FILES s3 |
| Gate a step on a Strata decision | Run the mm command without a terminal and without `MM_YES`. At a prompt it exits 1 with `needs confirmation: <question>` on stderr. After approval, rerun with `MM_YES=1` | `bin/mm:81-87` |
| Tell outcomes apart | Exit code 0 or 1, then the stderr text: `is locked:`, `needs confirmation:`, `interrupted` | section 2 "Exit codes" |
| Machine-readable sizing and SCN | `mm size --json`, `mm scn check --json` | section 2 |
| Assessment identity (STRATA-19 asks this repo to add `assess_version`, `rules_sha`, `collector_version`, `generated_at`) | Compute outside: the commit or image tag that ran, sha256 of `assess/rules.yaml`. `collector-output.json` already carries collector identity per STRATA-19 s2 | [inferred] |

**Constraints the external tool must handle** [read]:

1. **Decisions do not drive mm.** The path comes from `mm decide offline|online`, which writes `mm-state.json`. A rendered `decisions` block is documentation only. The tool must call `mm decide` (row 16).
2. **Connection names are fixed.** mm reads only `MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_SOURCE_CDB_URL`, `MM_COLLECT_URL`, `MM_FAILBACK_URL` and `MM_APP_SOURCE_URL` from the environment or `.mm.env`. It never reads `execution_config` (`grep` finds no use in `bin/mm`). The STRATA-02 s11 renderer's mapping of `secret_ref` to `url_env` therefore has no effect on execution. The operator must supply these exact names (DISCREPANCIES D31).
3. **Downtime key.** `import-intake` reads `downtime_tolerance`. The renderer should write that key, not `downtime_tolerance_min` (D25).
4. **Render needs the full skeleton.** A missing key raises `KeyError` on the next `set` or `set-phase` (section 2).
5. **Validation.** STRATA-02 s11 and STRATA-17 s10 validate rendered and returned files against `blueprint.schema.yaml`. That file is a template, not a validator. A blueprint that mm has run contains `decisions.D1_downtime`, which is not in the schema. A strict validator would reject real evidence files (D24, D32).
6. **Approval granularity.** A rerun with `MM_YES=1` answers every prompt in that command. Cutover has one prompt, at step 1, so one approval covers the whole cut-over (row 8). `load` can ask twice (`bin/mm:995,1001`). STRATA-14 s8 "never G2 for cutover" cannot be met without change C1.
7. **No approver in evidence.** mm records no person and timestamps are local to the minute (rows 4-5). Approver identity must come from Strata's own records.
8. **Concurrent reads.** Writes of `blueprint.yaml` and `mm-state.json` are not atomic on master. An external reader can see a truncated file during a write and should retry on a parse error (STATE-FILES s2; Q34).

**Would need a change in this repository** [read]:

| Item | Why | Evidence |
|---|---|---|
| Level 1.5 and Level 2 as console extensions (STRATA-20 s7) | They are new files under `tools/console/ext/`: code in this repo, even if the core is untouched | STRATA-20 s7, s15 |
| A token-authenticated contract API inside the console | `route()` requires a session before any extension handler runs; this needs a core change | section 2 |
| Per-question approval (C1), `blueprint.py apply` (C2), `status --json` with ISO timestamps (C3), distinct exit codes (C4) | Not present; each has the external workaround above except C1 | STRATA-14 s11 |
| `metadata.strata` in the schema (C5) | Documentation only; not needed for function | section 2 |

A separate shim process next to mm (STRATA-14 s5, the fallback in STRATA-20 s7.1) is the option that matches the
owner's direction. It can use everything in the first table, and it accepts constraints 1-8 [inferred].

## Needs confirmation from KT

- Whether adding question ids to `confirm()` (STRATA-14 C1) and distinct exit codes (C4) is acceptable to the code owner.
- Whether `mm decide` should write `D1_downtime_tolerance` and `D2_transfer_path` instead of `D1_downtime`.
- Whether mm should ever read `decisions` or waves from the Blueprint, or the Blueprint stays documentation plus status.
- Whether a token-authenticated route for services may be added to the core (`H.user()`), and who approves it.
- Whether Level 1.5 and Level 2 stay out of this repository (owner direction 2026-12-03) and STRATA-18 and STRATA-20 are updated to match.
- A read of the Executor Service Contract and OpenAPI file against section 4, to map each operation to an mm command or file.

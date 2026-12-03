# mm commands

Purpose: every `mm` subcommand and flag. For each: what it does, its phase, inputs, files read and written,
external tools, environment variables, exit paths and background processes. Also every `confirm()` call and exactly
what `MM_YES=1` approves.

- Date: 2026-12-02
- Sources read: `bin/mm` in full (2,330 lines; identical in A and B), plus `blueprint/blueprint.py` lines 24-30 and
  86-107 for the gate that `phase()` relies on. The console call sites that set `MM_YES`: `tools/console/server.py:1215-1236`
  and `tools/console/index.html:405-547`.
- Not read: the scripts mm calls (`collectors/oracle/collect.sh`, `assess/*.py`, `convert/oracle_convert.py`,
  `app/*.py`, `bin/osql`), so their own file outputs are named only as mm passes them. MOLT and Replicator behaviour
  beyond the flags mm passes.
- Conventions: see QUESTIONS-FOR-KT.md. All line numbers are `bin/mm` unless another file is named.

## 1. Common behaviour

| Topic | Behaviour | Evidence |
|---|---|---|
| Workspace | `~/migrations/<name>` (or `MM_WORKSPACES/<name>`) for `start`. Otherwise `MM_WORKSPACE`, else the current directory if it holds `blueprint.yaml`, else the path in `~/.mm-current` | `bin/mm:91-101` [read] |
| Connections | Read from the environment first, then `<ws>/.mm.env` (only `MM_*` keys, only if not already set and non-empty). `env_line()` strips inline comments | `bin/mm:104-123` [read] |
| Before any command except `start` and `doctor` | Resolve the workspace, load `.mm.env`, create `logs/` | `bin/mm:2320-2321` [read] |
| Gate | `gate(ws, name)` refuses (exit 1) when any earlier phase is not `done`, then marks the phase `in-progress`. `phase()` calls `blueprint.py set-phase`, which also refuses `in-progress`/`done` while an earlier phase is not done unless `--override` is given. mm never passes `--override` | `bin/mm:148-164`; `blueprint/blueprint.py:92-93` [read] |
| Tool execution | `run()` runs tools natively (`MM_NATIVE=1` or `MM_IN_TOOLBOX=1`) or in `podman/docker run --rm -i -v <ws>:<ws> mm-toolbox:latest`. It mounts this checkout at `/opt/mm:ro`, uses host networking on Linux, and adds `--arch amd64` on podman or ARM | `bin/mm:209-245` [read] |
| Logging | Commands and output are appended to the step log with `redact()`, which masks URL userinfo passwords and `user/pass@` forms only | `bin/mm:205-206,238-240` [read] |
| Oracle SQL | `sqlplus()` runs `bin/osql` (thin mode) natively, locally if python-oracledb is importable, or in the toolbox. `MM_SQLPLUS=sqlplus` switches to SQL*Plus. Any `ORA-`, `SP2-` or `DPY-` line exits 1 | `bin/mm:396-439` [read] |
| CockroachDB SQL | `crdb()` runs `cockroach sql --url $MM_TARGET_URL --format=tsv -e/-f` | `bin/mm:442-445` [read] |
| Timestamps | `ts()` is local time `YYYYmmdd-HHMMSS` with no timezone | `bin/mm:167-168` [read] |
| Exit codes | 0 on success. 1 from every `die()` (errors, locked gates, "needs confirmation", "interrupted" on Ctrl-C) and from the explicit `sys.exit(1)` in `convert` (`:708`) and `cutover` (`:1492`). 2 from argparse usage errors [inferred: argparse default]. No other codes | `bin/mm:78,2325-2330` [read] |
| Machine-readable output | Only `mm size --json` and `mm scn check --json`. `mm status` has no JSON mode | `bin/mm:644-645,1197-1198,1909-1916` [read] |

## 2. The confirm() function and MM_YES

`confirm(question)` (`bin/mm:81-87`) [read]:

1. If `MM_YES=1`: prints the question with `[auto-yes]` and returns True.
2. Else, if stdin is not a terminal: `die("needs confirmation: <question> (rerun in a terminal or set MM_YES=1)")`, exit 1.
3. Else: asks `[y/N]` and returns True only for `y` or `yes`.

### Every confirm() call

| # | Location | Question text (abridged) | What it protects | Effect of MM_YES=1 |
|---|---|---|---|---|
| C1 | `bin/mm:815` (prepare) | "{n} table(s) already exist in {db}.{schema}. Drop that schema and re-create it?" | Existing tables in the target schema; a yes runs `DROP SCHEMA ... CASCADE` (`:817`) | Drops the target schema without asking |
| C2 | `bin/mm:995` (load, offline path only) | "Offline path: has the application stopped writing to Oracle? Writes made after this load starts are not copied." | Consistency of an offline copy | Treats the source as frozen |
| C3 | `bin/mm:1001` (load) | "The target already holds ~{n} rows in {schema}. Truncate those tables and reload?" | Data already on the target (Fetch uses `truncate-if-exists`, `:835`) | Truncates and reloads without asking |
| C4 | `bin/mm:1217` (replicate start --scn/--scn-time, only when there was no `mm load`) | "No mm load for this task: is the data on CockroachDB consistent as of SCN {scn} ...? Changes before it are not copied." | Starting CDC on data loaded outside mm; a yes also marks `load` done (`:1220-1221`) | Accepts the operator's claim of consistency |
| C5 | `bin/mm:1431` (cutover) | "1. Has the application stopped writing to Oracle (write freeze)?" | The whole cut-over. It is the **only** confirmation in `cmd_cutover`, despite the message "Each step asks before it runs" at `:1430` | Runs the entire cut-over unattended: drain, replicate stop, reloads, DATE repair, final verify, FKs and sequences, switch message, `appverify`, `tune --apply` |
| C6 | `bin/mm:1550` (retire, only when no sessions are connected) | "Mark the migration retired?" | Marking phase 11 done | Marks retired |

There are six `confirm()` calls in total [read: `grep -n "confirm(" bin/mm`].

### Who sets MM_YES

| Setter | Scope | Evidence |
|---|---|---|
| The operator's environment | Whole process | `bin/mm:82` [read] |
| `mm auto` | Sets `os.environ["MM_YES"]="1"` just before running `load`. It is never unset, so it also covers every later command `auto` runs in the same process (replicate, finalize, verify, `app` and its `tune --apply`). `auto` stops before cutover and retire (`:2102`), so C5 and C6 are not reached from `auto` | `bin/mm:2121-2122` [read] |
| `mm auto` on the offline path | Refuses to run load unless `--writes-frozen` or `MM_YES=1` (`:2110-2112`). Then sets `MM_YES=1` as above, so C2 and C3 are both auto-approved | [read] |
| Console | `start_job(..., confirmed=True)` adds `MM_YES=1` to the job environment for the whole `mm` invocation | `tools/console/server.py:1229-1230` [read] |
| Console UI: when `confirmed` is true | Cut-over after the "Start cut-over?" modal (`index.html:525-530`); retire after its modal (`:532`); offline full load after "Writes are frozen, start" (`:534`); reload after "Truncate and reload" (`:536`); one-click only when the "writes frozen" box is ticked (`:540-545`); **every prepare** (`:546`, comment "re-creating the target schema on a retry is part of Prepare"); replicate start at a chosen SCN (`:731`) | [read] |

What MM_YES approves, per command:

- **cutover**: everything after one answer. One modal in the console equals the whole cut-over (C5). The prior-knowledge claim that cutover "asks before each step" is incorrect for the current code [read `bin/mm:1430-1431`].
- **offline load**: both the frozen-writes question (C2) and the truncate-and-reload question (C3).
- **prepare** (console): dropping and re-creating an existing target schema (C1), with no modal in the UI [read `index.html:546`].
- **retire**: marking retired (C6). The retire script is written either way.

## 3. Commands

Columns: phase (blueprint index, `bin/mm:67-68`); gate = whether `gate()` is called. Every command can also exit 1
through `need()` when a required variable is missing (`bin/mm:126-129`).

| Command and flags | Purpose | Phase, gate | Inputs (env) | Reads | Writes | External tools | Background | Notable exit paths |
|---|---|---|---|---|---|---|---|---|
| `start <name> [--target self-hosted\|advanced\|standard\|basic] [--customer C] [--schema APP] [--downtime-minutes N] [--force]` (`:495-523`) | Create the workspace and Blueprint | 0 intake, set to done; no gate | none | none | `blueprint.yaml` and `BLUEPRINT.md` (via `blueprint.py init`, `import-intake`), `intake.yaml`, `.mm.env` template (mode 600, only if absent), `mm-state.json`, `~/.mm-current` | `blueprint.py` | no | Workspace exists without `--force` (`:497-498`) |
| `diagnose [--from-file F]` (`:526-595`) | Run the Oracle collector (or import a customer's `collector-output.json`), scope, assess, leftovers, sizing, report | 1 collect and 2 assess done; 3 design set to waiting-approval; gate on collect | `MM_COLLECT_URL` or `MM_SOURCE_URL` | `intake.yaml`, `assess/rules.yaml` | `collector/collector-output.json` (+ `.full.json` via `scope.py`, `collector-report.md`), `assessment/`, `leftovers/leftovers.json/.md`, `sizing/`, Blueprint `assessment.sizing`, `report.html`, `logs/diagnose.log`; `mm-state.json` keys `recommended_path`, `sizing_overrides` | `collectors/oracle/collect.sh` (osql or SQL*Plus), `render_report.py`, `assess/scope.py`, `assess.py`, `leftovers.py`, `report_html.py`, `ccloud` (help only) | no | Not an Oracle file (`:535-536`); no collector output (`:549-550`); assess failure (`:569-570`). Sizing never blocks (`:585-589`) |
| `size [--growth X] [--peak-factor X] [--regions N] [--rf N] [--vcpu-per-node N] [--json]` (`:636-648`; hidden `--files-only`) | Cluster sizing from collector output | none; no gate | none | `collector/collector-output.json` | `sizing/sizing.json`, `sizing/create-cluster.md`, Blueprint `assessment.sizing`, `sizing_overrides` (not with `--files-only`) | `assess/sizing.py` (import), `ccloud` | no | Range checks (`:638-641`); no diagnostic (`:621-622`) |
| `decide offline\|online` (`:651-658`) | Record the path | 3 design done (refused by `blueprint.py` if earlier phases are not done); no gate | none | `mm-state.json` | `mm-state.json` `path`; Blueprint `decisions.D1_downtime.chosen` | `blueprint.py` | no | `phase()` failure |
| `convert` (`:661-712`) | Export Oracle DDL, clean it, `molt convert`, post-process, test-apply on a scratch database | 4 convert; gate | `MM_SOURCE_URL` (or `MM_COLLECT_URL` for export), `MM_TARGET_URL` | `convert/oracle_export_ddl.sql`, collector output | `schema/source.sql`, `clean.sql`, `clean.sql.defaults.json`, `molt-target.sql`, `target.sql`, `finalize.sql`, `edit-log.md`, `logs/convert-*.log`. Creates and drops target databases `_conv_<task>` and `_check_<task>` | osql, `oracle_convert.py pre/post`, `molt convert oracle --db _conv_<task>` (finding #12), `cockroach sql` | no | No tables in `target.sql` (blocked, `:690-693`); scratch apply failed (blocked, `sys.exit(1)`, `:705-708`) |
| `prepare` (`:788-822`) | Check source prerequisites, write the DBA script, create the target schema | 5 prepare; gate | `MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_SOURCE_FLAVOR=rds` for the RDS script | `schema/target.sql` | `schema/source-dba.sql` (if anything is missing), target schema (DROP + CREATE), `mm-state.json` `source_checks`, `unsupported_version`, `logs/prepare-*.log` | osql, `cockroach sql` | no | Online path with missing prerequisites (blocked, `:808-810`); C1 declined (`:815-816`) |
| `load [--app-users U]` (`:982-1068`) | MOLT Fetch (PK tables, retry once on 23505; then PK-less), side-load object-type and DATE-keyed tables, DATE repair | 6 load; offline path also marks 7 replicate done; gate | `MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_SOURCE_CDB_URL` (optional) | collector output | Target tables (truncated), `logs/load-*.log`, temporary `logs/sideload-*.sql` and `logs/daterepair-*.sql` (deleted after use, they hold row data, `:886-887,950-953`). Drops `_repl_<task>` when a new snapshot is taken (`:1020,1037`). `mm-state.json` keys `sideload`, `scn`, `backfill_scn`, `load`, `date_repair`, `measured_rate_mbps` | `molt fetch --direct-copy --table-handling truncate-if-exists`, osql, `cockroach sql` | no | C2/C3 declined; current SCN unreadable (`:1034-1035`); any pass failed (blocked, `:1060-1062`) |
| `replicate start [--scn N \| --scn-time T] [--reset]` (`:1235-1289`) | Start Replicator from the load SCN, its checkpoint, or a chosen SCN | 7 replicate done once running; gate | `MM_SOURCE_URL`, `MM_SOURCE_CDB_URL`, `MM_TARGET_URL`, `MM_CONSOLE_USER`/`USER` (recorded) | `mm-state.json` | `run/mm-repl-<task>.pid` + `logs/mm-repl-<task>.log` (native) or container `mm-repl-<task>`; staging database `_repl_<task>`; `mm-state.json` keys `scn_choice`, `metrics_port`, `replicating` | `replicator oraclelogminer`, `cockroach sql`, osql | **yes**: Replicator, own session (`:298`) | Not online (`:1236-1237`); no SCN (`:1240-1241`); checkpoint without `--reset` (`:1215-1216`); C4 declined; fatal log pattern within 60 s (`:1275-1284`) |
| `replicate status \| logs \| stop` (`:1290-1312`) | Progress from metrics, last-10-minute errors, finding #17 detection; tail of logs; stop (TERM, KILL after 30 s) | no gate | as above | metrics `http://localhost:<port>/_/varz` | `stop` sets `replicating=false` | `podman/docker ps/logs/stop` or pidfile | stops it | none specific |
| `scn check <n> \| --time T [--json]` (`:1194-1203`) | Read-only checks: SCN in the past, time mapping, archived logs kept, supplemental logging, existing checkpoint | no gate | `MM_SOURCE_URL`, `MM_TARGET_URL` | Oracle `v$` views, `_repl_<task>` checkpoint | nothing | osql, `cockroach sql` | no | Any `bad` check (`:1201-1202`) |
| `finalize` (`:1328-1346`) | Apply indexes and defaults. FKs and `setval` are deferred to cut-over while replicating | 8 finalize; gate | `MM_TARGET_URL` | `schema/finalize.sql` | `schema/finalize-now.sql`, `schema/finalize-cutover.sql` (when deferred), `mm-state.json` `finalize_deferred` | `cockroach sql` | no | SQL error |
| `verify` (`:1359-1421`) | MOLT Verify (log capped at 1,000 per-row lines), row counts for PK-less and side-loaded tables, DATE value check, DATE-artefact reconciliation | 9 verify; gate (not when called by cutover with `final=True`) | `MM_SOURCE_URL`, `MM_TARGET_URL` | collector output | `logs/verify-*.log`, `mm-state.json` `verify`, `report.html` | `molt verify --log-file stdout`, osql, `cockroach sql` | no | Mismatches when not replicating (blocked, `:1417-1419`) |
| `cutover` (`:1424-1526`) | Freeze confirmation; drain (5-minute limit, row-count equality, still-changing detection); stop Replicator; reload PK-less and side-loaded tables; DATE repair since the SCN; final verify; deferred FKs and sequences with live values; switch instructions; then `appverify` + `tune --apply` | 10 cutover; gate | `MM_SOURCE_URL`, `MM_TARGET_URL` | `mm-state.json`, `schema/finalize.sql` | `logs/cutover-*.log`, `schema/finalize-cutover.sql`, `mm-state.json` `cutover`, `report.html` | `molt fetch`, `replicator` stop, osql, `cockroach sql`, `app/prove.py`, `app/tune.py` | stops Replicator | C5 declined (`:1431-1432`); Replicator not running or no drain (`:1436-1440`); source still changing (`:1451-1454`); stopped short (`:1455-1457`); reload failed (`:1472`); final verify failed (blocked, `sys.exit(1)`, `:1489-1492`) |
| `retire` (`:1529-1553`) | Check for sessions on the schema; write the cleanup script | 11 retire; gate | `MM_SOURCE_URL` | Oracle `v$session` | `schema/retire-dba.sql`, `report.html` | osql | no | Leaves the phase open while sessions exist (no error) |
| `failback plan \| start [--cursor TS] \| status [--no-counts] \| logs \| repair \| stop [--drop-staging] [--no-drain]` (hidden `--before-cutover`) (`:1729-1906`) | CockroachDB changefeed to Replicator to Oracle; DBA script; DATE repair on Oracle; sequence catch-up script | no phase; requires `st.cutover` unless `--before-cutover` | `MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_FAILBACK_URL` (Oracle writer), `MM_FAILBACK_WEBHOOK_HOST` | Oracle dictionary, CockroachDB | `schema/failback-dba.sql`, `schema/failback-sequences.sql`, `failback/ec.key` (600), `failback/ec.pub`, `failback/token.jwt` (600), staging database `_fb_<task>`, `jwt_public_keys` row, `logs/failback-*.log`, `mm-state.json` `failback`. **Changes cluster setting `kv.rangefeed.enabled=true`** (`:1762-1764`). Writes to Oracle (repair) | `replicator start` and `make-jwt`, `openssl`, `cockroach sql` (CREATE CHANGEFEED, CANCEL JOB), osql | **yes**: Replicator `mm-fb-<task>` | No cutover (`:1735-1736`); already running; missing privileges; Replicator did not start; changefeed failed |
| `status` (`:1909-1916`) | `blueprint.py status` plus path, SCN and replicating | none | none | `blueprint.yaml`, `mm-state.json` | nothing | `blueprint.py` | no | |
| `next` (`:2146-2158`) | Run the next phase's command (`NEXT` table, `:2142-2143`); design prints a hint | that phase's | that command's | `blueprint.yaml` | that command's | that command's | that command's | |
| `report [--no-open]` (`:2161-2166`) | Render `report.html`; opens it on macOS | none | none | workspace | `report.html` | `assess/report_html.py`, `open` | no | |
| `doctor` (`:2169-2211`) | Runtime, toolbox image, drivers, Oracle client, AI provider, workspace, env names set; **connects to Oracle and CockroachDB when URLs are set** | none | the four `ENV_KEYS` | `.mm.env` | nothing | podman/docker, osql, `cockroach sql`, `app/aiconvert.py --check` | no | Never exits non-zero for failures; prints them [read] |
| `appscan [roots...]` (`:1950-1966`) | Scan application source for SQL | none | none | source dirs, collector output, `schema/source.sql` | `app/` (inventory, report), `mm-state.json` `app_roots`, `app.scan` | `app/appscan.py` | no | No roots (`:1953-1954`) |
| `appconvert [--no-ai] [--limit N] [--only ID] [--verify]` (`:1969-1991`) | Compile check, optional AI conversion, re-compile | none | `MM_TARGET_URL`, AI variables | `app/app-inventory.json`, `schema/target.sql` | inventory updates, `mm-state.json` `app.ai` | `app/prove.py compile`, `app/aiconvert.py` | no | |
| `appverify` (`:1994-2027`) | Equivalence proof on both databases; create proven views | none | `MM_SOURCE_URL`, `MM_APP_SOURCE_URL`, `MM_TARGET_URL` | inventory | **creates views on the target** (`apply-views`), `mm-state.json` `app.proof` | `app/prove.py equivalence/apply-views` | no | Data differs and not replicating (`:2003-2005`) |
| `tune [--apply] [--vcpus N]` (`:2030-2049`) | EXPLAIN-based index and setting proposals; `--apply` creates them | none | `MM_TARGET_URL`, `MM_APP_SOURCE_URL`/`MM_SOURCE_URL` | inventory | `app/tune-report.md`, `app/tune.sql`, target indexes with `--apply`, `mm-state.json` `app.tune` | `app/tune.py` | no | |
| `app [roots...] [--no-ai] [--vcpus N]` (`:2052-2079`) | appscan (or uploaded report) + appconvert + appverify + `tune --apply` (the last two are skipped while replicating) | none | as above | `app/uploaded-report.json` | as above | as above | no | |
| `auto [--app DIR...] [--vcpus N] [--no-ai] [--writes-frozen] [--app-report]` (`:2090-2139`) | Run phases in order up to the cut-over gate, deciding the path from the diagnostic, then the application layer | each phase's | as each | `blueprint.yaml`, `leftovers.json` | `DECISIONS.md`, `mm-state.json` `auto_decisions`, plus each command's | as each | Replicator (online) | Offline without `--writes-frozen` returns (exit 0) with a warning (`:2110-2112`) |
| `help` | Prints the docstring | | | | | | | |

## 4. Background processes

| Process | Started by | Native mode | Container mode | Stopped by |
|---|---|---|---|---|
| `mm-repl-<task>`: `replicator oraclelogminer` | `replicate start` (`:1266`) | `Popen(..., start_new_session=True)`; `run/<name>.pid` (JSON: pid, exe, started, log, ports, written atomically, `:299-302`); output in `logs/<name>.log` (the previous one is rotated to `.1`) | `podman/docker run -d --name ... --log-driver k8s-file --log-opt max-size=50mb` | `replicate stop`, `cutover`; the console on SIGTERM [history dd5b84d] |
| `mm-fb-<task>`: `replicator start` (webhook) | `failback start` (`:1784`) | as above | as above | `failback stop` (also cancels the changefeed job) |
| Changefeed job (inside CockroachDB) | `failback start` (`:1805-1812`) | | | `failback stop` (`CANCEL JOB`) |

## 5. External tools and the flags mm passes

| Tool | Where | Flags of note |
|---|---|---|
| `molt fetch` | `:835-836` | `--source`, `--target`, `--source-cdb` (URLs with credentials, `:458-461`), `--schema-filter`, `--non-interactive`, `--allow-tls-mode-disable` (insecure target), `--metrics-listen-addr`, `--table-handling truncate-if-exists`, `--direct-copy`, `--pprof-listen-addr`, `--table-exclusion-filter`, `--table-filter`, `--skip-pk-check`, `--ignore-replication-check`, `--oracle-application-users` |
| `molt verify` | `:1372-1373` | common flags plus `--log-file stdout`, `--table-exclusion-filter` |
| `molt convert oracle` | `:679-680` | `--schema`, `--format crdb`, `--out`, `--url`, `--db _conv_<task>` |
| `replicator oraclelogminer` | `:1246-1264` | `--sourceConn`, `--sourcePDBConn`, `--targetConn`, `--stagingConn` (credentials), `--sourceSchema`, `--targetSchema`, `--stagingSchema _repl_<task>.public`, `--stagingCreateSchema`, `--metricsAddr`, `--scn`, `--backfillFromSCN`, `--allowUnsupportedOracleVersion` |
| `replicator start`, `replicator make-jwt` | `:1777-1782` | `--bindAddr`, `--tlsSelfSigned`, `--metricsAddr`, `--targetConn` (Oracle writer URL), `--stagingConn`; `make-jwt -k ec.key -a <schema>` |
| `cockroach sql` | `:443-444` | `--url $MM_TARGET_URL` (credentials on the command line) |
| osql / SQL*Plus | `:426-435` | Connection inside the script on stdin (`CONNECT user/pass@...`), not on the command line [read] |
| `openssl` | `:1774-1775` | EC P-256 key for the failback JWT |

Credentials passed as command-line arguments (MOLT, Replicator, `cockroach --url`, and the bearer token inside
`CREATE CHANGEFEED` via `-e`) are visible to other local users through the process list while those processes run
[inferred from `run()` building argv, `:209-237`]. See SECURITY-REVIEW.

## 6. Prior knowledge checked (Appendix A of the brief)

| Claim | Result |
|---|---|
| Command list (start ... auto) | Confirmed: every listed command exists in `main()` (`:2214-2318`) [read]. Hidden flags not in the docstring: `size --files-only`, `failback --before-cutover` [read] |
| "MM_YES=1 answers yes to every confirmation; without a terminal and without MM_YES it stops with 'needs confirmation'" | Confirmed (`:81-87`) [read] |
| Cutover "asks before each step" (STRATA-14 section 2) | **Not true of the code**: one confirmation (`:1431`). See DISCREPANCIES |
| "mm CLI is validated end to end for Oracle only" | `start` hard-codes `--engine oracle` and every phase uses Oracle SQL (`:501`, `:716-722`) [read]. Validation evidence is outside the code (`A:lab/oracle/E2E-v0.3.md`) |
| Connection variables `MM_SOURCE_URL`, `MM_SOURCE_CDB_URL`, `MM_COLLECT_URL`, `MM_TARGET_URL`; files record names only | The four variables are confirmed (`:69`). mm writes only the template `.mm.env` (`:508-516`) and passes values on argv. Logs are redacted with `redact()` [read]. "Names only" holds for the files mm writes, except `.mm.env` itself and the `failback/` key and token [read] |

## Needs confirmation from KT

- Whether a single cutover confirmation is intended, and whether the console's one modal should keep approving the whole run (Q16).
- Whether `mm auto` should keep `MM_YES=1` after load (Q17), and whether the console should pre-approve prepare (Q18).
- Whether automatic `tune --apply` after cut-over is intended (Q19).
- Whether exit codes should distinguish locked gate, needs confirmation, failure and interruption (STRATA-14 C4).
- Whether `doctor` connecting to both databases is acceptable as a "preflight" for STRATA-14's getPreflight.

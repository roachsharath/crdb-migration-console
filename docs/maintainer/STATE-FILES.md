# State files

Purpose: every file and database object that mm and the console use to keep state: location, writer, readers,
format, fields, permissions and whether writes are atomic. Credential files are described by field **names only**.

- Date: 2026-12-02
- Sources read (code only): `bin/mm:117-147,252-307,495-523` and the `st[...]` accesses across `bin/mm`;
  `blueprint/blueprint.py:22-108,170-185`; `blueprint/blueprint.schema.yaml` (top-level and status keys);
  `assess/leftovers.py:49,159`; `tools/console/server.py:94-135,140-200,305-348,1123-1262,1440-1456,1727-1760,1800-1850,2075-2130`;
  grep of `tools/console/ext/*.py` for the files they write.
- Not read: any actual state file. No workspace exists on this machine (`~/migrations` is absent) and none were
  opened. `.mm.env`, `endpoints.json`, `users.json`, `sandbox.json`, `ai.json` and `~/.mm-console` were not read, as
  the brief requires. Their fields below come from the code that writes them.
- Conventions: see QUESTIONS-FOR-KT.md.

## 1. Where everything lives

| Root | Default | Override | Evidence |
|---|---|---|---|
| Workspaces | `~/migrations/<task>` | `MM_WORKSPACES` (`/data/migrations` in the app image); `MM_WORKSPACE` selects one | `bin/mm:91-101`; `Containerfile.app:58` [read] |
| Current workspace pointer | `~/.mm-current` (plain path) | | `bin/mm:519` [read] |
| Console home | `~/.mm-console` | `MM_CONSOLE_HOME` (`/data/console`, chmod 700 by `entrypoint.sh`) | `server.py:49`; `entrypoint.sh:7-8` [read] |
| Scratch CockroachDB store | `/data/crdb` (app image only) | `MM_SCRATCH_CRDB_STORE` | `server.py:63` [read] |
| Lab state | `~/.mm-lab/` (for example `aws-demo.env`) | | `tools/aws-demo.sh:12`; `tools/package.sh:8` [read]; see ASSET-INVENTORY |

## 2. Workspace files (one per task)

| File | Writer | Readers | Format and contents | Atomic? | Mode |
|---|---|---|---|---|---|
| `blueprint.yaml` | `blueprint.py` only (`save()`, `blueprint.py:36-40`) | mm (`gate()` reads it directly, `bin/mm:159-160`), console (`read_task`), extensions | YAML from `blueprint.schema.yaml`. Top-level keys: `blueprint_version`, `metadata`, `summary`, `intake`, `collector_summary`, `assessment`, `decisions`, `schema`, `execution_config`, `status`, `cutover`, `post_migration` (`schema.yaml:4-433`). `status` is a list of 12 records `{phase, name, gate, owner, started, finished, status, evidence}` (`:315-412`) | **No**: `open(..., "w")` then `safe_dump`. The fix is only on `origin/sqlserver-source` [history 41771dc] | default umask [inferred] |
| `BLUEPRINT.md` | `blueprint.py render`, after every `set-phase`/`set` | People | Markdown rendering of the Blueprint | No | default |
| `intake.yaml` | `mm start` | `blueprint.py import-intake`, `assess/normalize.py` | `customer`, `source_engine` (always `oracle`), `target_tier`, `schemas`, `downtime_tolerance_min`, `exclude_tables` (`REPLICATOR_SENTINEL`) (`bin/mm:503-505`) | No | default |
| `mm-state.json` | mm (`save_state`, `bin/mm:136-137`); `cmd_start` creates it | Console (`read_task` `server.py:569`, `resume_replication` 1171, `replication_holder` 274, `attach_report` 1025), ext `failback`, `live` | JSON; keys in section 3 | **No**: `json.dump(st, open(p, "w"))`. A reader that runs during a write can see a truncated file [inferred]; fix unmerged [history 41771dc] | default |
| `.mm.env` | `mm start` (template, `bin/mm:507-516`); **overwritten** by the console when it creates a task (`server.py:1828-1845`); `write_app_login` edits it (`server.py:423-433`) | mm `load_env` (`bin/mm:117-123`), console `env_display`, `task_target_url`, `env_value` | Shell-style `NAME='value'` lines. Names: `MM_SOURCE_URL`, `MM_SOURCE_CDB_URL`, `MM_COLLECT_URL`, `MM_TARGET_URL`, `MM_SOURCE_FLAVOR`, `MM_APP_SOURCE_URL`. URLs embed user and password | No | 600 after creation (`bin/mm:516`; `server.py:1845`). The template is created first and chmod-ed afterwards [read] |
| `certs/target-ca.crt` | Console at task creation, when the target endpoint has a CA | mm via `sslrootcert` in the URL [inferred] | PEM CA certificate (public) | No | default |
| `collector/collector-output.json`, `collector-output.full.json`, `collector-report.md` | `collect.sh` / `scope.py` / `render_report.py` | assess, load, verify, sizing | Oracle dictionary inventory | | |
| `assessment/` | `assess/assess.py` | `blueprint.py import-assessment`, report | Verdicts per table and rule hits | | |
| `leftovers/leftovers.json`, `leftovers.md` | `assess/leftovers.py` | `mm auto` (path choice), report | `{"leftovers": [{kind, object, detail, handling, owner, ...}], "path": {... "recommendation"}}` (`leftovers.py:49,159`) | No | |
| `sizing/sizing.json`, `sizing/create-cluster.md` | `mm size` / `diagnose` | Blueprint `assessment.sizing`, report | Sizing math and the cluster-creation text | No | |
| `schema/*.sql` | `convert`, `prepare`, `finalize`, `cutover`, `retire`, `failback` | Operator, DBA | `source.sql`, `clean.sql`, `clean.sql.defaults.json`, `molt-target.sql`, `target.sql`, `finalize.sql`, `edit-log.md`, `source-dba.sql`, `finalize-now.sql`, `finalize-cutover.sql`, `retire-dba.sql`, `failback-dba.sql`, `failback-sequences.sql` | | |
| `report.html` | `assess/report_html.py` | People | Customer report | | |
| `DECISIONS.md` | `mm auto` | People | Decisions `auto` made | | |
| `app/` | `app/*.py` | Console Application tab | `app-inventory.json`, `tune-report.md`, `tune.sql`, `uploaded-report.json` | | |
| `failback/ec.key`, `ec.pub`, `token.jwt` | `mm failback start` | Replicator (key), changefeed (token) | EC P-256 private key, public key, JWT | | **600** for key and token, set by chmod after the file is created (`bin/mm:1772-1778`) [read] |
| `x-plsql/` | ext `plsql` | ext `plsql` | `plsql.json`, `plsql-report.md`, `converted.sql`, `run.log` (`ext/plsql.py:4`) | | |
| `x-live/metrics.jsonl` | ext `live` | ext `live` | Replication progress sampled every 10 s (`ext/live.py:2`) | append | |

## 3. mm-state.json keys

Found by grepping `st[...]`, `st.get(...)`, `st.setdefault(...)` and `st.update(...)` in `bin/mm` [read]. There is no
schema or version field.

| Key | Set by | Meaning |
|---|---|---|
| `name`, `schema`, `target`, `downtime_minutes`, `created` | `start` | Task identity. `created` is `ts()` local time without a timezone (`bin/mm:167-168,517`) |
| `recommended_path`, `sizing_overrides` | `diagnose`, `size` | Leftovers recommendation; sizing inputs |
| `path` | `decide`, `auto` | `offline` or `online` |
| `source_checks`, `unsupported_version` | `prepare` | Prerequisite results |
| `load`, `scn`, `backfill_scn`, `sideload`, `date_repair`, `measured_rate_mbps` | `load` | Load results, snapshot SCN, side-load and DATE repair records, measured throughput |
| `scn_choice`, `metrics_port`, `replicating` | `replicate` | Chosen start SCN, Replicator metrics port, running flag (the console's resume key) |
| `finalize_deferred` | `finalize` | FKs and sequences deferred to cut-over |
| `verify` | `verify` | Last verify result |
| `cutover` | `cutover` | `{at, freeze_minutes}` |
| `failback` | `failback` | Failback state |
| `app_roots`, `app` | `appscan`, `appconvert`, `appverify`, `tune` | Application-layer results (`app.scan`, `app.ai`, `app.proof`, `app.tune`) |
| `auto_decisions` | `auto` | List of automated decisions |

## 4. Background-process files (run/ and logs/)

| File | Writer | Contents | Evidence |
|---|---|---|---|
| `run/<name>.pid` (`mm-repl-<task>`, `mm-fb-<task>`) | `bg_start` | JSON `{pid, exe, started, log, ports}`, written to `.tmp` then `os.replace` (atomic) | `bin/mm:256-257,299-302` [read] |
| `logs/<name>.log` and `.log.1` | `bg_start` | Replicator output; the previous run's file is rotated to `.1` | `bin/mm:293-294` [read] |
| `logs/<cmd>-<YYYYmmdd-HHMMSS>.log` | each mm command | Command log, redacted with `redact()` (URL userinfo passwords only) | `bin/mm:205-206,665,791,...` [read] |
| `logs/diagnose.log` | `diagnose` | Collector run | `bin/mm:547` [read] |
| `logs/console-<YYYYmmdd-HHMMSS>-<cmd>.log` | console `_launch` | Full stdout and stderr of the mm job (served by `/api/jobs/<id>`) | `server.py:1223` [read] |
| `logs/sideload-<table>.sql`, `logs/daterepair-<table>.sql` | `load`, `cutover` | Row data; deleted after use. Left behind if mm is killed mid-step [inferred] | `bin/mm:881,948` [read] |
| `logs/verify-*.log` | `verify` | MOLT Verify output, per-row lines capped at `VERIFY_LOG_ROWS=1000` | `bin/mm:469-483` [read] |

No log rotation or retention exists for command logs [inferred: none found in `bin/mm` or `server.py`].

## 5. Console home files

All of these are written by `jsave()`: write to `.tmp`, chmod 600, `os.replace` (atomic). Read-modify-write goes
through `jupdate()` under one in-process `FILE_LOCK` (`server.py:100-117`) [read]. The lock does not cover another
process, such as `server.py --reset-password` run while the console is up [inferred].

| File | Fields (names only) | Written by | Evidence |
|---|---|---|---|
| `users.json` | key = username or email; `pw` (PBKDF2-SHA256, 200,000 iterations, 16-byte salt, `salt$hash` base64), `created`, `role` (`admin`/`user`), `slug`, `name`, `lab_schema_status` | `/api/setup`, `/api/signup`, `bootstrap_admin`, `--reset-password`, password change, ext `brand` (SSO users) | `server.py:120-123,1445-1455,2075-2087`; `ext/brand.py:184-201` [read] |
| `endpoints.json` | key = `<user>/<id>` (`ep_key`); `id`, `engine`, `role`, `host`, `port`, `service`, `cdb_service`, `database`, `sslmode`, `username`, `description`, `deployment`, `flavor`, **`password`**, `last_test`, `owner` (sandbox), **`ca_pem`**, `ca_file` | `POST /api/endpoints` | `server.py:1738-1756` [read] |
| `sandbox.json` | `invite`, `lab_source` {engine, host, port, service, cdb_service, username, **password**}, `lab_target` {engine, host, port, sslmode, username, password}, `shared_sources.<id>` {engine, host, port, service, username, **password**, flavor, schemas, description, **app_password**, **collect_url**} | `--init-sandbox`, `--add-shared-source`, invite rotation | `server.py:2101-2130,1686-1687` [read] |
| `ai.json` | `provider` (`off`/`anthropic`/command), `api_key`, `model`, `command` | AI settings route | `server.py:936-968,1702-1711` [read] |
| `tasks.json` | key = task name; `source`, `target`, `source_key`, `created_by`, `created` (local `%Y-%m-%d %H:%M`), `app_users`, `customer` | task creation | `server.py:1846-1849` [read] |
| `jobs.json` | last 500 jobs: `id`, `task`, `cmd`, `status`, `rc`, `started`, `ended`, `log`, `args` | job runner | `server.py:1132-1138` [read] |
| `kits/<user-slug or local>/<run-id>/run.json` + outputs | Diagnostic-kit runs | `kit_run` | `server.py:800-833` [read] |
| `apps/<app-id>/` | Uploaded application sources | app upload route | `server.py:1549` [read] |
| `scratch/`, `scratch/certs/` | Connection-test and explore working files; CA files per endpoint (`cert_path`) | connection tests | `server.py:248-252,437,492,735` [read] |
| `x-brand.json` | Brand settings | ext `brand` | `ext/brand.py:48,159` [read] |
| `x-program/<user-slug>.json` | Cost and plan inputs | ext `program` | `ext/program.py:7,653` [read] |

In memory only (lost on restart): `SESSIONS` (sign-in sessions), `FAILS` (sign-in throttling), `KITRUNS` (reloaded
from `run.json`), `QUEUE` (queued jobs become `interrupted`) (`server.py:88-91,644,1189`) [read].

## 6. Database objects mm creates

| Object | Where | Created by | Removed by | Evidence |
|---|---|---|---|---|
| `_conv_<task>`, `_check_<task>` | Target cluster (scratch databases) | `convert` | `convert` (dropped after the test apply) | `bin/mm:661-712` [read] |
| `_repl_<task>` | Target (Replicator staging, schema `public`) | `replicate start` (`--stagingCreateSchema`) | `load` (when a new snapshot is taken), `replicate start --reset` drops the checkpoint | `bin/mm:1071-1074,1020,1037,1215` [read] |
| `_fb_<task>` | Target (failback staging) | `failback start` | `failback stop --drop-staging` | `bin/mm:1729-1906` [read] |
| `jwt_public_keys` row | Failback staging | `failback start` | [unknown] | [read] |
| Changefeed job | Target | `failback start` | `failback stop` (`CANCEL JOB`) | [read] |
| Cluster setting `kv.rangefeed.enabled=true` | Target | `failback start` when off | never reset | `bin/mm:1762-1764` [read] |
| Proven views | Target | `appverify` (`apply-views`) | [unknown] | `bin/mm:1994-2027` [read] |
| Indexes from `tune --apply` | Target | `tune --apply`, `cutover`, `app` | [unknown] | [read] |
| `sbx_<user-slug>` database | Sandbox target | console sandbox mode | sandbox reset route | `server.py:153-154,254-260` [read] |
| `MM_<NAME>` lab schema | Lab Oracle | `lab.sh schema-create` via console | `lab.sh schema-drop` | `server.py:157-176`; `lab/oracle/lab.sh:8` [read] |
| `appdb` on the scratch node | Built-in scratch CockroachDB (insecure, `127.0.0.1:26300`) | `scratch_up()` | volume removal | `server.py:310-329` [read] |

## 7. Answers to questions that depend on these files

| Question | Answer |
|---|---|
| Does the Blueprint tolerate extra keys such as `metadata.strata`? | Yes, as far as the code goes. `blueprint.py` loads with `yaml.safe_load` and writes back the whole dictionary with `safe_dump`; there is no schema validation in `blueprint.py`, and `set` creates intermediate keys (`blueprint.py:32-40,170-177`) [read]. Whether other readers (`read_task`, `report_html.py`, extensions) ignore unknown keys was not checked [unknown] |
| Is the approver recorded? | Only through `blueprint.py set-phase --override <who>`, which appends `[gate override approved by <who> at <time>]` to `evidence` (`blueprint.py:92-104`). mm never passes `--override`, `--owner` or `--by`, so `last_updated_by` is always the default `migrate` and `owner` stays empty (`bin/mm:148-154`) [read] |
| Timestamps | Local time with no timezone everywhere: Blueprint `now()` `%Y-%m-%d %H:%M` (`blueprint.py:30`), mm `ts()` (`bin/mm:167-168`), console `tasks.json created` (`server.py:1847`). `jobs.json` and `users.json` use epoch seconds [read] |

## Needs confirmation from KT

- Whether a crash during `save_state` or `blueprint.py save` has corrupted a workspace in practice, and when 41771dc will be merged (Q34).
- The intended retention for workspace logs and `jobs.json` command logs, which can contain row data and tool output.
- Whether `kv.rangefeed.enabled`, proven views and `tune` indexes should be reverted by `retire` or `failback stop`.
- Whether `sandbox.json` passwords for the shared sources are expected to be rotated, and by whom (Q8).
- Whether any external reader (STRATA importer) needs a version field in `mm-state.json`.

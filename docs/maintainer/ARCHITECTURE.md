# Architecture

Purpose: the components of the Migration Method (mm CLI, Migration Console, Blueprint, toolbox and app images),
how data and credentials flow between them, and where each of the 12 phases lives in the code.

- Date: 2026-12-02
- Sources read: `bin/mm` (structure, `run()`, `PHASE`, `main()`), `bin/mm-console`, `tools/console/server.py`
  lines 1-140, 305-350, 899-926, 1110-1262, 1328-1510, 2051-2158; `tools/console/ext/README.md`;
  `blueprint/blueprint.py` (constants and subcommands); `compose.yaml`; `tools/container/Containerfile`,
  `Containerfile.app`, `entrypoint.sh`; header comments of `install.sh`, `tools/deploy.sh`, `tools/aws-demo*.sh`,
  `tools/package.sh`, `lab/oracle/lab.sh`; `.github/workflows/image.yml` (trigger lines).
- Not read: the bodies of the collectors, `assess/*.py`, `app/*.py`, `convert/oracle_convert.py`, `bin/osql`, the
  extension Python and JS (covered by API-ROUTES), `index.html` beyond the confirm call sites.
- Conventions: see QUESTIONS-FOR-KT.md. Paths without a prefix are identical in A and B.

## 1. Components

| Component | What it is | Size | Evidence |
|---|---|---|---|
| `bin/mm` | The Migration Method CLI. A single Python file with one `cmd_*` function per subcommand. It orchestrates external tools and keeps per-migration state in a workspace directory | 2,275 lines | [read] |
| `blueprint/blueprint.py` | Owns `blueprint.yaml` and renders `BLUEPRINT.md`. Subcommands: `init`, `status`, `set-phase`, `import-intake`, `import-assessment`, `set`, `render`. mm calls it as a subprocess, never as a module | 250 lines | `blueprint/blueprint.py:236-247` [read] |
| `blueprint/blueprint.schema.yaml` | Schema of `blueprint.yaml` | | [read: file exists; contents in STATE-FILES] |
| Migration Console, `tools/console/server.py` | Web UI and JSON API on `http.server.ThreadingHTTPServer`, no framework. **It loads `bin/mm` as a Python module** (`mm`) and reuses its helpers (toolbox runner, osql, URL handling, background-process helpers) | 2,158 lines | `tools/console/server.py:73-77` [read] |
| `tools/console/index.html` | The single-page UI (vanilla JS) | 1,226 lines | [read] |
| Console extensions, `tools/console/ext/` | `brand`, `failback`, `live`, `plsql`, `program`, `resilience` (`.py` + `.js`); `proof` and `tour` (`.js` only). Loaded at start in file-name order. A broken extension is skipped and recorded in `EXT_ERRORS` | about 3,800 lines | `tools/console/server.py:899-925`; `ext/README.md` [read] |
| `bin/osql` | Oracle SQL client in python-oracledb thin mode, used instead of SQL*Plus | 1,233 lines | [read: header] |
| Collectors, `collectors/<engine>/` | Read-only diagnostic SQL. Oracle: `collect.sh` + `sql/C00-C15`. MySQL, Postgres, SQL Server and CockroachDB collectors also exist, but mm drives only Oracle | | `bin/mm:526-595` [read] |
| `assess/` | `scope.py`, `assess.py` + `rules.yaml`, `leftovers.py`, `sizing.py` + `sizing.yaml`, `report_html.py` | | [read: names] |
| `convert/` | `oracle_export_ddl.sql`, `oracle_convert.py` (pre and post processing around `molt convert`) | | [read: names] |
| `app/` | Application layer: `appscan.py`, `extract.py`, `rules.py`, `prove.py`, `aiconvert.py`, `tune.py`, `plsql.py`, `plsql_rules.py` | | [read: names] |
| Toolbox image, `tools/container/Containerfile` | `mm-toolbox:latest`: MOLT and Replicator binaries copied from `cockroachdb/molt:oracle-1.4.3`, `cockroach` from `cockroachdb/cockroach:v26.2.5`, Oracle Instant Client and SQL*Plus downloaded from Oracle, python-oracledb. Used by the CLI on a laptop | 42 lines | [read] |
| App image, `tools/container/Containerfile.app` | Console + mm + MOLT + Replicator + cockroach + Python venv (oracledb, psycopg, PyYAML). Copies the Instant Client 21 Basic Lite libraries out of the MOLT image. Runs as uid 10001; all state in `/data`; `VERSION` file from build arg `MM_VERSION`; health check on `/api/health` | 69 lines | [read] |
| `compose.yaml` | Service `mm` (the app image; default `ghcr.io/cockroachlabs/migration-console:latest` in A, `ghcr.io/roachsharath/crdb-migration-console:latest` in B), profile `lab` (Oracle 23ai Free, `gvenzl/oracle-free:23-slim-faststart`), profile `tls` (Caddy 2) | 76 lines | `compose.yaml:14,37,63` [read] |
| `lab/oracle/` | Practice lab: Oracle Free in a container plus a native single-node CockroachDB on port 26300 | | `lab/oracle/lab.sh:2-13` [read] |
| Deployment scripts | `install.sh` (host install, optional systemd user service), `tools/package.sh` (customer bundle, optional toolbox image), `tools/deploy.sh` (one VM on AWS, GCP or Azure behind Caddy), `tools/aws-demo*.sh` (the internal CloudFront sandbox demo) | | header comments [read] |
| CI, `.github/workflows/image.yml` | Builds and pushes the app image on pushes to `main`/`master` and on `v*` tags | | [read] |
| `skill/SKILL.md` | An agent skill describing how to drive mm | | [read: file exists] |

## 2. Deployment topologies

| Topology | How it runs | Where tools run | State location | Evidence |
|---|---|---|---|---|
| CLI on a laptop | `mm <cmd>` from the checkout | `podman/docker run --rm -i mm-toolbox:latest` per tool call. The workspace is mounted at the same path and the checkout at `/opt/mm:ro`. Host networking on Linux | `~/migrations/<name>`, `~/.mm-current` | `bin/mm:209-245` [read] |
| CLI or console natively | `MM_NATIVE=1` | Tools from `PATH` | as above; console state in `~/.mm-console` | `bin/mm:64-65`; `server.py:49` [read] |
| App image (`docker run` or compose) | `entrypoint.sh console` runs `server.py --host 0.0.0.0 --port 8790`. `docker exec mm mm <cmd>` runs the CLI against the same `/data` | Inside the container (`MM_IN_TOOLBOX=1`): no Docker socket | `/data/console`, `/data/migrations`, `/data/crdb` | `Containerfile.app:13-16,55-64`; `entrypoint.sh` [read] |
| One cloud VM (`tools/deploy.sh`) | cloud-init installs Docker and runs the app image + Caddy; firewall limited to the operator's IP on 443 and 22 | as app image | VM disk | `tools/deploy.sh:2-11` [read] |
| Internal sandbox demo (AWS) | Sandbox mode (`MM_CONSOLE_MODE=sandbox`) behind CloudFront. Requests must carry the `X-MM-Origin` secret; direct access only from localhost (SSH tunnel) | Checkout plus systemd `mm-console`, or the app image (`aws-demo-container.sh`) | `~/.mm-console`, `~/migrations` on the host, or the volume | `server.py:14-24,1383-1387`; `tools/aws-demo-publish.sh:4-12` [read]. Identifiers in ASSET-INVENTORY |

## 3. Data flow

```mermaid
flowchart LR
  subgraph Operator
    U[Browser] -->|HTTPS or localhost; cookie mmsid| C
    CLI[mm CLI in a terminal]
  end
  subgraph Console["Migration Console (server.py)"]
    C[HTTP handler H] --> EXT[ext/*.py ROUTES]
    C --> J[Job runner: start_job / _launch, MAX_JOBS=3, queue]
    C --> CS[(Console home: users.json, endpoints.json, sandbox.json, jobs.json, AI settings)]
    C -. imports bin/mm as module .-> MMMOD[mm helpers]
  end
  J -->|subprocess: python bin/mm args, MM_WORKSPACE, MM_YES if confirmed| MM
  CLI --> MM[bin/mm]
  C -->|writes .mm.env from the chosen endpoints| WS
  MM --> BP[blueprint.py] --> WS
  MM <--> WS[(Workspace ~/migrations/name: blueprint.yaml, BLUEPRINT.md, mm-state.json, .mm.env, schema/, logs/, run/)]
  MM -->|run: toolbox container or native| T[molt fetch / verify / convert, replicator, cockroach sql, osql, openssl]
  T -->|read: collector SQL, DDL export, Fetch, LogMiner CDC| ORA[(Oracle source)]
  T -->|write: schema, data, staging _repl_ and _fb_, scratch _conv_ and _check_| CRDB[(CockroachDB target)]
  T -. failback: changefeed to webhook to Replicator .-> ORA
  MM --> APP[app/*.py: appscan, prove, aiconvert, tune]
  APP -->|optional AI| AI[Anthropic API or claude CLI]
```

Notes on the flow:

- **Credentials.** The console keeps endpoint passwords in `endpoints.json` (or `sandbox.json` for sandbox
  sources). When a task is created it writes connection URLs into the task's `.mm.env` (mode 600). A job
  inherits no `MM_SOURCE*`/`MM_TARGET*`/`MM_COLLECT*` variables from the console's environment, only from
  `.mm.env`, which mm reads at start (`server.py:1224-1226`; `bin/mm:117-123`) [read]. mm then puts the URLs,
  passwords included, on the command lines of MOLT, Replicator and `cockroach sql` (`bin/mm:458-461,443-444`) [read].
  See SECURITY-REVIEW.
- **AI.** `ai_env()` removes every `MM_AI_*` and `ANTHROPIC_API_KEY` variable from the job environment, then adds
  only the admin's choice: `MM_AI_OFF=1` (default), the stored API key and model, or `MM_AI_CMD`
  (`server.py:958-968`) [read]. A job's environment can therefore hold the API key; job logs are not checked for it here.
- **Console sessions** are in memory (`SESSIONS`, 8-hour sliding expiry), so a restart signs everyone out
  (`server.py:88,1358-1364,1491-1495`) [read].
- **Jobs** are persisted to `jobs.json` (last 500). After a restart, running or queued jobs are marked
  `interrupted` (`server.py:1135-1152`) [read].
- **Replication survives restarts.** On start, `resume_replication()` re-attaches to a still-running Replicator
  through its pidfile, or re-runs `mm replicate start` for tasks with `replicating: true`. It does this only in
  native mode (`server.py:1163-1185`) [read]. On a container stop, `on_container_stop` sends SIGTERM to every
  Replicator process group and to the scratch node (`server.py:2051-2072`) [read].
- **Scratch CockroachDB.** Only inside the app image: an insecure single node on `127.0.0.1:26300` (HTTP
  `127.0.0.1:8300`), store `/data/crdb`. It starts on demand when a job's target is that node, and is offered as
  endpoint `scratch-cockroachdb` (`server.py:305-348,1216-1221`) [read].

## 4. The 12 phases mapped to code

The phase index and names are defined in `bin/mm:67-68` and `blueprint/blueprint.py:24`. The console's "next step"
button uses `next_action()` (`server.py:1110-1120`). `mm next` uses `NEXT` (`bin/mm:2142-2143`) [read].

| # | Phase | mm command (function, lines) | Console button | Main helpers and scripts | Writes (summary) |
|---|---|---|---|---|---|
| 0 | intake | `start` (`cmd_start`, 495-523): set done at creation | task creation (`POST /api/tasks`, see API-ROUTES) | `blueprint.py init`, `import-intake` | `blueprint.yaml`, `intake.yaml`, `.mm.env`, `mm-state.json` |
| 1 | collect | `diagnose` (`cmd_diagnose`, 526-595) | `diagnose` | `collectors/oracle/collect.sh`, `render_report.py` | `collector/` |
| 2 | assess | `diagnose` (same run) | `diagnose` | `assess/scope.py`, `assess.py`, `leftovers.py`, `sizing.py`, `report_html.py` | `assessment/`, `leftovers/`, `sizing/`, `report.html` |
| 3 | design | `decide offline\|online` (`cmd_decide`, 651-658). `diagnose` leaves it at waiting-approval | none (`next_action` has no entry). The user chooses the path in the UI [inferred from `server.py:1114-1119`] | `blueprint.py set` | `mm-state.json path`, `decisions.D1_downtime` |
| 4 | convert | `convert` (`cmd_convert`, 661-712) | `convert` | `oracle_export_ddl.sql` via osql, `oracle_convert.py`, `molt convert`, `cockroach sql` | `schema/*.sql`, scratch databases `_conv_`/`_check_` |
| 5 | prepare | `prepare` (`cmd_prepare`, 788-822; `source_checks` 715, `dba_script_rds` 733, `dba_script` 763) | `prepare` (always `confirmed`) | osql, `cockroach sql` | `schema/source-dba.sql`, target schema |
| 6 | load | `load` (`cmd_load`, 982-1068; `load_plan` 825, `fetch` 833, `sideload` 849, `date_repair` 918, `date_check` 958) | `load` | `molt fetch`, osql, `cockroach sql` | target data, `scn`, `load` |
| 7 | replicate | `replicate start` (`cmd_replicate`, 1231-1325; `choose_start_scn` 1206, `scn_check` 1141). Offline load marks it done | `replicate start` (online only) | `replicator oraclelogminer`, `bg_*` helpers 252-393 | `run/`, `logs/`, `_repl_<task>` |
| 8 | finalize | `finalize` (`cmd_finalize`, 1328-1346) | `finalize` | `cockroach sql` | `schema/finalize-now.sql`, `finalize-cutover.sql` |
| 9 | verify | `verify` (`cmd_verify`, 1359-1421) | `verify` | `molt verify`, osql | `verify` in state |
| 10 | cutover | `cutover` (`cmd_cutover`, 1424-1526) | `cutover` (confirmed after a modal) | `molt fetch`, Replicator stop, `app/prove.py`, `app/tune.py` | `cutover` in state |
| 11 | retire | `retire` (`cmd_retire`, 1529-1553) | `retire` (confirmed after a modal) | osql | `schema/retire-dba.sql` |
| no phase | failback | `failback` (`cmd_failback`, 1729-1906) | ext `failback` (see API-ROUTES) | `replicator start`, `openssl`, CREATE CHANGEFEED | `failback/`, `_fb_<task>` |
| no phase | application layer | `appscan`, `appconvert`, `appverify`, `tune`, `app` (1950-2079) | Application tab | `app/*.py` | `app/` |

Statuses are `not-started`, `in-progress`, `blocked`, `waiting-approval` and `done` (`blueprint/blueprint.py:26`) [read].
How mm uses them: `gate()` sets `in-progress`; failures set `blocked` (for example `bin/mm:690-693,705-708,808-810,1060-1062,1489-1492`);
only `diagnose` sets `waiting-approval` [read].

## 5. Coupling and fragile points

| Point | Why it matters | Evidence |
|---|---|---|
| The console imports `bin/mm` as a module | Renaming or changing the signature of any mm helper (`runtime`, `bg_info`, `bg_status`, `pid_alive`, `repl_name`, `bg_native`, osql helpers) can break the console and extensions at runtime. There are no tests for this interface [inferred; see TESTS-BASELINE] | `server.py:73-77,1176-1180,2059-2061` [read] |
| Extensions get the whole server module | `init(srv)` passes `sys.modules[__name__]`; extensions call internal helpers freely. The ext README lists the expected helpers | `server.py:913-918`; `ext/README.md` [read] |
| State files written from two processes | The console and mm subprocesses both read `mm-state.json`. mm's `save_state` is not atomic on master; the fix is only on `origin/sqlserver-source` (41771dc) | [history 41771dc]; see STATE-FILES |
| Single source of truth for phases is duplicated | `bin/mm:67-68`, `blueprint.py:24`, `server.py:1114-1119` (`next_action`), `bin/mm:2142` (`NEXT`) | [read] |
| Two images with different Oracle client stories | The toolbox downloads Instant Client and SQL*Plus. The app image copies the client libraries from the MOLT image. The Containerfile comment says the MOLT image has no Instant Client, while Containerfile.app copies those libraries from it | `Containerfile:7-10`; `Containerfile.app:2-4,36-41` [read]; see DISCREPANCIES |
| amd64 only | MOLT ships amd64 builds. Apple Silicon needs Rosetta or `--arch amd64` | `Containerfile.app:17`; `bin/mm:226-229` [read] |

## Needs confirmation from KT

- Is the console importing `bin/mm` as a module a deliberate interface, and which mm helpers are treated as stable?
- Container mode (laptop with a toolbox container) skips replication resume (`server.py:1181-1182`). Is that intentional, and what does "the toolbox container has its own restart story" mean in practice?
- Which topology is supported for customers: install.sh bundle, app image, or deploy.sh VM?
- Is the AWS sandbox demo still running on the checkout (systemd) or on the app image (Q4-Q8)?
- Should the phase list live in one place (blueprint schema) rather than four?

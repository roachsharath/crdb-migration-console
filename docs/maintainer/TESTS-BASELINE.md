# Tests baseline

- **Purpose:** record which tests exist in crdb-migration-console, what they cover, how to run them, what ran offline on 2026-12-02 and with what result, what CI does, where coverage is missing, and which characterisation tests to add first.
- **Sources read:** tools/test_mm_env.py, tools/test_osql.py, tools/test_plsql_rules.py (structure, offline() and live()), assess/e2e/run.sh, assess/README.md:38-50, collectors/postgres/test/fixture_schema.sql (head), collectors/cockroachdb/test/fixture_schema.sql (head), .github/workflows/image.yml, bin/mm (helpers 62-165, 209-230, 396-452, 466-495, 885-982, 1359-1527, 2082-2146, 2169-2275), bin/osql:20-58, blueprint/blueprint.py:60-130 and 225-250, tools/console/server.py (route lists, 482-489, 1192-1245, 1845-1900), tools/console/ext/*.py ROUTES lists, tools/console/README.md:18-30.
- **What was not read:** .env.example, any .mm.env / endpoints.json / users.json, anything under ~/.mm-console or ~/.mm-lab (hard security rule); the reference/ folder; app/*.py bodies (only checked for tests and `__main__`); assess/*.py bodies; convert/oracle_convert.py body; tools/console/index.html beyond a grep; the remainder of server.py.
- **Date:** 2026-12-02
- **Conventions:** see QUESTIONS-FOR-KT.md. Runs used a copy of repo B (code identical to A).
- **Evidence labels:** [read file:line] = seen in the file; [ran] = command executed in this session, output kept in the scratchpad; [inferred] = my reading, not verified; [unknown] = not determined.

## 1. Environment used for the runs

- Python: `python3` = /opt/anaconda3/bin/python3, version 3.12.7 [ran].
- PyYAML 6.0.1 and psycopg 3.2.9 import fine; `import oracledb` fails with `ModuleNotFoundError: No module named 'oracledb'` [ran]. Nothing was installed.
- `molt`, `replicator` (/usr/local/bin), `cockroach`, `psql`, `pg_isready` (/opt/homebrew/bin) are on PATH [ran]. None of them was executed.
- All runs were made from a copy: `rsync -a --exclude .git --exclude reference ... repo-copy/` (secret-pattern files were also excluded from the copy). Live gates were explicitly removed: `env -u OSQL_TEST_CONNECT -u PLSQL_TEST_CRDB_URL` [ran].

## 2. Inventory of tests

| Test | Covers | Offline part | Live part and gate |
|---|---|---|---|
| tools/test_mm_env.py | `.mm.env` parsing in bin/mm: `env_line()` on 10 lines (quoted values containing `#` and quotes, unquoted ` #` comments, `export`, CRLF, empty) and `load_env()` on the `mm start` template (blank optional URLs stay unset) [read tools/test_mm_env.py:27-63] | All of it; "No database needed" [read tools/test_mm_env.py:2]. Loads bin/mm as a module with SourceFileLoader [read tools/test_mm_env.py:13-16] | None |
| tools/test_osql.py | bin/osql: statement terminator detection, connect-string parsing (EZConnect, `as sysdba`, `oracle://` with URL-encoded user, quoted password, `/nolog`, TNS alias), Oracle date masks, NUMBER formatting/NUMWIDTH/FORMAT masks, `&` substitution and SET DEFINE OFF [read tools/test_osql.py:32-63] | Lines 32-63 [read tools/test_osql.py:32-63] | PL/SQL + DBMS_OUTPUT, DEFINE/VERIFY, WHENEVER SQLERROR exit codes, CLOB/SET LONG, MARKUP CSV, compile warnings (creates and drops `osql_test_bad`), bad login ORA-01017 [read tools/test_osql.py:72-98]. Gate: `conn = os.environ.get("OSQL_TEST_CONNECT")` [read tools/test_osql.py:72]; needs a real Oracle schema that may create objects [read tools/test_osql.py:2-6] |
| tools/test_plsql_rules.py | app/plsql_rules.py rule-based PL/SQL to PL/pgSQL translation: DDL column parsing, user exception codes, 22 units translated with expected substrings, 10 residual cases that must stay untranslated, literal masking, effort estimate and level [read tools/test_plsql_rules.py:286-306; counts from ran output] | `offline()` [read tools/test_plsql_rules.py:288-306] | `live()` compiles each translation on CockroachDB and compares call results with Oracle's known values; creates/drops database `mm_plsql_rules_test`; needs `cockroach` on PATH [read tools/test_plsql_rules.py:1-8, 347-371]. Gate: `url = os.environ.get("PLSQL_TEST_CRDB_URL")` [read tools/test_plsql_rules.py:376] |
| assess/e2e/run.sh | collector -> normalize -> assess regression for PostgreSQL and CockroachDB; refreshes golden files under assess/e2e/<engine>/ [read assess/e2e/run.sh:2-6; assess/README.md:44-48] | None: every branch connects to a database [read assess/e2e/run.sh:21-58] | PostgreSQL: local server via `pg_isready`, creates `molt_collector_test`, loads the fixture, drops the DB unless `KEEP_PG_DB=1` [read assess/e2e/run.sh:21-29]. CockroachDB: starts a throwaway insecure single node on 26299 unless `CRDB_URL` is set [read assess/e2e/run.sh:33-45]. MySQL/Oracle/SQL Server only if `MYSQL_URL` / `ORACLE_CONN` / `MSSQL_URL` set [read assess/e2e/run.sh:49-57] |
| assess/e2e/{postgresql,cockroachdb}/*.json, *.md | Golden outputs (collector-output.json, normalized.json, assessment.json, assessment.md) to diff against [read assess/e2e/run.sh:3, 58] | Can be re-assessed offline from the stored collector-output.json (see 3.4) [ran] | Regenerating collector-output.json needs the databases above |
| collectors/postgres/test/fixture_schema.sql (75 lines) | Schema with constructs the PG collector must flag (extensions hstore/citext/ltree, enum, composite, domain, nondeterministic collation, money, xml, generated column, ...) [read collectors/postgres/test/fixture_schema.sql:1-30] | No | Loaded only by run.sh [read assess/e2e/run.sh:26] |
| collectors/cockroachdb/test/fixture_schema.sql (30 lines) | CRDB fixture: enum, sequence, TTL, hash-sharded PK, no-PK table, identity, partial index, view, MV, UDF [read collectors/cockroachdb/test/fixture_schema.sql:1-15] | No | Loaded only by run.sh [read assess/e2e/run.sh:39] |
| .github/workflows/image.yml smoke step | Container starts, `/api/health` answers, `mm doctor` prints its first 3 lines [read .github/workflows/image.yml:60-66] | n/a (CI) | Runs in GitHub Actions on push to main/master, v* tags, manual dispatch [read .github/workflows/image.yml:7-12] |

Other test-like code searched for (grep for `def test`, `unittest`, `pytest`, `assert`, `__main__`, self-test flags, excluding reference/):
- `def test_app_login` and `def test_endpoint` in tools/console/server.py:435 and :490 are runtime connection checks for the UI, not unit tests [read tools/console/server.py:435, 490; purpose inferred from names].
- `assert` appears once outside tests, as a runtime input check [read tools/console/server.py:1986].
- `app/aiconvert.py --check` prints which AI model would be used; `mm doctor` calls it [read app/aiconvert.py:195; bin/mm:2194]. Not a test.
- `__main__` entry points exist in app/*.py, assess/*.py, blueprint/blueprint.py, convert/oracle_convert.py, collectors/*render_report.py, bin/mm, bin/osql, server.py [grep]; none of them is a test harness [inferred from grep, bodies not read].
- No MySQL, Oracle or SQL Server collector fixture exists in the repo [read: git ls-files].

## 3. Offline run results (2026-12-02)

All commands below were run from `.../scratchpad/repo-copy`. Raw output files were kept in the session scratchpad only (`test_*.out`, `assess-*.log`) and are not part of this repo.

### 3.1 tools/test_mm_env.py

```
env -u OSQL_TEST_CONNECT -u PLSQL_TEST_CRDB_URL python3 tools/test_mm_env.py
```
- Exit code **0**; **16 ok, 0 FAIL** [ran].
- Tail: `ok   template: MM_TARGET_URL read` / blank / `0 failure(s)` [ran].

### 3.2 tools/test_osql.py

```
env -u OSQL_TEST_CONNECT -u PLSQL_TEST_CRDB_URL python3 tools/test_osql.py
```
- Exit code **1**; **0 checks ran** [ran].
- Full output: `osql: python-oracledb is not installed for /opt/anaconda3/bin/python3` / `pip install oracledb   (or point MM_PYTHON at an interpreter that has it; MM_SQLPLUS=sqlplus uses a full Oracle client instead)` [ran].
- Cause: the test imports bin/osql as a module [read tools/test_osql.py:17-21]; bin/osql does `import oracledb` at import time and on ImportError calls `_reexec_with_oracledb()`, which exits 1 if no candidate interpreter exists [read bin/osql:35-54]. So even the offline checks need python-oracledb.
- Hazard: if one of the candidate interpreters exists (`MM_PYTHON`, /opt/venv/bin/python, ~/.mm/venv/bin/python, ~/.mm-lab/venv/bin/python, <repo>/.venv/bin/python) [read bin/osql:38-39], `os.execv` replaces the *test process* with bin/osql itself, not the test [read bin/osql:42-43] [inferred: the test would then hang reading SQL from stdin or behave as osql, not run its checks].

Supplementary run (my own, not part of the repo): a stub `oracledb` package written in the scratchpad (`stubs/oracledb/__init__.py`: defines `defaults`, `Error`, `LOB`, `DbObject`, `DbObjectType`, lazy `DB_TYPE_*`, and a `connect` that always raises):
```
env -u OSQL_TEST_CONNECT PYTHONPATH=<scratchpad>/stubs python3 tools/test_osql.py
```
- Exit code **0**; **24 ok, 0 FAIL**; tail `(live checks skipped: set OSQL_TEST_CONNECT)` / `0 failure(s)` [ran].
- Meaning: the offline osql logic passes; the only obstacle is the import-time driver requirement [inferred].

### 3.3 tools/test_plsql_rules.py

```
env -u OSQL_TEST_CONNECT -u PLSQL_TEST_CRDB_URL python3 tools/test_plsql_rules.py
```
- Exit code **0**; **79 ok, 0 FAIL** (22 `translates`, 10 `leaves ... untranslated`, rest substring/helper checks) [ran].
- Tail: `ok   estimate counts dynamic SQL` / `ok   level B for coded units` / `skip live checks (set PLSQL_TEST_CRDB_URL)` / `all ok` [ran].

### 3.4 assess/e2e/run.sh: not run

- Not run because it is not offline: it connects to a local PostgreSQL if `pg_isready` succeeds, and starts a local CockroachDB node if the `cockroach` binary exists [read assess/e2e/run.sh:21, 34-37]. Both preconditions are met on this machine (binaries on PATH) [ran: which], so running it would start a database and, if PG is up, create and then drop `molt_collector_test` on the local server [read assess/e2e/run.sh:23-28].
- It also writes into the repo tree: `--out-dir "$HERE/$eng"` and `cp ... "$HERE/$eng/collector-output.json"` where HERE is assess/e2e [read assess/e2e/run.sh:8, 14-17].
- If `CRDB_URL` is set in the caller's environment, the collector runs against that URL and no fixture is loaded [read assess/e2e/run.sh:34, 42-43] [inferred: a stray CRDB_URL pointing at a real cluster would collect from it].

Offline substitute that I did run: re-assess the stored collector outputs, writing into the scratchpad:
```
python3 assess/assess.py --collector assess/e2e/<eng>/collector-output.json --intake assess/sample/intake.sample.yaml \
  --out-dir <scratchpad>/assess-out/<eng> --dump-normalized <scratchpad>/assess-out/<eng>/normalized.json
```
| Engine | Exit | Summary line | normalized.json | assessment.md | assessment.json |
|---|---|---|---|---|---|
| postgresql | 0 | `status=blocked complexity=C effort_days=8.1 approach='Phased Delta with Failback' tables={'MOLT-ready': 4, 'fix-then-MOLT': 5, 'manual': 3}` | identical | differs (7 diff lines) | differs (154 diff lines) |
| cockroachdb | 0 | `status=ok complexity=A effort_days=6.4 approach='BACKUP/RESTORE (Classic Bulk Load with downtime)' tables={'MOLT-ready': 5, 'fix-then-MOLT': 2}` | identical | differs (7 diff lines) | differs (149 diff lines) |

[ran] The differences are: new text for rules R-ALL-082 and R-ALL-130 (sizing now "computed by assess/sizing.py"), sizing changed from "3 x 8 vCPU, Basic" to "3 x 4 vCPU, Standard", a new "Sizing confidence Low" line, and a new `detail`/`confidence` block in assessment.json. So **the committed golden files are stale**: they predate assess/sizing.py and the rule-text changes [inferred from the diff]. The normalizer output is unchanged. The golden collector outputs carry `collected_at` 2026-10-22 [ran: diff output].

### 3.5 Summary

| Command | Exit | ok | FAIL | Notes |
|---|---|---|---|---|
| test_mm_env.py | 0 | 16 | 0 | |
| test_osql.py | 1 | 0 | 0 | import-time `oracledb` missing |
| test_osql.py with scratchpad stub | 0 | 24 | 0 | supplementary, not the repo's own setup |
| test_plsql_rules.py | 0 | 79 | 0 | live skipped |
| assess.py on stored e2e inputs (x2) | 0, 0 | n/a | n/a | goldens stale (assessment.*), normalized identical |
| assess/e2e/run.sh | not run | | | needs local PG / CockroachDB; writes into repo |

## 4. What CI does

- One workflow, `image`: builds tools/container/Containerfile.app for linux/amd64 and pushes to ghcr.io (`:latest`, `:sha-<short>`, `:<tag>`) [read .github/workflows/image.yml:1-3, 47-58].
- Smoke test: `docker run`, poll `curl -fsS localhost:8790/api/health` up to 30 x 2 s, then `docker exec mm mm doctor | head -3` [read .github/workflows/image.yml:60-66].
- `mm doctor | head -3` cannot fail the step on a doctor problem: the pipeline's exit status is that of `head` [inferred; GitHub's default bash shell uses `-e` but not `pipefail` unless `shell: bash` is set explicitly, which the step does not do: [read .github/workflows/image.yml:60-61]].
- The image is pushed before the smoke test runs (`push: true` in the build step) [read .github/workflows/image.yml:53, 60] [inferred: a failing smoke test still leaves the pushed tags in the registry].
- **CI runs no unit tests**: none of tools/test_*.py, no assess regression [read .github/workflows/image.yml whole file].

## 5. Coverage gaps

### 5.1 bin/mm commands (parser at bin/mm:2214-2262)

| Command | Function | Automated coverage |
|---|---|---|
| start | cmd_start bin/mm:495 | none |
| diagnose | cmd_diagnose :526 | none (collector + assess pieces only via run.sh for PG/CRDB, not via mm) |
| size | cmd_size :636 | none |
| decide | cmd_decide :651 | none |
| convert | cmd_convert :661 | none (convert/oracle_convert.py untested) |
| prepare | cmd_prepare :788 | none |
| load | cmd_load :982 (DATE repair, 23505 retry :1009-1012) | none |
| replicate | cmd_replicate :1231 | none |
| scn | cmd_scn :1194 | none |
| finalize | cmd_finalize :1328 | none |
| verify | cmd_verify :1359 | none |
| cutover | cmd_cutover :1424 | none |
| retire | cmd_retire :1529 | none |
| failback | cmd_failback :1729 | none |
| status / next / report | :1909 / :2146 / :2161 | none |
| doctor | cmd_doctor :2169 | CI smoke prints first 3 lines only [read .github/workflows/image.yml:65] |
| appscan / appconvert / appverify / tune / app | :1950 / :1969 / :1994 / :2030 / :2052 | none |
| auto | cmd_auto :2090 | none |
| (helpers) env_line, load_env | :104, :117 | tools/test_mm_env.py |

[read bin/mm line numbers via grep of `def cmd_`]. Only the `.mm.env` parser of bin/mm has tests.

### 5.2 Other components

- blueprint/blueprint.py (init, status, set-phase gate and --override, import-intake, import-assessment, set, render): no tests [read: no test file references it].
- tools/console/server.py: about 27 literal `/api/...` paths plus the `/api/tasks/<name>/...` sub-routes in `route()` [read tools/console/server.py:1399-2043, 1851] plus extension routes (live.py 3, plsql.py 3, failback.py 3, brand.py 3, resilience.py 5, program.py 3) [read tools/console/ext/*.py ROUTES; tools/console/ext/failback.py:102-104]. Only `/api/health` is exercised, in CI [read .github/workflows/image.yml:62-63]. No test of sign-in, origin checks, `public_ep` credential stripping [read tools/console/server.py:482-488], job launch / MM_YES propagation, or allow-listed file downloads.
- assess/ (assess.py, normalize.py, scope.py, sizing.py, leftovers.py, report_html.py): only the golden-file regression, which is stale and needs databases to refresh (section 3.4). sizing.py and leftovers.py have no goldens [inferred: goldens predate sizing.py].
- convert/oracle_convert.py: none.
- app/: only plsql_rules.py (offline). aiconvert.py, appscan.py, extract.py, plsql.py, prove.py, rules.py, tune.py: none.
- Collectors: Oracle, MySQL, SQL Server collectors have no fixture and are not run by any automation unless a URL is supplied [read assess/e2e/run.sh:49-57].

## 6. Proposed characterisation tests

Common harness (all of (a)-(e) can share it) [inferred design]:
- Load bin/mm as a module the same way tools/test_mm_env.py does [read tools/test_mm_env.py:13-16], and monkeypatch `mm.sqlplus`, `mm.crdb`, `mm.run` to return canned output; or run the real CLI with stubs.
- CLI route: `MM_NATIVE=1` makes `run()` call tools directly instead of the container [read bin/mm:65, 211-212]; `MM_SQLPLUS=sqlplus` makes `sqlplus()` call a `sqlplus` on PATH [read bin/mm:396-398, 427-428], which is easier to stub than osql. Put stub `molt`, `replicator`, `cockroach`, `sqlplus` scripts first on PATH that log argv/stdin and print canned output.
- Always set `MM_WORKSPACE=<tmp>` explicitly: otherwise `ws_path()` falls back to `blueprint.yaml` in cwd or `~/.mm-current` [read bin/mm:91-101], i.e. the operator's real current workspace. Set `MM_WORKSPACES=<tmp>` for `mm start` [read bin/mm:93].
- Fake workspace: create blueprint.yaml with `python3 blueprint/blueprint.py init <ws> --engine oracle --target self-hosted --customer T` [read blueprint/blueprint.py:236-238] (offline; I ran this [ran]), then `set-phase ... --override test` to reach the wanted phase; write mm-state.json (keys used: `schema`, `path`, `replicating`, `scn`, `backfill_scn`, `sideload`, `finalize_deferred` [read bin/mm:1424-1497]) and a `.mm.env` with placeholder non-routable URLs; create `logs/`.
- None of (a)-(e) needs Oracle, CockroachDB or the lab when stubbed [inferred]. A later lab tier can re-run the same assertions against real databases.

### (a) Oracle DATE value checks and repair

Code: `date_columns()` [read bin/mm:891-915], `date_repair()` [read bin/mm:918-955], `date_check()` [read bin/mm:958-979]; used by load [read bin/mm:987, 1049], verify [read bin/mm:1378, 1383-1389, 1396-1406], cutover step 2d [read bin/mm:1466, 1481-1485], failback [read bin/mm:1653-1690].
Assert:
1. date_columns keeps only (table, column) pairs that are DATE on Oracle and `timestamp%` on the target; PK numeric flag set for NUMBER/FLOAT/INTEGER [read bin/mm:906-914].
2. date_repair skips tables without a PK; builds `WHERE (d <> TRUNC(d) OR ...)`, adds `AS OF SCN n` when `scn` given and `AND ORA_ROWSCN > n` when `since_scn` given [read bin/mm:925-932]; batches 1,000 rows per UPDATE [read bin/mm:937]; quotes string keys and doubles `'`; NULL for empty CSV values [read bin/mm:935-936]; deletes the temporary daterepair-*.sql even if `crdb` raises [read bin/mm:944-949].
3. date_check returns ok only when count, seconds-past-midnight sum, min and max strings are equal [read bin/mm:964-979]. Add a case where Oracle min `2024-01-14 12:22:47` and CockroachDB `2024-01-14 12:22:47` match, and one with fractional seconds or a CSV-quoted value on the CockroachDB side (`fmt="csv"` at :970) [inferred risk: string comparison may report a false mismatch; needs confirmation].
4. cmd_verify reclassifies MOLT mismatches as DATE artefacts only when every mismatching column is a DATE column whose target value starts with the source day, the artefact count equals the mismatch count, and every DATE check for that table is ok [read bin/mm:1383-1389, 1402-1406].
Build: canned sqlplus output lines `D|T|COL`, `K|T|ID|NUMBER`; canned `cockroach` TSV; canned MOLT JSON lines with `mismatching row value` and `finished` events. Offline.

### (b) Cut-over freeze

Code: cmd_cutover [read bin/mm:1424-1527]. It prints "Each step asks before it runs." [read bin/mm:1430] but there is exactly one `confirm()` in the function, at step 1 [read bin/mm:1431]; steps 2-6 run without asking [read bin/mm:1433-1523].
Assert:
1. With MM_YES unset and stdin not a TTY, cutover exits 1 with "needs confirmation" and changes nothing (no phase change beyond the gate's in-progress, no stub tool called) [read bin/mm:81-87, 1426, 1431-1432]. Note `gate()` already sets the phase to in-progress before the confirm [read bin/mm:165, 1426] [inferred: an aborted cutover leaves phase 10 in-progress].
2. Answering "n" exits with "cut-over paused; nothing changed".
3. Online path: drain wait, then row-count loop dies when Oracle counts change between rounds ("still changing during the write freeze") and when 300 s pass with a difference [read bin/mm:1446-1458]; replication is stopped only after counts are equal [read bin/mm:1461].
4. Final verify failure sets phase cutover `blocked` and exits 1 [read bin/mm:1487-1492].
5. Sequence values from live Oracle replace the Diagnose-time value in `setval(...)` [read bin/mm:1497-1504].
6. Characterise the message/behaviour mismatch so a future fix (more confirms, or changed wording) is a deliberate test change.
Build: stub `molt`/`cockroach`/`sqlplus`; monkeypatch `wait_drained`, `repl_progress`, `time.sleep` for the online path. Offline.

### (c) Verify log cap

Code: `VERIFY_LOG_ROWS = 1000` [read bin/mm:469], `compact_verify_log()` [read bin/mm:472-483], used on stdout and stderr separately [read bin/mm:1376]; MOLT run with `--log-file stdout` [read bin/mm:1372]. The cap was added in repo A commit d441f73 ("mm verify: keep MOLT Verify's per-row lines out of the disk"), contained in v0.3.2 and later [history d441f73]; repo B carries the same code without that history.
Assert:
1. 1,500 mismatch lines + 1 other line -> 1,000 mismatch lines kept, other lines kept, one trailer `(mm: 500 more 'mismatching row value' lines not kept; 1,500 in all, counted in the result)`; total 1,002 lines. I ran this probe in the scratchpad and got exactly that [ran].
2. Exactly 1,000 -> no trailer; 0 -> unchanged text.
3. Because stdout and stderr are compacted separately, up to 2,000 row lines can be kept per run [inferred from bin/mm:1376].
4. Counting in `st["verify"]` uses the full output, not the compacted log [read bin/mm:1379-1389].
5. No root-level MOLT verify-*.log is created (the E2E fix) [read A:lab/oracle/E2E-v0.3.md:66]: assert stub molt receives `--log-file stdout`.
Offline; pure function plus a stubbed `molt`.

### (d) confirm() with and without MM_YES

Code: [read bin/mm:81-87]. MM_YES=1 prints `[auto-yes]` and returns True; no TTY and no MM_YES -> `die()` (exit 1); TTY -> `y`/`yes` (case-insensitive) is True, anything else False.
Callers: prepare drop schema [read bin/mm:815], offline load freeze [:995], load truncate [:1001], replicate start without load [:1217], cutover [:1431], retire [:1550].
Who sets MM_YES: `cmd_auto` sets `os.environ["MM_YES"] = "1"` before running `load` and never unsets it [read bin/mm:2121-2122] [inferred: every later confirm in the same process, e.g. replicate start at :1217, auto-answers yes]; MM_YES=1 also bypasses auto's own offline-load writes-frozen gate [read bin/mm:2110]. The console sets `MM_YES=1` for any job started with `confirmed` [read tools/console/server.py:1229-1230], for any allow-listed action including cutover and retire [read tools/console/server.py:1863-1865, 1898].
Assert: the four branches (probe run: MM_YES=1 -> True with `[auto-yes]`; no TTY -> SystemExit 1 [ran]); TTY branch via a pty or patched `sys.stdin.isatty`/`input`; that MM_YES persists after cmd_auto's load; that the console's `_launch` env contains MM_YES only when confirmed (call `_launch` with a stub MM_BIN). Offline.

### (e) Blueprint gate and --override

Code: blueprint.py `cmd_set_phase` refuses `in-progress`/`done` when an earlier phase is not done unless `--override` is given, and appends `[gate override approved by X at T]` to evidence [read blueprint/blueprint.py:89-104]. mm's own `gate()` reads blueprint.yaml and dies if any earlier phase is not `done`, then sets the phase in-progress through `phase()` -> `blueprint.py set-phase` [read bin/mm:148-165]. mm never passes `--override` [read: grep `override` in bin/mm finds only sizing_overrides].
Probe results [ran, scratchpad workspace]: set-phase 3 done without override -> exit 1 with the refusal; with `--override probe` -> exit 0; set-phase 5 `blocked` while earlier phases are open -> exit 0 (status `blocked` and `waiting-approval` are not gated) [read blueprint/blueprint.py:92]; invalid status -> exit 1; `mm.gate(ws, "verify")` on a fresh workspace -> exit 1 "`verify` is locked: phase 0 intake is in-progress".
Assert: the above, plus that `gate()` and blueprint.py agree on phase numbers (`PHASE` dict [read bin/mm:66-67] vs `PHASES` list [read blueprint/blueprint.py:24]), that the console cannot bypass (`/run` only accepts allow-listed actions and launches `mm` [read tools/console/server.py:1863-1867, 1898]), and that override text lands in evidence. Offline; needs PyYAML.

## Needs confirmation from KT

1. Is anyone running tools/test_*.py today, and with which interpreter (the docstring points at the lab venv) [read tools/test_osql.py:6]? Should the offline osql checks work without python-oracledb?
2. Are the assess/e2e golden files expected to be stale, or should they be regenerated (needs local PG + CockroachDB) and committed?
3. Was `mm doctor | head -3` meant to be a pass/fail check in CI?
4. Is pushing the image before the smoke test intentional?
5. Is cut-over meant to ask at each step (as its message says) or only once?
6. Is it intended that `mm auto` leaves MM_YES=1 set for the rest of its run, and that console "confirmed" applies MM_YES to cutover and retire?
7. Where were the live osql and PL/SQL tests last run, and against what (lab Oracle 23ai, RDS 19c)?
8. Is there any test material (fixtures, rehearsal scripts) outside this repo, for example in the sibling repo, that should be brought over?
9. Should setting `blocked` on a phase bypass the gate (current behaviour)?

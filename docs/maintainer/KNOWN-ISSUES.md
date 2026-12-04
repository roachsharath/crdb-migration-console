# Known issues and limitations

- **Purpose:** one list of open markers in code, limitations the docs state, and what the v0.3 end-to-end record found, fixed or left open, so a new maintainer knows what is already known.
- **Sources read:** grep over every tracked file except reference/ and secret-pattern files for TODO/FIXME/XXX/HACK (case-sensitive and case-insensitive, `todo:` style); keyword grep over README.md, DEPLOY.md, ORACLE-QUICKSTART.md, PLAN-docker-sizing-scn.md, recipes/*.md, collectors/README.md, collectors/*/README.md, assess/README.md, tools/console/README.md, tools/console/ext/README.md, docs/plsql-crdb-compatibility.md, skill/SKILL.md, lab/oracle/MOLT-FINDINGS.md (whole file read); sibling repo A:lab/oracle/E2E-v0.3.md (whole file read); spot checks in bin/mm, bin/osql, tools/console/server.py, .github/workflows/image.yml; `git log` of this repo.
- **What was not read:** .env.example, .mm.env, endpoints.json, users.json, ~/.mm-console, ~/.mm-lab (hard security rule); reference/; full text of the recipes and READMEs beyond keyword hits and nearby lines; sibling repo apart from the E2E record; sibling repo git history.
- **Date:** 2026-12-02
- **Conventions:** see QUESTIONS-FOR-KT.md. Paths without a prefix are identical in A and B.
- **Evidence labels:** [read file:line]; [read A:path:line] for the sibling repo /Users/jleelong/workspace/migration-console; [ran] = command run this session; [inferred]; [unknown].

## 1. TODO / FIXME / XXX / HACK markers

**Count: 0 real markers.**

- Case-sensitive `\b(TODO|FIXME|XXX|HACK)\b`: no hits [ran].
- Lowercase `todo:` style: 5 hits, all Python variable names, not markers [ran]: app/plsql.py:570 `if not todo:`, app/plsql.py:583 `for u in todo:`, app/plsql.py:789 `if not todo:`, bin/mm:162 `if todo:`, bin/mm:2151 `if not todo:`.
- Case-insensitive `todo|fixme|xxx|hack|tbd`: further hits are all the variable `todo` (app/aiconvert.py:160,177,182; app/plsql.py:628,629,796,797,821; app/prove.py:91,92; bin/mm:1336; tools/console/index.html:403-411) [ran].
- So known problems are recorded in docs (sections 2-4), not in code comments [inferred].

## 2. Limitations stated in the docs

### 2.1 Platform and validation scope

| Limitation | Source |
|---|---|
| Oracle 12.1 or later only; 11g and older not supported (python-oracledb thin mode) | [read DEPLOY.md:99], [read README.md:269], [read collectors/oracle/README.md:11], [read bin/osql:22] |
| osql cannot connect when the listener requires Native Network Encryption (ORA-12660); use TLS/TCPS | [read DEPLOY.md:101], [read README.md:269-270], [read bin/osql:22-23] |
| osql: no OS authentication (`/ as sysdba`), no STARTUP/SHUTDOWN | [read bin/osql:22-23] |
| ORACLE-QUICKSTART says "validated ... against Oracle 23ai Free ... Not yet run against a customer Oracle 19c/21c" | [read ORACLE-QUICKSTART.md:10-12] |
| ORACLE-QUICKSTART says "Validated on Oracle 23ai Free only" | [read ORACLE-QUICKSTART.md:119] |
| ORACLE-QUICKSTART says failback "not yet a button or lab-tested" | [read ORACLE-QUICKSTART.md:120] |
| Oracle collector executed on 23ai Free only, "Not yet run on 19c/21c" | [read collectors/oracle/README.md:3] |
| MySQL collector: "syntax-reviewed, not executed" | [read collectors/mysql/README.md:3] |
| SQL Server collector: "syntax-reviewed, not executed" | [read collectors/sqlserver/README.md:3] |
| PostgreSQL collector executed on 18.4 only (claims 11-18 compatible) | [read collectors/postgres/README.md:79-82] |
| CockroachDB collector validated on v26.2.5 single node | [read collectors/cockroachdb/README.md:62-63] |
| assess e2e runs MySQL/Oracle/SQL Server only when a URL is set; otherwise "syntax-reviewed, not executed" | [read assess/README.md:47], [read assess/e2e/run.sh:56] |
| Skill guidance: when a collector is syntax-reviewed only, warn, run anyway, skip failed sections | [read skill/SKILL.md:165] |

Stale or contradictory statements [inferred]:
- MOLT-FINDINGS says the path was "Validated end to end afterwards on Amazon RDS for Oracle 19c ... and Oracle 21c XE (2026-10-30)" [read lab/oracle/MOLT-FINDINGS.md:34], and the E2E record ran on RDS 19c [read A:lab/oracle/E2E-v0.3.md:5]. ORACLE-QUICKSTART.md:12 and :119 and collectors/oracle/README.md:3 still say 23ai only.
- `mm failback` exists with plan/start/status/logs/repair/stop [read bin/mm:1729, 2240] and the console has a failback extension [read tools/console/ext/failback.py:102-104], while ORACLE-QUICKSTART.md:120 says it is not a button. Whether failback has been lab-tested is [unknown]; MOLT finding #19 describes a failback DATE loss found in testing [read lab/oracle/MOLT-FINDINGS.md:29], which suggests it was exercised at least once [inferred].
- MOLT-FINDINGS: after the DATE fixes, "Re-validated ... on 23ai (offline and online, 2026-11-02); 19c/21c not re-run yet" [read lab/oracle/MOLT-FINDINGS.md:32]. The 2026-11-04 E2E on RDS 19c later reports every DATE column identical [read A:lab/oracle/E2E-v0.3.md:8, 36]. 21c re-run after the fixes is [unknown].

### 2.2 MOLT / Replicator behaviour the method works around (lab/oracle/MOLT-FINDINGS.md)

Environment: MOLT 1.4.3, Replicator 1.5.0, CockroachDB v26.2.5 [read lab/oracle/MOLT-FINDINGS.md:36]. "Items 13-15 are the most serious: they lose data silently" [read lab/oracle/MOLT-FINDINGS.md:7].

| # | Limitation (upstream) | Method's workaround / status | Source |
|---|---|---|---|
| 1-3 | macOS molt has no Oracle driver; oracle images fail on glibc or lack Instant Client | run in mm-toolbox image | [read lab/oracle/MOLT-FINDINGS.md:11-13] |
| 4-5 | `molt convert oracle` converts 0/13 unmodified statements; NUMBER(19,0) -> DECIMAL | mm's own conversion; key columns pre-mapped | [read lab/oracle/MOLT-FINDINGS.md:14-15] |
| 6-7 | Fetch aborts on one no-PK table; object-type columns fail fetch and verify | split passes, side-load, row-count checks | [read lab/oracle/MOLT-FINDINGS.md:16-17] |
| 9 | Possible data loss when FKs are added on target while replicating | rule: no target DDL while replicating; FKs at cut-over | [read lab/oracle/MOLT-FINDINGS.md:19] |
| 11 | Restart with same `--scn` replays from that SCN | `mm replicate start` omits `--scn` when a checkpoint exists | [read lab/oracle/MOLT-FINDINGS.md:21] |
| 13-15 | Oracle DATE loses time of day in Fetch and Replicator; Verify cannot see it | DATE repair + DATE value check (bin/mm:891-979) | [read lab/oracle/MOLT-FINDINGS.md:23-25] |
| 16 | Fetch duplicate-key failure under heavy writes (1 of 4 loads) | one automatic retry when all errors are 23505 | [read lab/oracle/MOLT-FINDINGS.md:26], [read bin/mm:1009-1012] |
| 17 | Replicator (19c) stalls then skips rows on RAW(16) values containing 0x5C | detected at drain/verify; **workaround: offline path for RAW schemas on 19c "until Replicator is fixed"** (open upstream) | [read lab/oracle/MOLT-FINDINGS.md:27] |
| 18 | Fetch fails on a PK containing DATE (ORA-01861) | side-load | [read lab/oracle/MOLT-FINDINGS.md:28] |
| 19 | Failback (changefeed -> Oracle) loses DATE time of day | `mm failback repair` / stop compares and repairs | [read lab/oracle/MOLT-FINDINGS.md:29] |
| 20 | Fetch cannot load as of a chosen SCN (feature gap; request filed as "candidate") | export outside Fetch + `replicate start --scn` | [read lab/oracle/MOLT-FINDINGS.md:30], [read PLAN-docker-sizing-scn.md:69], [read recipes/oracle.md:156] |
| - | Earlier "0 mismatches" results (confidence suite, 5.1M rows, RDS 19c/21c) likely lost DATE times unnoticed | re-validation noted above | [read lab/oracle/MOLT-FINDINGS.md:32] |

Whether MIG tickets were filed for these is [unknown]; the file calls them "Candidates for MIG tickets" [read lab/oracle/MOLT-FINDINGS.md:5].

### 2.3 Path and engine limitations (recipes)

| Limitation | Source |
|---|---|
| Filtered (partial) MOLT verify not supported for Oracle; use counts + hash comparison | [read recipes/oracle.md:185] |
| SQL Server: MOLT covers schema conversion only; data path is AWS DMS or partner tools | [read recipes/sqlserver.md:3] |
| SQL Server: DMS cannot write spatial or computed columns; failback has no SQL Server target | [read recipes/sqlserver.md:37-38, 175] |
| PostgreSQL: MOLT Fetch v1.4.1 cannot skip a column whose type it cannot register | [read recipes/postgres.md:141] |
| PostgreSQL: tables without a PK cannot be moved by MOLT even from a view | [read recipes/postgres.md:219] |
| MySQL: MariaDB "best effort" | [read recipes/mysql.md:3] |
| CRDB Basic is single-region; multi-region source into Basic or single-region Advanced refused (R-CRDB-142) | [read recipes/crdb-to-cloud-standard-basic.md:10, 35], [read recipes/crdb-to-cloud-advanced.md:35] |
| PCR: limited access, enrolled orgs only; standby cannot serve SQL until failover | [read recipes/crdb-to-cloud-advanced.md:8, 83, 94] |
| Oracle: LogMiner cannot replicate names longer than 30 characters; object-type columns side-loaded | [read ORACLE-QUICKSTART.md:113-114] |

### 2.4 PL/SQL conversion limits (docs/plsql-crdb-compatibility.md)

| Limitation | Source |
|---|---|
| Rules are all-or-nothing per unit | [read docs/plsql-crdb-compatibility.md:29] |
| CockroachDB v26.2 lacks RECORD variables, GET DIAGNOSTICS, dynamic EXECUTE, CASE statement, trigger column lists, statement-level/INSTEAD OF triggers, catching retry errors; dynamic SQL and those triggers are not translatable | [read docs/plsql-crdb-compatibility.md:50-66] |
| CockroachDB quirks: `NEW.col` read, `t.*` in recursive CTE, RETURNS TABLE type match, `set_config` visibility, `trunc(int)` ambiguity, `LIMIT NULL` | [read docs/plsql-crdb-compatibility.md:97-104] |
| Left for AI or an engineer: autonomous transactions, package state, collections/BULK COLLECT/FORALL, SQLCODE/SQLERRM/re-raise, MERGE, most DBMS_/UTL_, ROWNUM with ORDER BY, complex `(+)`/CONNECT BY, MONTHS_BETWEEN and NLS-dependent functions, compound triggers, overloaded routines | [read docs/plsql-crdb-compatibility.md:165-180] |
| Rows in section 2 must be re-verified on each new CockroachDB version (live test) | [read docs/plsql-crdb-compatibility.md:182-188] |

### 2.5 Product behaviour

| Limitation | Source |
|---|---|
| AI is off by default; with AI off, AI-dependent conversion steps are skipped | [read README.md:280], [read A:lab/oracle/E2E-v0.3.md:22, 39-40] |
| One replication per schema per source at a time (console refuses a second) | [read tools/console/server.py:1886-1891] |
| Console docs: "Gates are enforced by `mm` itself, so a step can't be pressed out of order even through the API" | [read tools/console/README.md:23-24] |
| Cut-over prints "Each step asks before it runs" but asks once (step 1) | [read bin/mm:1430-1431] |
| Sizing is a heuristic; confidence Low without workload statistics | [read assess/README.md:4], [ran: assess output "Sizing confidence Low"] |

## 3. Found in the v0.3 end-to-end run (sibling repo record)

Run: 2026-11-04, v0.3 console, RDS Oracle 19c SE2 to the in-container CockroachDB v26.2.5, 10 schemas, with the demo application [read A:lab/oracle/E2E-v0.3.md:1-7]. Result: 10,804,048 rows validated, every table and DATE column identical; PAYMENTS and ORDERS cut over with 2.4 and 2.0 min freezes; all 10 tasks to the cut-over gate in 16.5 min [read A:lab/oracle/E2E-v0.3.md:8].

### 3.1 Found and fixed

| # | Issue | Fix | Release | Present in this repo? |
|---|---|---|---|---|
| 1 | `/api/endpoints` returned the shared source's `collect_url` (with the read-only MM_COLLECT password) to every signed-in user | commit 02a99c0: `public_ep` drops `collect_url` and `app_password` [read A:lab/oracle/E2E-v0.3.md:64] | v0.3.1 [read A:lab/oracle/E2E-v0.3.md:69] | Yes: `public_ep` excludes `collect_url` and `app_password` [read tools/console/server.py:482-488] |
| 2 | Oracle and CockroachDB "Rows" views showed different rows (heap vs key order); CockroachDB table list showed sequences as 0-row tables | commit bd89d4a: both order by PK [read A:lab/oracle/E2E-v0.3.md:65] | v0.3.1 | ORDER BY PK code present [read tools/console/server.py:750-751]; sequence filtering not checked [unknown] |
| 3 | MOLT Verify logs ~5.8 GB per run (one line per DATE row, stored twice), host disk 79% -> 91% | commit d441f73: `--log-file stdout`, task log keeps first 1,000 per-row lines plus a count [read A:lab/oracle/E2E-v0.3.md:66] | v0.3.2 [read A:lab/oracle/E2E-v0.3.md:70] | Yes [read bin/mm:469-483, 1372, 1376] |

The three commits are in repo A (02a99c0 and bd89d4a in v0.3.1 and later, d441f73 in v0.3.2 and later) [history]. Repo B is a squashed copy of A, so it has the code but not the commits [history B]. Re-test on v0.3.1/v0.3.2 passed: no collect_url, identical Rows views, verify log 270 KB instead of 2 x 216 MB [read A:lab/oracle/E2E-v0.3.md:46].

### 3.2 Deferred, not proven, or left open

| Item | Detail | Source |
|---|---|---|
| MM_COLLECT password rotation | "Rotate the MM_COLLECT password with the planned rotation" after the leak in 3.1 #1; whether done is [unknown] | [read A:lab/oracle/E2E-v0.3.md:64] |
| 10 application statements not proven | 61/71 proven. 6 "not converted yet" (AI needed; AI was off); 3 application changes (DB link, RETURNING INTO, DBMS_XMLGEN); 1 failure: HR MONTHS_BETWEEN, AI suggestion using `extract(age(...))` correctly rejected by the proof | [read A:lab/oracle/E2E-v0.3.md:37] |
| AI paths not exercised | Ask-AI convert skipped (no key); PL/SQL convert on ACME_LOANS skipped, extract only ("partial") | [read A:lab/oracle/E2E-v0.3.md:22, 39-40] |
| Resilience stop delay | Stop takes ~35 s after a crash because n3's drain times out before it is killed | [read A:lab/oracle/E2E-v0.3.md:45] |
| Sizing confidence Low | PAYMENTS sizing Low (50.3 h uptime sampled) | [read A:lab/oracle/E2E-v0.3.md:30] |
| SCN check warning | Expected warning that the existing checkpoint would need a reset | [read A:lab/oracle/E2E-v0.3.md:32] |
| Leftovers on the demo host | 10 e2e tasks remain (8 at the cut-over gate); Replicator staging DBs `_repl_e2e_test_acme_live_*` remain; RDS keeps 21,496 app rows; v0.3.1 kept as rollback image | [read A:lab/oracle/E2E-v0.3.md:76-80] |
| Host disk headroom | Host at 81% before the run, 80% after | [read A:lab/oracle/E2E-v0.3.md:19, 77] |
| Code kit counts differ by run | 73 statements: 15 ok/15 easy (run here) vs 16 ok/14 easy (uploaded) | [read A:lab/oracle/E2E-v0.3.md:27-28] [inferred: different kit versions or inputs] |

## 4. Issues observed while preparing these drafts

| Issue | Evidence |
|---|---|
| tools/test_osql.py cannot run its offline checks without python-oracledb (exit 1, 0 checks) because bin/osql imports the driver at module load | [ran], [read bin/osql:51-54] |
| bin/osql's re-exec fallback would replace the test process with osql when a candidate venv exists | [read bin/osql:35-43] [inferred effect] |
| assess/e2e golden files are stale against current assess.py (sizing and rule text) | [ran: diff, see TESTS-BASELINE 3.4] |
| assess/e2e/run.sh writes into the repo and drops a local PG database by default | [read assess/e2e/run.sh:14-17, 28] |
| CI runs no unit tests; `mm doctor | head -3` cannot fail the job; image is pushed before the smoke test | [read .github/workflows/image.yml:53, 60-66] [inferred on pipefail] |
| `mm auto` sets MM_YES=1 before load and never unsets it, so later confirms in the same run auto-answer | [read bin/mm:2121-2122] [inferred effect] |
| `gate()` sets the phase in-progress before cutover's confirm, so declining leaves phase 10 in-progress | [read bin/mm:157-165, 1426-1432] [inferred effect] |
| blueprint set-phase does not gate `blocked` / `waiting-approval` | [read blueprint/blueprint.py:92] [ran probe] |
| `date_check` compares Oracle and CockroachDB min/max as strings (CockroachDB output requested as CSV) | [read bin/mm:964-979] [inferred risk, unverified] |
| Placeholder credentials in test data (not real): example connection URLs with the literal word `password` | tools/test_mm_env.py:29-31, 53-56 (type: placeholder password in example URL); tools/test_osql.py:4 uses `<password>` |

No real credential literal was seen in the files read [read].

## 5. Behaviour found in the code by the other handover documents

| Issue | Where documented |
|---|---|
| Cut-over has a single confirmation; one console modal approves the whole run, including `tune --apply` | MM-COMMANDS section 2 (C5) |
| The console pre-confirms every prepare, so an existing target schema is dropped without a prompt | MM-COMMANDS section 2; `tools/console/index.html:546` |
| `mm verify` during replication marks phase 9 done even with mismatches; the real gate is the final verify inside cutover | `bin/mm:1417-1420` [read] |
| `mm-state.json` and `blueprint.yaml` are written non-atomically on master; the fix (41771dc) is on the unmerged `origin/sqlserver-source` branch | STATE-FILES section 2 |
| mm never records who approved a phase (`--override`, `--owner`, `--by` unused) | STATE-FILES section 7 |
| Failback turns on `kv.rangefeed.enabled` and never reverts it | STATE-FILES section 6 |
| Credentials on command lines; narrow redaction; console auth gaps | SECURITY-REVIEW section 3 |
| Two Oracle-client strategies in the two images; docs that disagree with code | CAPABILITY-LEDGER F3; DISCREPANCIES |
| Rule R-ORA-045 does not fire on `TIMESTAMP(6) WITH LOCAL TIME ZONE` (substring match on the type) [ran 2026-12-04] | COVERAGE-PLAN section 4.2; `assess/assess.py:58-60` |
| No preflight for RAW on 19c with the online path (F17); detected only at `replicate status` | COVERAGE-PLAN section 4.1; `bin/mm:1301` |
| The compose lab in a 6 GB podman machine: Oracle server processes killed by the out-of-memory killer during Convert, seen as DPY-4011; 10 GB worked [ran 2026-12-03] | COVERAGE-PLAN section 5.2 |

## Needs confirmation from KT

1. Has the MM_COLLECT password been rotated since the v0.3 E2E leak?
2. Should ORACLE-QUICKSTART.md and collectors/oracle/README.md be updated to say 19c (RDS) and 21c XE were validated, and was 21c re-run after the DATE fixes?
3. Is failback considered supported (button exists) or still experimental, and has it been lab-tested end to end?
4. Were MIG tickets filed for MOLT findings 9, 13-15, 17, 19, 20? Is Replicator finding #17 (RAW on 19c) fixed in a newer Replicator?
5. Is the resilience ~35 s stop delay accepted, or planned for a fix?
6. Are the 10 unproven application statements expected to be handled by AI in real engagements, and who owns the 3 application-change items?
7. Is the demo host still holding the e2e tasks and staging databases, and should they be cleaned up?
8. Which repo is authoritative going forward (A keeps the history and tags; B is a squashed public copy) (Q3)?
9. Is the "Each step asks before it runs" message in cut-over intended to match the code?
10. Are there known issues tracked elsewhere (issue tracker, Slack) that never made it into the docs, given there are no TODO markers in code?

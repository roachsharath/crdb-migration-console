# Discrepancies

Purpose: every place where a document (in the repos, in `reference/`, or the handover brief) disagrees with the
code, where two documents disagree with each other, and every difference between repo A and repo B. Each row says
which side is right according to the code, or [unknown].

- Date: 2026-12-02 (D31-D33 and B1 updated 2026-12-03)
- Sources: the other files in `docs/maintainer/` (each row cites the underlying file:line); `reference/HANDOVER-BRIEF.md`;
  STRATA-14 and STRATA-20 text exports; `diff -rq` of A `master` and B `main` working trees (excluding `.git`,
  `reference/`, `docs/maintainer/`), with per-file diffs read after masking account numbers, domains and ids.
- Not read: the Executor Service Contract and its OpenAPI file in full (see README).
- Conventions: see QUESTIONS-FOR-KT.md. "Code says" is what runs today.

## 1. Documents vs code

| # | Document claim | Code says | Right side | Evidence |
|---|---|---|---|---|
| D1 | Cutover "asks before each of its steps" (STRATA-14 s2, s7.2, s8); mm prints "Each step asks before it runs" | One `confirm()` at step 1; steps 2-6 run unasked | Code (message is wrong) | `bin/mm:1430-1431`; MM-COMMANDS s2 |
| D2 | Known prompts are offline load and cutover (STRATA-14 s2) | Six prompts: prepare, offline load, load truncate, replicate start with `--scn`, cutover, retire | Code | `bin/mm:815,995,1001,1217,1431,1550` |
| D3 | "Override records approver" (STRATA-14 s2; STRATA-20 s4 #1) | Only `blueprint.py --override` records it; mm never passes it, nor `--owner`/`--by` | Code | `blueprint.py:92-104`; `bin/mm:148-154` |
| D4 | "Only variable names are written to files" (STRATA-14 s2) | `.mm.env` holds full URLs with passwords; failback key and token files | Code | `bin/mm:507-516,1772-1778`; `server.py:1828-1845` |
| D5 | Retire "asks before cleanup" (STRATA-14 s7.2) | Asks only to mark retired; cleanup is a DBA script mm never runs | Code | `bin/mm:1529-1553` |
| D6 | Console "version 0.3.2" (brief App. A; STRATA-20 s4 #13) | No version in code; read from `VERSION` written by the image build from the git tag; latest tag in A is v0.4.3 | Code; 0.3.2 was the tag deployed on 2026-11-04 | `server.py:67-70`; `Containerfile.app:62-63`; HISTORY |
| D7 | Toolbox "pins MOLT 1.4.3, Replicator 1.5.0 ... reasons in Containerfile" (brief App. A) | Only `cockroachdb/molt:oracle-1.4.3` and `cockroach:v26.2.5` are pinned; Replicator comes from inside the MOLT image; 1.5.0 appears only in `MOLT-FINDINGS.md:36` | Code; Replicator version is implied, not pinned | `Containerfile:13-14,36`; `Containerfile.app:19-20` |
| D8 | Extension list includes `proof` (brief App. A); STRATA-20 cites `ext/proof` for application proof | `ext/proof.js` only; no `proof.py`, no proof routes | Code | `git ls-files tools/console/ext` |
| D9 | "Private image ghcr.io/cockroachlabs/migration-console" (STRATA-20 s4 #16) | True for A. B's CI publishes the public `ghcr.io/roachsharath/crdb-migration-console`, and B's docs default to it | Both, per repo | `image.yml:2-3,21` in A and B |
| D10 | `Containerfile:7-10` and MOLT-FINDINGS #3: MOLT images contain no Oracle Instant Client | `Containerfile.app:36-41` copies Instant Client 21 Basic Lite libraries **from** the MOLT image (and comments that the MOLT image ships them) | [unknown]: may differ between MOLT 1.4.1 and 1.4.3; the app-image build `ldd` check passes in CI per its design | CAPABILITY-LEDGER F3 |
| D11 | MOLT-FINDINGS #11: checkpoint read from `_replicator._oracle_checkpoint` | `_repl_<task>.public._oracle_checkpoint` | Code (doc predates per-task staging) | `bin/mm:1186,1257,1071-1074` |
| D12 | MOLT-FINDINGS #12: `mm convert` passes `--db <target>_mm_convert` | `--db _conv_<task>` | Code | `bin/mm:677-680` |
| D13 | MOLT-FINDINGS:32: after the DATE fixes "19c/21c not re-run yet" | `A:lab/oracle/E2E-v0.3.md` reports a 2026-11-04 run on RDS 19c with every DATE column identical | E2E record is later; 21c re-run [unknown] | KNOWN-ISSUES s2.1 |
| D14 | `ORACLE-QUICKSTART.md:10-12,119` and `collectors/oracle/README.md:3`: validated on 23ai only | `MOLT-FINDINGS.md:34`, `DEPLOY.md:197-202` and the E2E record: also RDS 19c SE2 and 21c XE | Later docs; quickstart and collector README are stale | [read] |
| D15 | `ORACLE-QUICKSTART.md:120`: failback "not yet a button or lab-tested" | `mm failback` (6 actions) and `ext/failback` with a console tab exist; finding #19 came from testing it | Code | `bin/mm:1729-1906`; `ext/failback.py:102-104` |
| D16 | `server.py:17` docstring: endpoints "can't be added or edited except by the admin" in sandbox mode | Any sandbox user can add, edit, test and delete their own endpoints | Code | API-ROUTES s6 #1 |
| D17 | `server.py:18`: "one online replication runs at a time" | One per source schema and source | Code | `server.py:268-282,1886-1892` |
| D18 | `server.py:11-12` and console README: passwords only in `endpoints.json` and `.mm.env` | Also `sandbox.json`, `ai.json` (API key), process environment | Code | API-ROUTES s6 #6 |
| D19 | Console README: "cross-origin POSTs refused", "8-hour session" | Origin-less POSTs pass; setup/login/logout unchecked; session slides on every request | Code | `server.py:1373-1375,1358-1364`; API-ROUTES s6 #7-8 |
| D20 | `server.py:18`: "users see only their own tasks" | `/api/jobs/<id>` has no owner check | Code | `server.py:2026-2029` |
| D21 | `ext/README.md:20-22`: extensions edit nothing outside their files; state in `HOME/x-<feature>/`; every handler checks access | `brand.py` relies on hook lines in `server.py:1365-1370` and replaces `SSO_USER`; keeps state in one file; some handlers rely on sign-in alone | Code | API-ROUTES s6 #10-11 |
| D22 | `DEPLOY.md:146`: "The admin adds users" | No route creates users; local mode has the first admin only (plus SSO); sandbox has self sign-up with invite | Code | API-ROUTES s1 "Roles" |
| D23 | `DEPLOY.md:163`, README: AI "off by default" | `ai_cfg()` defaults to provider `anthropic` when the server environment has `ANTHROPIC_API_KEY` (DEPLOY lists that variable as a setting) | Both, conditionally | `server.py:936-937` |
| D24 | Blueprint schema decision key `D1_downtime_tolerance` with options `zero/minutes/hours/window` | `mm decide` writes `decisions.D1_downtime.chosen = offline\|online`, a new key | Code works, schema not followed | `bin/mm:655`; `schema.yaml:141-147` |
| D25 | `mm start` writes `downtime_tolerance_min` to `intake.yaml` and imports it | `import-intake` reads `downtime_tolerance`, so the downtime value never reaches the Blueprint | Code bug [inferred] | `bin/mm:503-506`; `blueprint.py:119` |
| D26 | STRATA-20 s4 #3 "Five findings are silent data loss" | MOLT-FINDINGS labels only #13-15 as silent; five-item set inferred as #9, #13, #15, #17, #19 | [unknown] | CAPABILITY-LEDGER s3 |
| D27 | `tools/aws-demo-publish.sh:3` "run `~/migration-console/tools/...`" (B) | The systemd unit it writes and `tools/aws-demo.sh:54-61` use `~/Migration-Method` on the host | Host path is `~/Migration-Method` [inferred]; B's rename touched only comments | `tools/aws-demo-publish.sh:65` |
| D28 | `assess/e2e/*/assessment.{md,json}` golden outputs | Current `assess.py` output differs (sizing and rule text) | Code; goldens stale | TESTS-BASELINE s3.4 |
| D29 | `image.yml:2` tags `:sha-<short>` | `MM_VERSION` inside the image is `sha-<full sha>` for branch builds, so the console shows a different string than the tag | Both; cosmetic | `image.yml:45,56` |
| D30 | STRATA-14 s16 asks if `mm doctor` is read-only, implying a preflight without connections | `doctor` connects to Oracle and CockroachDB when URLs are set | Code | `bin/mm:2169-2211` |
| D31 | STRATA-02 s11: the Blueprint renderer maps endpoints to `execution_config` `url_env` names, and `secret_ref env:` maps to `url_env` | mm never reads `execution_config`; it reads the fixed names `MM_SOURCE_URL`, `MM_TARGET_URL`, `MM_SOURCE_CDB_URL`, `MM_COLLECT_URL`, `MM_FAILBACK_URL`, `MM_APP_SOURCE_URL`. The schema defaults (`TARGET_URL`, `SOURCE_URL`) also differ from the names `blueprint.py init` writes (`MM_TARGET_URL`, `MM_SOURCE_URL`) | Code | `bin/mm` (no `execution_config` use); `schema.yaml:261,263`; `blueprint.py:70-71` |
| D32 | STRATA-02 s11, STRATA-17 s10: validate rendered and returned `blueprint.yaml` against `blueprint.schema.yaml` | The schema file is a template with defaults, not a validator, and no validator exists. Files mm has run contain `decisions.D1_downtime` (D24), which a strict validator would reject | Code; Strata needs its own tolerant validator [inferred] | `blueprint.py:32-40`; `bin/mm:655` |
| D33 | STRATA-18 (D-20 update) and STRATA-20 s7, s15: Level 1.5 and Level 2 are console extensions built in this repository | Owner direction of 2026-12-03: integration happens outside this repository, ideally with no code change here | Direction is newer; the documents need updating | STRATA-INTEGRATION-NOTES s4 |
| D34 | DEPLOY.md:99, README.md:269 and collectors/oracle/README.md:11: Oracle "12.1 or later" is supported (the driver's floor); collectors/oracle/README.md:5: "12.2/18c mostly work" | Rule R-ORA-141 marks every version starting with 11 or 12 as a blocker; its fix says Fetch supports 19c EE and 21c XE | Unclear: the driver floor and the supported floor differ, and the docs state only the first | `assess/rules.yaml:1369-1373`; CUSTOMER-DEPLOYMENT s2.4 |
| D35 | DEPLOY.md:129: the target needs "a CockroachDB SQL user that can create the target schema" | mm creates and drops the databases `_conv_<task>`, `_check_<task>` and `_repl_<task>`; failback also sets a cluster setting and creates a changefeed | Code (the doc understates the privileges) | `bin/mm:677-681, 695-704, 1073, 1763, 1805`; CUSTOMER-DEPLOYMENT s2.5 |
| D36 | Rule R-ALL-170: a Cloud target without a staging bucket is a blocker ("Cloud clusters cannot read --local-path file servers") | mm always runs Fetch with `--direct-copy`, which needs no bucket | Unclear: the rule may describe a load mode mm does not use | `assess/rules.yaml:1598-1608`; `bin/mm:835`; CUSTOMER-DEPLOYMENT s2.5 |

## 2. The handover brief vs what was found

| # | Brief says | Found | Evidence |
|---|---|---|---|
| B1 | "Known from a file-hash comparison on 2026-12-03" | That date is later than the date the brief and these documents carry (2026-12-02), and the brief file was last modified on 2026-12-02. Re-checked on 2026-12-03: the A vs B differences in section 3 still hold | `reference/HANDOVER-BRIEF.md:17` |
| B2 | Differences listed: README, DEPLOY, ORACLE-QUICKSTART, PLAN-docker-sizing-scn, .env.example, compose.yaml, Containerfile.app, deploy and aws-demo scripts, image.yml, SKILL.md, collectors/README.md, EXAMPLE-blueprint-postgres.md, "assess/e2e fixtures" | Confirmed, plus `.gitignore` (B's `reference/` line). "assess/e2e fixtures" is one file: `assess/e2e/postgresql/collector-output.json`. Two A-only docs confirmed | section 3 |
| B3 | "All code files are identical" | Confirmed for Python, shell logic and SQL; the shell scripts and `Containerfile.app` differ only in defaults, comments and the key path | section 3 |

## 3. Repo A vs repo B (every differing file)

B was created as one squashed commit of A at v0.4.3 with personal identifiers removed (HISTORY s8). A's two later
commits (PR #7) were re-applied to B. Current differences:

| File | Difference | Kind |
|---|---|---|
| `.env.example` | Image default and comment: A private cockroachlabs image; B public roachsharath image | image name, wording |
| `.github/workflows/image.yml` | `IMAGE` and header comment (A private, B public) | image name |
| `.gitignore` | B ignores `reference/` (user's handover commit faa7f51) | handover |
| `DEPLOY.md` | Image name throughout; B drops the private-image sign-in requirement (B:f42e3e8) | image name, wording |
| `README.md` | B:f42e3e8 rewrote deployment guide and security checklist | B-only content |
| `ORACLE-QUICKSTART.md` | Paths `~/Desktop/Migration-Method` (A) vs `~/migration-console` (B) | paths |
| `PLAN-docker-sizing-scn.md` | Same path change | paths |
| `skill/SKILL.md` | Same path change | paths |
| `collectors/README.md` | A points at `One-Click-Migration-Method-Plan.md` s4.3; B at each collector's README | link (A-only doc) |
| `blueprint/EXAMPLE-blueprint-postgres.md` | Owner and updater name replaced by `<EA name>` in B | personal name |
| `assess/e2e/postgresql/collector-output.json` | `collected_by` and object owners: a personal user name in A, `mm_user` in B | personal name |
| `compose.yaml` | Image default | image name |
| `tools/container/Containerfile.app` | Comment's `docker run` image | image name |
| `tools/deploy.sh` | Image default; GHCR credential comment wording | image name, wording |
| `tools/aws-demo.sh` | A: AWS account number in a comment, personal key file, key-pair and SG description names (`A:tools/aws-demo.sh:13,16,34,67,69`); B: `MM_DEMO_KEY`, generic names | personal identifiers |
| `tools/aws-demo-publish.sh` | Path comment; personal key file; CloudFront caller reference and comment naming the owner (A) | personal identifiers |
| `tools/aws-demo-container.sh` | Personal key file (A) vs `MM_DEMO_KEY`; image default | personal identifiers, image name |
| `One-Click-Migration-Method-Plan.md` | A only | removed in B |
| `lab/oracle/E2E-v0.3.md` | A only (the v0.3 end-to-end record cited by KNOWN-ISSUES) | removed in B |

Not in the working trees: tags (A only), the `origin/sqlserver-source` branch and 8 merged branches (A only), and
all history before v0.4.3 (A only) (HISTORY s8).

## Needs confirmation from KT

- Which side is intended for D1 (message or behaviour), D24-D25 (decision and downtime keys) and D10 (Oracle client in the MOLT image).
- Whether the stale docs (D13-D15, D28) should be fixed in A, B or both, and how fixes flow between the repos (Q3).
- The five silent data-loss items (D26, Q20).
- The source of the brief's "2026-12-03" hash comparison (B1).
- The demo host's checkout path (D27).

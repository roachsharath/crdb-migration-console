# History

Purpose: what the git history of both repositories says. It covers the milestones and releases, who changed what
and where, the most significant changes and their stated reasons, and the fixes that reveal fragile areas. It also
covers how repo A and repo B diverged, and every security-relevant change.

- Date: 2026-12-02
- Sources read: `git log`, `git shortlog`, `git log --numstat`, `git tag` and the annotated tag messages, and the
  commit messages of every commit on every branch of repo A (cockroachlabs/migration-console, 61 commits on master,
  9 remote branches, 8 tags) and repo B (roachsharath/crdb-migration-console, 4 commits on main plus one by
  Lee Long on `docs/handover`). Tree and patch comparisons between A and B (`git diff`, `git patch-id`, `diff -r`).
  `public_ep` in `tools/console/server.py`, to check the v0.3.1 fix.
  A-only docs `lab/oracle/E2E-v0.3.md` and `One-Click-Migration-Method-Plan.md`.
- Not read: GitHub pull-request pages, reviews and comments, releases and package history (no network).
  The PR numbers below come from merge-commit subjects only.
- Conventions: see QUESTIONS-FOR-KT.md. Shas are repo A unless written `B:<sha>`.

## 1. Timeline

| Date | Event | Evidence |
|---|---|---|
| 2026-09-23 | Needs analysis and proposed method drafted (author Sharath Kampili, reviewer "Leo", status "awaiting approval") | `A:One-Click-Migration-Method-Plan.md:3` [read] |
| 2026-09-24 | First commit: Migration Method v0.1. Blueprint, intake, collectors for five engines, 126 assessment rules, recipes, the migrate skill. PG and CRDB collectors run live; MySQL, Oracle and SQL Server syntax-reviewed only | [history 52efbcf] |
| 2026-09-24 | Two same-day corrections to the PostgreSQL extension-type recipe from the "kampilis-apg" Aurora reference run | [history d67f4ee, da5bab0] |
| 2026-09-24 to 2026-11-03 | No commits for six weeks. The Oracle console, mm CLI and lab were built outside git during this time | [history 87b502a] message: "Brings the untracked product under version control" [inferred: no history exists for that work] |
| 2026-10-22 | MOLT and Replicator findings recorded from the Oracle lab (20 items; verification notes dated 2026-10-29, 10-30 and 11-02) | `lab/oracle/MOLT-FINDINGS.md:1,21,22,32,34` [read] |
| 2026-11-02, 11-03 | Rehearsals 5 and 6 of the demo | `A:lab/oracle/E2E-v0.3.md:52-53` [read] |
| 2026-11-03 | Snapshot commit of `bin/mm`, the console, toolbox, app, convert and labs (129 files, +15,769). CDC starting point, background Replicator, sizing, app image, compose, deploy.sh and CI follow the same day. PR #1 merged; tag **v0.2** | [history 87b502a .. c4941bf]; tag v0.2 -> c4941bf |
| 2026-11-04 | osql (thin-mode SQL*Plus replacement); the app image drops its Instant Client download; tag **v0.3** | [history 89eed0c, b85fc68, d4e00d8]; tag v0.3 -> 23a901e |
| 2026-11-04 | End-to-end run on the CloudFront demo (RDS 19c, 10,804,048 rows). Three defects found and fixed; tags **v0.3.1** (endpoint credential exposure, row views) and **v0.3.2** (verify log volume) | `A:lab/oracle/E2E-v0.3.md:8-13,62-72` [read]; tags v0.3.1 -> bd89d4a, v0.3.2 -> d441f73 |
| 2026-11-04 to 11-06 | Rule-based PL/SQL converter by Sai (PR #3, #4); tag **v0.4** | [history 274e3b2, b62a9b9, 0bbc6b7, a55f551]; tag v0.4 -> fcb7015 |
| 2026-11-06 | PL/SQL proofs with an application login, report section, `dba_arguments` fix (PR #5); tag **v0.4.1**. Scratch node started before PL/SQL runs (PR #6); tag **v0.4.2** | tags v0.4.1 -> 977db91, v0.4.2 -> d04f7cb |
| 2026-11-12 | Repository and image renamed from migration-method to migration-console; tag **v0.4.3** (last tag) | [history ab5d580]; tag v0.4.3 -> ab5d580 |
| 2026-11-20 to 11-21 | Sai builds the SQL Server source engine on branch `sqlserver-source` (14 commits, about +18,800 lines). **Not merged** | [history 8a7ff64 .. ee58e66] |
| 2026-11-20 | `.mm.env` inline-comment parsing fix (PR #7), merged 2026-11-26; untagged | [history 3622758, 83e5755] |
| 2026-11-26 | Repo B created as "Initial public release" (a single squashed commit); the PR #7 fix is re-applied two minutes later | [history B:91cf034, B:ee351d6] |
| 2026-12-01 | Repo B: README rewritten as a deployment guide; "image is private" wording removed (B PR #1) | [history B:f42e3e8, B:7946ffb] |
| 2026-12-02 | Repo B: branch `docs/handover` with `reference/` ignored (Lee Long), pushed to B's origin | [history B:faa7f51] |

## 2. Releases and tags

| Tag | Repo | Commit | Tagger, date | Annotated message | Image |
|---|---|---|---|---|---|
| v0.2 | A | c4941bf | sharathkampili, 2026-11-03 | Oracle console, CDC starting point, sizing, one-command Docker deploy | Built by CI on `v*` tags (`.github/workflows/image.yml:9`) [read]; published images [unknown] |
| v0.3 | A | 23a901e | same, 2026-11-04 | no Oracle Instant Client download (python-oracledb thin via osql) | as above |
| v0.3.1 | A | bd89d4a | same, 2026-11-04 | e2e fixes (no collector URL in /api/endpoints; same rows in both table views) | "Both image builds succeeded" (`A:lab/oracle/E2E-v0.3.md:72`) [read] |
| v0.3.2 | A | d441f73 | same, 2026-11-04 | compact MOLT Verify logs | same; the demo console ran v0.3.2 (`A:lab/oracle/E2E-v0.3.md:13,76`) [read] |
| v0.4 | A | fcb7015 | same, 2026-11-06 | rule-based PL/SQL converter (SaiKiran, #3, #4) on top of v0.3.2 | [unknown] |
| v0.4.1 | A | 977db91 | same, 2026-11-06 | PL/SQL proofs with an application login, PL/SQL in the report, dba_arguments fix | [unknown] |
| v0.4.2 | A | d04f7cb | same, 2026-11-06 | PL/SQL runs start the built-in CockroachDB | [unknown] |
| v0.4.3 | A | ab5d580 | same, 2026-11-12 | repository and image renamed to migration-console | [unknown] |
| (none) | B | - | - | B has no tags; every push to main publishes `:latest` and `:sha-<short>` to the roachsharath package | `.github/workflows/image.yml:7-9,43-45` [read] |

Observations:

- All tags are annotated and created by one person [history]. No release notes beyond the tag message are in either
  repo [read: file list].
- Master in A is one commit (PR #7) past the last tag, so the `.mm.env` fix exists only in `:latest` and `:sha-*`
  images, not in a version tag [history 83e5755; inferred from `image.yml:43-45`].
- The console reports the version from a VERSION file written at image build (the tag name, or `sha-<sha>`), else
  `dev` (`tools/console/server.py:67-70`, `tools/container/Containerfile.app:58-60`, `image.yml:56`) [read].
  The "0.3.2" in STRATA-20 is the version deployed on 2026-11-04, not a constant in code [inferred].

## 3. Commits per author

| Author identity | A master (non-merge + merge) | A all refs | B | What | Evidence |
|---|---|---|---|---|---|
| sharathkampili | 45 | 45 | 1 (B:f42e3e8) | Nearly all product code since 2026-11-03 | [history] |
| Sharath Kampili | 4 | 4 | 1 (B:91cf034) | v0.1 commits on 2026-09-24; the B snapshot | [history] |
| roachsharath | 6 merges | 6 | 1 merge (B PR #1) | Merged PR #1, #4, #5, #6, #7 and the v0.2 merge in A | [history] |
| Sai Kiran Kshatriya | 5 | 19 | 1 (B:ee351d6) | PL/SQL converter and docs, `.mm.env` fix, SQL Server branch (14) | [history] |
| saikirankshatriyacrdb | 1 merge | 1 | 0 | Merged his own PR #3 | [history a07d538] |
| Lee Long | 0 | 0 | 1 (B:faa7f51) | Handover branch | [history] |
| roachdev-claude (co-author trailer) | on 47 of the 61 commits | - | on B:91cf034 and B:f42e3e8 | AI-assisted commits | [history] |

Sharath's three identities together account for 55 of the 61 commits on A master [history].

## 4. Churn by area (A master, non-merge commits)

| Directory | Lines added | Lines removed | Commits touching | Main authors |
|---|---|---|---|---|
| assess | 17,984 | 2,811 | 12 | Sharath (rules, normalizer, sizing) |
| tools (console, container, deploy, tests) | 8,545 | 104 | 25 | Sharath; Sai 493 lines (tests, PL/SQL tab) |
| collectors | 5,990 | 62 | 5 | Sharath |
| app (PL/SQL, proof, tune, AI) | 5,458 | 42 | 6 | Sharath 3,086; Sai 2,414 |
| bin (mm, osql) | 3,579 | 68 | 11 | Sharath; Sai 19 |
| lab | 2,317 | 22 | 8 | Sharath |
| blueprint | 1,374 | 2 | 3 | Sharath |
| recipes | 1,351 | 8 | 5 | Sharath |
| root docs and config | 980 | 22 | 12 | Sharath |
| convert, intake, docs, skill, .github | 353 / 238 / 192 / 168 / 68 | small | 1 to 3 each | Sharath; docs by Sai |

The unmerged `sqlserver-source` branch adds churn mostly in `tools` (7,004 lines), a new `sqlserver/` package (6,638),
`lab` (2,880) and `docs` (1,616) [history].

## 5. Files changed most often (A master, non-merge)

| File | Commits | Note |
|---|---|---|
| `tools/console/server.py` | 11 | Single-file server, about 121 KB [read] |
| `bin/mm` | 9 | Single-file CLI, about 137 KB [read] |
| `tools/console/index.html` | 6 | Single-file UI, about 134 KB [read] |
| `tools/deploy.sh`, `assess/sizing.py`, `assess/rules.yaml`, `ORACLE-QUICKSTART.md` | 5 each | |
| `tools/container/Containerfile.app`, `lab/oracle/lab.sh`, `assess/rules.json`, `app/plsql.py`, `DEPLOY.md` | 4 each | `rules.yaml` and `rules.json` change together [inferred: two formats of one rule set] |

The real change frequency of `bin/mm` and `server.py` before 2026-11-03 is not recorded (section 1) [history 87b502a].

## 6. The 15 most significant changes

| # | Commit | Size | What and why (from the message) |
|---|---|---|---|
| 1 | 52efbcf | 194 files, +23,364 | Method v0.1: "one Blueprint, one button per phase": plan, intake, collectors for five engines, 126 rules, normalizer, recipes, migrate skill [history] |
| 2 | 87b502a | 129 files, +15,769 | Snapshot of `bin/mm`, the console, toolbox, app conversion, convert and labs, which had been untracked, before the container, SCN and sizing work [history] |
| 3 | 13884af | 6 files, +223 | `mm replicate start --scn/--scn-time` and `mm scn check`, because MOLT Fetch cannot load as of a chosen SCN (finding #20). The choice is recorded as `scn_choice` in `mm-state.json` [history] |
| 4 | cddea76 | +186 | Replicator as a detached process with `run/<name>.pid` and `logs/<name>.log` when tools run natively (app image), with pid-reuse checks [history] |
| 5 | a244250 + dc59168 | +356 | App image: console, mm and every tool in one container (uid 10001, `/data`). The console gains a scratch CockroachDB, admin bootstrap from environment variables, persistent `jobs.json`, replication resume, and `ANTHROPIC_API_KEY` from the environment [history] |
| 6 | f18704b, 975b58f, 25ea99d | +553 | Sizing from collector output with the math shown, `mm size`, console Sizing tab and hand-off files [history] |
| 7 | 98b95d3 | +238 | `tools/deploy.sh` for AWS, GCP and Azure behind Caddy, admitting only the caller's IP [history] |
| 8 | 89eed0c, b85fc68, d4e00d8 | +1,416 | osql on python-oracledb thin mode replaces SQL*Plus. The app image stops downloading Instant Client (1.19 GB to 859 MB). MOLT uses the libraries from its own image [history] |
| 9 | 02a99c0 | 3 lines | **Security**: `/api/endpoints` returned a shared source's `collect_url` with the read-only `MM_COLLECT` password to every signed-in user. `public_ep` now also drops `collect_url` and `app_password` (v0.3.1) [history] |
| 10 | d441f73 | small | MOLT Verify logged one line per DATE row, twice; one run used 5.8 GB and filled the demo disk to 91%. Verify now uses `--log-file stdout` and keeps the first 1,000 per-row lines plus a count (v0.3.2) [history] |
| 11 | 274e3b2, b62a9b9, 0bbc6b7 | +2,840 | Rule-based Oracle PL/SQL to PL/pgSQL translator that re-implements ora2pg behaviour ("not code: ora2pg is GPLv3"). Rules run before AI; 141 checks verified on CockroachDB v26.2.8 [history] |
| 12 | 7cbf485 + 09d0824 + 7db1bc5 | +~200 | PL/SQL could never be proven as the migration user. Arguments are now read from `dba_arguments`, an application login is stored as `MM_APP_SOURCE_URL` in `.mm.env`, and proofs say "no application login" when it is missing [history] |
| 13 | ab5d580 | rename | Repo and image renamed to migration-console; old images kept for rollback (v0.4.3) [history] |
| 14 | 3622758 | +89 | `.mm.env` template lines with inline comments produced junk URLs (passed to MOLT as `--source-cdb`). `env_line()` is now shared by `load_env` and the console. Adds `tools/test_mm_env.py` [history] |
| 15 | 8a7ff64 .. 41771dc (unmerged) | 104 files, +18,769 | SQL Server source engine via native CDC and Change Tracking, plus console support. Also includes the atomic-write fix for `blueprint.yaml` and `mm-state.json`: 3 of 225 concurrent reads failed before the fix [history] |

## 7. Reverts and fixes that reveal fragile areas

No commit in either repo is a revert [history: `git log --all --grep=revert` is empty].

| Area | Evidence | What it suggests |
|---|---|---|
| deploy.sh image shipping and teardown | Three follow-ups on the same day: b6d9ec1 (token in user data readable by anyone who can describe the VM), ee8268a (wrong runtime picked), 08340f8 (`--destroy` exited silently without a terminal) [history] | Paths that are hard to test without real clouds [inferred] |
| MOLT's Oracle client loading in the app image | d4e00d8 removed Instant Client; ea537a8 had to set `LD_LIBRARY_PATH` because MOLT 1.4.3 fails without it ("any value works; found by testing") [history] | A behaviour learned empirically, with no upstream reference; a MOLT bump could change it [inferred] |
| Credential redaction in API responses | 02a99c0 added two keys to a denylist in `public_ep` (`tools/console/server.py:482-487`) [read] | Any new credential-bearing endpoint field leaks unless it is added to the list [inferred] |
| Verify output volume | d441f73 [history] | Depends on MOLT's logging and finding #13 [inferred] |
| Console extension runner vs core job runner | 27cbb95: PL/SQL runs bypassed `_launch`, so the scratch node was not started after a restart [history] | Extensions duplicate core job behaviour [inferred] |
| PL/SQL dictionary access | 09d0824 (`all_arguments` empty for the migration user), 7db1bc5 [history] | Results depend on the source user's grants [inferred] |
| `.mm.env` parsing | 3622758: the same regex lived in mm and in the console (`env_display`, `env_value`) [history] | Duplicated logic between `bin/mm` and `server.py` [inferred] |
| State file writes | 41771dc (unmerged): non-atomic writes of `blueprint.yaml` and `mm-state.json` gave the console empty or half-written reads [history] | **Still present on master** [inferred from the branch being unmerged] |
| Origin check vs health check | ffd0f5f: `/api/health` had to answer before the origin check inside the container [history] | Request-gating order is subtle [inferred] |
| ccloud command generation | 63ba602: ccloud 0.8.23 rejects two flags together [history] | Generated commands depend on the ccloud version [inferred] |
| PostgreSQL extension-type recipe | d67f4ee corrected 30 minutes later by da5bab0 ("MOLT Fetch cannot read views") [history] | Recipe steps verified only by a reference run [inferred] |

## 8. Divergence between repo A and repo B

| Question | Answer | Evidence |
|---|---|---|
| How was B created? | One parentless commit B:91cf034 (308 files) whose tree equals A's ab5d580 (tag v0.4.3) except for 18 files: 16 edited and 2 removed (`One-Click-Migration-Method-Plan.md`, `lab/oracle/E2E-v0.3.md`). A's 52 commits up to v0.4.3 were squashed; no history or tags carried over | `git diff --stat ab5d580 91cf034` [history] |
| What do the 16 edits do? | (a) Image name `ghcr.io/cockroachlabs/migration-console` to `ghcr.io/roachsharath/crdb-migration-console`. (b) "private image" to "public image" wording (completed in B:f42e3e8). (c) `~/Desktop/Migration-Method` to `~/migration-console` paths. (d) Personal identifiers removed: AWS account number, personal SSH key name, owner tags and CloudFront comments, personal security-group descriptions, personal names in the example blueprint and the PostgreSQL e2e fixture (owner names replaced with `mm_user`). (e) Docs that pointed at the One-Click plan point at the Blueprint template, the skill and the collector READMEs. (f) The demo key path becomes `MM_DEMO_KEY` (B only) | redacted diff of the trees [history B:91cf034]; see DISCREPANCIES for each file |
| Commits in B not in A | B:f42e3e8 (README deployment guide, security checklist; private-image wording removed from DEPLOY.md, .env.example, image.yml and deploy.sh) and its merge B:7946ffb; B:faa7f51 (handover branch) | [history] |
| Commits in A not in B | Everything before ab5d580 exists in B only as a squash. PR #7 (3622758) was re-applied as B:ee351d6 (identical patch-id 9932df9...). All 14 `sqlserver-source` commits and the other remote branches exist only in A | `git patch-id` [history] |
| Code identical? | Yes for every code file at the current heads. The working-tree difference is 17 files plus the 2 A-only docs: the 16 edited files, plus README.md (also changed by B:f42e3e8) and `.gitignore` (B's `reference/` line). Code-bearing files among them are the deploy and aws-demo scripts and `Containerfile.app`, where only the image name, comments and the key path differ | `diff -rq` [history] |
| Tags and releases | A: v0.2 to v0.4.3. B: none | [history] |
| Branches | A: master plus 9 remote branches, 8 of them fully merged and `sqlserver-source` 14 ahead and 2 behind. B: main, `docs/deploy-readme` (merged), `docs/handover` | [history] |

## 9. Security-relevant history

| Commit | Change | Status now |
|---|---|---|
| 02a99c0 (v0.3.1) | `/api/endpoints` exposed shared sources' `collect_url` (with the `MM_COLLECT` password) to every signed-in user; `public_ep` now drops `collect_url` and `app_password` | Fix present: `tools/console/server.py:482-487` strips `password`, `ca_pem`, `ca_file`, `owner`, `collect_url`, `app_password` [read]. The rotation the E2E record asks for is [unknown] (`A:lab/oracle/E2E-v0.3.md:64`). Full route check in API-ROUTES |
| b6d9ec1 | `GHCR_TOKEN` in VM user data is readable by anyone who can describe the instance; `--ship-image` avoids putting it there | The token and the admin password still travel in user data when set (`tools/deploy.sh:23`, `tools/cloud-init.yaml:10-19`) [read] |
| ffd0f5f | Demo container: `/api/health` answers before the origin-secret check; "It only returns the version" | `tools/console/server.py:1403-1404` [read] |
| dc59168 | `GET /api/health` without sign-in; admin bootstrap from `MM_ADMIN_EMAIL`/`MM_ADMIN_PASSWORD`; `ANTHROPIC_API_KEY` taken from the environment | [history]; review in SECURITY-REVIEW |
| 7cbf485 | The application login password is written to `.mm.env`; GET task returns only `app_login`/`app_login_user`, "never the password" | [history]; verify in API-ROUTES |
| B:91cf034 | Personal and account identifiers removed for the public release | Still present in A [history] |
| 41771dc (unmerged) | Atomic state writes (an integrity fix, not a security fix) | Not on master [history] |

## Needs confirmation from KT

- Whether development history from before 2026-11-03 exists anywhere (Q58), and the reasons and order behind the workarounds.
- Which images were actually published for each tag, and what the demo host runs now (Q36, Q37).
- The status of the `sqlserver-source` branch and whether it is PR #8; whether PR #2 existed (Q40).
- Whether the `MM_COLLECT` password was rotated after 02a99c0 (Q8).
- That repo B is meant to be a public mirror, and how fixes should flow between A and B from now on (Q3).

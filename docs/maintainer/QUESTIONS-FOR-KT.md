# Questions for the knowledge-transfer session

Purpose: questions that only Sharath Kampili or SaiKiran (Sai) Kshatriya can answer before Sharath's last day (2026-12-04).
They cover what the code and the git history do not explain. Each question names the file, line or commit that prompted
it and carries an evidence label.

- Date: 2026-12-02
- Sources read: both repositories' git history (all branches and tags). In repo B (identical code to repo A):
  `bin/mm` (header, `confirm()`, `main()`, `cmd_cutover`, `cmd_auto`, `cmd_next`), `tools/console/server.py`
  (header, settings, job launcher, SSO hook, shared-source setup), `tools/console/index.html` (confirmation modals),
  `blueprint/blueprint.py` (constants and `set-phase`), `app/aiconvert.py` (`config`), the container files,
  `compose.yaml`, `.github/workflows/image.yml`, the deploy, package, install and aws-demo scripts, `lab/oracle/rds.sh`
  and `lab/oracle/MOLT-FINDINGS.md`. A-only: `lab/oracle/E2E-v0.3.md` and `One-Click-Migration-Method-Plan.md`.
  The `origin/sqlserver-source` commit messages in A. Reference documents STRATA-14 and STRATA-20 (DRAFT v1.0, 2026-12-02).
- Not read: the bulk of `bin/mm`, `server.py` and `index.html`; the extensions; `app/`, `assess/`, `convert/` and
  `collectors/` code; the recipes; the unmerged `sqlserver-source` code. No GitHub web data (pull requests, settings,
  packages) was read, because this session has no network access.
  No secret file was opened (.env, .mm.env, endpoints.json, ~/.mm-console, ~/.mm-lab).

## Conventions used in every file in docs/maintainer/

- Repo A = cockroachlabs/migration-console (master). Repo B = roachsharath/crdb-migration-console (main).
  A path with no prefix exists with identical content in both repos. `A:` marks a path or content that exists only
  in A (or differs there).
- Labels: `[read file:line]` = seen in the file. `[history sha]` = from a commit (A shas unless marked B).
  `[inferred]` = my reasoning, not verified. `[unknown]` = not found.
- B is described as a public release [history B:91cf034]. B's root commit removed some internal identifiers that A
  still carries: an AWS account number, a personal SSH key name and personal resource tags [history B:91cf034 vs
  A:ab5d580]. These docs live in B, so they point at the A file and line for such identifiers instead of
  copying the values.

## Ask these first (if there is only an hour)

1. Q1, Q2, Q3: who owns the image registries and the repos after 2026-12-04, and which repo is canonical.
2. Q4 to Q8: the demo AWS account, the demo host, the RDS source and the secrets that only exist on a laptop.
3. Q16 to Q19: the confirmation and auto-approve behaviour of cutover, auto, prepare and post-cutover tuning.
4. Q20 to Q22: which findings are the silent data-loss set, and whether upstream tickets exist.
5. Q36, Q40: how a release is made, and the plan for the unmerged SQL Server branch.

## 1. Assets and access

| # | Question | Prompted by |
|---|---|---|
| Q1 | Who owns the GHCR package `ghcr.io/roachsharath/crdb-migration-console`, which B's defaults pull and B's CI pushes to? Is it public today, and what happens to it when Sharath's account loses org access? | B defaults: `compose.yaml:14`, `tools/deploy.sh:34`, `.env.example:4`, `.github/workflows/image.yml:21` [read]. "The GHCR image is public" [history B:f42e3e8] |
| Q2 | Who has admin on repo A and on the package `ghcr.io/cockroachlabs/migration-console`? Is the older package `ghcr.io/cockroachlabs/migration-method` still kept, and for how long? | Rename commit says old images "stay available for rollback" [history ab5d580]. The first CI pushed to `migration-method` [history 60c9ef0] |
| Q3 | Which repo is canonical for bug fixes: A, B or both? B was created on 2026-11-26 as a squash of A's v0.4.3 plus edits. B's README rewrite is not in A, and A's PR #7 was re-applied to B by hand. How should fixes flow between them? | B root `91cf034` = A `ab5d580` + 16 edited files − 2 docs; B `ee351d6` has the same patch-id as A `3622758`; B `f42e3e8` has no A counterpart [history] |
| Q4 | Which AWS account hosts the demo (CloudFront distribution, EC2 instance, security group, key pair, Elastic IP)? Who pays for it, and who will own it after 2026-12-04? | Account number in `A:tools/aws-demo.sh:13` (removed in B). Key name and owner tags in `A:tools/aws-demo-publish.sh:17,35-36,47` [read] |
| Q5 | How was the demo EC2 host created? `aws-demo.sh` assumes `~/.mm-lab/aws-demo.env` already exists and no script in either repo creates it. | `tools/aws-demo.sh:15-17` [read]; [unknown] creation script |
| Q6 | `aws-demo-publish.sh` sources `~/.mm-lab/aws-demo.secrets` for `ORIGIN_SECRET` and `INVITE`. Where else are these kept, who has them, and how are they rotated? | `tools/aws-demo-publish.sh:15,41,76` [read] |
| Q7 | Which account owns the Amazon RDS for Oracle 19c lab source (`rds-19c`)? Should it be kept, transferred or deleted? Where do its master credentials (`~/.mm-lab/rds.env`) live besides the laptop? | `lab/oracle/rds.sh:2,10,18` [read]; `A:lab/oracle/E2E-v0.3.md:5` [read] |
| Q8 | Was the read-only `MM_COLLECT` password rotated after the `/api/endpoints` exposure? The E2E record says "rotate ... with the planned rotation". | `A:lab/oracle/E2E-v0.3.md:64` [read]; fix `02a99c0` [history] |
| Q9 | The admin account `e2e-test` was written straight into `users.json` on the demo host, and its password is "only on the laptop". Does it still exist, and should it be removed? | `A:lab/oracle/E2E-v0.3.md:22,78` [read] |
| Q10 | Can the laptop-only material be moved into the repo or Drive with secrets removed? That covers the demo script (`~/Desktop/Migration-Foundation/demo-2026-11-04/DEMO-SCRIPT.md`), the demo kit output (`demo-2026-11-03/kit/out/app-inventory.json`) and the local prior-art files. | `A:lab/oracle/E2E-v0.3.md:3,28` [read]; `A:One-Click-Migration-Method-Plan.md:215-217` [read] |
| Q11 | Whose AWS account and SSO profile run the SQL Server lab EC2 instance named in the unmerged branch's design notes? Is it still running? | `A:origin/sqlserver-source:docs/superpowers/specs/2026-11-20-sqlserver-source-context.md:60` [history 7cc2e73] |
| Q12 | Which Anthropic API key, if any, is configured on the demo host (Settings > AI or `ANTHROPIC_API_KEY`), and who pays for it? Is the default model id `claude-opus-5-5` intended? | `tools/console/server.py:65`, `app/aiconvert.py:59-60,86` [read]; at E2E time "There was no ai.json" (`A:lab/oracle/E2E-v0.3.md:21`) [read] |
| Q13 | `aiconvert` falls back to a `claude -p` or `roachdev claude` command when one is on PATH. Which machines rely on this, and which credentials does it use there? | `app/aiconvert.py:61` [read] |
| Q14 | Which Slack channels matter: the one where the sandbox invite code is shared, and `#migration-assistant-feedback`? Please add Lee and Sai. | `tools/aws-demo-publish.sh:76`, `lab/oracle/MOLT-FINDINGS.md:5-6` [read] |
| Q15 | Has Legal reviewed Oracle Instant Client redistribution? The toolbox image downloads Instant Client unpinned. The public app image copies the Instant Client libraries from the MOLT image. `package.sh --with-image` ships the toolbox image to customers. | `tools/container/Containerfile:20,25-26`, `tools/container/Containerfile.app:4,37`, `tools/package.sh:8` [read]; STRATA-20 section 5.1 "Confirm with Legal" |

## 2. mm and MOLT workarounds

| # | Question | Prompted by |
|---|---|---|
| Q16 | `mm cutover` prints "Each step asks before it runs" but calls `confirm()` once (the write-freeze question). Everything after that runs unasked: drain, replicate stop, reloads, DATE repair, final verify, FKs and sequences, `tune --apply`. Is one confirmation the intended design? | `bin/mm:1430-1431` [read]. STRATA-14 section 2 says cutover "asks before each of its steps"; see DISCREPANCIES |
| Q17 | `mm auto` sets `MM_YES=1` in its own process before `load` and never unsets it. A later "truncate those tables and reload?" therefore auto-answers yes. Intended? | `bin/mm:2122` sets it; `bin/mm:1001` is the prompt [read] |
| Q18 | The console always sends `confirmed=true` for `prepare`, which becomes `MM_YES=1`. That auto-answers "Drop that schema and re-create it?". Intended for customer use? | `tools/console/index.html:546`, `tools/console/server.py:1229-1230`, `bin/mm:815` [read] |
| Q19 | After a successful online cutover, mm runs `appverify` and `tune --apply` automatically against the target the application has just switched to. Should index creation on a freshly live target be automatic? | `bin/mm:1519-1524` [read] |
| Q20 | Which five findings make up the "five silent data-loss items"? MOLT-FINDINGS names 13 to 15 as silent loss. #9 is "possible data loss", #17 skips rows, and #19 is "silent data loss in failback". | `lab/oracle/MOLT-FINDINGS.md:7,19,27,29` [read]; STRATA-20 section 4 row 3 |
| Q21 | Were any upstream tickets filed for the 20 findings, and with whom in the MOLT team? The findings document only says "Candidates for MIG tickets". | `lab/oracle/MOLT-FINDINGS.md:5-6` [read]; [unknown] ticket ids |
| Q22 | Is the line "19c/21c not re-run yet" for the DATE fixes stale? The E2E run on RDS 19c shows DATE repair and identical DATE columns. | `lab/oracle/MOLT-FINDINGS.md:32` vs `A:lab/oracle/E2E-v0.3.md:8,34` [read] |
| Q23 | For finding #17 (RAW on 19c) the workaround is "offline path for schemas with RAW columns on 19c". Does mm enforce or recommend this, or is it advice only? | `lab/oracle/MOLT-FINDINGS.md:27` [read]; [unknown] in code |
| Q24 | The `LD_LIBRARY_PATH` must be set for MOLT 1.4.3 ("any value works; found by testing"). Was this reported upstream? | `tools/container/Containerfile.app:33-36,47` [read]; [history ea537a8] |
| Q25 | The toolbox comment says the `molt:oracle-1.4.3` image has no Instant Client. Yet the app image copies Instant Client 21 Basic Light libraries out of that same image. Which is correct, and does the toolbox still need its own Instant Client download? | `tools/container/Containerfile:8-11` vs `tools/container/Containerfile.app:4,37` [read]; `lab/oracle/MOLT-FINDINGS.md:13` [read] |
| Q26 | Why exactly MOLT 1.4.3, Replicator 1.5.0 and cockroach v26.2.5? Has anyone tried newer releases, and what is the minimum re-test before bumping a pin? | `tools/container/Containerfile:14-15`, `Containerfile.app:20-21` [read]; Replicator version only in `lab/oracle/MOLT-FINDINGS.md:36` [read] |
| Q27 | Which workaround was found in what order, and where is the evidence (logs, repro scripts) for each finding? | STRATA-20 section 10 item 1; [unknown] repro artefacts beyond the findings table |
| Q28 | Is the PostgreSQL extension-type staging-view recipe still current, and does anyone use the skill-driven PostgreSQL path? | [history d67f4ee, da5bab0] |

## 3. Console server

| # | Question | Prompted by |
|---|---|---|
| Q29 | Does the CloudFront demo still run in sandbox mode, and who are its users? Which `sbx_*` databases and tasks are left, and is it to be handed over or shut down? | `tools/console/server.py:14-24` [read]; `A:lab/oracle/E2E-v0.3.md:74-80` [read] |
| Q30 | `aws-demo-container.sh install` writes `~/mm-backup-<time>.tgz` of `~/.mm-console` and `~/migrations`, which include credential stores, on the demo host. Are those archives still there, and can they be deleted? | `tools/aws-demo-container.sh:12,45` [read] |
| Q31 | How was the shared `rds-19c` source configured? `--add-shared-source` reads `MM_SHARED_*` variables and stores the source's credentials in `sandbox.json`. | `tools/console/server.py:2106-2118` [read] |
| Q32 | Is the trusted-header SSO hook used anywhere, and which proxy sets the header? | `tools/console/server.py:1365-1370`, `tools/console/ext/brand.py:175` [read] |
| Q33 | `ext/proof.js` has no `ext/proof.py`. Does the proof tab use only core routes? STRATA-20 lists "proof" as an extension. | File list of `tools/console/ext/` [read] |
| Q34 | The atomic-write fix for `blueprint.yaml` and `mm-state.json` (reads during a write saw empty or half files) exists only on the unmerged `sqlserver-source` branch. Can it go to master on its own? | [history 41771dc] |
| Q35 | Is there a design reason to keep `server.py` (121 KB) and `index.html` (134 KB) as single files, or a preference for how they may be split? | File sizes [read] |

## 4. Release and ops

| # | Question | Prompted by |
|---|---|---|
| Q36 | How is a release made today? Who pushes `v*` tags, is there a checklist, and how is the demo host upgraded? Does anything depend on `:latest`? | Tags v0.2 to v0.4.3 in A [history]; `image.yml:7-9,43-45` [read]; `tools/aws-demo-container.sh:4-7` [read] |
| Q37 | Which version runs on the demo host now? The E2E record ends on v0.3.2 with v0.3.1 kept as rollback, and A has since tagged v0.4 to v0.4.3. | `A:lab/oracle/E2E-v0.3.md:76-77` [read]; [unknown] current |
| Q38 | B has no tags but its CI pushes `:latest` on every push to main. Is B ever released, and do people install from it? | `git tag` in B is empty; `.github/workflows/image.yml:7-9,43` [read] |
| Q39 | Are there branch protection rules, required reviews or CODEOWNERS in GitHub settings? None are in the tree. | No CODEOWNERS file [read]; [unknown] GitHub settings |
| Q40 | Is `origin/sqlserver-source` (14 commits ahead, 2 behind master) the "PR #8" that STRATA-20 mentions? What is the merge, hold or close decision and who reviews it? What were PR #2 and any other closed PRs? | [history 8a7ff64..ee58e66]; PR numbers #1, #3 to #7 appear in merge commits, #2 and #8 do not |
| Q41 | Can the fully merged remote branches in A be deleted (`feature/docker`, `feature/sizing`, `oracle-console`, `docs-plsql-crdb-compat`, `fix/plsql-dba-arguments`, `fix/plsql-scratch-up`, `fix-mm-env-inline-comments`)? | Each is 0 commits ahead of master [history] |
| Q42 | CI builds the image and smoke-tests `/api/health` and `mm doctor` but runs none of the three unit test files. Deliberate? | `.github/workflows/image.yml:60-66` [read] |
| Q43 | Has a `tools/package.sh` bundle ever been given to a customer? Which version, to whom? | `tools/package.sh:2-9,39` [read]; [unknown] |
| Q44 | Has `tools/deploy.sh` been run on all three clouds, in which accounts and projects, and are any of those VMs still running? | `tools/deploy.sh:4-23` [read]; [unknown] |
| Q45 | Python packages (`oracledb`, `psycopg[binary]`, `pyyaml`) are unpinned in both images and in `install.sh`. Are there known-good versions? | `tools/container/Containerfile:30`, `Containerfile.app:31`, `install.sh:30-32` [read] |

## 5. PL/SQL and application proof

| # | Question | Prompted by |
|---|---|---|
| Q46 | Which Oracle and CockroachDB instances did the live PL/SQL checks use (141 checks)? How does a maintainer re-run them? | `tools/test_plsql_rules.py:374-378` [read]; [history 0bbc6b7] |
| Q47 | The converter was verified on CockroachDB v26.2.8 while the images pin v26.2.5. Does any rule depend on 26.2.8 behaviour? | [history b62a9b9, 0bbc6b7]; `Containerfile.app:21` [read] |
| Q48 | What masking is applied before text goes to the AI provider? Has it been reviewed, and what is `MM_AI_CMD` meant for? | `app/aiconvert.py:55-60` [read]; STRATA-20 section 4 row 15 "masks data-like strings" [unknown] in code |
| Q49 | Are the 10 not-proven statements of the E2E application proof tracked anywhere (6 needing AI, 3 application changes, 1 rejected)? | `A:lab/oracle/E2E-v0.3.md:37` [read] |
| Q50 | Was Legal asked about re-implementing ora2pg behaviour ("behaviour, not code: ora2pg is GPLv3")? | [history 274e3b2] |
| Q51 | Which demo application is current: `lab/oracle/demo/acme-app` (Python) or `lab/oracle/sample-app` (Java and MyBatis)? What is each for? | File list [read]; `A:lab/oracle/E2E-v0.3.md:7` names acme-app [read] |

## 6. People and pilots

| # | Question | Prompted by |
|---|---|---|
| Q52 | Is there any pilot customer, or any commitment made to one? The plan names Accenture AI as the only live signal. | `A:One-Click-Migration-Method-Plan.md:44,172` [read]; STRATA-20 section 2 says "no customer yet" |
| Q53 | Who is "Leo", and was the plan approved? A's README called it "the approved plan", while the plan itself says "awaiting approval". | `A:One-Click-Migration-Method-Plan.md:3` vs `A:README.md:5` [read] |
| Q54 | Who uses the console today (field, SEs, sandbox users), and who should hear about the owner change? | [unknown] |
| Q55 | What contact and artefacts were shared with the Continuum Migration Assistant team (Dipti Joshi, Data Onboarding)? | `A:One-Click-Migration-Method-Plan.md:158` [read] |
| Q56 | What is Sai's ongoing scope: SQL Server branch owner, PL/SQL converter, second maintainer? | Sai authored 19 commits across all refs [history]; STRATA-20 section 11 |
| Q57 | Most commits carry a `roachdev-claude` co-author. Are prompts, session notes or a CLAUDE.md that explain intent kept anywhere? | Trailers on 47 of the 61 commits on A master [history] |
| Q58 | Is there history from before 2026-11-03? The snapshot commit "brings the untracked product under version control", so the earlier development of `bin/mm` and the console (and the order of the workarounds) is not in git. | [history 87b502a]; gap 2026-09-24 to 2026-11-03 |
| Q59 | Neither repo has a LICENSE file, yet B is described as a public release. What licence is intended, and who decides? | Root of A and B [read]; [history B:91cf034] |
| Q60 | In which CockroachDB Cloud organisation were the generated `ccloud` commands tested? Are those clusters (an Advanced 3-node and a Standard cluster) deleted? | [history 63ba602] |

## 7. Coverage and proof

| # | Question | Evidence |
|---|---|---|
| Q61 | Which customer schema shapes did you expect to break the Method, and were any tried beyond the lab APP schema and the Acme estate? | COVERAGE-PLAN s2, s4.4 [inferred] |
| Q62 | May a public Oracle sample schema (HR, OE, SH, CO) be stored in this repository as a test case, or must it be downloaded at test time? | COVERAGE-PLAN s5.4 case 9; licence [unknown] |
| Q63 | What does "blocker" mean in the diagnostic: "MOLT alone can't" or "the Method can't"? R-ORA-041 rates object-type tables blocker / manual, yet mm side-loads them and cut-over matches. | `assess/rules.yaml:567` [read]; `bin/mm:829,1040` [read]; lab assessment [ran] |
| Q64 | Was `e2e-source.sh <task> xe21` (21c XE) run after the DATE fixes, and where are the results? | `lab/oracle/e2e-source.sh:1-10` [read]; KNOWN-ISSUES KT question 2 |
| Q65 | What are the Acme Shop sample app's `appverify` results, and what write rate does the heavy workload produce? | `lab/oracle/sample-app/README.md` [read]; `lab/oracle/sql/06_heavy_workload.sql` [unknown rate] |
| Q66 | Which artifact is the supported customer path: the app image or the `package.sh` bundle with the toolbox (DEPLOY.md "Option A, recommended")? How does the app image reach a site without internet, given `--with-image` saves only `mm-toolbox`? | `tools/package.sh:23-25` [read]; CUSTOMER-DEPLOYMENT s1 |
| Q67 | Was failback ever run against a remote CockroachDB cluster (the changefeed must reach the host inbound), and do webhook changefeeds need a licence on the target versions? | `bin/mm:1572-1579, 1805-1806` [read]; [unknown] |

## Needs confirmation from KT

- Every question above is open. The ones whose answers change what the maintainer does first are Q1 to Q8, Q16 to Q20, Q36, Q40 and Q59.
- Confirm that the A and B labelling convention (and the decision not to copy A-only identifiers into B) is acceptable.
  B is public and these docs are committed in B.

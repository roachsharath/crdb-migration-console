# KT answers: Sharath Kampili

Author: Sharath Kampili (GitHub: roachsharath), original author of migration-console
Date: 2026-12-04

## Author and role on this project

I am the original author of migration-console: the Migration Method and Blueprint (2026-09), the `mm` CLI and the
Oracle path (2026-10), the Migration Console, sandbox demo, application layer, extensions and container image
(2026-10 to 2026-11), and the public release of this repository (2026-11-26).

- I stay on this project as **original author**, and repo B stays **public under my account** (`roachsharath`), with its
  public image. It is the version intended for customers and the field, and it is already in use outside the team:
  on 2026-12-04 it had 7 forks (6 by outside accounts), and 65 clones by 43 unique cloners in the 14 days to
  2026-12-03. Removing it, making it private or re-creating it elsewhere would break those forks and existing pulls, so
  it is maintained, not retired.
- **Lee** and **Sai** are the primary maintainers for this Console. Both have write access on repo B (Sai's invitation is pending acceptance) and edit access to the handover Drive folder.
- Repo A stays the internal working repo, where development happens. Repo B is released as versions (v1.0.0 on
  2026-12-04) following `RELEASING.md`.
- Details that should not be public (demo infrastructure, where credentials live, clean-up steps) are in a private
  handover doc in the shared Drive folder. Answers below point to it where needed.

Items marked [CONFIRM] are for our session on 2026-12-04. No secret values are written here; only where they live and who holds them.

---

## Q1
**Question:** Who owns the GHCR package `ghcr.io/roachsharath/crdb-migration-console`, which B's defaults pull and B's CI pushes to? Is it public today, and what happens to it when Sharath's account loses org access?

**Answer:** I own the GHCR package `ghcr.io/roachsharath/crdb-migration-console`. It is public and linked to repo B, and
B's CI pushes to it. It stays where it is as the public image of the public repo; it does not depend on my org
access. Lee and Sai have write access on repo B; package access for publishing is to be granted in the package settings.

## Q2
**Question:** Who has admin on repo A and on the package `ghcr.io/cockroachlabs/migration-console`? Is the older package `ghcr.io/cockroachlabs/migration-method` still kept, and for how long?

**Answer:** Repo A is in the cockroachlabs org; admins are the org's GitHub admins. I am not a standing admin on A: I used
a time-limited ghadmin grant for the rename on 2026-11-12. Both org packages (`migration-console` and the older
`migration-method`) are private. Keep `migration-method` until the demo host no longer runs it (it runs
`migration-method:v0.4.2`); after that it can be deleted.

## Q3
**Question:** Which repo is canonical for bug fixes: A, B or both? B was created on 2026-11-26 as a squash of A's v0.4.3 plus edits. B's README rewrite is not in A, and A's PR #7 was re-applied to B by hand. How should fixes flow between them?

**Answer:** The two repos are deliberate.
- A (cockroachlabs/migration-console, private): internal working repo with full history, tags, internal identifiers,
  demo-host tooling and internal findings. Day-to-day development lands here first.
- B (roachsharath/crdb-migration-console, public): the scrubbed external release I created so the console can be shared
  with customers. It stays public and under my account, with me as original author.
- Flow: A to B. When a fix in A is safe to publish, re-apply it to B with internal identifiers removed, as with A PR #7
  = B ee351d6. Changes made directly in B (the README deployment guide, B:f42e3e8) are back-ported to A.
- A is canonical for development; B is canonical for anything shared outside Cockroach Labs.
- Recommendation: maintain both. B is not to be archived, deleted, made private or replaced by a new repo, because
  outside users already fork and clone it (7 forks, 6 by outside accounts, as of 2026-12-04). B is released as
  versioned tags, starting with v1.0.0; development stays in A. Every release in
  A that is safe to publish gets a matching tag and image in B, and issues and pull requests from outside users on B
  are triaged by Lee and Sai.

## Q4
**Question:** Which AWS account hosts the demo (CloudFront distribution, EC2 instance, security group, key pair, Elastic IP)? Who pays for it, and who will own it after 2026-12-04?

**Answer:** The demo runs in a shared Cockroach Labs AWS account reached through company SSO, not a personal
account, and it is still running. Account, resource and cost details are in the private handover doc. Lee decides
whether the demo stays up. If it stays, Lee's key pair and owner tags replace mine; if not, the private doc lists
what to terminate. [CONFIRM] keep or shut down.

## Q5
**Question:** How was the demo EC2 host created? `aws-demo.sh` assumes `~/.mm-lab/aws-demo.env` already exists and no script in either repo creates it.

**Answer:** I created it by hand from my laptop with the AWS CLI on 2026-10-30; no script creates it. The resource list
and how to rebuild the env file are in the private handover doc.

## Q6
**Question:** `aws-demo-publish.sh` sources `~/.mm-lab/aws-demo.secrets` for `ORIGIN_SECRET` and `INVITE`. Where else are these kept, who has them, and how are they rotated?

**Answer:** Where they are kept and how to rotate them is in the private handover doc. Rotating them and moving them into
a team vault is handed to Lee.

## Q7
**Question:** Which account owns the Amazon RDS for Oracle 19c lab source (`rds-19c`)? Should it be kept, transferred or deleted? Where do its master credentials (`~/.mm-lab/rds.env`) live besides the laptop?

**Answer:** It is in the same shared company account, private, and reachable only from the demo host. Where its
credentials live and the keep-or-delete steps are in the private handover doc. Note: RDS restarts a stopped instance
by itself after 7 days, so if the demo is shut down, take a final snapshot and delete it rather than stopping it.

## Q8
**Question:** Was the read-only `MM_COLLECT` password rotated after the `/api/endpoints` exposure? The E2E record says "rotate ... with the planned rotation".

**Answer:** The exposure was fixed in code in v0.3.1 (02a99c0). The status of every lab credential and the rotation steps
are in the private handover doc; rotation is handed to Lee.

## Q9
**Question:** The admin account `e2e-test` was written straight into `users.json` on the demo host, and its password is "only on the laptop". Does it still exist, and should it be removed?

**Answer:** Its status and the removal steps are in the private handover doc; removing it is handed to Lee.

## Q10
**Question:** Can the laptop-only material be moved into the repo or Drive with secrets removed? That covers the demo script (`~/Desktop/Migration-Foundation/demo-2026-11-04/DEMO-SCRIPT.md`), the demo kit output (`demo-2026-11-03/kit/out/app-inventory.json`) and the local prior-art files.

**Answer:** Yes, done. I moved the laptop-only material, with secrets removed, to a Drive folder shared with Lee and Sai:
demo scripts and runbooks, the demo kit output, test-run evidence (2026-10-23, 10-29, 10-30, 11-02), console
screenshots and the plan documents. The folder is "Migration Console - Handover
(Sharath Kampili)" and has a README index.

Comparing LAB-WALKTHROUGH with my November demo (Drive, `02-demo`): mine was console-only on the RDS 19c Acme estate
(10 schemas, one task per schema, "One click on every task", 2 online and 8 offline), not the compose lab. Talking
points worth adding to the lab walkthrough: run the Oracle diagnostic kit and the code kit from the Diagnostic kits
page ("Run it here") and open the reports; Explore > Databases and Explore > Application before migrating; the Live
tab's write-freeze timer during cut-over; the Proof tab (statements proven identical on both databases); and the
program summary download (cost, plan, payback) at the end. The lab walkthrough is the right script for a laptop demo;
mine is the script for the hosted demo.

## Q11
**Question:** Whose AWS account and SSO profile run the SQL Server lab EC2 instance named in the unmerged branch's design notes? Is it still running?

**Answer:** Ask Sai. The SQL Server work moved to its own repo (see Q40).

## Q12
**Question:** Which Anthropic API key, if any, is configured on the demo host (Settings > AI or `ANTHROPIC_API_KEY`), and who pays for it? Is the default model id `claude-opus-5-5` intended?

**Answer:** As of the E2E run, no AI key was set on the demo host; AI is optional and off by default. Whoever enters a key
in Settings pays for it. The default model id `claude-opus-5-5` is intended: it was the most capable model when I wrote
it.

## Q13
**Question:** `aiconvert` falls back to a `claude -p` or `roachdev claude` command when one is on PATH. Which machines rely on this, and which credentials does it use there?

**Answer:** Only my laptop. There it uses `claude -p` (Claude Code with the company's standard setup), not an API key.
`roachdev claude` is the fallback for other company laptops.

## Q14
**Question:** Which Slack channels matter: the one where the sandbox invite code is shared, and `#migration-assistant-feedback`? Please add Lee and Sai.

**Answer:** `#migration-assistant-feedback` (MOLT findings posted 2026-11-06). The sandbox invite code was shared directly
with invited users, not in a channel. Lee and Sai to be added to the channel. [CONFIRM] any other channels.

## Q15
**Question:** Has Legal reviewed Oracle Instant Client redistribution? The toolbox image downloads Instant Client unpinned. The public app image copies the Instant Client libraries from the MOLT image. `package.sh --with-image` ships the toolbox image to customers.

**Answer:** Oracle Instant Client is free to use, host and redistribute unmodified under Oracle's Free Distribution,
Hosting, and Use Terms, on condition that the licence is included, the Oracle part is not charged for separately and
Oracle's notices are kept. The toolbox image meets this: the downloaded zips include `BASIC_LICENSE` and
`SQLPLUS_LICENSE`. The app image copied the libraries from the MOLT image without the licence file; v1.0.0 adds the
licence file and a NOTICE to the image. Follow-ups for Lee: pin the Instant Client version in the toolbox download,
and get a final Legal sign-off before shipping an image to a customer.

## Q16
**Question:** `mm cutover` prints "Each step asks before it runs" but calls `confirm()` once (the write-freeze question). Everything after that runs unasked: drain, replicate stop, reloads, DATE repair, final verify, FKs and sequences, `tune --apply`. Is one confirmation the intended design?

**Answer:** One confirmation is intended. The write freeze is the point of no return the operator must own. After it,
stopping half-way is worse than finishing, so the drain, DATE repair, final verify and switch run as one step. The
safety gate is the final verify and the drain row-count check, which refuse the switch if anything differs, not more
prompts. The message "Each step asks before it runs" is left over from an earlier version and is wrong: fix the
message (D1), not the behaviour. `tune --apply` is the exception; see Q19.

## Q17
**Question:** `mm auto` sets `MM_YES=1` in its own process before `load` and never unsets it. A later "truncate those tables and reload?" therefore auto-answers yes. Intended?

**Answer:** Intended: `mm auto` is the unattended "one click" path, and a prompt in the middle would block it. Scoping
`MM_YES` to the load step only is a fine refinement.

## Q18
**Question:** The console always sends `confirmed=true` for `prepare`, which becomes `MM_YES=1`. That auto-answers "Drop that schema and re-create it?". Intended for customer use?

**Answer:** Intended for the sandbox, where every user has their own scratch target database. For a customer target that
already holds objects, the console should ask explicitly before dropping the schema. That is a gap to fix. Lee's lab finding confirms it:
outside sandbox mode every lab task targets `appdb.app`, so a second task drops the first task's tables. Fix: give each
task its own target database or schema by default (as sandbox mode does with `sbx_<user>`), and ask before dropping a
schema that already has tables.

## Q19
**Question:** After a successful online cutover, mm runs `appverify` and `tune --apply` automatically against the target the application has just switched to. Should index creation on a freshly live target be automatic?

**Answer:** It was built as "apply the indexes the application proof showed are needed", with replaced indexes made NOT
VISIBLE rather than dropped. That is fine in the lab and the demo. For customers it should be opt-in after cut-over
(a separate confirmation or flag).

## Q20
**Question:** Which five findings make up the "five silent data-loss items"? MOLT-FINDINGS names 13 to 15 as silent loss. #9 is "possible data loss", #17 skips rows, and #19 is "silent data loss in failback".

**Answer:** My count is 13, 14, 15, 17 and 19. #13 and #15: DATE loses its time in Fetch and in Replicator. #14: Verify
cannot see it, which is what makes 13 and 15 silent. #17: Replicator skips RAW rows on 19c. #19: DATE loss in
failback. #9 is "possible" loss, prevented by the method rule (no target DDL while replicating). I did not write
STRATA-20, so check that its author used the same five.

## Q21
**Question:** Were any upstream tickets filed for the 20 findings, and with whom in the MOLT team? The findings document only says "Candidates for MIG tickets".

**Answer:** I reported the findings to the MOLT team: the findings document in `#migration-assistant-feedback`
(2026-11-06) and a walkthrough of the findings and asks with the MOLT/Data Onboarding team (2026-11-17). Filing the
formal MIG tickets, linking the findings document, is the next step and is handed to Lee.

## Q22
**Question:** Is the line "19c/21c not re-run yet" for the DATE fixes stale? The E2E run on RDS 19c shows DATE repair and identical DATE columns.

**Answer:** The line is stale. After the fixes: 21c XE online with heavy writes passed twice on 2026-11-02 with DATE values
identical; RDS 19c offline passed; the v0.3 E2E on RDS 19c (2026-11-04) showed DATE identical. 19c online is blocked
only by #17. Update the line. The 21c logs are in Drive, `03-test-evidence/test-run-2026-11-02/oracle21c-xe-datefix*.log`
(see Q64).

## Q23
**Question:** For finding #17 (RAW on 19c) the workaround is "offline path for schemas with RAW columns on 19c". Does mm enforce or recommend this, or is it advice only?

**Answer:** It is advice plus detection: replicate status names it, and the cut-over drain refuses the switch on a row-count
gap. There is no early refusal. I agree with risk 9: add a preflight check in `decide`/`prepare`.

## Q24
**Question:** The `LD_LIBRARY_PATH` must be set for MOLT 1.4.3 ("any value works; found by testing"). Was this reported upstream?

**Answer:** Not in a ticket yet; include it with the MIG tickets (Q21).

## Q25
**Question:** The toolbox comment says the `molt:oracle-1.4.3` image has no Instant Client. Yet the app image copies Instant Client 21 Basic Light libraries out of that same image. Which is correct, and does the toolbox still need its own Instant Client download?

**Answer:** I don't remember which comment is current. Check with `ldd` inside the published image. If the app image
has working client libraries, the toolbox can drop its own download.

## Q26
**Question:** Why exactly MOLT 1.4.3, Replicator 1.5.0 and cockroach v26.2.5? Has anyone tried newer releases, and what is the minimum re-test before bumping a pin?

**Answer:** They were the latest versions that worked in 2026-10. MOLT oracle 1.4.2 and later needed GLIBC 2.38 (F2),
fixed by rebuilding on Ubuntu 24.04. Nobody has tried newer versions. Minimum re-test before a bump: a lab online run
with live writes and the DATE value check, an offline run, a Replicator kill and resume, and an RDS 19c run to check
#17.

## Q27
**Question:** Which workaround was found in what order, and where is the evidence (logs, repro scripts) for each finding?

**Answer:** The findings are roughly numbered in the order found: 1-8 on 2026-10-22 (lab build), 11 on 10-29, 12 on 10-30,
13-18 on 11-02, 19-20 on 11-03. Evidence is in my test-run folders in the shared Drive folder (Q10).

## Q28
**Question:** Is the PostgreSQL extension-type staging-view recipe still current, and does anyone use the skill-driven PostgreSQL path?

**Answer:** The recipe comes from the first reference run (Aurora PostgreSQL 17 to CockroachDB Cloud, 2026-09-24, MOLT
1.4.1) and has not been re-tested on newer MOLT. Only I used the skill-driven PostgreSQL path.

## Q29
**Question:** Does the CloudFront demo still run in sandbox mode, and who are its users? Which `sbx_*` databases and tasks are left, and is it to be handed over or shut down?

**Answer:** Yes, it runs in sandbox mode, with company users signing up through an invite. Lee decides whether to keep it
(Q4); the clean-up steps (old `sbx_*` databases and tasks) are in the private handover doc.

## Q30
**Question:** `aws-demo-container.sh install` writes `~/mm-backup-<time>.tgz` of `~/.mm-console` and `~/migrations`, which include credential stores, on the demo host. Are those archives still there, and can they be deleted?

**Answer:** Covered in the private handover doc: delete them once the running version is confirmed good.

## Q31
**Question:** How was the shared `rds-19c` source configured? `--add-shared-source` reads `MM_SHARED_*` variables and stores the source's credentials in `sandbox.json`.

**Answer:** I ran `server.py --add-shared-source` on the host with the `MM_SHARED_*` values for a read-only collect user
and the demo app user. They are rotated with the other lab credentials (Q8).

## Q32
**Question:** Is the trusted-header SSO hook used anywhere, and which proxy sets the header?

**Answer:** It isn't used anywhere. I built it for a future identity-aware proxy; it stays off unless the header env is
set.

## Q33
**Question:** `ext/proof.js` has no `ext/proof.py`. Does the proof tab use only core routes? STRATA-20 lists "proof" as an extension.

**Answer:** Yes. The proof tab reads the evidence `app/prove.py` stores, through core routes, so no backend extension is
needed.

## Q34
**Question:** The atomic-write fix for `blueprint.yaml` and `mm-state.json` (reads during a write saw empty or half files) exists only on the unmerged `sqlserver-source` branch. Can it go to master on its own?

**Answer:** Yes, it can be cherry-picked on its own. Please do it in A and B.

## Q35
**Question:** Is there a design reason to keep `server.py` (121 KB) and `index.html` (134 KB) as single files, or a preference for how they may be split?

**Answer:** Keeping them single files was deliberate: stdlib-only, no build step, easy to ship in one image. Splitting is
fine if it keeps both properties; the extension pattern (`ext/`) is the preferred way to grow.

## Q36
**Question:** How is a release made today? Who pushes `v*` tags, is there a checklist, and how is the demo host upgraded? Does anything depend on `:latest`?

**Answer:** Today the process is: merge a PR to A master, then I push a `v*` tag; `image.yml` then builds and pushes
`:vX` and `:latest`. Before tagging I ran a lab E2E or demo rehearsal (recorded in `A:lab/oracle/E2E-v0.3.md` and my
test-run folders). The demo host is upgraded with `tools/aws-demo-container.sh upgrade`, which keeps the previous
image for rollback. The demo host pins a tag. The docs use `:latest` for convenience; customers should pin a tag.
From now on, development and internal tags stay in A, and Lee and Sai publish versioned releases
on B following `RELEASING.md`.

## Q37
**Question:** Which version runs on the demo host now? The E2E record ends on v0.3.2 with v0.3.1 kept as rollback, and A has since tagged v0.4 to v0.4.3.

**Answer:** v0.4.2, from the older `migration-method` image, with v0.3.2 kept for rollback. It was never upgraded to v0.4.3.

## Q38
**Question:** B has no tags but its CI pushes `:latest` on every push to main. Is B ever released, and do people install from it?

**Answer:** Yes. B is the public distribution and people install from its README with the public image. B is released as
versions: v1.0.0 (2026-12-04) is A's v0.4.3 plus B's README and deployment guide, the credit and NOTICE files, the
Oracle licence file in the image, and docs pinned to the version tag. Each tag publishes
`ghcr.io/roachsharath/crdb-migration-console:<tag>`. Later releases are synced from A as described in
`RELEASING.md`.

## Q39
**Question:** Are there branch protection rules, required reviews or CODEOWNERS in GitHub settings? None are in the tree.

**Answer:** None. Neither A master nor B main has branch protection, and there is no CODEOWNERS.
Recommend protecting B main with one required review and adding CODEOWNERS (me, Lee, Sai).

## Q40
**Question:** Is `origin/sqlserver-source` (14 commits ahead, 2 behind master) the "PR #8" that STRATA-20 mentions? What is the merge, hold or close decision and who reviews it? What were PR #2 and any other closed PRs?

**Answer:** Yes, PR #8 is `sqlserver-source`, by Sai. It was closed (not merged) on 2026-11-24: the SQL Server work moved
to its own repo and image, `cockroachlabs/sqlserver-migration-console`, and this console stays Oracle-only. Sai owns
that repo. PR #2 existed: "Oracle migration console v0.2" (oracle-console), merged 2026-11-03. All PRs:
#1, #2, #5 and #6 by me; #3, #4, #7 and #8 by Sai.

## Q41
**Question:** Can the fully merged remote branches in A be deleted (`feature/docker`, `feature/sizing`, `oracle-console`, `docs-plsql-crdb-compat`, `fix/plsql-dba-arguments`, `fix/plsql-scratch-up`, `fix-mm-env-inline-comments`)?

**Answer:** Yes, delete them.

## Q42
**Question:** CI builds the image and smoke-tests `/api/health` and `mm doctor` but runs none of the three unit test files. Deliberate?

**Answer:** Not deliberate. The tests were written against the lab venv and live databases. The offline checks can run in
CI and should.

## Q43
**Question:** Has a `tools/package.sh` bundle ever been given to a customer? Which version, to whom?

**Answer:** Not to my knowledge. I tested installing from the bundle on an Ubuntu host only. [CONFIRM]

## Q44
**Question:** Has `tools/deploy.sh` been run on all three clouds, in which accounts and projects, and are any of those VMs still running?

**Answer:** deploy.sh was dry-run tested on all three clouds. The AWS demo host was built by hand, not with deploy.sh. I
don't believe any deploy.sh VMs are running. [CONFIRM]

## Q45
**Question:** Python packages (`oracledb`, `psycopg[binary]`, `pyyaml`) are unpinned in both images and in `install.sh`. Are there known-good versions?

**Answer:** No pins. The known-good versions are the ones inside the published v0.4.3 image; run `pip freeze` in it and pin
those.

## Q46
**Question:** Which Oracle and CockroachDB instances did the live PL/SQL checks use (141 checks)? How does a maintainer re-run them?

**Answer:** Ask Sai.

## Q47
**Question:** The converter was verified on CockroachDB v26.2.8 while the images pin v26.2.5. Does any rule depend on 26.2.8 behaviour?

**Answer:** Ask Sai.

## Q48
**Question:** What masking is applied before text goes to the AI provider? Has it been reviewed, and what is `MM_AI_CMD` meant for?

**Answer:** `aiconvert` replaces literal, data-like strings with placeholders before sending text to the provider
(`app/aiconvert.py`). A security review of the masking is an open item before customer use. `MM_AI_CMD` is for any
command-line AI gateway a customer or the company already uses.

## Q49
**Question:** Are the 10 not-proven statements of the E2E application proof tracked anywhere (6 needing AI, 3 application changes, 1 rejected)?

**Answer:** Not tracked anywhere else. Please open issues for them.

## Q50
**Question:** Was Legal asked about re-implementing ora2pg behaviour ("behaviour, not code: ora2pg is GPLv3")?

**Answer:** Not asked yet. It is an open item for Lee to take to Legal. The converter re-implements behaviour, not code.

## Q51
**Question:** Which demo application is current: `lab/oracle/demo/acme-app` (Python) or `lab/oracle/sample-app` (Java and MyBatis)? What is each for?

**Answer:** `lab/oracle/demo/acme-app` (Python) is current: it drives the multi-schema demo estate on RDS 19c.
`lab/oracle/sample-app` (Java/MyBatis) is the fixture for the Application tab and tests against the single lab
schema. Both are kept.

## Q52
**Question:** Is there any pilot customer, or any commitment made to one? The plan names Accenture AI as the only live signal.

**Answer:** No signed pilot and no commitments. There has been interest from field account teams; details are in the
internal repo and docs.

## Q53
**Question:** Who is "Leo", and was the plan approved? A's README called it "the approved plan", while the plan itself says "awaiting approval".

**Answer:** "Leo" is my VP. The plan was approved on 2026-09-24; the "awaiting approval" text in the plan was never
updated.

## Q54
**Question:** Who uses the console today (field, SEs, sandbox users), and who should hear about the owner change?

**Answer:** Company field users (SEs and EAs) invited to the sandbox, leadership demos, and the MOLT/Data Onboarding team.
They should hear that Lee and Sai are now the maintainers and that I remain the author.

## Q55
**Question:** What contact and artefacts were shared with the Continuum Migration Assistant team (Dipti Joshi, Data Onboarding)?

**Answer:** I shared the MOLT findings document and gave a demo (2026-11-17) to the Data Onboarding/MOLT team. No other
artefacts were handed over.

## Q56
**Question:** What is Sai's ongoing scope: SQL Server branch owner, PL/SQL converter, second maintainer?

**Answer:** My view: Sai owns the PL/SQL converter and the SQL Server console repo, and is second maintainer here. Sai to
confirm.

## Q57
**Question:** Most commits carry a `roachdev-claude` co-author. Are prompts, session notes or a CLAUDE.md that explain intent kept anywhere?

**Answer:** I built this project with Claude Code as my assistant. Session notes are not in the repo; intent is in the
commit messages, `docs/`, `lab/oracle/MOLT-FINDINGS.md`, `A:lab/oracle/E2E-v0.3.md` and the plan documents
(`A:One-Click-Migration-Method-Plan.md` and `A:PLAN-docker-sizing-scn.md`).

## Q58
**Question:** Is there history from before 2026-11-03? The snapshot commit "brings the untracked product under version control", so the earlier development of `bin/mm` and the console (and the order of the workarounds) is not in git.

**Answer:** Yes, partly. A holds the v0.1 commits from 2026-09-24. Between 2026-10-22 and 2026-11-03 I developed `bin/mm`,
the console and the workarounds in my local working copy without committing, then committed it as the snapshot
87b502a. The order of the work is in the dated MOLT findings and my test-run folders (Q27).

## Q59
**Question:** Neither repo has a LICENSE file, yet B is described as a public release. What licence is intended, and who decides?

**Answer:** B has a NOTICE file that names Cockroach Labs as the copyright holder and me as the creator, and the README,
AUTHORS and CITATION.cff credit me as original author. Choosing an open-source licence is a decision for Lee to take
to Legal; until then no licence is granted beyond GitHub's terms, which allow viewing and forking.

## Q60
**Question:** In which CockroachDB Cloud organisation were the generated `ccloud` commands tested? Are those clusters (an Advanced 3-node and a Standard cluster) deleted?

**Answer:** The shared company CockroachDB Cloud organisation I used for EA work, where my clusters are prefixed
`sharath`. The list of mine that are still running, and which belong to this project, is in the private handover doc;
cleaning them up is on my handover checklist.

## Q61
**Question:** Which customer schema shapes did you expect to break the Method, and were any tried beyond the lab APP schema and the Acme estate?

**Answer:** The shapes I expected to break it: object types and nested tables, tables without a primary key, DATE and
TIMESTAMP WITH (LOCAL) TIME ZONE columns, RAW/GUID keys on 19c, LOBs and XMLTYPE, partitioned and index-organised
tables, heavy PL/SQL (packages, triggers, autonomous transactions), synonyms and database links across schemas, and
cross-schema foreign keys. The lab APP schema and the Acme estate were built to cover the first four (that is how F6,
F13-F15, F17 and F18 were found). Beyond those two, the only real source I ran was the PostgreSQL reference run (Aurora
PostgreSQL 17, 2026-09-24). No Oracle customer schema has been run yet, so COVERAGE-PLAN's corpus is the right next step.

## Q62
**Question:** May a public Oracle sample schema (HR, OE, SH, CO) be stored in this repository as a test case, or must it be downloaded at test time?

**Answer:** `oracle-samples/db-sample-schemas` is MIT-licensed on GitHub, so storing a pinned copy with its licence file
is likely fine, but because this repo is public I would download it at test time (pinned to a commit) until Legal
confirms, which also keeps the repo small.

## Q63
**Question:** What does "blocker" mean in the diagnostic: "MOLT alone can't" or "the Method can't"? R-ORA-041 rates object-type tables blocker / manual, yet mm side-loads them and cut-over matches.

**Answer:** "Blocker" was meant as "the Method can't migrate this without a manual decision". The rules were written in
2026-09, before mm's side-load existed (added 2026-10 after F6), so R-ORA-041 describes MOLT alone and is out of date.
It should become "handled by mm (side-load, verified by row count)", with a warning that object attributes land as
JSON. Any rule whose fix is now automated in mm should be downgraded the same way.

## Q64
**Question:** Was `e2e-source.sh <task> xe21` (21c XE) run after the DATE fixes, and where are the results?

**Answer:** Yes, 21c XE was run after the DATE fixes, twice on 2026-11-02, online with the heavy workload. Results:
ORDERS 152,880 and 154,264 rows, 0 missing and 0 mismatches including the DATE value check, write freeze 0.7 minutes
both times. In both runs the application step then reported one statement failing (`ReportMapper.xml:11`, view
`v_customer_orders` missing on the target), which needs a look. Logs: Drive, `03-test-evidence/test-run-2026-11-02/
oracle21c-xe-datefix.log` and `-2.log`. I don't remember whether I started them through `e2e-source.sh` or by hand.

## Q65
**Question:** What are the Acme Shop sample app's `appverify` results, and what write rate does the heavy workload produce?

**Answer:** On the lab (2026-11-02): 29 of 32 statements proven identical on both databases, with 3 needing application
changes. With rule-based conversion only (no AI), the hosted console test proved 14, left 17 unconverted and 1 manual,
and proved none different. Heavy workload: about 10 orders per second with their items, plus 3 customer credit updates
(which fire the audit trigger), 1 order update and 1 delete of a recent order per second (`06_heavy_workload.sql:2-4`,
`lab.sh:8`).

## Q66
**Question:** Which artifact is the supported customer path: the app image or the `package.sh` bundle with the toolbox (DEPLOY.md "Option A, recommended")? How does the app image reach a site without internet, given `--with-image` saves only `mm-toolbox`?

**Answer:** The app image is the supported path: one `docker run`, tools inside, no Docker socket. That is the design I
moved to in 2026-11. DEPLOY.md's "Option A, recommended" predates it and should be updated. The bundle stays for hosts
that cannot run containers. For a site without internet there is no supported path yet: the answer is
`docker save` of the pinned app image, carried in and loaded with `docker load`. `package.sh --with-image` should save
the app image instead of `mm-toolbox`. That is a gap to fix, along with image signing and an SBOM.

## Q67
**Question:** Was failback ever run against a remote CockroachDB cluster (the changefeed must reach the host inbound), and do webhook changefeeds need a licence on the target versions?

**Answer:** No. Failback was only run in the lab, with CockroachDB on the same host as mm. Against a remote or Cloud
cluster, the cluster must reach the migration host inbound over HTTPS, which most customer networks will need to open.
On current CockroachDB versions every cluster needs a licence key and changefeeds are covered by it, but please confirm
the licence position for the customer's target version with the product team before promising failback.

## DISCREPANCIES: D34 Oracle version floor
**Question:** The intended Oracle version floor: the docs say 12.1 or later (the driver's floor), while R-ORA-141 blocks all of 11.x and 12.x.

**Answer:** Supported means validated: 19c and 21c (RDS 19c SE2 and 21c XE, plus 23ai/26ai Free in the lab). 12.2 and
18c are best effort; 12.1 and 11g are not supported. The docs should say that, and keep 12.1 only as the driver's
technical floor. R-ORA-141 is right to flag 11.x and 12.x.

## DISCREPANCIES: D35 CockroachDB privileges
**Question:** The intended CockroachDB privilege set, given mm creates and drops `_conv_`, `_check_` and `_repl_` databases and failback sets a cluster setting and creates a changefeed.

**Answer:** The code is right and DEPLOY.md understates it. The target user needs CREATEDB (or admin) for the scratch
databases, ownership of the target database, and for failback the CHANGEFEED privilege and the right to set
`kv.rangefeed.enabled`. Document the full list.

## DISCREPANCIES: D36 bucket rule
**Question:** Whether R-ALL-170 (a Cloud target without a staging bucket is a blocker) is meant for a load mode mm does not use.

**Answer:** Yes. The rule dates from the PostgreSQL/IMPORT path in 2026-09. mm always uses `--direct-copy`, which needs no
bucket. Downgrade the rule to information for the mm path, or keep it only for very large tables where a bucket load
would be faster.

## LAB-WALKTHROUGH: Which demo application to show for the lab schema
**Question:** Which demo application to show in the Application tab for the lab schema (Q51); `lab-sample` can be scanned but not run.

**Answer:** For the lab schema, scan `lab/oracle/sample-app` and show the statements, the conversion and the Proof tab.
Running an app is a feature of the Acme estate (`acme-app`, Run app and Start traffic). For a live app on the lab,
use `lab.sh workload start` for traffic instead.

## LAB-WALKTHROUGH: Typical timings per step
**Question:** Typical timings per step on the command-line lab, to set expectations under emulation.

**Answer:** From my lab runs (Apple Silicon, amd64 under Rosetta): about 16 minutes from first click to retire for an
online run of about 590,000 rows, with a write freeze of 0.6 to 1.5 minutes; about 140 seconds for an offline one-click
run on RDS 19c; about 5.5 minutes for `mm auto` from empty to the cut-over gate on the lab. Convert and the first
Fetch are the slowest steps under emulation. Lee's 10 GB podman memory finding is right; I ran with more.

## COVERAGE-PLAN: Whether R-ORA-045's miss was known
**Question:** Whether R-ORA-045's miss (TIMESTAMP(6) WITH LOCAL TIME ZONE) was known, and whether other rules have the same issue.

**Answer:** Not known; good catch. The likely cause is a pattern that matches the type name without a precision. Rules
written the same way (types with an optional precision) should be checked with the same offline test.

## CUSTOMER-DEPLOYMENT: Telemetry
**Question:** Whether the scratch node, MOLT or Replicator send telemetry, and whether that was ever turned off for a customer.

**Answer:** Never turned off. mm does not set `diagnostics.reporting.enabled` or `COCKROACH_SKIP_ENABLING_DIAGNOSTIC_REPORTING`
for the scratch node. For a customer site, set both off by default; check MOLT and Replicator with the MOLT team.

## CUSTOMER-DEPLOYMENT: Customer security review
**Question:** Whether any customer security review has already been done, and what it asked for.

**Answer:** None yet. No customer has run the console inside their network.

## README: risk ranking
**Question:** The ranking of the top 10 risks in README.md, especially whether risk 3 (ownership) should come first given the timing of the transfer.

**Answer:** Agree with the ranking, with one change to risk 3: the public repo and image are not an ownership problem to fix by
moving them. They stay public under my account by design (Q1, Q3). What risk 3 should cover is access: Lee and Sai now have
write access on B (package access still to grant), and the AWS demo resources move to Lee or are shut down.

## README: Whether integration stays outside this repository
**Question:** Whether integration stays outside this repository (STRATA-INTEGRATION-NOTES s4; DISCREPANCIES D33).

**Answer:** Yes, keep it outside.

## ARCHITECTURE: Which topology is supported for customers
**Question:** Which topology is supported for customers: install.sh bundle, app image, or deploy.sh VM?

**Answer:** The app image is primary. The install.sh bundle is for hosts without containers. deploy.sh is a convenience wrapper
that has only been dry-run tested.

## ARCHITECTURE: Is the AWS sandbox demo still running on the checkout or on the app image
**Question:** Is the AWS sandbox demo still running on the checkout (systemd) or on the app image (Q4-Q8)?

**Answer:** The app image (container `mm-app`), since 2026-11-04.

## ARCHITECTURE: Should the phase list live in one place
**Question:** Should the phase list live in one place (blueprint schema) rather than four?

**Answer:** Yes. The Blueprint schema should be the single source.

## KNOWN-ISSUES: Is failback supported or experimental
**Question:** Is failback considered supported (button exists) or still experimental, and has it been lab-tested end to end?

**Answer:** Experimental. It was lab-tested on 23ai (that test found #19), not on 19c or 21c.

## QUESTIONS-FOR-KT: A and B labelling convention
**Question:** Confirm that the A and B labelling convention (and the decision not to copy A-only identifiers into B) is acceptable.

**Answer:** Acceptable. Keeping A-only identifiers out of B is right.

## RELEASE-AND-OPS: Whether `:latest` deployments are acceptable for customers
**Question:** Whether `:latest` deployments are acceptable for customers.

**Answer:** No. Customers should pin a version tag.

## Correction: README "These files live in B on branch docs/handover, not pushed"
**What the document says:** README says: "These files live in B on branch `docs/handover`, not pushed."

**Correction:** `docs/handover` is pushed, and B is public, so these documents are publicly readable. Before merging, remove customer
and prospect names and internal-only material from them, or move those parts to A.

## Correction: HISTORY / DISCREPANCIES "squashed public copy" (risk 8)
**What the document says:** HISTORY, DISCREPANCIES and risk 8 describe repo B as a "squashed public copy" with no agreed flow of fixes.

**Correction:** B is not an accidental duplicate of A. It is the planned public release, created by me so the console can be shared
outside the company (Q3), and it already has outside forks and clones. Both repos are maintained going forward. The
open item is the sync policy, not which repo to keep.

---

Sharath Kampili, original author. Handed over to Lee Long and SaiKiran Kshatriya on 2026-12-04.

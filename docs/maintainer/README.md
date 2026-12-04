# Maintainer handover: index and top risks

Purpose: index of the handover documents for migration-console (mm CLI, Migration Console, Blueprint), and the ten
risks a new maintainer should act on first.

- Date: 2026-12-02
- Sources read: the 14 documents below, which list their own sources.
- Updated 2026-12-03 after the Strata documents and the KT agenda were added to `reference/`: KT-AGENDA-CROSSWALK
  is new; STRATA-INTEGRATION-NOTES section 4 and DISCREPANCIES D31-D33 were added.
- Not read: secret files (brief rule 3). The Strata documents were searched for migration-console references, and
  only the KT agenda, STRATA-14, -17, -20 and STRATA-02 s11 were read in full. Still missing: the Tool Proposal,
  weekly pages, the Slack thread, the Confluence walkthrough, PR #8 details. Empty tables in the exports: the KT
  agenda (s3, s4, s5, s11) and STRATA-20 s16.
- Conventions: see QUESTIONS-FOR-KT.md. Repo A = cockroachlabs/migration-console (history, tags). Repo B =
  roachsharath/crdb-migration-console (squashed public copy, identical code). These files live in B on branch
  `docs/handover`, not pushed.

## Index

| File | One line |
|---|---|
| [QUESTIONS-FOR-KT.md](QUESTIONS-FOR-KT.md) | 67 questions for the knowledge-transfer session, most important first, plus the labelling conventions |
| [KT-AGENDA-CROSSWALK.md](KT-AGENDA-CROSSWALK.md) | Each question in the 2026-12-04 KT agenda: what these documents already answer, and what to ask live |
| [LAB-WALKTHROUGH.md](LAB-WALKTHROUGH.md) | Demo script for one end-to-end migration in the console against the compose lab (not yet dry-run) |
| [COVERAGE-PLAN.md](COVERAGE-PLAN.md) | What is proven to migrate (coverage matrix for Oracle features), gaps found, and a proposed test corpus |
| [CUSTOMER-DEPLOYMENT.md](CUSTOMER-DEPLOYMENT.md) | Prerequisites for running inside a customer network (host, image delivery, ports, Oracle and CockroachDB privileges) and a plan to simulate one |
| [ASSET-INVENTORY.md](ASSET-INVENTORY.md) | Repos, registries, images, cloud resources, hosts, secrets by name, credential files by path, people |
| [HISTORY.md](HISTORY.md) | Timeline, tags, authors, churn, significant changes, fragile areas, A vs B divergence, security history |
| [MM-COMMANDS.md](MM-COMMANDS.md) | Every mm subcommand and flag; files, tools, env, exits; the six `confirm()` calls and what `MM_YES` approves |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Components, deployment topologies, Mermaid data-flow diagram, 12 phases mapped to code, coupling points |
| [STATE-FILES.md](STATE-FILES.md) | Workspace files, `mm-state.json` keys, run/ and logs/, console stores (field names only), database objects |
| [API-ROUTES.md](API-ROUTES.md) | 57 core and 20 extension routes with auth, state changed and secret exposure; v0.3.1 fix verified |
| [CAPABILITY-LEDGER.md](CAPABILITY-LEDGER.md) | 20 MOLT findings and 19 STRATA-20 capabilities: workaround location, tests, status; silent data-loss set |
| [TESTS-BASELINE.md](TESTS-BASELINE.md) | Three unit tests and their offline results, CI behaviour, coverage gaps, five proposed characterisation tests |
| [RELEASE-AND-OPS.md](RELEASE-AND-OPS.md) | How releases are built and tagged, install and upgrade, day-to-day operations, demo-host scripts, runbook gaps |
| [SECURITY-REVIEW.md](SECURITY-REVIEW.md) | Credential scan (no real secrets in files or history), runtime credential stores, 18 findings by severity |
| [KNOWN-ISSUES.md](KNOWN-ISSUES.md) | No TODO markers; documented limits; v0.3 E2E fixed and open items; code behaviour found during the handover |
| [STRATA-INTEGRATION-NOTES.md](STRATA-INTEGRATION-NOTES.md) | STRATA-14 claims checked; interactivity, JSON, exit codes, token APIs, import requirements, `metadata.strata` |
| [DISCREPANCIES.md](DISCREPANCIES.md) | 33 doc-vs-code mismatches, 3 brief corrections, every A vs B file difference |

## Top 10 risks

Ranked by this author's judgement of likelihood times impact [inferred]; each row links to the evidence.

| # | Risk | Why it matters | Evidence | First action |
|---|---|---|---|---|
| 1 | **Silent data loss in Oracle DATE and Replicator paths** (F9, F13, F15, F17, F19) relies on mm workarounds with **no regression tests** | A refactor of `date_repair`, `date_check`, the verify acceptance rule or the cutover drain could silently corrupt customer data | CAPABILITY-LEDGER s1, s3; TESTS-BASELINE s5-6 | Write characterisation tests (a)-(e) before changing `bin/mm` |
| 2 | **One confirmation approves the whole cut-over**; the console modal sets `MM_YES=1` for the entire run (drain, reload, DATE repair, FKs, sequences, `tune --apply`), while mm and STRATA-14 say each step asks | Operators and integrators assume step-by-step control that does not exist | MM-COMMANDS s2 (C5); DISCREPANCIES D1 | Decide intended behaviour (Q16); fix the message or add confirms |
| 3 | **Key-person and ownership risk**: all tags by one person; the public repo, its GHCR package and the demo AWS account sit under personal or unclear ownership | Access can disappear with an account change; published images cannot be updated or withdrawn | ASSET-INVENTORY s1-3; HISTORY s3 | Transfer repo B, the GHCR package and AWS resources to org ownership (Q1-Q7) |
| 4 | **Credentials on process command lines** (MOLT, Replicator, `cockroach --url`, changefeed bearer token) and in detached container arguments | Readable by any local user or anyone with container-runtime access on a shared host | SECURITY-REVIEW S1 | Move to env or files where tools allow; document single-tenant host requirement |
| 5 | **Non-atomic writes of `mm-state.json` and `blueprint.yaml`** on master; the fix (41771dc) sits on the unmerged `sqlserver-source` branch | A crash or concurrent console read during a write can truncate the state that drives gates and replication resume | STATE-FILES s2; HISTORY | Cherry-pick 41771dc after review (Q34) |
| 6 | **Console authorization is thin outside sandbox mode**: every local user is admin; SSO users become admins; admins can set a command that jobs execute; no CSRF token; Origin-less POSTs pass | Exposing the console beyond localhost (as deploy.sh and compose TLS do) widens a remote-execution path | SECURITY-REVIEW S2, S4; API-ROUTES s1 | Add roles in local mode and mandatory Origin or CSRF token before wider rollout |
| 7 | **Releases are untested and unpinned**: CI runs no unit tests, pushes before its smoke test, the smoke test cannot fail on `mm doctor`, and docs deploy `:latest`, which moves on every push | A broken image reaches users with no signal; no reproducible version in the field | RELEASE-AND-OPS s1; TESTS-BASELINE s4 | Run unit tests in CI, smoke-test before push, deploy version tags |
| 8 | **Two canonical-looking repos** (A private with history and tags; B public, squashed, different image namespace) with no agreed flow of fixes | Fixes land in one and not the other; customers pull B's public image | HISTORY s8; DISCREPANCIES s3 | Decide the canonical repo and sync policy (Q3) |
| 9 | **Replicator RAW(16) skip on Oracle 19c (F17) is detection-only**; the "offline path for RAW on 19c" rule is advice, not enforced | An online migration of an affected schema reaches cut-over and is refused late, or misses rows if checks are bypassed | CAPABILITY-LEDGER F17; KNOWN-ISSUES s2.2 | Add a preflight refusal in `decide`/`prepare` for RAW columns on 19c; chase the upstream fix (Q21) |
| 10 | **Console data leakage paths**: denylist `public_ep` (cause of the v0.3.1 leak), unredacted error and output paths, `/api/jobs/<id>` without owner check, possibly unrotated `MM_COLLECT` password | Another credential field or verbose tool error reaches the browser of a demo user | API-ROUTES s4-5; SECURITY-REVIEW S3, S5, S8; Q8 | Allow-list `public_ep`; route all browser output through one redactor; confirm rotation |

## Needs confirmation from KT

- The ranking above, especially whether risk 3 (ownership) should come first given the timing of the transfer.
- The answers to the "ask these first" list in QUESTIONS-FOR-KT.md (Q1-Q8, Q16-Q20, Q36, Q40, Q59).
- Fresh exports (or PDFs) of the KT agenda and STRATA-20 s16, whose tables are empty in the current files.
- Whether integration stays outside this repository (STRATA-INTEGRATION-NOTES s4; DISCREPANCIES D33).

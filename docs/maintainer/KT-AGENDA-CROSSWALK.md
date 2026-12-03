# KT agenda crosswalk

Purpose: for each question in the knowledge-transfer agenda for Friday 2026-12-04, say what the handover documents
already answer, where, and what is left to ask live. The agenda's own rule is "ask 'where is it written down?'
before 'explain it'"; this file is the "where".

- Date: 2026-12-03
- Sources read: `reference/Migration Console Knowledge Transfer_ Agenda for Friday 2026-12-04.docx` (text export;
  cited as "Agenda s<section>"); the other files in `docs/maintainer/`, which carry the code and history citations.
- Not read: the agenda's tables in sections 3 (before the session), 4 (agenda and timings), 5 (asset table) and 11
  (capture template). They are empty in the exported file, so the block timings, the cut line and Block 3 are
  [unknown]. A fresh export or PDF would fix this.
- Conventions: see QUESTIONS-FOR-KT.md. "Pre-read" is what the documents already say. "Ask live" names the
  QUESTIONS-FOR-KT ids that only Sharath can answer.

## Block 1: assets and access (Agenda s5, s5.1)

| Agenda question | Pre-read | Ask live |
|---|---|---|
| Asset owners | Every repo, registry, image, cloud resource, host and secret name found in code or history is listed with its evidence. Personal or unclear ownership: B's GHCR package, the demo AWS account, the RDS 19c source, the laptop-only files (ASSET-INVENTORY s1-3, s7) [read] | Q1, Q2, Q4-Q7, Q10-Q12 |
| Which repo is the source of truth, and why do README and deploy files differ? | A has the history and tags. B is one squashed commit of A at v0.4.3, with personal identifiers removed and the public image name. Every differing file is listed (DISCREPANCIES s3; HISTORY s8) [history] | Q3: which one is canonical, and how fixes flow |
| Created with history or as a fresh import? Where is the full history? | B is a fresh squash (root 91cf034). A's history starts at the snapshot commit 87b502a of 2026-11-03. Work before that date is not in git (HISTORY s1, s8) [history] | Q58: is there earlier history anywhere |
| Tags or releases for v0.3.1 and v0.3.2; release notes | Both tags exist in A, along with v0.2 to v0.4.3. All are annotated, by one person. No changelog or release notes beyond the tag messages (HISTORY s2; RELEASE-AND-OPS s1) [history] | Q36, Q37 |
| The five changes that most need context | Candidates from churn and fix history: the DATE repair and check, the cutover drain, the v0.3.1 `public_ep` fix 02a99c0, the verify log cap d441f73, and the unmerged atomic-write fix 41771dc (HISTORY s6-7) [inferred] | Ask him to name his own five |
| Local branches or stashes not pushed | Only remote refs are visible: `origin/sqlserver-source` (unmerged) and 7 fully merged branches in A (HISTORY s8; Q41) [history]. His laptop: [unknown] | Ask, together with Q10 |
| How the image workflow authenticates; secrets it relies on | `docker/login-action` with `secrets.GITHUB_TOKEN` and `packages: write`. No other repository secret is referenced (`.github/workflows/image.yml:12-14,32-36`) [read]. `tools/deploy.sh` needs a `GHCR_TOKEN` at deploy time (SECURITY-REVIEW S18) [read] | Where `GHCR_TOKEN` comes from and whose it is |

## Block 2: mm and the workaround layer (Agenda s6)

| Agenda question | Pre-read | Ask live |
|---|---|---|
| Map of mm: phases, state, background processes | All subcommands with files, tools and exits (MM-COMMANDS). Phase-to-code map (ARCHITECTURE). `mm-state.json`, blueprint, run/ and logs/ (STATE-FILES) [read] | Only the why: Q27 |
| The 20 findings: symptom, workaround, ticket, test | All 20 rows with file and function, status and a proposed test. No ticket ids exist in the repo, and no test covers any finding (CAPABILITY-LEDGER s1) [read] | Q21 (tickets), Q27 (repro evidence) |
| Five silent data-loss findings in depth | The three DATE paths named by the agenda are F13 (Fetch), F15 (CDC) and F19 (failback). The inferred five also include F9 (FKs while replicating) and F17 (RAW on 19c) (CAPABILITY-LEDGER s3) [inferred]. How the checks and repair work: `date_columns`, `date_repair`, `date_check`, the verify acceptance rule, cutover step 2d (MM-COMMANDS; CAPABILITY-LEDGER F13-F15) [read] | Q20; "how to prove a run is clean" |
| FKs while replicating, RAW on 19c, no as-of-SCN, verify log growth | FKs are deferred while replicating (F9). RAW on 19c is detection only, and the offline path is advice, not enforced (F17; Q23). As-of-SCN is a partial workaround (F20). The verify log is capped at 1,000 per-row lines since d441f73 (KNOWN-ISSUES s3) [read] | What a newer MOLT changes (Q26) |
| Confirmations: which prompts, what `MM_YES` approves, "how cutover prompts per step" | Six `confirm()` calls. **Cutover asks once, not per step**: one answer approves drain, reload, DATE repair, final verify, FKs, sequences and `tune --apply`. The console sets `MM_YES=1` for a whole job. `mm auto` leaves it set after load (MM-COMMANDS s2; DISCREPANCIES D1) [read] | Q16-Q19: intended behaviour. The agenda's wording assumes per-step prompts |
| Version pins; private toolbox image instead of the public one | Pins: `molt:oracle-1.4.3` and `cockroach:v26.2.5`; Replicator comes from the MOLT image. The public images fail on GLIBC and lack the Oracle client (F2, F3; DISCREPANCIES D7, D10) [read] | Q24-Q26: how to test a newer release |
| Failback: validated or not | Six actions. Repair uses `crdb_internal_mvcc_timestamp`. It sets `kv.rangefeed.enabled` and never reverts it (CAPABILITY-LEDGER F19, C11) [read]. Lab coverage: [unknown] | Ask |
| Three things most likely to go wrong on a customer run | README top 10 risks 1, 2 and 9 are this author's guess [inferred] | Ask him |

## Blocks 4 and 5: console server, extensions, release (Agenda s7)

| Agenda question | Pre-read | Ask live |
|---|---|---|
| Start-up, request flow, users, roles, sessions, endpoints, job runner, logs, sandbox | ARCHITECTURE; API-ROUTES s1 (auth and roles: every local user is admin); STATE-FILES (console stores, field names only) [read] | Q29, Q32 |
| `/api/endpoints` leak fixed in 0.3.1: what leaked, to whom, what to rotate | The shared source's `collect_url`, which contains the `MM_COLLECT` password, was returned to signed-in demo users. Fixed in 02a99c0, which is in v0.3.1 and later. `public_ep` is still a denylist (API-ROUTES s4; SECURITY-REVIEW s1, S8) [history] | Q8: was it rotated; anything else |
| Extension loader: order, failure, state dirs, access checks | `load_extensions` (`server.py:907`). Every handler runs after the core sign-in check. `brand.py` hooks the core and keeps its state in one file. `proof` is JS only (API-ROUTES s6; DISCREPANCIES D8, D21) [read] | Q33 |
| State compatibility across upgrades | No schema version in `mm-state.json` or the console stores. Writes are non-atomic on master (STATE-FILES s2-3) [read] | Q34; what broke before |
| Support problems, performance limits, browsers | Not in the repo [unknown] | Ask |
| Fragile parts of `server.py` and `index.html` | Churn and fix history (HISTORY s7) [history] | Q35 |
| Build, test, release live | Unit test results offline: `test_mm_env` 16 ok, `test_plsql_rules` 79 ok, `test_osql` needs `oracledb`. The assess goldens are stale. CI runs no unit tests and pushes before its smoke test (TESTS-BASELINE; RELEASE-AND-OPS) [read] | Q36, Q38, Q42; the rollback step; who may publish |

## Block 6: PL/SQL converter, application proof, tuning (Agenda s8)

| Agenda question | Pre-read | Ask live |
|---|---|---|
| Converter architecture, grading, adding a rule, AI gating and masking | Covered by unit tests (79 checks). AI is off unless set, but defaults to `anthropic` when the server has `ANTHROPIC_API_KEY` (CAPABILITY-LEDGER C8, C15; DISCREPANCIES D23) [read]. Masking code not reviewed [unknown] | Q46-Q48, Q50 |
| Application proof: 61 of 71 and the 10 | Six need AI, three need application changes and one was rejected (`A:lab/oracle/E2E-v0.3.md:37`) [read] | Q49 |
| Tuning maturity | `tune --apply` runs automatically after cutover (Q19) [read] | Maturity |
| Sai's scope and time | Sai authored 19 commits across all refs [history] | Q56 |

## Blocks 7 and 8: people, pilots, the first 30 days (Agenda s9, s10)

| Agenda question | Pre-read | Ask live |
|---|---|---|
| Users, pilots, promises | No customer per STRATA-20. The One-Click plan names one pilot signal (Q52) [read] | Q52-Q55 |
| PR #8 (SQL Server) | `origin/sqlserver-source` is 14 commits ahead and 2 behind master. It was built by Sai on 2026-11-20 and 11-21 and contains the atomic-write fix 41771dc. Whether it is PR #8 is [unknown] (HISTORY; Q40) [history] | Q40, Q34 |
| Known bugs and TODOs | No TODO or FIXME markers. Code behaviour found during the handover (KNOWN-ISSUES s5) [read] | Ask |
| Expiring things: certificates, tokens, cloud resources, licences, MOLT 27.1 | No LICENSE file (Q59). Nothing in the repo records expiry dates [unknown] | Ask; Q15 (Instant Client licence) |
| What he would do first; what he would not touch without a lab run | This author's proposal: README top 10 risks [inferred] | Ask |

## Needs confirmation from KT

- The agenda's empty tables (sections 3, 4, 5, 11): timings, the cut line and what Block 3 covers.
- Every "Ask live" item above, most important first as in QUESTIONS-FOR-KT "Ask these first".
- Whether the five changes in Block 1 match the ones he would name.

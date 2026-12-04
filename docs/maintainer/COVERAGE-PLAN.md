# Coverage plan: what the Migration Method is proven to handle, and how to prove more

Purpose: answer "will this work with any application?" with evidence. This file lists what has been run, sets out
a feature-by-feature coverage matrix for Oracle sources, names the gaps found while building it, and proposes a
corpus of test cases (schemas plus application SQL, each with an expected outcome) to close them. It is a proposal
for the team to review. Nothing here has been built yet.

- Date: 2026-12-04
- Sources read: `assess/rules.yaml` (the Oracle-relevant rules), `assess/assess.py:54-65`, `bin/mm` (lines cited
  below), `app/extract.py:11-16`, `lab/oracle/sql/03_app_schema.sql`, the headers of `lab/oracle/demo/sql/*.sql`,
  `lab/oracle/demo/acme-app/README.md`, `lab/oracle/sample-app/README.md`, `lab/oracle/e2e-source.sh`,
  `A:lab/oracle/E2E-v0.3.md`. Also the other handover files: CAPABILITY-LEDGER, KNOWN-ISSUES, TESTS-BASELINE.
- Also used: the `lab-online` assessment from the compose lab run of 2026-12-03 (`assessment.json`, field names and
  rule hits only) [ran], and one offline call of `has_type` [ran].
- Not read: the bodies of `app/`, `convert/` and the collectors; the recipes beyond their first lines; the
  `sqlserver-source` branch; any secret file.
- Conventions: see QUESTIONS-FOR-KT.md. `[ran]` = run in this session or reported by the user from their run.

## 1. The claim we can defend

"Works with any application" cannot be proven, because the set of applications is open. The claim the evidence
can support is narrower [inferred]:

> For an Oracle schema and application whose features are inside the coverage matrix, the Method migrates the
> data identically and proves each application statement. For anything outside the matrix, the diagnostic says
> so before the data moves, and the cut-over gate refuses rather than lose rows.

That claim rests on three properties, and each one needs its own evidence:

| # | Property | What proves it | Today |
|---|---|---|---|
| P1 | **No false "ready".** Every feature is either handled, flagged as a leftover, or refused before load | A case per feature that asserts the diagnostic's verdict and the gate's behaviour | Partly: rules exist for most features (section 3), and two gaps were found (section 4) |
| P2 | **Data is identical** for everything accepted, under live writes, restarts and interruption | Final verify, the DATE check and row counts, on cases that use the feature | Run on two fixture estates (section 2). No regression test covers any of the five silent data-loss workarounds (CAPABILITY-LEDGER s3) |
| P3 | **Application SQL behaves the same**, statement by statement | `appverify` results per statement and per idiom | 61 of 71 statements on one application, plus the Acme Shop sample (section 2) |

The scope is also fixed by the code. `mm start` writes `source_engine: oracle` and initialises the blueprint with
`--engine oracle` [read bin/mm:501-503]. PostgreSQL, MySQL and SQL Server have collectors and recipes, but they have
no automated end-to-end path in mm (KNOWN-ISSUES s2). This plan covers Oracle sources only.

## 2. What has been run

| Fixture | Where | Source versions run | Result |
|---|---|---|---|
| Lab APP schema: 7 tables, one per hard feature, plus a package, a business trigger, a (+) view, an MV, a synonym and a scheduler job | `lab/oracle/sql/03_app_schema.sql` | 23ai Free (compose lab) | Console walkthrough, online path, reported as working by the user on 2026-12-03 [ran]. The quickstart records the same run from the command line [read ORACLE-QUICKSTART.md:63-115] |
| Acme Financial estate: 10 schemas, about 10.8M rows at full scale | `lab/oracle/demo/sql/`, `demo/setup.sh` | RDS 19c SE2 19.32 | 2026-11-04: every table and DATE column identical; 2 online and 8 offline; freezes of 2.4 and 2.0 minutes [read A:lab/oracle/E2E-v0.3.md] |
| Acme Financial application: Python, 73 statements, one package per schema | `lab/oracle/demo/acme-app` | RDS 19c | 61 of 71 proven identical. Not proven: 6 need AI, 3 need application changes (DB link, RETURNING INTO, DBMS_XMLGEN), and 1 AI suggestion was rejected (MONTHS_BETWEEN) [read A:lab/oracle/E2E-v0.3.md] |
| Acme Shop application: Spring/JDBC DAOs, a MyBatis mapper, a Python job | `lab/oracle/sample-app` | APP schema | Written for `mm appverify` [read lab/oracle/sample-app/README.md]. Results: [unknown] |
| Scripted online run with heavy writes | `lab/oracle/e2e-source.sh <task> <xe21\|rds>` | 21c XE (`xe21`) and RDS | The runner exists [read e2e-source.sh:1-10]. A recorded 21c result: [unknown] (KNOWN-ISSUES, KT question 2) |

Limits of that evidence [inferred from the table]:

- **One target version:** CockroachDB v26.2.5 single node, the scratch node. No run against a multi-node or Cloud
  target is recorded here (Q60).
- **Scale:** about 10.8M rows and two concurrent online schemas. The heavy workload's write rate is not recorded
  [unknown].
- **Application languages:** the extractor reads 12 languages (Java, Kotlin, Scala, C#, Go, JavaScript, TypeScript,
  Python, Groovy, PHP, Ruby, plus SQL, PL/SQL and XML files) [read app/extract.py:12-15]. Only Python, Java and
  MyBatis XML have a fixture application.
- **The fixtures were written by the same people as the tool,** for the features they knew it handles. They show
  what works, but not what is missing.

## 3. Coverage matrix: Oracle features

Status values:
- **E2E**: a fixture uses the feature, and a recorded end-to-end run passed with it.
- **Flag**: the diagnostic flags it, and the fixture confirms the flag.
- **Rule only**: a diagnostic rule exists, but no fixture exercises it.
- **Detect late**: caught only after replication starts.
- **None**: no rule and no fixture.

Rule ids are from `assess/rules.yaml`, and the F-ids are from CAPABILITY-LEDGER. "Lab" is the APP schema;
"Acme" is the demo estate.

### 3.1 Data types and table structures

| Feature | Rule | What mm does | Fixture | Status |
|---|---|---|---|---|
| DATE with time of day (F13, F15) | R-ORA-043 info | `date_repair` after load and inside the cut-over freeze; `date_check` in verify | Every fixture | E2E on 23ai and 19c; no regression test |
| DATE in a primary key (F18) | none | Side-load with explicit `TO_CHAR` | Acme REPORTING `daily_summary` PK (day, region) [read demo/sql/reporting.sql:8] | E2E 19c |
| NUMBER without precision | R-ORA-042 warn | Converted | Lab (hit on 3 tables in the lab run) [ran] | Flag + E2E |
| NUMBER(19,0) keys (F5) | none | Pre-mapped to NUMBER(18,0) | none found by grep [ran] | None |
| RAW(16) / `SYS_GUID()` | none | BYTES with `uuid_v4()` default | Lab ORDERS (23ai, online); Acme CARDS (19c, offline) | E2E on 23ai online and 19c offline |
| RAW on 19c, **online** (F17) | **none** | Detected at `replicate status` [read bin/mm:1301] and refused at the cut-over drain | none | **Detect late** (section 4.1) |
| XMLTYPE | R-ALL-030 fix | STRING | Lab PRODUCT_DOCUMENTS | E2E 23ai |
| CLOB, BLOB, LONG | R-ORA-044 warn | STRING / BYTES | Lab PRODUCT_DOCUMENTS (BLOB) | E2E 23ai (BLOB); CLOB and LONG: [unknown] |
| Object-type column | R-ORA-041 **blocker** | Side-loaded as JSON; reloaded inside the freeze [read bin/mm:829, 1040] | Lab CUSTOMER_ADDRESSES | E2E 23ai, although the diagnostic says "manual" (section 4.3) |
| VARRAY, nested table | R-ORA-041 blocker | [unknown] | none | Rule only |
| BFILE, ROWID, UROWID | R-ORA-040 blocker | Refused | none | Rule only |
| TIMESTAMP WITH LOCAL TIME ZONE | R-ORA-045 fix | [unknown] | Lab AUDIT_LOG `logged_at` [read 03_app_schema.sql:72] | **Missed** by the rule (section 4.2) |
| INTERVAL types | R-ORA-045 fix | [unknown] | none | Rule only |
| Spatial (SDO_GEOMETRY) | R-ALL-031 fix | [unknown] | none | Rule only |
| Virtual or computed columns | R-ALL-035 fix | [unknown] | Lab PRODUCT_DOCUMENTS (rule hit) [ran] | Flag |
| BINARY_FLOAT, BINARY_DOUBLE | R-ALL-033 info (BINARY_FLOAT only; no rule for BINARY_DOUBLE) | [unknown] | none | Rule only |
| NCHAR, NVARCHAR2 | none | [unknown] | none | None |
| Table without a primary key (F6, F7) | R-ALL-010 fix | Separate pass, reloaded inside the freeze | Lab AUDIT_LOG; Acme AUDIT | E2E 23ai and 19c |
| Interval partitions | R-ALL-090 fix | Partitions folded | Lab ORDERS | E2E 23ai |
| Index-organized table | R-ORA-090 info | [unknown] | none | Rule only |
| Names longer than 30 characters | R-ORA-092 fix | Flagged; LogMiner cannot replicate them | Lab PRODUCT_DOCUMENTS | Flag + E2E 23ai |
| Mixed-case quoted identifiers | R-ALL-061 warn | [unknown] | none (grep for `"[a-z]` found none) [ran] | Rule only |

### 3.2 Keys, constraints and indexes

| Feature | Rule | What mm does | Fixture | Status |
|---|---|---|---|---|
| Sequence with a BEFORE INSERT key trigger | R-ALL-070, R-ALL-080 | Sequence re-created, `DEFAULT nextval()`, live `setval` at cut-over | Lab CUSTOMERS; Acme CRM, PAYMENTS | E2E 23ai and 19c |
| Identity column | none | INT8 `unique_rowid` | Lab ORDERS; Acme ACCOUNTS | E2E |
| Composite key, DEFERRABLE foreign key | R-ALL-100 info | FK added NOT VALID, validated after load | Lab ORDER_ITEMS | E2E 23ai |
| Foreign keys while replicating (F9) | none needed | FKs deferred to cut-over | Every online fixture | E2E; no regression test |
| Function-based and bitmap index | none found | Expression index; bitmap becomes a plain index | Lab CUSTOMERS; Acme CRM | E2E |
| CHECK with function calls | R-ALL-104 warn | [unknown] | [unknown] | Rule only |

### 3.3 Code objects (leftovers)

| Feature | Rule | Fixture | Status |
|---|---|---|---|
| PL/SQL packages | R-ORA-080 warn | Lab; Acme LOANS | Flag; the converter needs AI or a person |
| Procedures with COMMIT/ROLLBACK | R-ALL-081 blocker | Lab (hit in the lab run) [ran] | Flag |
| Business trigger | R-ALL-080 fix | Lab | Flag |
| Views with (+) joins | (view conversion in appscan) | Lab, Acme CRM | E2E (as app SQL) |
| Materialized view | R-ALL-091 warn | Lab, Acme REPORTING | Flag |
| Synonym, DB link | R-ORA-091 warn | Lab | Flag; the DB link is one of the 3 statements that need app changes |
| Scheduler job | R-ORA-081 warn | Lab | Flag |
| Advanced Queuing, VPD | R-ORA-160 blocker | none | Rule only |
| XA / two-phase commit | R-ALL-160 blocker | none | Rule only |

### 3.4 Source environment

| Condition | Rule or code | Fixture | Status |
|---|---|---|---|
| ARCHIVELOG, supplemental logging, sentinel table missing (F8) | R-ORA-140 blocker; Prepare writes `source-dba.sql` | Compose lab (blocked, then DBA script) [ran] | E2E |
| Oracle 11g or 12.1 | R-ORA-141 blocker | none | Rule only |
| Native Network Encryption on the listener (ORA-12660) | documented limit (KNOWN-ISSUES s2) | none | None |
| RDS for Oracle (`rdsadmin` DBA script) | `dba_script_rds` (CAPABILITY-LEDGER F8) | Acme on RDS | E2E 19c |
| Long open transactions; DDL during replication | R-ALL-150, R-ALL-151 | Lab (R-ALL-151 hit) [ran] | Flag |

## 4. Gaps found while writing this plan

### 4.1 No preflight for RAW columns on 19c with the online path

F17 is a skip-rows defect in Replicator on 19c [read CAPABILITY-LEDGER F17]. No diagnostic rule mentions RAW. The
only detection is in `replicate status` [read bin/mm:1301], and the cut-over drain refuses later. The workaround,
"offline path for RAW on 19c", is advice that nothing enforces (KNOWN-ISSUES s2.2).

Expected behaviour for a case: a 19c schema with a RAW column and the online path is refused or flagged at
**decide**, before the load. Today it would only be caught after the load and replication have run [inferred].

### 4.2 R-ORA-045 misses `TIMESTAMP(n) WITH LOCAL TIME ZONE`

`has_type` is a plain substring test on the lower-cased type [read assess/assess.py:54-60]. Oracle reports the
column as `TIMESTAMP(6) WITH LOCAL TIME ZONE`, as in the lab run's C04 section [ran]. The pattern
`timestamp with local time zone` is not a substring of that type, so the rule does not fire:

- `has_type({"columns":[{"type":"TIMESTAMP(6) WITH LOCAL TIME ZONE"}]}, [...])` returned `False` [ran].
- The same call without `(6)` returned `True` [ran].
- In the lab run, AUDIT_LOG's hits were R-ALL-004 and R-ALL-010 only [ran].

The collector itself writes a note in C04 that this type is session-dependent [ran], so only the rule misses it. How
the data and the application behave for this column after migration: [unknown]. Other rules that use `has_type` with
a type that Oracle reports with a precision may have the same miss, for example `interval day` (`INTERVAL DAY(2) TO
SECOND(6)`) [inferred; not tested].

This is a code change, which is out of scope for this documentation leg. It is recorded in KNOWN-ISSUES s5.

### 4.3 The diagnostic's verdict and mm's behaviour disagree for object types

R-ORA-041 is a **blocker** [read assess/rules.yaml:567], and the lab run rated CUSTOMER_ADDRESSES "manual" [ran].
mm nevertheless side-loads the table and the walkthrough completes with 7/7 tables matching (the quickstart
expectation, ORACLE-QUICKSTART.md:88). A reader of the report and an operator of mm get different answers about
the same table.

Whether "blocker" means "MOLT alone can't" or "the Method can't" is a definition the corpus must fix before it can
assert P1 (Q63).

### 4.4 Classes with no fixture at all

From section 3:
- VARRAY and nested tables; BFILE, ROWID and UROWID.
- INTERVAL types, spatial, IOT, NCHAR and NVARCHAR2.
- AQ, VPD and XA.
- 11g and 12.1 sources, NNE listeners, NUMBER(19,0) keys and mixed-case identifiers.
- Application languages other than Python, Java and MyBatis.

## 5. Proposed corpus

### 5.1 Shape

Build it as a **case per feature with an expected outcome**, not as more demo applications. A case is small: one or
a few tables, enough rows to exercise the code path, and optional application statements. Its manifest states what
must happen. All of this is a proposal [inferred]; the field names below are invented for the proposal and do not
exist in the code.

```
lab/oracle/cases/<case-id>/
  case.yaml        features, source versions, path (online/offline), expected outcome
  schema.sql       DDL and data, written to run as the lab APP user, like lab/oracle/sql/
  app/             optional: application statements in one of the extractor's languages
  expected/        optional: expected rule hits, verdict per table, appverify results
```

Expected outcome values:
- **migrates**: P2 holds and every listed statement is proven.
- **flagged**: a named rule fires and the run still completes.
- **refused**: a named rule or gate stops the run before the data moves.
- **refused-late**: allowed only for known defects with an F-id, and recorded as a gap.

Where to put it is a decision (section 6). `lab/oracle/` already holds the fixtures and the runner.

### 5.2 Three tiers

| Tier | Needs | Runs | Proves | Precedent |
|---|---|---|---|---|
| 1. Offline | Python only | Assess on a stored `collector-output.json` per case; asserts rule hits and verdicts | P1 for the diagnostic | `assess/e2e/` holds collector outputs and assessments for PostgreSQL and CockroachDB [read]. TESTS-BASELINE s6 tests (a)-(e) are offline too |
| 2. Lab | Compose lab, 10 GB or more for the podman machine (see below) | `e2e-source.sh`-style run per case: diagnose, decide, convert, prepare, load, replicate, verify, cut-over; asserts the expected outcome | P1 at the gates, P2, and P3 for cases with app statements | `lab/oracle/e2e-source.sh` |
| 3. Version | RDS 19c, 21c XE | Tier 2 for the version-specific cases (F17, R-ORA-141) | Version behaviour | `rds.sh`, `MM_LAB_INSTANCE=xe21` |

Tier 1 can run in CI. CI runs no unit tests today (TESTS-BASELINE s4). Tier 2 needs a host with enough memory: the
compose lab in a 6 GB podman machine lost Oracle server processes to the out-of-memory killer during Convert, and
10 GB worked [ran 2026-12-03].

### 5.3 Reuse before building

- Label the existing fixtures as cases first: the 7 lab tables, the 10 Acme schemas, and both applications. Most of
  the E2E column in section 3 is these.
- Turn `e2e-source.sh` into the tier 2 runner, with one assertion per expected outcome.
- Store each lab run's `collector-output.json` as a tier 1 fixture, so the diagnostic can be re-run on it offline.

### 5.4 Cases to build first

Ordered by risk to customer data, then by cost [inferred]:

| # | Case | Expected outcome | Why first |
|---|---|---|---|
| 1 | RAW(16) column, 19c, online | refused at decide (today: refused-late) | F17 skips rows; section 4.1 |
| 2 | DATE with time in every position: plain column, PK, CDC insert and update during load, failback | migrates, DATE check identical | F13, F15, F18, F19: silent loss with no regression test |
| 3 | FK child rows written in the same transaction as the parent during replication | migrates, 0 missing | F9 |
| 4 | `TIMESTAMP(6) WITH LOCAL TIME ZONE`, `INTERVAL DAY(2) TO SECOND(6)` | flagged (today: missed) | Section 4.2 |
| 5 | VARRAY, nested table, object type | per Q63: flagged or refused | Section 4.3 |
| 6 | BFILE, ROWID, UROWID; AQ; VPD; XA | refused | Rules exist and have never fired on a fixture |
| 7 | NUMBER(19,0) key, NCHAR/NVARCHAR2, mixed-case quoted names, IOT | migrates or flagged | No rule or no fixture |
| 8 | Application statements in C#, Go and JavaScript or TypeScript, using the idioms the Acme apps use | proven or listed as needing changes | Only Python and Java are covered |
| 9 | A public sample schema, such as Oracle's HR, OE, SH or CO | migrates, with leftovers listed | Not written by us, so a less biased check. Licence for use in this repo: [unknown] (Q62) |
| 10 | Scale: one schema at 10 times the Acme size, with the heavy workload | migrates; timings recorded | Largest run is about 10.8M rows |

### 5.5 How results are reported

One generated table per run: case, source version, path, expected outcome, actual outcome, and for P3 the number of
statements proven. A customer-facing statement of coverage should be generated from that table, not written by
hand [inferred]. Running the read-only diagnostic on real customer-shaped schemas then shows what share of each
estate falls inside the matrix, without moving data. The collector is read-only [read collectors/oracle/README.md:5],
but customer access is a separate decision.

## 6. Decisions needed

1. Whether to build the corpus in this repository, and where: `lab/oracle/cases/` next to the existing fixtures is
   the obvious place [inferred]. It is a code change, so it needs its own branch and review, not `docs/handover`.
2. What "blocker" means in the diagnostic (Q63), so P1 can be asserted.
3. Whether F17 should get a preflight refusal at decide (README top 10 risks, row 9).
4. Which tier 1 cases run in CI, and which host runs tiers 2 and 3.
5. Whether a public sample schema may be vendored, or must be downloaded at test time (Q62).

## Needs confirmation from KT

- Which customer schema shapes Sharath expected to break the Method, and whether any were tried (Q61).
- The intended meaning of "blocker" versus mm's side-load for object types (Q63).
- Whether the 21c XE run with `e2e-source.sh` was repeated after the DATE fixes, and where its results are (Q64;
  KNOWN-ISSUES KT question 2).
- The Acme Shop sample application's `appverify` results, and the heavy workload's write rate (Q65).
- Whether R-ORA-045's miss (section 4.2) was known, and whether other rules have the same issue.

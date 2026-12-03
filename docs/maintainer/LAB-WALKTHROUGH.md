# Lab walkthrough: an end-to-end Oracle to CockroachDB migration in the console

Purpose: a step-by-step script for demonstrating one complete migration in the Migration Console against the
compose lab (`docker compose --profile lab`), with what to say and what to expect at each step. It is the console
version of `ORACLE-QUICKSTART.md` section 3, which does the same run from the command line with `lab.sh`.

- Date: 2026-12-03
- Status: **written from the code and the quickstart and not yet run.** A dry run will correct the wording and
  timings. Each step that has been checked in a run gets "(checked <date>)".
- Sources read: `ORACLE-QUICKSTART.md:63-115`; `tools/console/index.html` (dashboard lab controls 261-276, task
  form 420-431, step texts 466-477, task page 494-517, confirmation dialogs 522-545); `tools/console/server.py`
  (built-in endpoints 204-216, scratch target 344-348, lab DBA route 1916-1923); `bin/mm:808-818`;
  `lab/oracle/compose-init.sh`; `lab/oracle/sql/03_app_schema.sql` (7 tables).
- Not read: the November demo script (only on Sharath's laptop, Q10); the console's Application tab in depth.
- Conventions: see QUESTIONS-FOR-KT.md. Expected results are quoted from the quickstart [read] and were recorded
  on the command-line lab, so row counts in the compose lab will differ (5,000 customers by default,
  `compose-init.sh`).

## 0. Before you start

| Check | Expected |
|---|---|
| Console at http://localhost:8790, signed in as the first (admin) user | Dashboard with **Lab controls** [read 261-276] |
| **Endpoints**: press **Test connection** on `lab-oracle` and on `scratch-cockroachdb` | Both succeed. `lab-oracle` is the lab Oracle 23ai (schema APP) and `scratch-cockroachdb` is the single node inside the console container [read server.py:204-216, 344-348] |
| Oracle lab finished its first start | `docker compose logs oracle` shows `lab ready` |
| No earlier lab task targets the scratch database | See section 3: every APP task writes to the same target schema `appdb.app` |

Talking point: everything runs inside the customer's network. Data goes straight from Oracle to CockroachDB, and
the console only holds the endpoints [read README.md:17].

## 1. The online path, with live writes (about 20 minutes; longer under emulation)

| # | Do | Expect | Say |
|---|---|---|---|
| 1 | **Migration tasks › Create task**: identifier `lab-online`, customer `Lab Retail`, source `lab-oracle`, target `scratch-cockroachdb`, schema `APP`, allowed downtime `1`, deployment `Self-hosted`, application users `APP,APP_RW` | The task page shows twelve steps and the next action: **Run the diagnostic** [read 420-431, 466-467] | One task per schema; each step is a button and stops at a gate |
| 2 | **Run diagnostic** | **Diagnostic** tab: readiness report, leftover list (what MOLT does not move). The recommendation is **online**, because the allowed downtime is 1 minute [read 466-468, 589-593] | Read-only queries on Oracle's data dictionary; nothing is changed |
| 3 | **Decide the migration path › Online (full load + CDC)** | The path is recorded; next is **Convert the schema** [read 491-492] | The decision is a person's, and the diagnostic only recommends |
| 4 | **Convert the schema** | **Migration plan** tab: schema conversion edits and plan files [read 469, 667-676] | MOLT convert plus the Oracle fixes; test-applied on a scratch database. Point at the quickstart's feature table (section 4 below) |
| 5 | **Prepare source and target** | On a fresh lab it is **Blocked**: the source is missing a prerequisite (the Replicator sentinel table), with a link to the DBA script [read 497; ORACLE-QUICKSTART.md:79] | mm never changes Oracle itself; it writes a script for the customer's DBA |
| 6 | **Run it as the lab DBA**, then **Retry** | Toast "DBA script ran. Press Retry."; Prepare completes and the target tables exist in `appdb.app` [read 497, 513-514; server.py:1916-1923] | In a real engagement the DBA runs the script; here you play the DBA |
| 7 | In the lab panel above the tabs: **Start light (~1/s)** | Live writes on: about one order a second on Oracle [read 517, 272-275] | This is the customer's application still running |
| 8 | **Run the full load** | Load completes: Fetch for tables with a primary key, a separate pass for the table without one (AUDIT_LOG), a side-load for the object-type table [read 470; ORACLE-QUICKSTART.md:108-113] | Customers keep writing during the load |
| 9 | **Start replication** | **Replication** tab: press **Refresh** a few times and watch "changes applied" grow [read 471, 680; ORACLE-QUICKSTART.md:84] | MOLT Replicator reads LogMiner from the load's SCN |
| 10 | **Finalize** | Secondary indexes and defaults created; foreign keys and sequences wait for cut-over [read 472] | Adding foreign keys while replicating loses rows (MOLT finding #9) |
| 11 | **Validate** | **Validation** tab: a few rows reported **missing**: they are in flight [read 473; ORACLE-QUICKSTART.md:86] | Expected while writes continue; the final validation inside the freeze is the one that counts |
| 12 | Lab panel: **Stop live writes** | Live writes off [read 275] | This is the application's write freeze |
| 13 | **Start cut-over**, tick **Writes to Oracle are frozen**, **Start cut-over** | Drain, replication stops, reload of the PK-less and object-type tables, DATE repair, final validation (**7/7 tables match**), then foreign keys and sequences from Oracle's live values [read 474, 527-529; ORACLE-QUICKSTART.md:88] | The switch is blocked unless every table matches |
| 14 | **Retire**, confirm | Checks nothing is connected to the APP schema and marks the migration complete; a cleanup script for the DBA [read 475, 532] | Oracle itself is never changed |

Notes for the presenter [read]:

- **Step 13 is one confirmation for the whole cut-over.** After the dialog, every step runs without asking again,
  including `appverify` and `tune --apply` against the target once the cut-over succeeds (MM-COMMANDS s2;
  DISCREPANCIES D1; Q16, Q19). Don't describe it as "asks before each step".
- **Step 6 is the only lab-only shortcut.** The button refuses for any source other than `lab-oracle`
  (`server.py:1918-1919`).
- **One click to cut-over** (shown until the cut-over step) runs every remaining step and stops at a DBA script
  and at the cut-over [read 503, 540]. Use it for a short demo; the step-by-step version shows more.

## 2. The offline path (about 10 minutes)

Run it after the online task, or skip it. Read section 3 first.

| # | Do | Expect |
|---|---|---|
| 1 | Create task `lab-offline`, same endpoints and schema, allowed downtime `120` | The diagnostic will recommend **offline** |
| 2 | Make sure live writes are off | The offline load copies a frozen source |
| 3 | **One click to cut-over**, tick **Writes to Oracle are frozen**, **Run** | Diagnostic, offline decision, convert, prepare, load, finalize and validate run in order; it stops at the cut-over [read 540-545] |
| 4 | **Start cut-over**, then **Retire** | As in section 1, steps 13 and 14 |

## 3. Things to know before running it twice

- **Both tasks use the same target schema.** Every APP task on `scratch-cockroachdb` writes to `appdb.app`
  [read server.py:347; bin/mm:448-449]. Prepare drops and re-creates that schema if it has tables, and the console
  answers that question yes on your behalf (`bin/mm:812-815`; Q18). Running `lab-offline` therefore replaces the
  online task's target tables. To keep both, add a second CockroachDB endpoint with another database [inferred].
- **One online replication per source schema** at a time (DISCREPANCIES D17). Finish or stop the online task before
  starting another online task on APP.
- **Resetting the lab** to a fresh state: `docker compose --profile lab down -v`, then `up -d` again. That also
  deletes the console's users and tasks (the `mm-data` volume).

## 4. What the lab schema exercises (from ORACLE-QUICKSTART.md:104-115)

| Oracle feature | Table | What mm does |
|---|---|---|
| Sequence and BEFORE INSERT key trigger | CUSTOMERS | Sequence re-created, `DEFAULT nextval()`, live `setval` at cut-over |
| Identity, `SYS_GUID()` RAW(16), interval partitions | ORDERS | INT8 `unique_rowid`, RAW to BYTES with `uuid_v4()`, partitions folded |
| Composite key, DEFERRABLE foreign key | ORDER_ITEMS | Foreign key added NOT VALID, then validated after the load |
| Function-based and bitmap index | CUSTOMERS | Expression index; bitmap to plain index (flagged) |
| No primary key | AUDIT_LOG | Separate pass; reloaded inside the freeze |
| XMLTYPE, BLOB, 45-character name | PRODUCT_DOCUMENTS_... | STRING and BYTES; flagged because LogMiner cannot replicate names over 30 characters |
| Object-type column | CUSTOMER_ADDRESSES | Side-loaded as JSON, reloaded inside the freeze |
| Package, business trigger, (+) view, MV, synonym, scheduler job | | Leftover list with owner and handling |

Optional extras from the quickstart [read ORACLE-QUICKSTART.md:98-99]: interrupt the load and run it again (it
reloads cleanly; the console asks "Truncate and reload"); try **Convert** before the diagnostic (the gate refuses).

## Needs confirmation from KT

- The November demo script and its talking points, to align this one (Q10).
- Whether the console's automatic yes to Prepare's drop-and-re-create (section 3) is intended (Q18).
- Which demo application to show in the Application tab for the lab schema (Q51); `lab-sample` can be scanned but
  not run (`server.py:636-641`).
- Typical timings per step on the command-line lab, to set expectations under emulation.

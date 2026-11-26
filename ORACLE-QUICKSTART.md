# Oracle → CockroachDB with `mm`: quick start and test guide

`mm` is one button per migration phase. Each button stops at a gate and records
what it did in the Migration Blueprint (`blueprint.yaml`) in the workspace.

```
mm start → diagnose → decide → convert → prepare → load → [replicate] → finalize → verify → cutover → retire
```

Status: **validated end to end on 2026-10-22** against Oracle 23ai Free in the
local lab: online path with live writes, offline path, and the "source missing a
prerequisite → DBA script" path. Not yet run against a customer Oracle 19c/21c.

---

## 1. What the customer (or EA) needs

| Need | Why |
|---|---|
| podman or docker | Every tool runs in the `mm-toolbox` image: MOLT 1.4.3 and Replicator 1.5.0 (Oracle builds), Oracle Instant Client + SQL*Plus, osql, cockroach CLI. Oracle SQL runs through `bin/osql` (python-oracledb thin mode): on this machine when a Python here has `oracledb`, otherwise in the toolbox. Thin mode needs Oracle 12.1+ and TLS rather than Native Network Encryption; `MM_SQLPLUS=sqlplus` uses SQL*Plus instead |
| A migration user on Oracle | `SELECT ANY TABLE`, `FLASHBACK ANY TABLE`, `SELECT ANY DICTIONARY`; for online also `LOGMINING` (see `recipes/oracle.md` Phase 5) |
| Optional read-only diagnostic user | `collectors/oracle/README.md`; Diagnose can run before anything else is agreed |
| CockroachDB target URL | any tier |

Build the image once (5 min; amd64, runs under Rosetta on Apple Silicon):

```bash
cd ~/migration-console
podman build --arch amd64 -t mm-toolbox:latest -f tools/container/Containerfile .
ln -sf "$PWD/bin/mm" /usr/local/bin/mm      # or /opt/homebrew/bin on a Mac
mm doctor
```

Apple Silicon + podman 6: Rosetta must be on (`~/.config/containers/containers.conf`: `[machine] rosetta = true`,
then `podman machine ssh sudo touch /etc/containers/enable-rosetta` and restart the machine). Without it, Go binaries
segfault under QEMU.

## 1b. Prefer a UI? `mm-console`

`mm-console` opens a local web console (http://127.0.0.1:8790) with sign-in, source/target endpoints with Test connection, migration tasks with one button per step, the migration plan and the diagnostic kit. It runs the same `mm` steps. See `tools/console/README.md`.

## 2. A migration, button by button

```bash
mm start acme-orders --schema APP --downtime-minutes 30 --target advanced
vi ~/migrations/acme-orders/.mm.env           # MM_SOURCE_URL, MM_SOURCE_CDB_URL, MM_TARGET_URL (chmod 600)
mm doctor                                      # both databases reachable?

mm diagnose        # read-only: report.html, leftover list, recommended path
mm decide online   # or offline, after reviewing report.html with the customer
mm convert         # schema/target.sql + finalize.sql + edit-log.md, test-applied on a scratch DB
mm prepare         # source checks; if something's missing it writes schema/source-dba.sql and stops
mm load            # MOLT Fetch (PK tables) + PK-less tables + object-type side-load; records SCN
mm replicate start # online only; `mm replicate status` shows applied changes and errors
mm finalize        # indexes now; FKs and sequences wait for cut-over while replicating
mm verify          # MOLT Verify + row counts
mm cutover         # freeze → drain → reload unreplicable tables → final verify → FKs/sequences → switch
mm retire          # nothing connected to Oracle? cleanup script
```

`mm next` presses the next button. `mm status` shows the board. `mm report` opens the report.

## 3. Test it yourself in the lab (about 20 minutes)

```bash
L=~/migration-console/lab/oracle/lab.sh
$L up                     # Oracle 23ai Free + CockroachDB, seeded "difficult" retail schema (first run ~5 min)
$L status

# --- online path, with live writes ---
$L reset-target
mm start lab-online --schema APP --downtime-minutes 1 --customer "Lab Retail"
$L env > ~/migrations/lab-online/.mm.env
cd ~/migrations/lab-online
$L workload start         # ~1 order/s on Oracle from now on
mm diagnose && mm report  # look at report.html
mm decide online
mm convert                # read schema/edit-log.md
mm prepare                # on a fresh lab this STOPS: the sentinel table is missing
$L dba schema/source-dba.sql   # you play the customer DBA
mm prepare
mm load --app-users APP,APP_RW
mm replicate start
mm replicate status       # run a few times, watch "changes applied" grow
mm finalize
mm verify                 # expect a few "missing" rows: they are in flight
$L workload stop          # = the application's write freeze
mm cutover                # expect 7/7 tables match, then FKs + sequences
mm retire

# --- offline path ---
$L reset-target
mm start lab-offline --schema APP --downtime-minutes 120
$L env > ~/migrations/lab-offline/.mm.env
cd ~/migrations/lab-offline && mm next   # keep running `mm next` (decide offline when asked)
```

Things worth trying: interrupt `mm load` and rerun it (it reloads cleanly); run `mm convert` before `mm diagnose`
(the gate refuses); add an index on the target during replication and see why the method forbids it
(`lab/oracle/MOLT-FINDINGS.md` #9).

Teardown: `$L down` (asks first). Passwords for the lab are generated once in `~/.mm-lab/secrets`.

## 4. What the seeded lab schema exercises

| Oracle feature | Where | What mm does |
|---|---|---|
| Sequence + BEFORE INSERT PK trigger | CUSTOMERS | sequence recreated, `DEFAULT nextval()`, live `setval` at cut-over |
| Identity, `SYS_GUID()` RAW(16), interval partitioning | ORDERS | identity → INT8 unique_rowid, RAW → BYTES + `uuid_v4()`, partitions folded |
| Composite PK, DEFERRABLE FK | ORDER_ITEMS | FK added NOT VALID + VALIDATE after load |
| Function-based + bitmap index | CUSTOMERS | expression index; bitmap → plain index (flagged for review) |
| No primary key | AUDIT_LOG | separate `--skip-pk-check` pass; reloaded inside the freeze (replication would duplicate) |
| XMLTYPE + BLOB + 45-char name | PRODUCT_DOCUMENTS_… | STRING/BYTES; flagged: LogMiner can't replicate > 30-char names |
| Object type column | CUSTOMER_ADDRESSES | MOLT can't read it: read-only SQL*Plus side-load as JSON, reloaded in the freeze |
| Package (dynamic SQL, autonomous txn, CONNECT BY, ROWNUM), business trigger, view with (+), MV, synonym, scheduler job | — | leftover list with owner and handling |

## 5. Known limits (honest list)

- Validated on Oracle **23ai Free** only. MOLT/Replicator support 19c and 21c; mm passes `--allowUnsupportedOracleVersion` automatically on 23ai.
- Failback (CockroachDB → Oracle) is in `recipes/oracle.md` but not yet a button or lab-tested.
- PL/SQL (`app/plsql.py`, console PL/SQL tab): built-in rules (`app/plsql_rules.py`, ora2pg-style rewrites adapted to
  CockroachDB PL/pgSQL) convert the units whose constructs all have a faithful rewrite. AI converts the rest when it is on.
  Every conversion is compiled and proven against Oracle. The rules also cover `(+)` joins (→ LEFT JOIN), CONNECT BY
  (→ WITH RECURSIVE) and ROWNUM (→ LIMIT where it selects the same rows). Dynamic SQL, autonomous transactions, package
  state, collections and SQLCODE/SQLERRM are left to AI or an engineer, and the report gives the reason.
  `tools/test_plsql_rules.py` checks the rules, and with `PLSQL_TEST_CRDB_URL` set it compiles and runs them on a cluster.
  What CockroachDB v26.2 PL/pgSQL does and doesn't support, and where Oracle and CockroachDB differ: `docs/plsql-crdb-compatibility.md`.
- The leftover list statuses (open/done/waived) are tracked by hand for now.
- Bulk load uses `--direct-copy`; for large databases add a bucket (`recipes/oracle.md` Phase 6).
- The `diagnose` estimate (fixed minimums for finalize/verify/switch) and `assess.py`'s approach can disagree on very small databases.

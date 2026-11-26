# Recipe: Oracle -> CockroachDB

> **Use `bin/mm` to run this recipe** (see `ORACLE-QUICKSTART.md`). Validated 2026-10-22 on the Oracle lab. Lessons that changed this recipe: Replicator also needs `SUPPLEMENTAL LOG DATA (PRIMARY KEY)` and a `REPLICATOR_SENTINEL` table; tables without a PK or with object types are bulk-loaded separately and reloaded inside the cut-over freeze; never change the target schema while replicating (FKs at cut-over).

Covers Oracle 19c Enterprise and 21c Express (MOLT Fetch/Verify support matrix); Replicator lists 19c+. Older versions (11g/12c) use AWS DMS for the data path (see `sqlserver.md` for the DMS mechanics) or upgrade first. Tools: `molt convert oracle`, `molt fetch`, `replicator oraclelogminer`, `molt verify`.

```
SOURCE='oracle://MIGRATION_USER:***@src-host:1521/APPPDB'        # PDB service
SOURCE_CDB='oracle://C##MIGRATION_USER:***@src-host:1521/ORCLCDB' # CDB root (multitenant only)
TARGET='postgresql://migration_user:***@crdb-host:26257/appdb?sslmode=verify-full'
```

Oracle identifiers are upper case. Decide in Convert whether to lower-case everything on target (recommended, then run Fetch/Verify without `--case-sensitive`) or keep upper case with quoted identifiers and `--case-sensitive`.

---

## Phase 4 Convert

```bash
# DDL export without storage clauses
sqlplus -s MIGRATION_USER/***@APPPDB <<'EOF' > $BP/schema/source.sql
SET LONG 2000000 PAGESIZE 0 LINESIZE 32767 TRIMSPOOL ON FEEDBACK OFF HEADING OFF
EXEC DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM,'STORAGE',FALSE);
EXEC DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM,'TABLESPACE',FALSE);
EXEC DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM,'SEGMENT_ATTRIBUTES',FALSE);
EXEC DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM,'SQLTERMINATOR',TRUE);
SELECT DBMS_METADATA.GET_DDL('TABLE', table_name, 'APP') FROM all_tables WHERE owner='APP' ORDER BY table_name;
SELECT DBMS_METADATA.GET_DDL('SEQUENCE', sequence_name, 'APP') FROM all_sequences WHERE sequence_owner='APP';
SELECT DBMS_METADATA.GET_DDL('INDEX', index_name, 'APP') FROM all_indexes WHERE owner='APP' AND index_type <> 'LOB';
EOF

molt convert oracle --schema $BP/schema/source.sql \
  --url 'postgres://root@localhost:26257?sslmode=disable' --format crdb --out $BP/schema/target.sql
```

Oracle-specific edits:

| Hit | Edit |
|---|---|
| R-ORA-042 NUMBER without scale holding integers | `INT8` (type-map `"source_type": "number", "crdb_type": "INT8"` per column) |
| `NUMBER(p,s)` | `DECIMAL(p,s)`; `NUMBER(1)` used as flag -> `BOOL` |
| R-ORA-043 DATE | `TIMESTAMP` |
| `VARCHAR2(n CHAR)` / `NVARCHAR2` | `STRING(n)` |
| `CLOB`/`NCLOB` | `STRING`; `BLOB`/`RAW`/`LONG RAW` -> `BYTES` |
| R-ORA-045 `TIMESTAMP WITH LOCAL TIME ZONE` | `TIMESTAMPTZ` |
| R-ORA-040 ROWID/UROWID/BFILE | drop or `STRING` pointer |
| R-ORA-041 object types / VARRAY / nested tables | JSONB or child tables |
| Sequence-backed PK via trigger (`:NEW.id := seq.NEXTVAL`) | `id INT8 DEFAULT nextval('seq')` or `unique_rowid()`; delete the trigger |
| `SYS_GUID()` default | `gen_random_uuid()` with `UUID` column |
| Function-based indexes | expression indexes |
| Bitmap indexes | plain or inverted index; usually drop |
| R-ORA-092 names > 30 chars | none in Oracle <12.2; if longer, rename before replication |
| Packages, procedures, DBMS_* jobs | park in `$BP/schema/routines/` for PL/pgSQL rewrite; score per assess/scoring.md |

**Gate / Blueprint writes:** as postgres.md.

---

## Phase 5 Prepare

Source grants (Fetch):

```sql
CREATE USER migration_user IDENTIFIED BY "***";
GRANT CONNECT, CREATE SESSION TO migration_user;
GRANT SELECT ANY TABLE, FLASHBACK ANY TABLE TO migration_user;      -- or per-table SELECT + FLASHBACK
GRANT SELECT ON ALL_USERS, DBA_USERS, DBA_OBJECTS, DBA_SYNONYMS, DBA_TABLES TO migration_user;
GRANT SELECT ON V_$DATABASE, V_$SESSION, V_$TRANSACTION TO migration_user;  -- replication checkpoint (skip with --ignore-replication-check)
GRANT SELECT_CATALOG_ROLE TO migration_user;   -- DBMS_METADATA.GET_DDL on the app schema (mm convert); found in console test 2026-10-24
```

Additional for Replicator (LogMiner), run as SYSDBA on the CDB:

```sql
ALTER DATABASE ARCHIVELOG;                              -- requires MOUNT state if not already on
ALTER DATABASE ADD SUPPLEMENTAL LOG DATA (ALL) COLUMNS;
ALTER DATABASE ADD SUPPLEMENTAL LOG DATA (PRIMARY KEY) COLUMNS;   -- Replicator preflight requires this too (verified 2026-10-22)
ALTER DATABASE FORCE LOGGING;
CREATE USER c##migration_user IDENTIFIED BY "***" CONTAINER=ALL;
GRANT CREATE SESSION, SET CONTAINER, LOGMINING, SELECT ANY TRANSACTION, EXECUTE_CATALOG_ROLE TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$LOGMNR_CONTENTS, V_$LOG, V_$LOGFILE, V_$ARCHIVED_LOG, V_$DATABASE TO c##migration_user CONTAINER=ALL;
GRANT SELECT ANY TABLE TO c##migration_user CONTAINER=ALL;
-- redo/archive retention must cover the longest expected Replicator outage
```

TLS (TCPS): put a TNS alias in `tnsnames.ora`, an auto-login `cwallet.sso`, and pass `--source-oracle-wallet-location` (Verify) / `--sourceOracleWalletLocation` (Replicator). Needs the Instant Client `basic` package on the MOLT host.

Target: as postgres.md, plus `CREATE SCHEMA app;` if keeping the Oracle schema name instead of `public`.

**Gate:** `molt verify --rows=false --schema-filter 'app'` passes; `SELECT log_mode, supplemental_log_data_pk, supplemental_log_data_all, force_logging FROM v$database` shows ARCHIVELOG / YES / YES / YES for Delta migrations.

---

## Phase 6 Load

`--schema-filter` is required for Oracle (case-insensitive).

```bash
molt fetch --source "$SOURCE" --source-cdb "$SOURCE_CDB" --target "$TARGET" \
  --bucket-path "$BUCKET" \
  --schema-filter 'app' \
  --table-handling truncate-if-exists \
  --export-concurrency 8 --table-concurrency 4 --row-batch-size 50000 \
  --type-map-file $BP/schema/type-map.json \
  --oracle-application-users APP_RW,APP_BATCH \
  --metrics-listen-addr 0.0.0.0:3030 --non-interactive 2>&1 | tee $BP/logs/fetch.log
```

- Bulk-only: add `--ignore-replication-check` and drop `--oracle-application-users`.
- `--source-cdb` only for multitenant databases.
- Fetch logs the snapshot SCN (`cdc_cursor`) and a backfill SCN; record both.
- LOB-heavy tables: lower `--row-batch-size` (10000) and raise MOLT host memory.

**Gate / Blueprint writes:** as postgres.md plus SCN values.

---

## Phase 7 Replicate

```bash
replicator oraclelogminer \
  --sourceConn "$SOURCE_CDB" --sourcePDBConn "$SOURCE" \
  --targetConn "$TARGET" \
  --sourceSchema APP \
  --targetSchema appdb.public \
  --scn <cdc_cursor SCN> --backfillFromSCN <backfill SCN> \
  --stagingSchema appdb._replicator --stagingCreateSchema \
  --metricsAddr :30005 --logDestination $BP/logs/replicator.log
```

Known gaps to design around (from the assessment): tables or columns with names over 30 characters, UDT/VARRAY/nested columns, CLOB over 4000 characters, LOB-only UPDATEs, XMLTYPE. Tables that hit these stay in a bulk-only wave that loads inside the cutover window.

Restart: same flags; the SCN comes from `appdb._replicator._oracle_checkpoint`.

### Choosing where CDC starts (online path only)

By default (**Automatic**) CDC starts at the full load's snapshot SCN, so nothing is missed or applied twice. To start somewhere else:

```bash
mm scn check 806884                          # or: mm scn check --time "2026-11-03 14:00:00"   (Oracle server time)
mm replicate start --scn 806884              # or: --scn-time "2026-11-03 14:00:00"; add --reset if replication ran before
```

`mm scn check` is read-only. It confirms:
- the SCN is in the past;
- the redo and archived logs from it to now are still on disk (on RDS: `rdsadmin` archivelog retention hours);
- supplemental logging is on;
- whether a previous replication checkpoint would take precedence (`--reset` drops it).

The console shows the same choice on the task's Replication tab, with a Check button.

Use it when:
- **The data reached CockroachDB another way, consistent as of one SCN.** For example, tables exported with `expdp … FLASHBACK_SCN=<n>` or `SELECT … AS OF SCN <n>` and imported. Then start CDC at that `<n>`. If no `mm load` ran for the task, mm asks you to confirm and records the load phase as "loaded outside mm, consistent as of SCN n".
- **You are restarting CDC from a known point** after a problem on the target (`--reset`).

MOLT Fetch 1.4.3 can't load *as of* a chosen SCN; it always takes its own snapshot. So a full load at an SCN you pick is done with an export like the ones above, then `replicate start --scn`.

The chosen mode, SCN, time and user are saved in `mm-state.json` (`scn_choice`) and shown in `mm status` and the console.

**Gate:** applied SCN within 10 s of `SELECT current_scn FROM v$database` for 30 min.

---

## Phase 8 Finalize

As postgres.md. Sequences:

```sql
-- source
SELECT sequence_name, last_number FROM all_sequences WHERE sequence_owner='APP';
-- target
SELECT setval('app.order_seq', <last_number> + cache_size);
```

---

## Phase 9 Verify

```bash
molt verify --source "$SOURCE" --source-cdb "$SOURCE_CDB" --target "$TARGET" \
  --schema-filter 'app' --concurrency 8 --non-interactive \
  --log-file $BP/logs/verify-$(date +%F-%H%M).log
```

Filtered (partial) verify is not supported for Oracle. For tables too large to verify fully in the window, compare `COUNT(*)` and a `SUM(ORA_HASH(pk))` on source versus `SUM(fnv64(pk::STRING))` bucketed by PK range on target, and record the method as an accepted exception.

---

## Phase 10 Cut over and failback

As postgres.md. Failback to Oracle:

```bash
replicator start --targetConn "$SOURCE" --stagingConn "$TARGET" \
  --stagingSchema appdb._replicator --bindAddr :30004 \
  --tlsCertificate $BP/certs/server.crt --tlsPrivateKey $BP/certs/server.key \
  --targetOracleWalletLocation /opt/oracle/wallet   # if TCPS
```

Changefeed webhook path is the upper-case schema: `webhook-https://host:30004/APP`. Oracle tables with `GENERATED ALWAYS AS IDENTITY` reject failback writes; change them to `GENERATED BY DEFAULT AS IDENTITY` first. `--disableOracleSequenceSync` if sequences must not be advanced by the failback stream. Note: `--targetOracleWalletLocation` and `--disableOracleSequenceSync` appear in the Replicator docs but are not present in the locally installed replicator v1.3.4; check `replicator start --help` on the version you deploy.

---

## Phase 11 Retire

Drop `c##migration_user`, turn supplemental logging back to its previous level if it was enabled only for the migration (`ALTER DATABASE DROP SUPPLEMENTAL LOG DATA (ALL) COLUMNS`), and archive the wallet. Everything else as postgres.md.

# Source Discovery Questionnaire (Collect phase fallback)

Use this when intake I13 is No: the customer cannot run the read-only collector script. It asks for the same fifteen sections, in the same order, with the same field IDs the collector scripts emit, so the Assess phase consumes either input without change.

For every section: what to provide, an example of the expected shape, and one query per engine a DBA can run by hand. Queries are read-only catalog or statistics queries. Replace `<schema>` with the schema(s) in scope.

## Data-handling rules

| Allowed to share | Not allowed |
|---|---|
| DDL (CREATE statements), object names, column names and types | Row data of any table |
| Counts, sizes, statistics, histograms, query text with literals stripped | Credentials, connection strings with passwords, private keys |
| Anonymized or synthetic sample rows, if the customer chooses to provide them | PII, secrets stored in tables, unredacted query literals |
| Configuration parameters (wal_level, binlog settings, NLS, collation) | Backup files or dumps containing data |

If a section cannot be shared, write `WITHHELD` and the reason. Assess marks the affected rules as unknown rather than pass.

---

## C01_object_inventory: object inventory by type, sizes, row counts, LOB sizes

Provide: one row per object type per schema with count; one row per table with estimated rows, total size, and LOB/TOAST size; the 20 largest tables.

Example:

| schema | table | est_rows | total_mb | lob_mb |
|---|---|---|---|---|
| app | orders | 412,000,000 | 96,400 | 12,100 |

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT schemaname, relname, n_live_tup, pg_total_relation_size(relid)/1048576 AS total_mb, (pg_total_relation_size(relid)-pg_relation_size(relid)-pg_indexes_size(relid))/1048576 AS toast_mb FROM pg_stat_user_tables ORDER BY 4 DESC;` plus `SELECT nspname, relkind, count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE nspname NOT IN ('pg_catalog','information_schema') GROUP BY 1,2;` |
| MySQL | `SELECT table_schema, table_name, table_rows, (data_length+index_length)/1048576 AS total_mb FROM information_schema.tables WHERE table_schema NOT IN ('mysql','sys','performance_schema','information_schema') ORDER BY 4 DESC;` |
| Oracle | `SELECT owner, segment_name, segment_type, SUM(bytes)/1048576 mb FROM dba_segments WHERE owner IN ('<SCHEMA>') GROUP BY owner, segment_name, segment_type ORDER BY 4 DESC;` plus `SELECT owner, object_type, COUNT(*) FROM dba_objects WHERE owner IN ('<SCHEMA>') GROUP BY owner, object_type;` and `SELECT table_name, num_rows FROM dba_tables WHERE owner='<SCHEMA>';` |
| SQL Server | `SELECT s.name, t.name, SUM(p.rows) AS rows, SUM(a.total_pages)*8/1024 AS total_mb, SUM(CASE WHEN a.type=2 THEN a.total_pages ELSE 0 END)*8/1024 AS lob_mb FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id JOIN sys.partitions p ON p.object_id=t.object_id JOIN sys.allocation_units a ON a.container_id=p.partition_id WHERE p.index_id IN (0,1) GROUP BY s.name, t.name ORDER BY 4 DESC;` |
| CockroachDB | `SELECT schema_name, table_name, estimated_row_count, (SELECT sum(range_size_mb) FROM [SHOW RANGES FROM TABLE ...]) FROM crdb_internal.table_row_statistics ...` in practice: `SELECT * FROM crdb_internal.table_row_statistics;` plus `SHOW RANGES FROM DATABASE <db> WITH DETAILS;` summed per table |

## C02_tables_without_pk: tables without a primary key or unique index

Provide: list of tables with no PK; for each, whether a unique NOT NULL index exists that could serve as the key.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE c.relkind='r' AND n.nspname NOT IN ('pg_catalog','information_schema') AND NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid=c.oid AND contype='p');` |
| MySQL | `SELECT t.table_schema, t.table_name FROM information_schema.tables t LEFT JOIN information_schema.table_constraints k ON k.table_schema=t.table_schema AND k.table_name=t.table_name AND k.constraint_type='PRIMARY KEY' WHERE t.table_type='BASE TABLE' AND k.constraint_name IS NULL AND t.table_schema NOT IN ('mysql','sys','performance_schema','information_schema');` |
| Oracle | `SELECT t.owner, t.table_name FROM dba_tables t WHERE t.owner='<SCHEMA>' AND NOT EXISTS (SELECT 1 FROM dba_constraints c WHERE c.owner=t.owner AND c.table_name=t.table_name AND c.constraint_type='P');` |
| SQL Server | `SELECT s.name, t.name FROM sys.tables t JOIN sys.schemas s ON s.schema_id=t.schema_id WHERE NOT EXISTS (SELECT 1 FROM sys.key_constraints k WHERE k.parent_object_id=t.object_id AND k.type='PK');` |
| CockroachDB | `SELECT table_schema, table_name FROM information_schema.tables t WHERE table_type='BASE TABLE' AND NOT EXISTS (SELECT 1 FROM information_schema.table_constraints c WHERE c.table_name=t.table_name AND c.table_schema=t.table_schema AND constraint_type='PRIMARY KEY');` (hidden rowid tables show as PK on rowid; also check `SHOW CREATE TABLE`) |

## C03_pk_types: primary key and leading index column types

Provide: for every PK and every secondary index, the leading column and its type, and whether it is sequence-backed (SERIAL, AUTO_INCREMENT, IDENTITY, DEFAULT nextval), monotonically increasing (timestamp, date), or random (UUID). Count of each class.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT n.nspname, c.relname, a.attname, format_type(a.atttypid,a.atttypmod), a.attidentity, pg_get_expr(d.adbin,d.adrelid) AS default FROM pg_index i JOIN pg_class c ON c.oid=i.indrelid JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_attribute a ON a.attrelid=c.oid AND a.attnum=i.indkey[0] LEFT JOIN pg_attrdef d ON d.adrelid=c.oid AND d.adnum=a.attnum WHERE n.nspname NOT IN ('pg_catalog','information_schema') ORDER BY 1,2;` |
| MySQL | `SELECT s.table_schema, s.table_name, s.index_name, s.column_name, c.column_type, c.extra FROM information_schema.statistics s JOIN information_schema.columns c USING (table_schema, table_name, column_name) WHERE s.seq_in_index=1 AND s.table_schema NOT IN ('mysql','sys','performance_schema','information_schema');` |
| Oracle | `SELECT ic.table_name, ic.index_name, ic.column_name, tc.data_type, tc.identity_column FROM dba_ind_columns ic JOIN dba_tab_columns tc ON tc.owner=ic.table_owner AND tc.table_name=ic.table_name AND tc.column_name=ic.column_name WHERE ic.column_position=1 AND ic.table_owner='<SCHEMA>';` plus `SELECT table_name, column_name FROM dba_tab_identity_cols WHERE owner='<SCHEMA>';` |
| SQL Server | `SELECT OBJECT_SCHEMA_NAME(i.object_id), OBJECT_NAME(i.object_id), i.name, c.name, ty.name, c.is_identity, i.is_primary_key FROM sys.indexes i JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id AND ic.key_ordinal=1 JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id JOIN sys.types ty ON ty.user_type_id=c.user_type_id WHERE OBJECTPROPERTY(i.object_id,'IsUserTable')=1;` |
| CockroachDB | `SELECT table_name, index_name, column_name, direction FROM [SHOW INDEXES FROM DATABASE <db>] WHERE seq_in_index=1;` plus `SELECT * FROM crdb_internal.ranges_no_leases` hot ranges via `SELECT * FROM crdb_internal.kv_node_status` and DB Console Hot Ranges |

## C04_type_histogram: data type histogram

Provide: count of columns per data type (with precision/scale where relevant), and the list of columns using: INT4 vs INT8, UNSIGNED, TINYINT(1), ENUM/SET, NUMBER(p,s) with s>0 or p unspecified, FLOAT(n), DATE, TIMESTAMP precision, ON UPDATE CURRENT_TIMESTAMP, zero dates, XML, spatial, BFILE/ROWID/UROWID/UDT/VARRAY/nested tables, JSON vs JSONB, arrays, range types, citext, money, hstore, tsvector, composite types, domains, generated columns.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT format_type(a.atttypid,a.atttypmod) AS type, t.typtype, count(*) FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid JOIN pg_namespace n ON n.oid=c.relnamespace JOIN pg_type t ON t.oid=a.atttypid WHERE c.relkind IN ('r','p') AND a.attnum>0 AND NOT a.attisdropped AND n.nspname NOT IN ('pg_catalog','information_schema') GROUP BY 1,2 ORDER BY 3 DESC;` (typtype: b base, e enum, c composite, d domain, r range) |
| MySQL | `SELECT column_type, count(*) FROM information_schema.columns WHERE table_schema NOT IN ('mysql','sys','performance_schema','information_schema') GROUP BY 1 ORDER BY 2 DESC;` plus `SELECT table_name, column_name, extra FROM information_schema.columns WHERE extra LIKE '%on update%';` |
| Oracle | `SELECT data_type, data_precision, data_scale, count(*) FROM dba_tab_columns WHERE owner='<SCHEMA>' GROUP BY data_type, data_precision, data_scale ORDER BY 4 DESC;` |
| SQL Server | `SELECT ty.name, c.precision, c.scale, count(*) FROM sys.columns c JOIN sys.types ty ON ty.user_type_id=c.user_type_id WHERE OBJECTPROPERTY(c.object_id,'IsUserTable')=1 GROUP BY ty.name, c.precision, c.scale ORDER BY 4 DESC;` |
| CockroachDB | `SELECT data_type, count(*) FROM information_schema.columns WHERE table_schema NOT IN ('pg_catalog','information_schema','crdb_internal','pg_extension') GROUP BY 1 ORDER BY 2 DESC;` |

## C05_collation: collations, identifier casing, NLS settings

Provide: database default collation and character set; columns with non-default collation; whether identifiers are mixed case or quoted; Oracle NLS parameters; SQL Server case-insensitive collation in use.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT datname, datcollate, datctype, pg_encoding_to_char(encoding) FROM pg_database;` plus `SELECT table_schema, table_name, column_name, collation_name FROM information_schema.columns WHERE collation_name IS NOT NULL;` plus `SELECT relname FROM pg_class WHERE relname <> lower(relname);` |
| MySQL | `SELECT @@character_set_database, @@collation_database, @@lower_case_table_names;` plus `SELECT table_schema, table_name, column_name, collation_name FROM information_schema.columns WHERE collation_name IS NOT NULL AND collation_name <> @@collation_database;` |
| Oracle | `SELECT parameter, value FROM nls_database_parameters WHERE parameter IN ('NLS_CHARACTERSET','NLS_NCHAR_CHARACTERSET','NLS_SORT','NLS_COMP','NLS_LENGTH_SEMANTICS','NLS_DATE_FORMAT','NLS_TIMESTAMP_FORMAT');` plus `SELECT object_name FROM dba_objects WHERE owner='<SCHEMA>' AND object_name <> UPPER(object_name);` |
| SQL Server | `SELECT name, collation_name FROM sys.databases;` plus `SELECT OBJECT_NAME(object_id), name, collation_name FROM sys.columns WHERE collation_name IS NOT NULL AND collation_name <> DATABASEPROPERTYEX(DB_NAME(),'Collation');` |
| CockroachDB | `SHOW COLLATIONS;` is not needed; provide `SELECT table_name, column_name, data_type FROM information_schema.columns WHERE data_type LIKE '%COLLATE%';` and `SHOW CLUSTER SETTING sql.defaults.default_int_size;` |

## C06_sequences: sequences and identity columns with current values

Provide: every sequence and identity column, owning table and column, data type, increment, current value, cache setting.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT schemaname, sequencename, data_type, increment_by, last_value, cache_size FROM pg_sequences;` plus `SELECT table_schema, table_name, column_name, is_identity, identity_generation FROM information_schema.columns WHERE is_identity='YES' OR column_default LIKE 'nextval%';` |
| MySQL | `SELECT table_schema, table_name, auto_increment FROM information_schema.tables WHERE auto_increment IS NOT NULL AND table_schema NOT IN ('mysql','sys','performance_schema','information_schema');` |
| Oracle | `SELECT sequence_owner, sequence_name, increment_by, last_number, cache_size FROM dba_sequences WHERE sequence_owner='<SCHEMA>';` plus `SELECT table_name, column_name, sequence_name FROM dba_tab_identity_cols WHERE owner='<SCHEMA>';` |
| SQL Server | `SELECT SCHEMA_NAME(schema_id), name, current_value, increment, cache_size FROM sys.sequences;` plus `SELECT OBJECT_SCHEMA_NAME(object_id), OBJECT_NAME(object_id), name, last_value, increment_value FROM sys.identity_columns;` |
| CockroachDB | `SELECT sequence_schema, sequence_name, data_type, increment FROM information_schema.sequences;` plus `SELECT last_value FROM <schema>.<sequence>;` per sequence, and `SHOW CREATE ALL SEQUENCES;` |

## C07_routines: stored procedures, functions, packages, triggers, jobs

Provide: count by type and language; per object, line count; which are called by the application versus only by other routines; triggers per table with timing and event; scheduled jobs.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT n.nspname, p.prokind, l.lanname, count(*), sum(array_length(string_to_array(p.prosrc, E'\n'),1)) AS lines FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace JOIN pg_language l ON l.oid=p.prolang WHERE n.nspname NOT IN ('pg_catalog','information_schema') GROUP BY 1,2,3;` plus `SELECT event_object_table, trigger_name, action_timing, event_manipulation FROM information_schema.triggers;` plus `SELECT rulename, tablename FROM pg_rules WHERE schemaname NOT IN ('pg_catalog');` |
| MySQL | `SELECT routine_schema, routine_type, count(*), sum(length(routine_definition)) FROM information_schema.routines WHERE routine_schema NOT IN ('mysql','sys') GROUP BY 1,2;` plus `SELECT event_object_table, trigger_name, action_timing, event_manipulation FROM information_schema.triggers;` plus `SELECT event_schema, event_name, status FROM information_schema.events;` |
| Oracle | `SELECT owner, object_type, count(*) FROM dba_objects WHERE owner='<SCHEMA>' AND object_type IN ('PROCEDURE','FUNCTION','PACKAGE','PACKAGE BODY','TRIGGER','TYPE','TYPE BODY','JOB','SCHEDULE') GROUP BY owner, object_type;` plus `SELECT owner, name, type, count(*) AS lines FROM dba_source WHERE owner='<SCHEMA>' GROUP BY owner, name, type ORDER BY 4 DESC;` plus `SELECT table_name, trigger_name, trigger_type, triggering_event FROM dba_triggers WHERE owner='<SCHEMA>';` |
| SQL Server | `SELECT type_desc, count(*), sum(len(definition)) FROM sys.sql_modules m JOIN sys.objects o ON o.object_id=m.object_id WHERE o.is_ms_shipped=0 GROUP BY type_desc;` plus `SELECT OBJECT_NAME(parent_id), name, is_instead_of_trigger FROM sys.triggers;` plus `SELECT name, enabled FROM msdb.dbo.sysjobs;` |
| CockroachDB | `SELECT routine_schema, routine_type, external_language, count(*) FROM information_schema.routines WHERE routine_schema NOT IN ('pg_catalog','information_schema','crdb_internal') GROUP BY 1,2,3;` plus `SHOW CREATE ALL TRIGGERS;` (v24.3+) and `SELECT * FROM [SHOW SCHEDULES];` |

## C08_partitioning_special: partitioning, IOTs, clustered, materialized views, synonyms, FDWs, dblinks, inheritance

Provide: partitioned tables with strategy and partition count; index-organized or clustered tables; materialized views and refresh method; synonyms; foreign tables or linked servers; table inheritance.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT n.nspname, c.relname, p.partstrat, (SELECT count(*) FROM pg_inherits WHERE inhparent=c.oid) AS parts FROM pg_partitioned_table p JOIN pg_class c ON c.oid=p.partrelid JOIN pg_namespace n ON n.oid=c.relnamespace;` plus `SELECT inhrelid::regclass, inhparent::regclass FROM pg_inherits i JOIN pg_class c ON c.oid=i.inhrelid WHERE NOT c.relispartition;` plus `SELECT schemaname, matviewname FROM pg_matviews;` plus `SELECT foreign_table_schema, foreign_table_name, foreign_server_name FROM information_schema.foreign_tables;` |
| MySQL | `SELECT table_schema, table_name, partition_method, count(*) FROM information_schema.partitions WHERE partition_name IS NOT NULL GROUP BY 1,2,3;` plus `SELECT table_schema, table_name, engine FROM information_schema.tables WHERE engine NOT IN ('InnoDB');` |
| Oracle | `SELECT owner, table_name, partitioning_type, subpartitioning_type, partition_count FROM dba_part_tables WHERE owner='<SCHEMA>';` plus `SELECT table_name, iot_type, cluster_name FROM dba_tables WHERE owner='<SCHEMA>' AND (iot_type IS NOT NULL OR cluster_name IS NOT NULL);` plus `SELECT mview_name, refresh_method, refresh_mode FROM dba_mviews WHERE owner='<SCHEMA>';` plus `SELECT synonym_name, table_owner, table_name, db_link FROM dba_synonyms WHERE owner='<SCHEMA>';` plus `SELECT db_link, host FROM dba_db_links;` |
| SQL Server | `SELECT OBJECT_SCHEMA_NAME(p.object_id), OBJECT_NAME(p.object_id), ps.name, count(DISTINCT p.partition_number) FROM sys.partitions p JOIN sys.indexes i ON i.object_id=p.object_id AND i.index_id=p.index_id JOIN sys.partition_schemes ps ON ps.data_space_id=i.data_space_id GROUP BY p.object_id, ps.name;` plus `SELECT name FROM sys.views v WHERE EXISTS (SELECT 1 FROM sys.indexes WHERE object_id=v.object_id);` (indexed views) plus `SELECT name, data_source FROM sys.servers WHERE is_linked=1;` plus `SELECT name FROM sys.synonyms;` |
| CockroachDB | `SHOW PARTITIONS FROM DATABASE <db>;` plus `SELECT schema_name, name FROM crdb_internal.tables WHERE ... ` for materialized views: `SELECT table_schema, table_name FROM information_schema.tables WHERE table_type='MATERIALIZED VIEW';` plus zone configs: `SHOW ZONE CONFIGURATIONS;` |

## C09_constraints_indexes: FKs, CHECKs, secondary, expression, prefix, hash, exclusion, RLS, deferrable

Provide: counts of FKs (and cross-schema FKs), CHECK constraints, secondary indexes by access method (btree, hash, gin, gist, brin, spatial, fulltext, columnstore), expression and partial indexes, prefix indexes, exclusion constraints, deferrable constraints, row-level security policies, unique constraints with NULLs.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT contype, condeferrable, count(*) FROM pg_constraint c JOIN pg_namespace n ON n.oid=c.connamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') GROUP BY 1,2;` plus `SELECT am.amname, count(*) FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid JOIN pg_am am ON am.oid=c.relam JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema') GROUP BY 1;` plus `SELECT count(*) FILTER (WHERE indexprs IS NOT NULL) AS expr, count(*) FILTER (WHERE indpred IS NOT NULL) AS partial FROM pg_index;` plus `SELECT schemaname, tablename, policyname FROM pg_policies;` |
| MySQL | `SELECT constraint_type, count(*) FROM information_schema.table_constraints WHERE table_schema NOT IN ('mysql','sys','performance_schema','information_schema') GROUP BY 1;` plus `SELECT index_type, count(DISTINCT table_schema, table_name, index_name) FROM information_schema.statistics WHERE table_schema NOT IN ('mysql','sys','performance_schema','information_schema') GROUP BY 1;` plus `SELECT table_name, index_name, column_name, sub_part FROM information_schema.statistics WHERE sub_part IS NOT NULL;` (prefix indexes) |
| Oracle | `SELECT constraint_type, deferrable, count(*) FROM dba_constraints WHERE owner='<SCHEMA>' GROUP BY 1,2;` plus `SELECT index_type, uniqueness, count(*) FROM dba_indexes WHERE owner='<SCHEMA>' GROUP BY 1,2;` plus `SELECT count(*) FROM dba_constraints WHERE owner='<SCHEMA>' AND constraint_type='R' AND r_owner <> owner;` (cross-schema FKs) plus `SELECT object_name, policy_name FROM dba_policies WHERE object_owner='<SCHEMA>';` (VPD) |
| SQL Server | `SELECT type_desc, is_disabled, count(*) FROM sys.foreign_keys GROUP BY 1,2 UNION ALL SELECT 'CHECK', is_disabled, count(*) FROM sys.check_constraints GROUP BY is_disabled;` plus `SELECT type_desc, has_filter, count(*) FROM sys.indexes WHERE OBJECTPROPERTY(object_id,'IsUserTable')=1 GROUP BY 1,2;` plus `SELECT name FROM sys.security_policies;` (RLS) plus `SELECT OBJECT_NAME(object_id), name FROM sys.columns WHERE is_computed=1;` |
| CockroachDB | `SELECT constraint_type, count(*) FROM information_schema.table_constraints WHERE table_schema NOT IN ('pg_catalog','information_schema','crdb_internal') GROUP BY 1;` plus `SELECT index_type, count(*) FROM crdb_internal.table_indexes WHERE descriptor_id > 100 GROUP BY 1;` plus `SHOW POLICIES` per table (v25.2+) |

## C10_privileges: users, roles, column-level privileges

Provide: roles and users with access to in-scope objects; any column-level grants; ownership per schema; authentication method (password, LDAP, Kerberos, IAM).

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT grantee, privilege_type, count(*) FROM information_schema.role_table_grants WHERE table_schema NOT IN ('pg_catalog','information_schema') GROUP BY 1,2;` plus `SELECT grantee, table_name, column_name, privilege_type FROM information_schema.column_privileges WHERE table_schema NOT IN ('pg_catalog','information_schema') LIMIT 100;` plus `SELECT rolname, rolsuper, rolcanlogin FROM pg_roles WHERE rolname NOT LIKE 'pg_%';` |
| MySQL | `SELECT user, host FROM mysql.user;` plus `SELECT grantee, table_schema, privilege_type, count(*) FROM information_schema.table_privileges GROUP BY 1,2,3;` plus `SELECT grantee, table_name, column_name, privilege_type FROM information_schema.column_privileges;` |
| Oracle | `SELECT grantee, privilege, count(*) FROM dba_tab_privs WHERE owner='<SCHEMA>' GROUP BY 1,2;` plus `SELECT grantee, table_name, column_name, privilege FROM dba_col_privs WHERE owner='<SCHEMA>';` plus `SELECT username, authentication_type, profile FROM dba_users WHERE oracle_maintained='N';` |
| SQL Server | `SELECT dp.name, dp.type_desc, dp.authentication_type_desc FROM sys.database_principals dp WHERE dp.type IN ('S','U','G','R') AND dp.principal_id>4;` plus `SELECT USER_NAME(grantee_principal_id), OBJECT_NAME(major_id), COL_NAME(major_id, minor_id), permission_name FROM sys.database_permissions WHERE class=1 AND minor_id>0;` (column grants) |
| CockroachDB | `SHOW GRANTS ON DATABASE <db>;` plus `SHOW GRANTS ON ALL TABLES IN SCHEMA <schema>;` plus `SHOW USERS;` plus `SHOW DEFAULT PRIVILEGES;` |

## C11_workload: top SQL, long-running queries, lock waits, throughput, write rate, connections, peak resources

Provide: top 50 statements by total time and by calls with literals stripped; statements with mean time over 1 s; lock wait or deadlock counts over 7 days; transactions per second peak and p95; WAL or redo generated per hour over 7 days; per-table insert/update/delete counts; peak and p95 connections; peak and p95 CPU, memory, IOPS over 30 days.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT queryid, calls, total_exec_time, mean_exec_time, rows, left(query,200) FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 50;` plus `SELECT relname, n_tup_ins, n_tup_upd, n_tup_del, n_tup_hot_upd FROM pg_stat_user_tables ORDER BY n_tup_ins+n_tup_upd+n_tup_del DESC;` plus `SELECT xact_commit, xact_rollback, deadlocks, conflicts FROM pg_stat_database WHERE datname=current_database();` plus `SELECT pg_current_wal_lsn();` sampled hourly, or `pg_stat_wal` on PG 14+ plus `SELECT max_conn, used FROM (SELECT setting::int max_conn FROM pg_settings WHERE name='max_connections') a, (SELECT count(*) used FROM pg_stat_activity) b;` |
| MySQL | `SELECT digest_text, count_star, sum_timer_wait/1e12 AS total_s, avg_timer_wait/1e12 AS avg_s, sum_rows_examined FROM performance_schema.events_statements_summary_by_digest ORDER BY sum_timer_wait DESC LIMIT 50;` plus `SELECT object_schema, object_name, count_insert, count_update, count_delete FROM performance_schema.table_io_waits_summary_by_table ORDER BY count_write DESC;` plus `SHOW GLOBAL STATUS LIKE 'Com_%';` plus `SHOW GLOBAL STATUS LIKE 'Innodb_deadlocks';` plus `SHOW GLOBAL STATUS LIKE 'Max_used_connections';` plus binlog volume: `SHOW BINARY LOGS;` |
| Oracle | `SELECT sql_id, executions, elapsed_time/1e6 AS elapsed_s, cpu_time/1e6, rows_processed, substr(sql_text,1,200) FROM v$sqlstats ORDER BY elapsed_time DESC FETCH FIRST 50 ROWS ONLY;` plus `SELECT table_name, inserts, updates, deletes FROM dba_tab_modifications WHERE table_owner='<SCHEMA>' ORDER BY inserts+updates+deletes DESC;` plus `SELECT TRUNC(first_time,'HH24'), SUM(blocks*block_size)/1048576 AS redo_mb FROM v$archived_log WHERE first_time > SYSDATE-7 GROUP BY TRUNC(first_time,'HH24') ORDER BY 1;` plus `SELECT metric_name, maxval, average FROM dba_hist_sysmetric_summary WHERE metric_name IN ('User Transaction Per Sec','Host CPU Utilization (%)','Physical Read Total IO Requests Per Sec','Physical Write Total IO Requests Per Sec','Session Count') AND begin_time > SYSDATE-30;` (needs Diagnostics Pack; otherwise Statspack) plus `SELECT event, total_waits, time_waited FROM v$system_event WHERE event LIKE 'enq: TX%';` |
| SQL Server | `SELECT TOP 50 qs.execution_count, qs.total_elapsed_time/1000 AS total_ms, qs.total_elapsed_time/qs.execution_count/1000 AS avg_ms, qs.total_logical_reads, SUBSTRING(st.text,1,200) FROM sys.dm_exec_query_stats qs CROSS APPLY sys.dm_exec_sql_text(qs.sql_handle) st ORDER BY qs.total_elapsed_time DESC;` (or Query Store: `sys.query_store_runtime_stats`) plus `SELECT OBJECT_NAME(object_id), leaf_insert_count, leaf_update_count, leaf_delete_count FROM sys.dm_db_index_operational_stats(DB_ID(),NULL,NULL,NULL) WHERE index_id IN (0,1);` plus `SELECT cntr_value FROM sys.dm_os_performance_counters WHERE counter_name IN ('Transactions/sec','Log Bytes Flushed/sec','User Connections','Number of Deadlocks/sec');` sampled plus `SELECT * FROM sys.dm_os_wait_stats WHERE wait_type LIKE 'LCK%' ORDER BY wait_time_ms DESC;` |
| CockroachDB | `SELECT fingerprint_id, metadata->>'query', statistics->'statistics'->>'cnt', statistics->'statistics'->'svcLat'->>'mean' FROM crdb_internal.statement_statistics ORDER BY (statistics->'statistics'->>'cnt')::int DESC LIMIT 50;` plus `SELECT * FROM crdb_internal.transaction_contention_events ORDER BY collection_ts DESC LIMIT 100;` plus `SELECT * FROM crdb_internal.cluster_contended_tables;` plus DB Console Metrics export (SQL statements/sec, p99 latency, CPU, IOPS) for 30 days |

## C12_cdc_prereqs: change data capture prerequisites

Provide: current settings and whether the customer can change them before the Load phase.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT name, setting FROM pg_settings WHERE name IN ('wal_level','max_replication_slots','max_wal_senders','wal_keep_size','max_slot_wal_keep_size','rds.logical_replication');` plus `SELECT slot_name, active, restart_lsn FROM pg_replication_slots;` plus `SELECT pubname FROM pg_publication;` plus `SELECT relname, relreplident FROM pg_class WHERE relkind='r' AND relreplident NOT IN ('d','f');` (REPLICA IDENTITY for PK-less tables) |
| MySQL | `SHOW VARIABLES WHERE variable_name IN ('log_bin','binlog_format','binlog_row_image','gtid_mode','enforce_gtid_consistency','binlog_expire_logs_seconds','server_id','binlog_row_metadata');` plus `SHOW MASTER STATUS;` plus `SELECT @@global.gtid_executed;` |
| Oracle | `SELECT log_mode, supplemental_log_data_min, supplemental_log_data_pk, supplemental_log_data_all, force_logging FROM v$database;` plus `SELECT owner, table_name, log_group_type FROM dba_log_groups WHERE owner='<SCHEMA>';` plus `SELECT name, value FROM v$parameter WHERE name IN ('db_recovery_file_dest_size','compatible','enable_pluggable_database');` plus `SELECT retention_target FROM dba_capture;` plus `SELECT max(length(table_name)), max(length(column_name)) FROM dba_tab_columns WHERE owner='<SCHEMA>';` (30-char limit for LogMiner on 12.2+) plus archive retention: `SELECT min(first_time) FROM v$archived_log WHERE deleted='NO';` |
| SQL Server | `SELECT name, is_cdc_enabled, recovery_model_desc FROM sys.databases;` plus `SELECT OBJECT_NAME(source_object_id), capture_instance FROM cdc.change_tables;` (if enabled) plus `SELECT SERVERPROPERTY('Edition'), SERVERPROPERTY('ProductVersion');` plus `SELECT name, is_ms_shipped FROM sys.tables WHERE is_tracked_by_cdc=1;` plus `EXEC sys.sp_cdc_help_jobs;` plus log size and backup cadence: `SELECT database_name, max(backup_finish_date), type FROM msdb.dbo.backupset GROUP BY database_name, type;` |
| CockroachDB | `SHOW CLUSTER SETTING kv.rangefeed.enabled;` plus `SHOW CHANGEFEED JOBS;` plus `SHOW CLUSTER SETTING cluster.organization;` (license for changefeeds) plus for PCR: `SHOW VIRTUAL CLUSTERS;` and `SHOW CLUSTER SETTING kv.closed_timestamp.target_duration;` |

## C13_open_txn_ddl: long open transactions and DDL frequency

Provide: longest open transaction observed over 7 days; count of DDL statements per day over 30 days; who or what runs DDL (migrations tool, ad hoc); whether a DDL freeze can be enforced during replication.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT pid, now()-xact_start AS age, state, left(query,100) FROM pg_stat_activity WHERE xact_start IS NOT NULL ORDER BY 2 DESC LIMIT 10;` plus `SELECT count(*) FROM pg_stat_statements WHERE query ~* '^(create|alter|drop) ';` plus `SELECT age(datfrozenxid) FROM pg_database WHERE datname=current_database();` |
| MySQL | `SELECT trx_id, trx_started, timestampdiff(SECOND, trx_started, now()) AS age_s, trx_query FROM information_schema.innodb_trx ORDER BY trx_started LIMIT 10;` plus `SHOW GLOBAL STATUS WHERE variable_name IN ('Com_create_table','Com_alter_table','Com_drop_table','Com_create_index');` plus `SELECT count(*) FROM performance_schema.events_statements_summary_by_digest WHERE digest_text LIKE 'ALTER TABLE%' OR digest_text LIKE 'CREATE%' OR digest_text LIKE 'DROP%';` |
| Oracle | `SELECT s.sid, s.username, t.start_time, (SYSDATE - TO_DATE(t.start_time,'MM/DD/YY HH24:MI:SS'))*86400 AS age_s FROM v$transaction t JOIN v$session s ON s.taddr=t.addr ORDER BY t.start_time;` plus `SELECT TRUNC(timestamp), count(*) FROM dba_audit_trail WHERE action_name LIKE '%TABLE%' AND timestamp > SYSDATE-30 GROUP BY TRUNC(timestamp);` (if auditing) or `SELECT object_name, last_ddl_time FROM dba_objects WHERE owner='<SCHEMA>' AND last_ddl_time > SYSDATE-30 ORDER BY 2 DESC;` plus `SELECT value FROM v$parameter WHERE name='undo_retention';` |
| SQL Server | `SELECT session_id, transaction_begin_time, DATEDIFF(SECOND, transaction_begin_time, GETDATE()) AS age_s FROM sys.dm_tran_active_transactions t JOIN sys.dm_tran_session_transactions s ON s.transaction_id=t.transaction_id ORDER BY 2;` plus `SELECT name, modify_date FROM sys.objects WHERE is_ms_shipped=0 AND modify_date > DATEADD(day,-30,GETDATE()) ORDER BY 2 DESC;` plus `SELECT TOP 100 * FROM sys.fn_trace_gettable(...)` default trace for DDL events, or `SELECT * FROM sys.dm_db_log_stats(DB_ID());` |
| CockroachDB | `SELECT * FROM crdb_internal.cluster_transactions WHERE now()-start > interval '1 min' ORDER BY start;` plus `SELECT count(*) FROM crdb_internal.statement_statistics WHERE metadata->>'query' ~* '^(create|alter|drop) ' AND aggregated_ts > now()-interval '30 days';` plus `SHOW JOBS` filtered to SCHEMA CHANGE in the last 30 days |

## C14_features_extensions: extensions, advisory locks, XA, prepared transactions, LISTEN/NOTIFY, temp tables, savepoints, other engine features

Provide: installed extensions or enabled features and which tables or code use them; use of advisory locks, two-phase commit or XA, LISTEN/NOTIFY, temporary tables, savepoints, SELECT FOR UPDATE SKIP LOCKED, cursors, MERGE, table hints, CTEs with writes, full-text search, spatial, linked servers, DBMS_* packages, service broker, CLR, filestream, temporal tables, sequences with ORDER, flashback.

| Engine | Query |
|---|---|
| PostgreSQL | `SELECT extname, extversion FROM pg_extension;` plus `SELECT count(*) FROM pg_stat_statements WHERE query ~* 'pg_advisory|pg_try_advisory';` plus `SELECT count(*) FROM pg_stat_statements WHERE query ~* 'prepare transaction|listen |notify |create temp|savepoint|skip locked|declare .* cursor';` plus `SELECT setting FROM pg_settings WHERE name='max_prepared_transactions';` plus `SELECT relname, relpersistence FROM pg_class WHERE relpersistence='u';` (UNLOGGED) |
| MySQL | `SHOW PLUGINS;` plus `SELECT count(*) FROM performance_schema.events_statements_summary_by_digest WHERE digest_text LIKE 'XA %' OR digest_text LIKE '%GET_LOCK%' OR digest_text LIKE 'CREATE TEMPORARY%' OR digest_text LIKE 'SAVEPOINT%' OR digest_text LIKE '%SKIP LOCKED%' OR digest_text LIKE '%FOR UPDATE%';` plus `SELECT table_schema, table_name FROM information_schema.tables WHERE engine <> 'InnoDB' AND table_schema NOT IN ('mysql','sys','performance_schema','information_schema');` plus `SELECT table_name, column_name FROM information_schema.columns WHERE column_type IN ('json','geometry','point','polygon') OR data_type LIKE '%text' AND column_key='MUL';` (fulltext) |
| Oracle | `SELECT comp_name, status FROM dba_registry;` plus `SELECT DISTINCT referenced_name FROM dba_dependencies WHERE owner='<SCHEMA>' AND referenced_owner='SYS' AND referenced_type='PACKAGE' AND referenced_name LIKE 'DBMS_%' OR referenced_name LIKE 'UTL_%';` plus `SELECT count(*) FROM dba_queues WHERE owner='<SCHEMA>';` (AQ) plus `SELECT table_name FROM dba_tables WHERE owner='<SCHEMA>' AND temporary='Y';` (GTT) plus `SELECT index_name, ityp_name FROM dba_indexes WHERE owner='<SCHEMA>' AND index_type='DOMAIN';` (Text, Spatial) plus `SELECT owner, table_name, flashback_archive_name FROM dba_flashback_archive_tables;` plus `SELECT sequence_name FROM dba_sequences WHERE sequence_owner='<SCHEMA>' AND order_flag='Y';` |
| SQL Server | `SELECT name, is_broker_enabled, is_trustworthy_on FROM sys.databases;` plus `SELECT count(*) FROM sys.assemblies WHERE is_user_defined=1;` (CLR) plus `SELECT OBJECT_NAME(object_id), temporal_type_desc FROM sys.tables WHERE temporal_type<>0;` plus `SELECT OBJECT_NAME(object_id) FROM sys.tables WHERE filestream_data_space_id IS NOT NULL;` plus `SELECT OBJECT_NAME(object_id) FROM sys.fulltext_indexes;` plus `SELECT count(*) FROM sys.sql_modules WHERE definition LIKE '%sp_getapplock%' OR definition LIKE '%WITH (NOLOCK)%' OR definition LIKE '%MERGE %' OR definition LIKE '%#temp%' OR definition LIKE '%OPENQUERY%' OR definition LIKE '%xp_cmdshell%';` plus `SELECT name FROM sys.xml_schema_collections WHERE schema_id>4;` |
| CockroachDB | `SHOW CLUSTER SETTINGS` diffed against defaults (`SELECT variable, value FROM [SHOW ALL CLUSTER SETTINGS] WHERE value <> default_value;` in v24+) plus `SHOW ZONE CONFIGURATIONS;` plus `SELECT * FROM [SHOW CHANGEFEED JOBS];` plus row-level TTL: `SELECT table_name FROM crdb_internal.tables WHERE ... ttl` via `SHOW CREATE ALL TABLES` grep for `ttl_` plus `SHOW REGIONS FROM DATABASE <db>;` (multi-region) plus `SHOW TYPES;` plus `SELECT * FROM crdb_internal.cluster_settings WHERE variable LIKE 'sql.defaults.%';` |

## C15_network_target: network reachability, staging, target tier

Provide: whether the source is reachable on a public IP, private only, or air-gapped; whether outbound access to S3/GCS/Azure Blob is possible from the machine that will run MOLT; whether a bastion or VPN is available; egress bandwidth; target tier and region from intake I03; whether the target cluster exists yet.

| Engine | Query or check |
|---|---|
| PostgreSQL | `SELECT inet_server_addr(), inet_server_port(), version();` plus `SHOW ssl;` plus `SHOW listen_addresses;` plus from the MOLT host: `psql "host=<host> port=5432 sslmode=require dbname=<db>" -c 'select 1'` and `aws s3 ls s3://<bucket>` (or `gsutil ls`) |
| MySQL | `SELECT @@hostname, @@port, @@version, @@require_secure_transport;` plus from the MOLT host: `mysql -h <host> --ssl-mode=REQUIRED -e 'select 1'` |
| Oracle | `SELECT sys_context('USERENV','SERVER_HOST'), sys_context('USERENV','IP_ADDRESS'), banner FROM v$version;` plus `SELECT name, network_name FROM dba_services;` plus from the MOLT host: `sqlplus <user>@//<host>:1521/<service>` or tnsping |
| SQL Server | `SELECT SERVERPROPERTY('MachineName'), SERVERPROPERTY('InstanceName'), local_net_address, local_tcp_port, encrypt_option FROM sys.dm_exec_connections WHERE session_id=@@SPID;` plus from the DMS or Striim host: `sqlcmd -S <host>,1433 -Q 'select 1'` |
| CockroachDB | `SELECT node_id, address, sql_address FROM crdb_internal.gossip_nodes;` plus `SHOW CLUSTER SETTING cloudstorage.gs.default.key;` (not the value, just whether external storage is configured) plus a test `BACKUP ... INTO 'external://...'` of one small table to the staging bucket |

---

## Return format

Return one document per source database, sections C01 through C15 in order, each with the query output pasted as a table or CSV attachment, or `WITHHELD` with a reason. The EA loads it into Blueprint section 3 and runs Assess.

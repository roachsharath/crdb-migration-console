-- C12: change-data-capture readiness for MOLT Replicator (LogMiner) / DMS / GoldenGate
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'log_mode' VALUE (SELECT log_mode FROM v$database),
  'force_logging' VALUE (SELECT force_logging FROM v$database),
  'supplemental_log_data_min' VALUE (SELECT supplemental_log_data_min FROM v$database),
  'supplemental_log_data_pk' VALUE (SELECT supplemental_log_data_pk FROM v$database),
  'supplemental_log_data_ui' VALUE (SELECT supplemental_log_data_ui FROM v$database),
  'supplemental_log_data_all' VALUE (SELECT supplemental_log_data_all FROM v$database),
  'table_level_log_groups' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'log_group_type' VALUE log_group_type,
      'always' VALUE always) RETURNING CLOB) FROM dba_log_groups WHERE owner IN (SELECT username FROM app)),
  'tables_with_supplemental_logging' VALUE (SELECT COUNT(DISTINCT owner||'.'||table_name) FROM dba_log_groups WHERE owner IN (SELECT username FROM app)),
  'current_scn' VALUE (SELECT current_scn FROM v$database),
  'incarnations' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('incarnation' VALUE incarnation#, 'resetlogs_time' VALUE TO_CHAR(resetlogs_time, 'YYYY-MM-DD HH24:MI'),
      'status' VALUE status) RETURNING CLOB) FROM v$database_incarnation),
  'archived_logs_24h' VALUE (SELECT JSON_OBJECT('count' VALUE COUNT(*), 'bytes' VALUE SUM(blocks * block_size),
      'oldest_available' VALUE TO_CHAR(MIN(first_time), 'YYYY-MM-DD HH24:MI'))
     FROM v$archived_log WHERE completion_time > SYSDATE - 1 AND deleted = 'NO'),
  'archived_log_retention_days_observed' VALUE (SELECT ROUND(SYSDATE - MIN(first_time), 1) FROM v$archived_log WHERE deleted = 'NO'),
  'recovery_area' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('file_type' VALUE file_type, 'percent_space_used' VALUE percent_space_used,
      'percent_reclaimable' VALUE percent_space_reclaimable) RETURNING CLOB) FROM v$recovery_area_usage),
  'archive_dest' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('dest' VALUE dest_name, 'status' VALUE status, 'target' VALUE target,
      'destination' VALUE destination) RETURNING CLOB) FROM v$archive_dest WHERE status <> 'INACTIVE'),
  'redo_groups' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('thread' VALUE thread#, 'group' VALUE group#, 'bytes' VALUE bytes) RETURNING CLOB) FROM v$log),
  'rac_threads' VALUE (SELECT COUNT(DISTINCT thread#) FROM v$log),
  'asm_in_use' VALUE (SELECT CASE WHEN COUNT(*) > 0 THEN 'Y' ELSE 'N' END FROM v$asm_diskgroup),
  'standby' VALUE (SELECT JSON_OBJECT('database_role' VALUE database_role, 'protection_mode' VALUE protection_mode,
      'dataguard_broker' VALUE dataguard_broker) FROM v$database),
  'goldengate_replication' VALUE (SELECT value FROM v$parameter WHERE name = 'enable_goldengate_replication'),
  'db_characterset' VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_CHARACTERSET'),
  'identifiers_over_30' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||object_name, 'type' VALUE object_type) RETURNING CLOB)
     FROM (SELECT owner, object_name, object_type FROM dba_objects WHERE LENGTH(object_name) > 30 AND owner IN (SELECT username FROM app)
           FETCH FIRST 200 ROWS ONLY)),
  'identifiers_over_30_count' VALUE (SELECT COUNT(*) FROM dba_objects WHERE LENGTH(object_name) > 30 AND owner IN (SELECT username FROM app))
     + (SELECT COUNT(*) FROM dba_tab_columns WHERE LENGTH(column_name) > 30 AND owner IN (SELECT username FROM app)),
  'lob_columns_per_table' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'lob_columns' VALUE cnt,
      'not_null_lobs' VALUE nn) RETURNING CLOB)
     FROM (SELECT c.owner, c.table_name, COUNT(*) cnt, SUM(CASE WHEN c.nullable = 'N' THEN 1 ELSE 0 END) nn
           FROM dba_tab_columns c WHERE c.data_type IN ('CLOB','NCLOB','BLOB','BFILE','LONG','LONG RAW') AND c.owner IN (SELECT username FROM app)
           GROUP BY c.owner, c.table_name)),
  'tables_without_pk' VALUE (SELECT JSON_ARRAYAGG(t.owner||'.'||t.table_name RETURNING CLOB)
     FROM dba_tables t WHERE t.owner IN (SELECT username FROM app) AND t.temporary = 'N'
       AND NOT EXISTS (SELECT 1 FROM dba_constraints c WHERE c.owner = t.owner AND c.table_name = t.table_name AND c.constraint_type = 'P')
       AND NOT EXISTS (SELECT 1 FROM dba_mviews m WHERE m.owner = t.owner AND m.container_name = t.table_name)),
  'undo_retention' VALUE (SELECT value FROM v$parameter WHERE name = 'undo_retention'),
  'streams_pool_size' VALUE (SELECT value FROM v$parameter WHERE name = 'streams_pool_size'),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'NOARCHIVELOG', 'message' VALUE 'ARCHIVELOG mode is required for LogMiner/DMS CDC',
       'count' VALUE (SELECT CASE WHEN log_mode = 'ARCHIVELOG' THEN 0 ELSE 1 END FROM v$database)),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'NO_SUPPLEMENTAL_LOGGING', 'message' VALUE 'Minimal supplemental logging must be enabled at DB level',
       'count' VALUE (SELECT CASE WHEN supplemental_log_data_min = 'NO' THEN 1 ELSE 0 END FROM v$database)),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'IDENTIFIERS_OVER_30', 'message' VALUE 'MOLT Replicator LogMiner path limits identifiers to 30 chars',
       'count' VALUE (SELECT COUNT(*) FROM dba_objects WHERE LENGTH(object_name) > 30 AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'TABLES_WITHOUT_PK', 'message' VALUE 'Replication needs a PK or unique key per table',
       'count' VALUE (SELECT COUNT(*) FROM dba_tables t WHERE t.owner IN (SELECT username FROM app) AND t.temporary = 'N'
         AND NOT EXISTS (SELECT 1 FROM dba_constraints c WHERE c.owner = t.owner AND c.table_name = t.table_name AND c.constraint_type = 'P')))
  ) RETURNING CLOB) AS section
FROM dual;

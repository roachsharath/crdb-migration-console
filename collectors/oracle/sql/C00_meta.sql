-- C00_meta: instance, database, logging and NLS facts. 19c+ (dba_users.oracle_maintained).
-- fallback: v$ views need SELECT_CATALOG_ROLE; no ALL_ equivalent.
SELECT JSON_OBJECT(
  'engine'              VALUE 'oracle',
  'version'             VALUE (SELECT banner FROM v$version WHERE ROWNUM = 1),
  'version_num'         VALUE (SELECT TO_NUMBER(REGEXP_SUBSTR(version, '^\d+')) FROM v$instance),
  'version_full'        VALUE (SELECT version FROM v$instance),
  'edition'             VALUE (SELECT edition FROM v$instance),
  'instance_name'       VALUE (SELECT instance_name FROM v$instance),
  'database'            VALUE SYS_CONTEXT('USERENV','CON_NAME'),
  'db_name'             VALUE (SELECT name FROM v$database),
  'db_unique_name'      VALUE (SELECT db_unique_name FROM v$database),
  'collected_by'        VALUE USER,
  'is_superuser'        VALUE CASE WHEN USER IN ('SYS','SYSTEM') THEN 'true' ELSE 'false' END FORMAT JSON,
  'is_cdb'              VALUE (SELECT cdb FROM v$database),
  'con_id'              VALUE SYS_CONTEXT('USERENV','CON_ID'),
  'rac_instance_count'  VALUE (SELECT COUNT(*) FROM gv$instance),
  'database_role'       VALUE (SELECT database_role FROM v$database),
  'open_mode'           VALUE (SELECT open_mode FROM v$database),
  'log_mode'            VALUE (SELECT log_mode FROM v$database),
  'force_logging'       VALUE (SELECT force_logging FROM v$database),
  'supplemental_log_data_min' VALUE (SELECT supplemental_log_data_min FROM v$database),
  'supplemental_log_data_pk'  VALUE (SELECT supplemental_log_data_pk  FROM v$database),
  'supplemental_log_data_ui'  VALUE (SELECT supplemental_log_data_ui  FROM v$database),
  'supplemental_log_data_all' VALUE (SELECT supplemental_log_data_all FROM v$database),
  'nls_characterset'      VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_CHARACTERSET'),
  'nls_nchar_characterset'VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_NCHAR_CHARACTERSET'),
  'nls_length_semantics'  VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_LENGTH_SEMANTICS'),
  'nls_date_format'       VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_DATE_FORMAT'),
  'nls_sort'              VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_SORT'),
  'nls_comp'              VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_COMP'),
  'db_timezone'           VALUE DBTIMEZONE,
  'block_size'            VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'db_block_size'),
  'sga_target_bytes'      VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'sga_target'),
  'memory_target_bytes'   VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'memory_target'),
  'pga_aggregate_target_bytes' VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'pga_aggregate_target'),
  'cpu_count'             VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'cpu_count'),
  'processes'             VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'processes'),
  'sessions'              VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'sessions'),
  'open_cursors'          VALUE (SELECT TO_NUMBER(value) FROM v$parameter WHERE name = 'open_cursors'),
  'max_string_size'       VALUE (SELECT value FROM v$parameter WHERE name = 'max_string_size'),
  'compatible'            VALUE (SELECT value FROM v$parameter WHERE name = 'compatible'),
  'datafile_bytes'        VALUE (SELECT NVL(SUM(bytes),0) FROM dba_data_files),
  'tempfile_bytes'        VALUE (SELECT NVL(SUM(bytes),0) FROM dba_temp_files),
  'used_segment_bytes'    VALUE (SELECT NVL(SUM(bytes),0) FROM dba_segments),
  'redo_log_groups'       VALUE (SELECT COUNT(*) FROM v$log),
  'redo_log_bytes_each'   VALUE (SELECT MAX(bytes) FROM v$log),
  'flavor'                VALUE CASE
                              WHEN EXISTS (SELECT 1 FROM dba_users WHERE username = 'RDSADMIN') THEN 'rds'
                              WHEN EXISTS (SELECT 1 FROM v$parameter WHERE name = 'cloud_identity' AND value IS NOT NULL) THEN 'oci'
                              WHEN EXISTS (SELECT 1 FROM dba_users WHERE username = 'ADMIN' AND oracle_maintained = 'N')
                                   AND EXISTS (SELECT 1 FROM v$pdbs WHERE name LIKE '%ADB%') THEN 'oci-autonomous'
                              ELSE 'vanilla' END,
  'oracle_maintained_schemas' VALUE (SELECT COUNT(*) FROM dba_users WHERE oracle_maintained = 'Y'),
  'application_schemas'   VALUE (SELECT JSON_ARRAYAGG(username ORDER BY username RETURNING CLOB)
                                 FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB') AND account_status NOT LIKE '%LOCKED%')
  FORMAT JSON
  RETURNING CLOB)
FROM dual;

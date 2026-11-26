-- C08: partitioning and special table kinds. fallback: ALL_ views if DBA_ not granted
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'partitioned_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT(
      'object' VALUE p.owner||'.'||p.table_name, 'partitioning_type' VALUE p.partitioning_type,
      'subpartitioning_type' VALUE p.subpartitioning_type, 'partition_count' VALUE p.partition_count,
      'interval' VALUE p.interval, 'ref_ptn' VALUE p.ref_ptn_constraint_name) ORDER BY p.partition_count DESC RETURNING CLOB)
     FROM dba_part_tables p WHERE p.owner IN (SELECT username FROM app)),
  'partitioned_table_count' VALUE (SELECT COUNT(*) FROM dba_part_tables WHERE owner IN (SELECT username FROM app)),
  'iot_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'iot_type' VALUE iot_type) RETURNING CLOB)
     FROM dba_tables WHERE iot_type IS NOT NULL AND owner IN (SELECT username FROM app)),
  'clustered_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'cluster' VALUE cluster_name) RETURNING CLOB)
     FROM dba_tables WHERE cluster_name IS NOT NULL AND owner IN (SELECT username FROM app)),
  'materialized_views' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||mview_name, 'refresh_mode' VALUE refresh_mode,
      'refresh_method' VALUE refresh_method, 'rewrite_enabled' VALUE rewrite_enabled, 'staleness' VALUE staleness) RETURNING CLOB)
     FROM dba_mviews WHERE owner IN (SELECT username FROM app)),
  'mview_logs' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE log_owner||'.'||master, 'log_table' VALUE log_table,
      'rowids' VALUE rowids, 'primary_key' VALUE primary_key) RETURNING CLOB)
     FROM dba_mview_logs WHERE log_owner IN (SELECT username FROM app)),
  'synonyms' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||synonym_name, 'target' VALUE table_owner||'.'||table_name,
      'db_link' VALUE db_link) RETURNING CLOB)
     FROM dba_synonyms WHERE table_owner IN (SELECT username FROM app) OR owner IN (SELECT username FROM app)),
  'db_links' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||db_link, 'host' VALUE host, 'username' VALUE username) RETURNING CLOB)
     FROM dba_db_links),
  'external_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'type' VALUE type_name,
      'access_type' VALUE access_type) RETURNING CLOB) FROM dba_external_tables WHERE owner IN (SELECT username FROM app)),
  'compressed_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'compress_for' VALUE compress_for) RETURNING CLOB)
     FROM dba_tables WHERE compression = 'ENABLED' AND owner IN (SELECT username FROM app)),
  'encrypted_columns' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name||'.'||column_name,
      'algorithm' VALUE encryption_alg) RETURNING CLOB) FROM dba_encrypted_columns),
  'tde_tablespaces' VALUE (SELECT JSON_ARRAYAGG(tablespace_name RETURNING CLOB) FROM dba_tablespaces WHERE encrypted = 'YES'),
  'temporary_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name, 'duration' VALUE duration) RETURNING CLOB)
     FROM dba_tables WHERE temporary = 'Y' AND owner IN (SELECT username FROM app)),
  'flashback_archive_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner_name||'.'||table_name,
      'archive' VALUE flashback_archive_name) RETURNING CLOB) FROM dba_flashback_archive_tables),
  'vpd_policies' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object_owner||'.'||object_name, 'policy' VALUE policy_name,
      'function' VALUE pf_owner||'.'||package||'.'||function, 'enabled' VALUE enable) RETURNING CLOB)
     FROM dba_policies WHERE object_owner IN (SELECT username FROM app)),
  'editions' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('edition' VALUE edition_name, 'parent' VALUE parent_edition_name, 'usable' VALUE usable) RETURNING CLOB)
     FROM dba_editions),
  'editioned_objects' VALUE (SELECT COUNT(*) FROM dba_objects WHERE edition_name IS NOT NULL AND owner IN (SELECT username FROM app)),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'IOT_TABLES', 'message' VALUE 'Index-organized tables become regular tables with PK in CockroachDB',
       'count' VALUE (SELECT COUNT(*) FROM dba_tables WHERE iot_type IS NOT NULL AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'DB_LINKS', 'message' VALUE 'Database links have no CockroachDB equivalent',
       'count' VALUE (SELECT COUNT(*) FROM dba_db_links)),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'VPD_POLICIES', 'message' VALUE 'VPD policies must be rewritten as row-level security or app logic',
       'count' VALUE (SELECT COUNT(*) FROM dba_policies WHERE object_owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'EXTERNAL_TABLES', 'message' VALUE 'External tables are unsupported; use IMPORT or app-side reads',
       'count' VALUE (SELECT COUNT(*) FROM dba_external_tables WHERE owner IN (SELECT username FROM app)))
  ) RETURNING CLOB) AS section
FROM dual;

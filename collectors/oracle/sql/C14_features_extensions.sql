-- C14: database features and Oracle-specific packages in use
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'features_in_use' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('feature' VALUE name, 'detected_usages' VALUE detected_usages,
      'last_usage' VALUE TO_CHAR(last_usage_date, 'YYYY-MM-DD')) RETURNING CLOB)
     FROM (SELECT name, MAX(detected_usages) detected_usages, MAX(last_usage_date) last_usage_date FROM dba_feature_usage_statistics
           WHERE currently_used = 'TRUE' AND detected_usages > 0
             AND (name LIKE 'Partitioning%' OR name LIKE '%Compression%' OR name LIKE 'Spatial%' OR name LIKE 'OLAP%'
               OR name LIKE 'Data Guard%' OR name LIKE 'Real Application Clusters%' OR name LIKE 'Flashback%' OR name LIKE 'Label Security%'
               OR name LIKE 'Virtual Private Database%' OR name LIKE 'Fine Grained%' OR name LIKE 'Advanced Queuing%' OR name LIKE 'XML DB%'
               OR name LIKE 'Java%' OR name LIKE 'Oracle Text%' OR name LIKE 'In-Memory%' OR name LIKE 'Transparent Data Encryption%'
               OR name LIKE 'Materialized Views%' OR name LIKE 'Result Cache%' OR name LIKE 'Edition%' OR name LIKE 'Multitenant%'
               OR name LIKE 'Sharding%' OR name LIKE 'Streams%' OR name LIKE 'GoldenGate%' OR name LIKE 'Application Express%')
           GROUP BY name)),
  'oracle_text_indexes' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE ityp_owner = 'CTXSYS' AND owner IN (SELECT username FROM app)),
  'java_classes' VALUE (SELECT COUNT(*) FROM dba_objects WHERE object_type IN ('JAVA CLASS','JAVA SOURCE','JAVA RESOURCE') AND owner IN (SELECT username FROM app)),
  'xml_schemas' VALUE (SELECT COUNT(*) FROM dba_xml_schemas WHERE owner IN (SELECT username FROM app)),
  'xmltype_columns' VALUE (SELECT COUNT(*) FROM dba_xml_tab_cols WHERE owner IN (SELECT username FROM app)),
  -- count SDO_GEOMETRY columns instead of ALL_SDO_GEOM_METADATA, which is absent when Spatial isn't installed
  'spatial_layers' VALUE (SELECT COUNT(*) FROM dba_tab_columns WHERE data_type = 'SDO_GEOMETRY' AND owner IN (SELECT username FROM app)),
  'scheduler_jobs' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||job_name, 'type' VALUE job_type,
      'enabled' VALUE enabled, 'repeat_interval' VALUE repeat_interval, 'state' VALUE state) RETURNING CLOB)
     FROM dba_scheduler_jobs WHERE owner IN (SELECT username FROM app)),
  'scheduler_chains' VALUE (SELECT COUNT(*) FROM dba_scheduler_chains WHERE owner IN (SELECT username FROM app)),
  'legacy_jobs' VALUE (SELECT COUNT(*) FROM dba_jobs WHERE schema_user IN (SELECT username FROM app)),
  'aq_queues' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||name, 'queue_table' VALUE queue_table,
      'queue_type' VALUE queue_type) RETURNING CLOB) FROM dba_queues WHERE owner IN (SELECT username FROM app) AND queue_type = 'NORMAL_QUEUE'),
  'aq_queue_tables' VALUE (SELECT COUNT(*) FROM dba_queue_tables WHERE owner IN (SELECT username FROM app)),
  'sys_package_dependencies' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('package' VALUE referenced_name, 'dependent_objects' VALUE cnt) ORDER BY cnt DESC RETURNING CLOB)
     FROM (SELECT referenced_name, COUNT(*) cnt FROM dba_dependencies
           WHERE referenced_owner IN ('SYS','PUBLIC') AND (referenced_name LIKE 'DBMS\_%' ESCAPE '\' OR referenced_name LIKE 'UTL\_%' ESCAPE '\'
              OR referenced_name IN ('OWA_UTIL','HTP','HTF','APEX_UTIL','SDO_GEOMETRY','XMLTYPE','ANYDATA'))
             AND owner IN (SELECT username FROM app) GROUP BY referenced_name)),
  'mview_refresh_methods' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('refresh_method' VALUE refresh_method, 'refresh_mode' VALUE refresh_mode, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT refresh_method, refresh_mode, COUNT(*) cnt FROM dba_mviews WHERE owner IN (SELECT username FROM app) GROUP BY refresh_method, refresh_mode)),
  'application_contexts' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('namespace' VALUE namespace, 'package' VALUE schema||'.'||package, 'type' VALUE type) RETURNING CLOB)
     FROM dba_context WHERE schema IN (SELECT username FROM app)),
  'object_types' VALUE (SELECT COUNT(*) FROM dba_types WHERE owner IN (SELECT username FROM app)),
  'collection_types' VALUE (SELECT COUNT(*) FROM dba_coll_types WHERE owner IN (SELECT username FROM app)),
  'result_cache_mode' VALUE (SELECT value FROM v$parameter WHERE name = 'result_cache_mode'),
  'directories' VALUE (SELECT COUNT(*) FROM dba_directories),
  'libraries' VALUE (SELECT COUNT(*) FROM dba_libraries WHERE owner IN (SELECT username FROM app)),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'AQ_IN_USE', 'message' VALUE 'Advanced Queuing has no equivalent; move to an external queue or changefeeds',
       'count' VALUE (SELECT COUNT(*) FROM dba_queues WHERE owner IN (SELECT username FROM app) AND queue_type = 'NORMAL_QUEUE')),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'SCHEDULER_JOBS', 'message' VALUE 'Scheduler jobs must move to an external scheduler',
       'count' VALUE (SELECT COUNT(*) FROM dba_scheduler_jobs WHERE owner IN (SELECT username FROM app) AND enabled = 'TRUE')),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'JAVA_IN_DB', 'message' VALUE 'Java stored code must move to the application tier',
       'count' VALUE (SELECT COUNT(*) FROM dba_objects WHERE object_type IN ('JAVA CLASS','JAVA SOURCE') AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'ORACLE_TEXT', 'message' VALUE 'Oracle Text indexes map to full-text search or trigram indexes with limits',
       'count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE ityp_owner = 'CTXSYS' AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'XMLTYPE', 'message' VALUE 'XMLTYPE is unsupported; store as STRING or convert to JSONB',
       'count' VALUE (SELECT COUNT(*) FROM dba_xml_tab_cols WHERE owner IN (SELECT username FROM app)))
  ) RETURNING CLOB) AS section
FROM dual;

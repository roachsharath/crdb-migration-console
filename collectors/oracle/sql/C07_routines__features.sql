-- C07_routines part "platform_features": scheduler jobs, AQ, MViews, Java, dependencies on SYS packages.
-- fallback: ALL_SCHEDULER_JOBS / ALL_QUEUES / ALL_MVIEWS / ALL_DEPENDENCIES.
SELECT JSON_OBJECT(
  'scheduler_jobs'      VALUE (SELECT COUNT(*) FROM dba_scheduler_jobs j WHERE j.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'scheduler_jobs_enabled' VALUE (SELECT COUNT(*) FROM dba_scheduler_jobs j WHERE j.enabled = 'TRUE' AND j.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'legacy_dbms_jobs'    VALUE (SELECT COUNT(*) FROM dba_jobs),
  'aq_queues'           VALUE (SELECT COUNT(*) FROM dba_queues q WHERE q.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'aq_queue_tables'     VALUE (SELECT COUNT(*) FROM dba_queue_tables q WHERE q.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'materialized_views'  VALUE (SELECT COUNT(*) FROM dba_mviews m WHERE m.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'mview_refresh_methods' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('refresh_method' VALUE refresh_method, 'refresh_mode' VALUE refresh_mode, 'count' VALUE COUNT(*)) RETURNING CLOB)
                               FROM dba_mviews m WHERE m.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')) GROUP BY refresh_method, refresh_mode),
  'java_classes'        VALUE (SELECT COUNT(*) FROM dba_objects o WHERE o.object_type LIKE 'JAVA%' AND o.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))),
  'sys_package_dependencies' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('package' VALUE referenced_name, 'dependents' VALUE COUNT(*)) ORDER BY COUNT(*) DESC RETURNING CLOB)
                               FROM dba_dependencies d
                               WHERE d.referenced_owner IN ('SYS','PUBLIC') AND (d.referenced_name LIKE 'DBMS\_%' ESCAPE '\' OR d.referenced_name LIKE 'UTL\_%' ESCAPE '\')
                                 AND d.owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
                               GROUP BY d.referenced_name)
  RETURNING CLOB)
FROM dual;

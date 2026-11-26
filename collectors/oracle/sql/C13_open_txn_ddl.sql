-- C13: open transactions, locking, DDL churn
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'open_transactions' VALUE (SELECT COUNT(*) FROM v$transaction),
  'oldest_open_transaction' VALUE (SELECT JSON_OBJECT('start_time' VALUE MIN(t.start_time),
      'age_seconds' VALUE ROUND(MAX((SYSDATE - TO_DATE(t.start_time, 'MM/DD/YY HH24:MI:SS')) * 86400)),
      'used_undo_blocks' VALUE MAX(t.used_ublk), 'used_urec' VALUE MAX(t.used_urec)) FROM v$transaction t),
  'long_running_transactions' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sid' VALUE s.sid, 'username' VALUE s.username, 'program' VALUE s.program,
      'start_time' VALUE t.start_time, 'used_ublk' VALUE t.used_ublk, 'status' VALUE s.status) RETURNING CLOB)
     FROM v$transaction t JOIN v$session s ON s.taddr = t.addr
     WHERE TO_DATE(t.start_time, 'MM/DD/YY HH24:MI:SS') < SYSDATE - 5/1440),
  'lock_waiters' VALUE (SELECT COUNT(*) FROM v$session WHERE blocking_session IS NOT NULL),
  'blocking_sessions' VALUE (SELECT COUNT(DISTINCT blocking_session) FROM v$session WHERE blocking_session IS NOT NULL),
  'waits_by_class' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('wait_class' VALUE wait_class, 'time_waited_ms' VALUE ROUND(time_waited_micro/1000),
      'total_waits' VALUE total_waits) RETURNING CLOB)
     FROM (SELECT wait_class, SUM(time_waited_micro) time_waited_micro, SUM(total_waits) total_waits FROM v$system_event
           WHERE wait_class <> 'Idle' GROUP BY wait_class ORDER BY time_waited_micro DESC)),
  'ddl_last_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object_type' VALUE object_type, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT object_type, COUNT(*) cnt FROM dba_objects WHERE last_ddl_time > SYSDATE - 7 AND owner IN (SELECT username FROM app) GROUP BY object_type)),
  'ddl_last_30d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object_type' VALUE object_type, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT object_type, COUNT(*) cnt FROM dba_objects WHERE last_ddl_time > SYSDATE - 30 AND owner IN (SELECT username FROM app) GROUP BY object_type)),
  'ddl_last_30d_total' VALUE (SELECT COUNT(*) FROM dba_objects WHERE last_ddl_time > SYSDATE - 30 AND owner IN (SELECT username FROM app)),
  'recently_changed_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||object_name,
      'last_ddl' VALUE TO_CHAR(last_ddl_time, 'YYYY-MM-DD HH24:MI')) RETURNING CLOB)
     FROM (SELECT owner, object_name, last_ddl_time FROM dba_objects WHERE object_type = 'TABLE' AND owner IN (SELECT username FROM app)
           ORDER BY last_ddl_time DESC FETCH FIRST 25 ROWS ONLY)),
  'distributed_transactions_pending' VALUE (SELECT COUNT(*) FROM dba_2pc_pending),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'LONG_OPEN_TXN', 'message' VALUE 'Transactions open over 5 minutes delay CDC start position and replication lag',
       'count' VALUE (SELECT COUNT(*) FROM v$transaction t WHERE TO_DATE(t.start_time, 'MM/DD/YY HH24:MI:SS') < SYSDATE - 5/1440)),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'FREQUENT_DDL', 'message' VALUE 'DDL during replication breaks MOLT Replicator; plan a DDL freeze',
       'count' VALUE (SELECT COUNT(*) FROM dba_objects WHERE last_ddl_time > SYSDATE - 7 AND object_type = 'TABLE' AND owner IN (SELECT username FROM app)))
  ) RETURNING CLOB) AS section
FROM dual;

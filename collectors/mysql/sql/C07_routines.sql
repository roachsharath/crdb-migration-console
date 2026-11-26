-- C07 stored routines, triggers, events with a coarse A/B/C conversion effort score.
SELECT JSON_OBJECT(
  'routine_count', (SELECT COUNT(*) FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'trigger_count', (SELECT COUNT(*) FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'event_count', (SELECT COUNT(*) FROM information_schema.EVENTS WHERE EVENT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'routines', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(ROUTINE_SCHEMA,'.',ROUTINE_NAME), 'kind', ROUTINE_TYPE, 'deterministic', IS_DETERMINISTIC,
        'sql_data_access', SQL_DATA_ACCESS, 'security_type', SECURITY_TYPE,
        'body_chars', CHAR_LENGTH(ROUTINE_DEFINITION),
        'body_lines', CHAR_LENGTH(ROUTINE_DEFINITION) - CHAR_LENGTH(REPLACE(ROUTINE_DEFINITION, '\n', '')) + 1,
        'uses_cursor', UPPER(ROUTINE_DEFINITION) LIKE '%CURSOR%',
        'uses_prepare', UPPER(ROUTINE_DEFINITION) LIKE '%PREPARE %',
        'uses_handler', UPPER(ROUTINE_DEFINITION) LIKE '%HANDLER%',
        'uses_loop', UPPER(ROUTINE_DEFINITION) LIKE '%LOOP%' OR UPPER(ROUTINE_DEFINITION) LIKE '%WHILE %' OR UPPER(ROUTINE_DEFINITION) LIKE '%REPEAT%',
        'uses_transaction', UPPER(ROUTINE_DEFINITION) LIKE '%START TRANSACTION%' OR UPPER(ROUTINE_DEFINITION) LIKE '%COMMIT%',
        'score', CASE
          WHEN UPPER(ROUTINE_DEFINITION) LIKE '%PREPARE %' OR UPPER(ROUTINE_DEFINITION) LIKE '%COMMIT%' OR CHAR_LENGTH(ROUTINE_DEFINITION) > 20000 THEN 'C'
          WHEN UPPER(ROUTINE_DEFINITION) LIKE '%CURSOR%' OR UPPER(ROUTINE_DEFINITION) LIKE '%HANDLER%' OR UPPER(ROUTINE_DEFINITION) LIKE '%LOOP%' OR CHAR_LENGTH(ROUTINE_DEFINITION) > 2000 THEN 'B'
          ELSE 'A' END)), JSON_ARRAY())
      FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'triggers', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(TRIGGER_SCHEMA,'.',TRIGGER_NAME), 'table', CONCAT(EVENT_OBJECT_SCHEMA,'.',EVENT_OBJECT_TABLE),
        'event', EVENT_MANIPULATION, 'timing', ACTION_TIMING, 'body_chars', CHAR_LENGTH(ACTION_STATEMENT))), JSON_ARRAY())
      FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'events', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(EVENT_SCHEMA,'.',EVENT_NAME), 'status', STATUS, 'event_type', EVENT_TYPE,
        'interval', CONCAT(COALESCE(INTERVAL_VALUE,''),' ',COALESCE(INTERVAL_FIELD,'')), 'body_chars', CHAR_LENGTH(EVENT_DEFINITION))), JSON_ARRAY())
      FROM information_schema.EVENTS WHERE EVENT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'event_scheduler', @@event_scheduler,
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','high','code','STORED_ROUTINES',
        'message','Stored procedures/functions must be rewritten in PL/pgSQL (CockroachDB UDFs and procedures) or moved to the application; PREPARE and transaction control inside routines are not portable',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(ROUTINE_SCHEMA,'.',ROUTINE_NAME))) f
      FROM information_schema.ROUTINES WHERE ROUTINE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
      UNION ALL
      SELECT JSON_OBJECT('severity','high','code','TRIGGERS',
        'message','Triggers must be rewritten as CockroachDB triggers (v24.3+ PL/pgSQL) or application logic; MOLT Replicator does not fire them and they must be disabled during load',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TRIGGER_SCHEMA,'.',TRIGGER_NAME)))
      FROM information_schema.TRIGGERS WHERE TRIGGER_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
      UNION ALL
      SELECT JSON_OBJECT('severity','medium','code','SCHEDULED_EVENTS',
        'message','Event scheduler jobs have no CockroachDB equivalent; move to an external scheduler or row-level TTL where they purge data',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(EVENT_SCHEMA,'.',EVENT_NAME)))
      FROM information_schema.EVENTS WHERE EVENT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  ) x)
);

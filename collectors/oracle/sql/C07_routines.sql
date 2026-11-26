-- C07_routines: PL/SQL inventory, triggers, invalid objects, and an ora2pg-style A/B/C effort score per routine.
-- Oracle regex has no \b; word boundaries are spelled out as (^|[^A-Z0-9_$#]).
-- fallback: ALL_OBJECTS / ALL_SOURCE / ALL_TRIGGERS. Feature counts (jobs, AQ, MViews) are in C07_routines__features.sql.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
src AS (
  SELECT s.owner, s.name, s.type, COUNT(*) AS lines,
         SUM(REGEXP_COUNT(UPPER(s.text), 'CURSOR\s'))                         AS cursors,
         SUM(REGEXP_COUNT(UPPER(s.text), 'EXECUTE\s+IMMEDIATE|DBMS_SQL\.'))   AS dynamic_sql,
         SUM(REGEXP_COUNT(UPPER(s.text), 'BULK\s+COLLECT|FORALL\s'))          AS bulk_ops,
         SUM(REGEXP_COUNT(UPPER(s.text), 'AUTONOMOUS_TRANSACTION'))           AS autonomous_txn,
         SUM(REGEXP_COUNT(UPPER(s.text), '(^|[^A-Z0-9_$#])(DBMS|UTL)_[A-Z_]+'))     AS sys_packages,
         SUM(REGEXP_COUNT(UPPER(s.text), 'PIPELINED|PIPE\s+ROW'))             AS pipelined,
         SUM(REGEXP_COUNT(UPPER(s.text), 'REF\s+CURSOR|SYS_REFCURSOR'))       AS ref_cursors,
         SUM(REGEXP_COUNT(UPPER(s.text), '(^|[^A-Z0-9_$#])EXCEPTION([^A-Z0-9_$#]|$)'))                    AS exceptions,
         SUM(REGEXP_COUNT(UPPER(s.text), '(^|[^A-Z0-9_$#])(COMMIT|ROLLBACK)([^A-Z0-9_$#]|$)'))          AS txn_control,
         SUM(REGEXP_COUNT(UPPER(s.text), 'CONNECT\s+BY|(^|[^A-Z0-9_$#])(ROWNUM([^A-Z0-9_$#]|$)|DECODE\s*\(|NVL2?\s*\(|SYSDATE([^A-Z0-9_$#]|$))|\(\+\)')) AS oracle_sql_idioms,
         SUM(REGEXP_COUNT(UPPER(s.text), '@[A-Z0-9_$.]+'))                    AS db_links
  FROM dba_source s JOIN app ON app.owner = s.owner
  WHERE s.type IN ('PACKAGE','PACKAGE BODY','PROCEDURE','FUNCTION','TRIGGER','TYPE','TYPE BODY')
  GROUP BY s.owner, s.name, s.type
),
scored AS (
  SELECT src.*,
         CASE WHEN lines > 500 OR type IN ('PACKAGE BODY') OR autonomous_txn > 0 OR pipelined > 0 OR dynamic_sql > 0 OR db_links > 0 THEN 'C'
              WHEN lines >= 50 OR cursors > 0 OR bulk_ops > 0 OR exceptions > 0 OR ref_cursors > 0 OR sys_packages > 0 THEN 'B'
              ELSE 'A' END AS score
  FROM src
),
obj AS (
  SELECT o.owner, o.object_type, o.status, COUNT(*) AS n
  FROM dba_objects o JOIN app ON app.owner = o.owner
  WHERE o.object_type IN ('PACKAGE','PACKAGE BODY','PROCEDURE','FUNCTION','TRIGGER','TYPE','TYPE BODY')
  GROUP BY o.owner, o.object_type, o.status
),
trg AS (
  SELECT tr.owner || '.' || tr.trigger_name AS object, tr.table_owner || '.' || tr.table_name AS table_object,
         tr.trigger_type, tr.triggering_event, tr.status, tr.base_object_type
  FROM dba_triggers tr JOIN app ON app.owner = tr.owner
)
SELECT JSON_OBJECT(
  'routine_count'     VALUE (SELECT COUNT(*) FROM scored),
  'total_plsql_lines' VALUE (SELECT NVL(SUM(lines),0) FROM scored),
  'by_type'           VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object_type' VALUE object_type, 'count' VALUE SUM(n),
                               'invalid' VALUE SUM(CASE WHEN status <> 'VALID' THEN n ELSE 0 END)) ORDER BY SUM(n) DESC RETURNING CLOB)
                             FROM obj GROUP BY object_type),
  'by_owner'          VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('owner' VALUE owner, 'routines' VALUE COUNT(*), 'lines' VALUE SUM(lines))
                               ORDER BY SUM(lines) DESC RETURNING CLOB) FROM scored GROUP BY owner),
  'by_score'          VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('score' VALUE score, 'count' VALUE COUNT(*), 'lines' VALUE SUM(lines))
                               ORDER BY score RETURNING CLOB) FROM scored GROUP BY score),
  'trigger_count'     VALUE (SELECT COUNT(*) FROM trg),
  'triggers_by_type'  VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('trigger_type' VALUE trigger_type, 'triggering_event' VALUE triggering_event,
                               'count' VALUE COUNT(*)) ORDER BY COUNT(*) DESC RETURNING CLOB) FROM trg GROUP BY trigger_type, triggering_event),
  'routines'          VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner || '.' || name, 'type' VALUE type, 'lines' VALUE lines,
                               'score' VALUE score, 'cursors' VALUE cursors, 'dynamic_sql' VALUE dynamic_sql, 'bulk_ops' VALUE bulk_ops,
                               'autonomous_txn' VALUE autonomous_txn, 'sys_packages' VALUE sys_packages, 'pipelined' VALUE pipelined,
                               'ref_cursors' VALUE ref_cursors, 'exceptions' VALUE exceptions, 'txn_control' VALUE txn_control,
                               'oracle_sql_idioms' VALUE oracle_sql_idioms, 'db_links' VALUE db_links)
                               ORDER BY score DESC, lines DESC RETURNING CLOB) FROM scored),
  'triggers'          VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'table' VALUE table_object, 'trigger_type' VALUE trigger_type,
                               'triggering_event' VALUE triggering_event, 'status' VALUE status, 'base_object_type' VALUE base_object_type)
                               ORDER BY object RETURNING CLOB) FROM trg),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'PLSQL_REWRITE_C',
            'message' VALUE 'Score C routines (packages, dynamic SQL, autonomous transactions, pipelined, db links) need redesign; CockroachDB PL/pgSQL has no packages or autonomous transactions',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(owner || '.' || name RETURNING CLOB) RETURNING CLOB) AS j
     FROM scored WHERE score = 'C' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'PLSQL_REWRITE_B',
            'message' VALUE 'Score B routines convert to PL/pgSQL with manual edits (cursors, exceptions, bulk ops, DBMS_/UTL_ calls)',
            'count' VALUE COUNT(*), 'objects' VALUE NULL RETURNING CLOB) FROM scored WHERE score = 'B' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'TRIGGERS_PRESENT',
            'message' VALUE 'Triggers are not migrated by MOLT and CockroachDB trigger support is limited; move logic to application or Finalize with PL/pgSQL triggers where supported',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) FROM trg HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'TXN_CONTROL_IN_ROUTINES',
            'message' VALUE 'COMMIT/ROLLBACK inside routines; CockroachDB functions cannot control transactions, procedures only at top level',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(owner || '.' || name RETURNING CLOB) RETURNING CLOB)
     FROM scored WHERE txn_control > 0 AND type <> 'TRIGGER' HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

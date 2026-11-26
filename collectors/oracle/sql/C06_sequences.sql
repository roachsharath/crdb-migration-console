-- C06_sequences: sequence definitions, current values, and which tables consume them (MOLT Fetch does not migrate sequences).
-- fallback: ALL_SEQUENCES / ALL_TRIGGERS / ALL_SOURCE / ALL_TAB_COLUMNS / ALL_TAB_IDENTITY_COLS.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
seq AS (
  SELECT s.sequence_owner AS owner, s.sequence_name, s.last_number, s.increment_by, s.cache_size,
         s.order_flag, s.cycle_flag, s.min_value, s.max_value
  FROM dba_sequences s JOIN app ON app.owner = s.sequence_owner
),
via_trigger AS (
  SELECT DISTINCT tr.table_owner || '.' || tr.table_name AS object, s.owner AS seq_owner, s.sequence_name, 'trigger' AS via
  FROM dba_triggers tr JOIN app ON app.owner = tr.owner
  JOIN dba_source src ON src.owner = tr.owner AND src.name = tr.trigger_name AND src.type = 'TRIGGER'
  JOIN seq s ON UPPER(src.text) LIKE '%' || s.sequence_name || '.NEXTVAL%'
),
via_default AS (
  SELECT tc.owner || '.' || tc.table_name || '.' || tc.column_name AS object, s.owner AS seq_owner, s.sequence_name, 'default' AS via
  FROM (SELECT tc.owner, tc.table_name, tc.column_name,
               XMLCAST(XMLQUERY('/ROWSET/ROW/D/text()' PASSING DBMS_XMLGEN.GETXMLTYPE('SELECT data_default D FROM dba_tab_cols WHERE owner='''||REPLACE(tc.owner,'''','''''')||''' AND table_name='''||REPLACE(tc.table_name,'''','''''')||''' AND column_name='''||REPLACE(tc.column_name,'''','''''')||'''') RETURNING CONTENT) AS VARCHAR2(4000)) AS data_default
        FROM dba_tab_columns tc JOIN app ON app.owner = tc.owner
        WHERE tc.default_length > 0 AND tc.data_type IN ('NUMBER','INTEGER','FLOAT')) tc
  JOIN seq s ON UPPER(tc.data_default) LIKE '%' || s.sequence_name || '.NEXTVAL%'
),
via_identity AS (
  SELECT i.owner || '.' || i.table_name || '.' || i.column_name AS object, i.owner AS seq_owner, i.sequence_name, 'identity' AS via
  FROM dba_tab_identity_cols i JOIN app ON app.owner = i.owner
),
usage AS (
  SELECT * FROM via_trigger UNION ALL SELECT * FROM via_default UNION ALL SELECT * FROM via_identity
)
SELECT JSON_OBJECT(
  'sequence_count'      VALUE (SELECT COUNT(*) FROM seq),
  'identity_sequences'  VALUE (SELECT COUNT(*) FROM via_identity),
  'ordered_sequences'   VALUE (SELECT COUNT(*) FROM seq WHERE order_flag = 'Y'),
  'nocache_sequences'   VALUE (SELECT COUNT(*) FROM seq WHERE cache_size = 0),
  'cycling_sequences'   VALUE (SELECT COUNT(*) FROM seq WHERE cycle_flag = 'Y'),
  'unreferenced_sequences' VALUE (SELECT COUNT(*) FROM seq s WHERE NOT EXISTS
                                    (SELECT 1 FROM usage u WHERE u.seq_owner = s.owner AND u.sequence_name = s.sequence_name)),
  'sequences' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner || '.' || sequence_name, 'last_number' VALUE last_number,
                       'increment_by' VALUE increment_by, 'cache_size' VALUE cache_size, 'order_flag' VALUE order_flag,
                       'cycle_flag' VALUE cycle_flag, 'min_value' VALUE min_value, 'max_value' VALUE max_value)
                       ORDER BY last_number DESC RETURNING CLOB) FROM seq),
  'usage' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'sequence' VALUE seq_owner || '.' || sequence_name,
                   'via' VALUE via) ORDER BY object RETURNING CLOB) FROM usage),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'SEQUENCES_NOT_MIGRATED',
            'message' VALUE 'MOLT Fetch does not migrate sequences; recreate each and setval to last_number plus cache headroom in Finalize, after the final delta',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(owner || '.' || sequence_name RETURNING CLOB) RETURNING CLOB) AS j
     FROM seq HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'SEQUENCE_TRIGGER_POPULATED_KEYS',
            'message' VALUE 'Keys populated by BEFORE INSERT triggers; CockroachDB triggers are limited, move to DEFAULT nextval() or unique_rowid()/gen_random_uuid()',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM via_trigger HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'ORDERED_OR_NOCACHE_SEQUENCE',
            'message' VALUE 'ORDER or NOCACHE sequences imply strict monotonic IDs; CockroachDB sequences are a contention hotspot, prefer CACHE or non-sequential keys',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(owner || '.' || sequence_name RETURNING CLOB) RETURNING CLOB)
     FROM seq WHERE order_flag = 'Y' OR cache_size = 0 HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

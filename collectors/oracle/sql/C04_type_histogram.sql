-- C04_type_histogram: column data-type distribution with CockroachDB-relevant flags.
-- fallback: ALL_TAB_COLUMNS.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
cols AS (
  SELECT tc.owner, tc.table_name, tc.column_name, tc.data_type, tc.data_type_owner,
         tc.data_precision, tc.data_scale, tc.data_length, tc.char_used, tc.char_length, tc.nullable, tc.data_default
  FROM dba_tab_columns tc JOIN app ON app.owner = tc.owner
  JOIN dba_tables t ON t.owner = tc.owner AND t.table_name = tc.table_name
),
norm AS (
  SELECT c.*, c.owner || '.' || c.table_name || '.' || c.column_name AS object,
         CASE
           WHEN c.data_type_owner IS NOT NULL AND c.data_type NOT IN ('XMLTYPE','SDO_GEOMETRY','ANYDATA') THEN 'UDT'
           WHEN c.data_type = 'NUMBER' AND c.data_precision IS NULL AND c.data_scale IS NULL THEN 'NUMBER(*)'
           WHEN c.data_type = 'NUMBER' AND NVL(c.data_scale,0) = 0 THEN 'NUMBER(p,0)'
           WHEN c.data_type = 'NUMBER' THEN 'NUMBER(p,s)'
           WHEN c.data_type LIKE 'TIMESTAMP(%) WITH LOCAL TIME ZONE' THEN 'TIMESTAMP WITH LOCAL TIME ZONE'
           WHEN c.data_type LIKE 'TIMESTAMP(%) WITH TIME ZONE' THEN 'TIMESTAMP WITH TIME ZONE'
           WHEN c.data_type LIKE 'TIMESTAMP(%)' THEN 'TIMESTAMP'
           WHEN c.data_type LIKE 'INTERVAL%' THEN 'INTERVAL'
           ELSE c.data_type END AS type_family,
         CASE WHEN c.data_type LIKE 'TIMESTAMP(%' THEN TO_NUMBER(REGEXP_SUBSTR(c.data_type, '\((\d+)\)', 1, 1, NULL, 1)) END AS ts_precision
  FROM cols c
)
SELECT JSON_OBJECT(
  'column_count'        VALUE (SELECT COUNT(*) FROM norm),
  'by_type_family'      VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('type_family' VALUE type_family, 'count' VALUE COUNT(*),
                                 'tables' VALUE COUNT(DISTINCT owner || '.' || table_name)) ORDER BY COUNT(*) DESC RETURNING CLOB)
                               FROM norm GROUP BY type_family),
  'number_precision_dist' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('precision' VALUE data_precision, 'scale' VALUE data_scale,
                                 'count' VALUE COUNT(*)) ORDER BY COUNT(*) DESC RETURNING CLOB)
                               FROM norm WHERE data_type = 'NUMBER' GROUP BY data_precision, data_scale),
  'timestamp_precision_dist' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('precision' VALUE ts_precision, 'count' VALUE COUNT(*))
                                 ORDER BY ts_precision RETURNING CLOB) FROM norm WHERE ts_precision IS NOT NULL GROUP BY ts_precision),
  'char_used_dist'      VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('char_used' VALUE char_used, 'count' VALUE COUNT(*)) RETURNING CLOB)
                               FROM norm WHERE char_used IS NOT NULL GROUP BY char_used),
  'max_varchar2_length' VALUE (SELECT MAX(char_length) FROM norm WHERE data_type = 'VARCHAR2'),
  'date_columns'        VALUE (SELECT COUNT(*) FROM norm WHERE data_type = 'DATE'),
  'lob_columns'         VALUE (SELECT COUNT(*) FROM norm WHERE data_type IN ('CLOB','NCLOB','BLOB')),
  'not_null_lob_columns' VALUE (SELECT COUNT(*) FROM norm WHERE data_type IN ('CLOB','NCLOB','BLOB') AND nullable = 'N'),
  'udt_columns'         VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'type' VALUE data_type_owner || '.' || data_type) RETURNING CLOB)
                               FROM norm WHERE type_family = 'UDT'),
  'flagged_columns'     VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'data_type' VALUE data_type,
                                 'type_family' VALUE type_family, 'nullable' VALUE nullable) ORDER BY type_family, object RETURNING CLOB)
                               FROM norm WHERE type_family IN ('UDT','LONG','LONG RAW','BFILE','ROWID','UROWID','XMLTYPE','SDO_GEOMETRY',
                                 'ANYDATA','TIMESTAMP WITH LOCAL TIME ZONE','INTERVAL','BINARY_FLOAT','BINARY_DOUBLE','FLOAT','NUMBER(*)')),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'UNSUPPORTED_TYPE',
            'message' VALUE 'LONG, LONG RAW, BFILE, ROWID/UROWID, XMLTYPE, ANYDATA, SDO_GEOMETRY and object types have no direct CockroachDB equivalent; MOLT Fetch skips or fails on them',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) AS j
     FROM norm WHERE type_family IN ('UDT','LONG','LONG RAW','BFILE','ROWID','UROWID','XMLTYPE','SDO_GEOMETRY','ANYDATA') HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'NUMBER_NO_PRECISION',
            'message' VALUE 'NUMBER without precision converts to DECIMAL; choose INT8 or DECIMAL(p,s) per column in the type map',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM norm WHERE type_family = 'NUMBER(*)' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'DATE_HAS_TIME',
            'message' VALUE 'Oracle DATE carries time to the second; map to TIMESTAMP(0) not DATE unless the application truncates',
            'count' VALUE COUNT(*), 'objects' VALUE NULL RETURNING CLOB)
     FROM norm WHERE data_type = 'DATE' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'TIMESTAMP_LOCAL_TZ',
            'message' VALUE 'TIMESTAMP WITH LOCAL TIME ZONE is session-dependent; convert to TIMESTAMPTZ and fix application session timezone',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM norm WHERE type_family = 'TIMESTAMP WITH LOCAL TIME ZONE' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'TIMESTAMP_PRECISION_GT6',
            'message' VALUE 'TIMESTAMP precision above 6 is truncated to microseconds in CockroachDB',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM norm WHERE ts_precision > 6 HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'NOT_NULL_LOB',
            'message' VALUE 'NOT NULL LOB columns; replication tools (DMS, Replicator) handle LOBs in a separate pass and may violate NOT NULL',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM norm WHERE data_type IN ('CLOB','NCLOB','BLOB') AND nullable = 'N' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'BYTE_LENGTH_SEMANTICS',
            'message' VALUE 'VARCHAR2 lengths declared in BYTE; CockroachDB STRING(n) counts characters, multi-byte data may exceed source limits',
            'count' VALUE COUNT(*), 'objects' VALUE NULL RETURNING CLOB)
     FROM norm WHERE char_used = 'B' AND data_type IN ('VARCHAR2','CHAR') HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

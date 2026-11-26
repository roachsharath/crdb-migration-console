-- C03_pk_types: primary key column types, identity/sequence backing, temporal-leading keys (hotspot risk).
-- fallback: ALL_CONSTRAINTS / ALL_CONS_COLUMNS / ALL_TAB_COLUMNS / ALL_TAB_IDENTITY_COLS / ALL_TRIGGERS / ALL_SOURCE / ALL_IND_COLUMNS.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
pkc AS (
  SELECT c.owner, c.table_name, cc.column_name, cc.position,
         COUNT(*) OVER (PARTITION BY c.owner, c.constraint_name) AS pk_columns,
         tc.data_type, tc.data_precision, tc.data_scale, tc.data_length,
         -- DATA_DEFAULT is LONG; DBMS_XMLGEN turns it into text without needing write access
         CASE WHEN tc.default_length > 0 THEN XMLCAST(XMLQUERY('/ROWSET/ROW/D/text()' PASSING DBMS_XMLGEN.GETXMLTYPE('SELECT data_default D FROM dba_tab_cols WHERE owner='''||REPLACE(tc.owner,'''','''''')||''' AND table_name='''||REPLACE(tc.table_name,'''','''''')||''' AND column_name='''||REPLACE(tc.column_name,'''','''''')||'''') RETURNING CONTENT) AS VARCHAR2(4000)) END AS data_default,
         t.num_rows AS est_rows
  FROM dba_constraints c
  JOIN app ON app.owner = c.owner
  JOIN dba_cons_columns cc ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name
  JOIN dba_tab_columns tc ON tc.owner = cc.owner AND tc.table_name = cc.table_name AND tc.column_name = cc.column_name
  JOIN dba_tables t ON t.owner = c.owner AND t.table_name = c.table_name
  WHERE c.constraint_type = 'P'
),
ident AS (
  SELECT owner, table_name, column_name, generation_type, sequence_name FROM dba_tab_identity_cols
),
trig_seq AS (
  SELECT DISTINCT tr.table_owner AS owner, tr.table_name
  FROM dba_triggers tr JOIN app ON app.owner = tr.owner
  WHERE tr.triggering_event LIKE '%INSERT%' AND tr.trigger_type LIKE 'BEFORE%'
    AND EXISTS (SELECT 1 FROM dba_source s WHERE s.owner = tr.owner AND s.name = tr.trigger_name
                AND s.type = 'TRIGGER' AND UPPER(s.text) LIKE '%NEXTVAL%')
),
classified AS (
  SELECT p.owner || '.' || p.table_name AS object, p.column_name, p.position, p.pk_columns, p.est_rows,
         p.data_type || CASE WHEN p.data_type = 'NUMBER' AND p.data_precision IS NOT NULL
                             THEN '(' || p.data_precision || ',' || NVL(p.data_scale,0) || ')'
                             WHEN p.data_type LIKE '%CHAR%' THEN '(' || p.data_length || ')' ELSE '' END AS data_type,
         CASE WHEN i.column_name IS NOT NULL THEN 'identity'
              WHEN UPPER(p.data_default) LIKE '%NEXTVAL%' THEN 'sequence_default'
              WHEN ts.table_name IS NOT NULL THEN 'sequence_trigger'
              WHEN p.data_type IN ('DATE') OR p.data_type LIKE 'TIMESTAMP%' THEN 'temporal'
              WHEN p.data_type = 'RAW' AND p.data_length = 16 THEN 'raw16_guid'
              WHEN p.data_type IN ('NUMBER','INTEGER','FLOAT') THEN 'number_app_assigned'
              WHEN p.data_type IN ('VARCHAR2','NVARCHAR2','CHAR','NCHAR') THEN 'string'
              ELSE 'other' END AS key_kind,
         CASE WHEN p.data_type = 'NUMBER' AND p.data_precision IS NULL THEN 'Y' ELSE 'N' END AS number_no_precision
  FROM pkc p
  LEFT JOIN ident i ON i.owner = p.owner AND i.table_name = p.table_name AND i.column_name = p.column_name
  LEFT JOIN trig_seq ts ON ts.owner = p.owner AND ts.table_name = p.table_name
),
leading AS (
  SELECT c.*, CASE WHEN key_kind IN ('identity','sequence_default','sequence_trigger','temporal') THEN 'Y' ELSE 'N' END AS hotspot_risk
  FROM classified c WHERE position = 1
),
idx_lead AS (
  SELECT i.table_owner || '.' || i.table_name AS object, i.index_name, ic.column_name AS leading_column, tc.data_type
  FROM dba_indexes i JOIN app ON app.owner = i.owner
  JOIN dba_ind_columns ic ON ic.index_owner = i.owner AND ic.index_name = i.index_name AND ic.column_position = 1
  JOIN dba_tab_columns tc ON tc.owner = i.table_owner AND tc.table_name = i.table_name AND tc.column_name = ic.column_name
  WHERE (tc.data_type = 'DATE' OR tc.data_type LIKE 'TIMESTAMP%')
    AND NOT EXISTS (SELECT 1 FROM dba_constraints c WHERE c.owner = i.owner AND c.index_name = i.index_name AND c.constraint_type = 'P')
)
SELECT JSON_OBJECT(
  'tables_with_pk'        VALUE (SELECT COUNT(*) FROM leading),
  'by_key_kind'           VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('key_kind' VALUE key_kind, 'count' VALUE COUNT(*),
                                   'est_rows' VALUE SUM(est_rows)) ORDER BY COUNT(*) DESC RETURNING CLOB) FROM leading GROUP BY key_kind),
  'composite_pk_tables'   VALUE (SELECT COUNT(*) FROM leading WHERE pk_columns > 1),
  'identity_columns'      VALUE (SELECT COUNT(*) FROM ident i JOIN app ON app.owner = i.owner),
  'pk_leading_columns'    VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'column_name' VALUE column_name,
                                   'data_type' VALUE data_type, 'key_kind' VALUE key_kind, 'pk_columns' VALUE pk_columns,
                                   'est_rows' VALUE est_rows, 'hotspot_risk' VALUE hotspot_risk, 'number_no_precision' VALUE number_no_precision)
                                   ORDER BY hotspot_risk DESC, est_rows DESC NULLS LAST RETURNING CLOB) FROM leading),
  'pk_all_columns'        VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'column_name' VALUE column_name,
                                   'position' VALUE position, 'data_type' VALUE data_type, 'key_kind' VALUE key_kind)
                                   ORDER BY object, position RETURNING CLOB) FROM classified),
  'temporal_leading_indexes' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'index_name' VALUE index_name,
                                   'leading_column' VALUE leading_column, 'data_type' VALUE data_type) RETURNING CLOB) FROM idx_lead),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'SEQUENTIAL_PK_HOTSPOT',
            'message' VALUE 'Primary keys led by a sequence, identity or DATE/TIMESTAMP column write to a single range in CockroachDB; use UUID, unique_rowid() or a hash-sharded primary key',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) AS j
     FROM leading WHERE hotspot_risk = 'Y' HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'TEMPORAL_LEADING_INDEX',
            'message' VALUE 'Secondary indexes led by DATE/TIMESTAMP concentrate writes; consider hash-sharded indexes',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object || ' (' || index_name || ')' RETURNING CLOB) RETURNING CLOB)
     FROM idx_lead HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'NUMBER_PK_NO_PRECISION',
            'message' VALUE 'NUMBER primary keys without precision map to DECIMAL in CockroachDB; declare INT8 explicitly in the type map',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM leading WHERE number_no_precision = 'Y' HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

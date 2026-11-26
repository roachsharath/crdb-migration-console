-- C02_tables_without_pk: tables lacking a PRIMARY KEY, and whether a NOT NULL unique key could substitute.
-- fallback: ALL_TABLES / ALL_CONSTRAINTS / ALL_CONS_COLUMNS / ALL_TAB_COLUMNS.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
t AS (
  SELECT t.owner, t.table_name, t.num_rows, t.iot_type, t.temporary, t.nested
  FROM dba_tables t JOIN app ON app.owner = t.owner
  WHERE t.temporary = 'N' AND t.nested = 'NO'
    -- materialized-view storage tables are rebuilt on the target, not migrated
    AND NOT EXISTS (SELECT 1 FROM dba_mviews m WHERE m.owner = t.owner AND m.container_name = t.table_name)
),
pk AS (
  SELECT owner, table_name FROM dba_constraints WHERE constraint_type = 'P' AND status = 'ENABLED'
),
nn_unique AS (
  SELECT c.owner, c.table_name, c.constraint_name
  FROM dba_constraints c
  WHERE c.constraint_type = 'U' AND c.status = 'ENABLED'
    AND NOT EXISTS (
      SELECT 1 FROM dba_cons_columns cc JOIN dba_tab_columns tc
        ON tc.owner = cc.owner AND tc.table_name = cc.table_name AND tc.column_name = cc.column_name
      WHERE cc.owner = c.owner AND cc.constraint_name = c.constraint_name AND tc.nullable = 'Y')
),
nopk AS (
  SELECT t.owner || '.' || t.table_name AS object, t.num_rows AS est_rows,
         CASE WHEN u.constraint_name IS NOT NULL THEN 'Y' ELSE 'N' END AS has_not_null_unique,
         u.constraint_name AS candidate_unique
  FROM t LEFT JOIN pk ON pk.owner = t.owner AND pk.table_name = t.table_name
  LEFT JOIN (SELECT owner, table_name, MIN(constraint_name) AS constraint_name FROM nn_unique GROUP BY owner, table_name) u
    ON u.owner = t.owner AND u.table_name = t.table_name
  WHERE pk.table_name IS NULL
)
SELECT JSON_OBJECT(
  'tables_total'            VALUE (SELECT COUNT(*) FROM t),
  'tables_without_pk'       VALUE (SELECT COUNT(*) FROM nopk),
  'without_pk_with_unique'  VALUE (SELECT COUNT(*) FROM nopk WHERE has_not_null_unique = 'Y'),
  'without_any_key'         VALUE (SELECT COUNT(*) FROM nopk WHERE has_not_null_unique = 'N'),
  'est_rows_without_pk'     VALUE (SELECT NVL(SUM(est_rows),0) FROM nopk),
  'tables'                  VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'est_rows' VALUE est_rows,
                                     'has_not_null_unique' VALUE has_not_null_unique, 'candidate_unique' VALUE candidate_unique)
                                     ORDER BY est_rows DESC NULLS LAST RETURNING CLOB) FROM nopk),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'NO_PRIMARY_KEY',
            'message' VALUE 'MOLT Fetch sharding and MOLT Replicator require a primary key; CockroachDB adds a hidden rowid otherwise. Promote the listed unique key or add a key',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) AS j
     FROM nopk HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'NO_KEY_AT_ALL',
            'message' VALUE 'No primary key and no NOT NULL unique constraint; replication cannot identify rows, supplemental logging must use ALL columns',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM nopk WHERE has_not_null_unique = 'N' HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

-- C05_collation part "column_collation": per-column collation (12.2+ only; dba_tab_cols.collation). Wrapper skips on ORA-00904.
-- fallback: ALL_TAB_COLS.
WITH c AS (
  SELECT collation FROM dba_tab_cols
  WHERE collation IS NOT NULL AND owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
),
totals AS (
  SELECT COUNT(*) n,
         SUM(CASE WHEN collation NOT IN ('USING_NLS_COMP','BINARY') THEN 1 ELSE 0 END) non_binary,
         SUM(CASE WHEN collation LIKE '%\_CI' ESCAPE '\' OR collation LIKE '%\_AI' ESCAPE '\' THEN 1 ELSE 0 END) ci
  FROM c
)
SELECT JSON_OBJECT(
  'columns_with_collation' VALUE t.n,
  'by_collation' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('collation' VALUE collation, 'count' VALUE cnt) ORDER BY cnt DESC RETURNING CLOB)
                        FROM (SELECT collation, COUNT(*) cnt FROM c GROUP BY collation)),
  'non_binary_collations' VALUE NVL(t.non_binary, 0),
  'case_insensitive_columns' VALUE NVL(t.ci, 0)
  RETURNING CLOB)
FROM totals t;

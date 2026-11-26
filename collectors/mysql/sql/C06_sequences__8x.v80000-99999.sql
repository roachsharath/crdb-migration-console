-- C06 part "8x": MySQL 8.0 has no native sequences; report tables using the common emulation pattern (single-row counter tables).
SELECT JSON_OBJECT('counter_table_candidates', COALESCE(JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME)), JSON_ARRAY()))
FROM information_schema.TABLES
WHERE TABLE_TYPE='BASE TABLE' AND TABLE_ROWS <= 1
  AND (TABLE_NAME LIKE '%seq%' OR TABLE_NAME LIKE '%counter%' OR TABLE_NAME LIKE '%id_gen%')
  AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema');

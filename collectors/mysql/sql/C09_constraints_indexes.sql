-- C09 constraints and indexes. MySQL 5.7.22+ / 8.x (CHECK, visibility, expression indexes are __8x parts).
SELECT JSON_OBJECT(
  'foreign_keys', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'constraint', CONCAT(rc.CONSTRAINT_SCHEMA,'.',rc.CONSTRAINT_NAME),
      'table', CONCAT(rc.CONSTRAINT_SCHEMA,'.',rc.TABLE_NAME),
      'referenced_table', CONCAT(rc.UNIQUE_CONSTRAINT_SCHEMA,'.',rc.REFERENCED_TABLE_NAME),
      'update_rule', rc.UPDATE_RULE, 'delete_rule', rc.DELETE_RULE,
      'cross_schema', rc.CONSTRAINT_SCHEMA <> rc.UNIQUE_CONSTRAINT_SCHEMA,
      'columns', (SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE k
                  WHERE k.CONSTRAINT_SCHEMA=rc.CONSTRAINT_SCHEMA AND k.CONSTRAINT_NAME=rc.CONSTRAINT_NAME
                    AND k.TABLE_NAME=rc.TABLE_NAME))), JSON_ARRAY())
    FROM information_schema.REFERENTIAL_CONSTRAINTS rc
    WHERE rc.CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'fk_summary', JSON_OBJECT(
    'total', (SELECT COUNT(*) FROM information_schema.REFERENTIAL_CONSTRAINTS
              WHERE CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
    'cascade_or_set_null', (SELECT COUNT(*) FROM information_schema.REFERENTIAL_CONSTRAINTS
              WHERE CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                AND (DELETE_RULE IN ('CASCADE','SET NULL') OR UPDATE_RULE IN ('CASCADE','SET NULL'))),
    'cross_schema', (SELECT COUNT(*) FROM information_schema.REFERENTIAL_CONSTRAINTS
              WHERE CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                AND CONSTRAINT_SCHEMA <> UNIQUE_CONSTRAINT_SCHEMA)),
  'index_types', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('index_type', INDEX_TYPE, 'non_unique', NON_UNIQUE, 'indexes', n)), JSON_ARRAY())
    FROM (SELECT INDEX_TYPE, NON_UNIQUE, COUNT(DISTINCT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME)) n
          FROM information_schema.STATISTICS
          WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY INDEX_TYPE, NON_UNIQUE) t),
  'prefix_indexes', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'index', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME), 'column', COLUMN_NAME, 'prefix_length', SUB_PART)), JSON_ARRAY())
    FROM information_schema.STATISTICS
    WHERE SUB_PART IS NOT NULL
      AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'indexes_per_table', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('index_count', c, 'tables', n)), JSON_ARRAY())
    FROM (SELECT c, COUNT(*) n FROM (
            SELECT TABLE_SCHEMA, TABLE_NAME, COUNT(DISTINCT INDEX_NAME) c FROM information_schema.STATISTICS
            WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY TABLE_SCHEMA, TABLE_NAME) x GROUP BY c) y),
  'wide_indexes', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('index', idx, 'columns', c)), JSON_ARRAY())
    FROM (SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME) idx, COUNT(*) c
          FROM information_schema.STATISTICS
          WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY TABLE_SCHEMA, TABLE_NAME, INDEX_NAME HAVING COUNT(*) >= 5) w),
  'redundant_index_candidates', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('table', tbl, 'leading_column', col, 'indexes', n)), JSON_ARRAY())
    FROM (SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME) tbl, COLUMN_NAME col, COUNT(DISTINCT INDEX_NAME) n
          FROM information_schema.STATISTICS
          WHERE SEQ_IN_INDEX = 1
            AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY TABLE_SCHEMA, TABLE_NAME, COLUMN_NAME HAVING COUNT(DISTINCT INDEX_NAME) > 1) r),
  '_flags', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('severity','medium','code','PREFIX_INDEX',
      'message','Prefix indexes are not supported in CockroachDB; index the full column or a computed hash',
      'count', n)), JSON_ARRAY())
    FROM (SELECT COUNT(*) n FROM information_schema.STATISTICS WHERE SUB_PART IS NOT NULL
          AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')) f WHERE n > 0)
);

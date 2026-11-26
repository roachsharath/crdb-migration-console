-- C09 part (8.0.16+): CHECK constraints.
SELECT JSON_OBJECT(
  'total', (SELECT COUNT(*) FROM information_schema.CHECK_CONSTRAINTS
            WHERE CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'not_enforced', (SELECT COUNT(*) FROM information_schema.TABLE_CONSTRAINTS
            WHERE CONSTRAINT_TYPE='CHECK' AND ENFORCED='NO'
              AND CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'per_table', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('table', t, 'checks', n)), JSON_ARRAY())
    FROM (SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME) t, COUNT(*) n FROM information_schema.TABLE_CONSTRAINTS
          WHERE CONSTRAINT_TYPE='CHECK'
            AND CONSTRAINT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY TABLE_SCHEMA, TABLE_NAME) x));

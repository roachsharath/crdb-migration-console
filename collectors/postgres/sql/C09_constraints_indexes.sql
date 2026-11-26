WITH usr AS (SELECT oid FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg\_%'),
fk AS (
  SELECT con.conname AS constraint_name, n.nspname || '.' || c.relname AS from_table, rn.nspname || '.' || rc.relname AS to_table,
         n.nspname <> rn.nspname AS cross_schema, con.condeferrable AS is_deferrable, con.condeferred AS initially_deferred,
         CASE con.confupdtype WHEN 'a' THEN 'no action' WHEN 'r' THEN 'restrict' WHEN 'c' THEN 'cascade' WHEN 'n' THEN 'set null' WHEN 'd' THEN 'set default' END AS on_update,
         CASE con.confdeltype WHEN 'a' THEN 'no action' WHEN 'r' THEN 'restrict' WHEN 'c' THEN 'cascade' WHEN 'n' THEN 'set null' WHEN 'd' THEN 'set default' END AS on_delete,
         CASE con.confmatchtype WHEN 'f' THEN 'full' WHEN 'p' THEN 'partial' WHEN 's' THEN 'simple' END AS match_type,
         con.convalidated AS validated, cardinality(con.conkey) AS columns
  FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_class rc ON rc.oid = con.confrelid JOIN pg_namespace rn ON rn.oid = rc.relnamespace
  WHERE con.contype = 'f' AND n.oid IN (SELECT oid FROM usr)
),
chk AS (
  SELECT n.nspname || '.' || c.relname AS object, count(*) AS check_constraints, count(*) FILTER (WHERE NOT con.convalidated) AS not_validated
  FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE con.contype = 'c' AND n.oid IN (SELECT oid FROM usr) GROUP BY 1
),
excl AS (
  SELECT n.nspname || '.' || c.relname AS object, con.conname AS constraint_name, pg_get_constraintdef(con.oid) AS definition
  FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE con.contype = 'x' AND n.oid IN (SELECT oid FROM usr)
),
uq AS (SELECT count(*) AS n FROM pg_constraint con JOIN pg_class c ON c.oid = con.conrelid WHERE con.contype = 'u' AND c.relnamespace IN (SELECT oid FROM usr)),
rls AS (
  SELECT n.nspname || '.' || c.relname AS object, c.relforcerowsecurity AS force_rls,
         (SELECT count(*) FROM pg_policy p WHERE p.polrelid = c.oid) AS policies
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relrowsecurity AND n.oid IN (SELECT oid FROM usr)
),
idx AS (
  SELECT n.nspname || '.' || c.relname AS object, ic.relname AS index_name, am.amname AS access_method,
         i.indisunique AS is_unique, i.indisprimary AS is_primary, i.indexprs IS NOT NULL AS is_expression, i.indpred IS NOT NULL AS is_partial,
         i.indisvalid AS is_valid, i.indnkeyatts < i.indnatts AS has_include, pg_relation_size(ic.oid) AS bytes,
         pg_get_indexdef(ic.oid) AS definition
  FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid JOIN pg_class ic ON ic.oid = i.indexrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace JOIN pg_am am ON am.oid = ic.relam
  WHERE n.oid IN (SELECT oid FROM usr)
),
per_table AS (SELECT object, count(*) AS indexes, sum(bytes) AS index_bytes FROM idx GROUP BY 1),
gen AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object, format_type(a.atttypid, a.atttypmod) AS data_type,
         CASE a.attgenerated WHEN 's' THEN 'stored' WHEN 'v' THEN 'virtual' ELSE a.attgenerated::text END AS kind, pg_get_expr(d.adbin, d.adrelid) AS expression
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
  WHERE a.attgenerated <> '' AND NOT a.attisdropped AND n.oid IN (SELECT oid FROM usr)
),
defaults AS (
  SELECT pg_get_expr(d.adbin, d.adrelid) AS default_expr, count(*) AS columns
  FROM pg_attrdef d JOIN pg_attribute a ON a.attrelid = d.adrelid AND a.attnum = d.adnum
  JOIN pg_class c ON c.oid = d.adrelid
  WHERE a.attgenerated = '' AND c.relnamespace IN (SELECT oid FROM usr)
    AND pg_get_expr(d.adbin, d.adrelid) LIKE '%(%' AND pg_get_expr(d.adbin, d.adrelid) NOT LIKE 'nextval(%'
  GROUP BY 1
)
SELECT json_build_object(
  'foreign_keys', json_build_object(
      'count', (SELECT count(*) FROM fk),
      'cross_schema', (SELECT count(*) FROM fk WHERE cross_schema),
      'deferrable', (SELECT count(*) FROM fk WHERE is_deferrable),
      'not_validated', (SELECT count(*) FROM fk WHERE NOT validated),
      'by_on_delete', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT on_delete, count(*) AS n FROM fk GROUP BY 1) x),
      'list', (SELECT coalesce(json_agg(f ORDER BY from_table), '[]') FROM (SELECT * FROM fk ORDER BY from_table LIMIT 1000) f)),
  'check_constraints', json_build_object('total', (SELECT coalesce(sum(check_constraints),0) FROM chk), 'not_validated', (SELECT coalesce(sum(not_validated),0) FROM chk),
      'per_table', (SELECT coalesce(json_agg(c ORDER BY check_constraints DESC), '[]') FROM (SELECT * FROM chk ORDER BY check_constraints DESC LIMIT 300) c)),
  'unique_constraints', (SELECT n FROM uq),
  'exclusion_constraints', (SELECT coalesce(json_agg(e), '[]') FROM excl e),
  'row_level_security', (SELECT coalesce(json_agg(r), '[]') FROM rls r),
  'indexes', json_build_object(
      'total', (SELECT count(*) FROM idx),
      'total_bytes', (SELECT coalesce(sum(bytes),0) FROM idx),
      'by_access_method', (SELECT coalesce(json_agg(x ORDER BY n DESC), '[]') FROM (SELECT access_method, count(*) AS n, sum(bytes) AS bytes FROM idx GROUP BY 1) x),
      'expression', (SELECT count(*) FROM idx WHERE is_expression),
      'partial', (SELECT count(*) FROM idx WHERE is_partial),
      'unique', (SELECT count(*) FROM idx WHERE is_unique AND NOT is_primary),
      'with_include', (SELECT count(*) FROM idx WHERE has_include),
      'invalid', (SELECT count(*) FROM idx WHERE NOT is_valid),
      'non_btree', (SELECT coalesce(json_agg(i ORDER BY object), '[]') FROM (SELECT object, index_name, access_method, bytes, definition FROM idx WHERE access_method <> 'btree' ORDER BY object LIMIT 500) i),
      'expression_indexes', (SELECT coalesce(json_agg(i), '[]') FROM (SELECT object, index_name, definition FROM idx WHERE is_expression LIMIT 300) i),
      'partial_indexes', (SELECT coalesce(json_agg(i), '[]') FROM (SELECT object, index_name, definition FROM idx WHERE is_partial LIMIT 300) i),
      'tables_with_many_indexes', (SELECT coalesce(json_agg(p ORDER BY indexes DESC), '[]') FROM (SELECT * FROM per_table WHERE indexes > 8 ORDER BY indexes DESC LIMIT 100) p)),
  'generated_columns', (SELECT coalesce(json_agg(g), '[]') FROM gen g),
  'function_defaults', (SELECT coalesce(json_agg(d ORDER BY columns DESC), '[]') FROM defaults d),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'DEFERRABLE_FKS_UNSUPPORTED' AS code,
             'DEFERRABLE foreign keys are not supported; constraints are checked at statement time in CockroachDB. Check insert ordering in the application' AS message,
             count(*) AS count, json_agg(from_table || ' (' || constraint_name || ')') AS objects FROM fk WHERE is_deferrable HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'EXCLUSION_CONSTRAINTS_UNSUPPORTED',
             'EXCLUDE constraints are not supported; enforce in application or with a unique index on a derived column',
             count(*), json_agg(object || ' (' || constraint_name || ')') FROM excl HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'FK_ON_UPDATE_SET_DEFAULT',
             'ON UPDATE SET DEFAULT is not supported for foreign keys',
             count(*), json_agg(from_table || ' (' || constraint_name || ')') FROM fk WHERE on_update = 'set default' HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'NON_BTREE_INDEXES',
             'GIN, GiST, BRIN, SP-GiST or hash indexes; CockroachDB supports inverted indexes (JSONB, arrays, TSVECTOR, spatial) and no BRIN/hash/SP-GiST. Review each',
             count(*), json_agg(object || ' (' || index_name || ' ' || access_method || ')') FROM idx WHERE access_method <> 'btree' HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'RLS_POLICIES',
             'Row-level security policies; CockroachDB supports RLS (v25.2+) with syntax differences. Each policy must be re-created and tested',
             count(*), json_agg(object) FROM rls HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'GENERATED_COLUMNS',
             'Generated columns are supported (STORED and VIRTUAL) but MOLT Fetch needs a transformation or table-handling rule to skip them on load',
             count(*), json_agg(object) FROM gen HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'EXPRESSION_INDEXES',
             'Expression indexes are supported but the expression must be immutable in CockroachDB; review each',
             count(*), json_agg(object || ' (' || index_name || ')') FROM idx WHERE is_expression HAVING count(*) > 0
      UNION ALL
      SELECT 'info', 'FKS_DEFERRED_TO_FINALIZE',
             'Foreign keys and secondary indexes are normally dropped for the bulk load and re-added in Finalize',
             count(*), NULL FROM fk HAVING count(*) > 0
  ) f)
);

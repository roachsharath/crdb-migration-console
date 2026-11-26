WITH db AS (SELECT to_jsonb(d) AS j FROM pg_database d WHERE d.datname = current_database()),
colcoll AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object, format_type(a.atttypid, a.atttypmod) AS data_type,
         co.collname AS collation
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_collation co ON co.oid = a.attcollation
  WHERE c.relkind IN ('r','p','m') AND a.attnum > 0 AND NOT a.attisdropped AND a.attcollation <> 0
    AND co.collname NOT IN ('default')
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
quoted_rel AS (
  SELECT n.nspname || '.' || c.relname AS object, CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'partitioned_table' WHEN 'v' THEN 'view' WHEN 'm' THEN 'materialized_view' WHEN 'S' THEN 'sequence' WHEN 'i' THEN 'index' ELSE c.relkind::text END AS kind
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r','p','v','m','S','i') AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND (c.relname <> lower(c.relname) OR c.relname !~ '^[a-z_][a-z0-9_]*$')
),
quoted_col AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r','p','v','m') AND a.attnum > 0 AND NOT a.attisdropped
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND (a.attname <> lower(a.attname) OR a.attname !~ '^[a-z_][a-z0-9_]*$')
),
quoted_schema AS (
  SELECT nspname AS object FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg\_%'
    AND (nspname <> lower(nspname) OR nspname !~ '^[a-z_][a-z0-9_]*$')
),
crdb_reserved AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object, a.attname AS word
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r','p') AND a.attnum > 0 AND NOT a.attisdropped
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND lower(a.attname) IN ('index','user','group','order','limit','offset','select','table','column','constraint','check','default','desc','asc','from','where','primary','references','foreign','unique','all','any','array','as','both','case','cast','collate','concurrently','create','current_date','current_role','current_time','current_timestamp','current_user','deferrable','distinct','do','else','end','except','false','fetch','for','grant','having','in','initially','intersect','into','lateral','leading','localtime','localtimestamp','not','null','on','only','or','placing','returning','session_user','some','symmetric','then','to','trailing','true','union','using','variadic','when','window','with','family','nothing','type','virtual','work','role','schema')
),
custom_coll AS (
  SELECT n.nspname || '.' || c.collname AS collation, c.collprovider::text AS provider, c.collcollate AS lc_collate
  FROM pg_collation c JOIN pg_namespace n ON n.oid = c.collnamespace
  WHERE n.nspname NOT IN ('pg_catalog','information_schema')
)
SELECT json_build_object(
  'encoding', (SELECT pg_encoding_to_char((j->>'encoding')::int) FROM db),
  'lc_collate', (SELECT j->>'datcollate' FROM db),
  'lc_ctype', (SELECT j->>'datctype' FROM db),
  'locale_provider', (SELECT j->>'datlocprovider' FROM db),
  'icu_locale', (SELECT coalesce(j->>'daticulocale', j->>'datlocale') FROM db),
  'default_text_search_config', current_setting('default_text_search_config'),
  'columns_with_explicit_collation', (SELECT coalesce(json_agg(c), '[]') FROM (SELECT * FROM colcoll LIMIT 500) c),
  'columns_with_explicit_collation_count', (SELECT count(*) FROM colcoll),
  'custom_collations', (SELECT coalesce(json_agg(c), '[]') FROM custom_coll c),
  'identifiers_requiring_quotes', json_build_object(
      'schemas', (SELECT coalesce(json_agg(object), '[]') FROM quoted_schema),
      'relations_count', (SELECT count(*) FROM quoted_rel),
      'relations', (SELECT coalesce(json_agg(q), '[]') FROM (SELECT * FROM quoted_rel LIMIT 300) q),
      'columns_count', (SELECT count(*) FROM quoted_col),
      'columns', (SELECT coalesce(json_agg(object), '[]') FROM (SELECT object FROM quoted_col LIMIT 300) q)),
  'columns_named_as_crdb_reserved_words', (SELECT coalesce(json_agg(r), '[]') FROM crdb_reserved r),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'MIXED_CASE_IDENTIFIERS' AS code,
             'Identifiers that need double quotes; decide a casing strategy in the Schema Conversion Tool and keep it consistent across app SQL' AS message,
             (SELECT count(*) FROM quoted_rel) + (SELECT count(*) FROM quoted_col) AS count,
             (SELECT json_agg(object) FROM (SELECT object FROM quoted_rel LIMIT 100) o) AS objects
      WHERE (SELECT count(*) FROM quoted_rel) + (SELECT count(*) FROM quoted_col) > 0
      UNION ALL
      SELECT 'medium', 'NONDEFAULT_COLLATIONS',
             'Columns with explicit collations; CockroachDB collated strings compare differently and MOLT Verify may report mismatches on collated primary keys',
             count(*), json_agg(object) FROM colcoll HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'CRDB_RESERVED_WORD_COLUMNS',
             'Column names that are reserved words in CockroachDB and will need quoting',
             count(*), json_agg(object) FROM crdb_reserved HAVING count(*) > 0
  ) f)
);

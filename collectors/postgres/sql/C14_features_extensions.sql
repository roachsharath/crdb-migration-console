WITH ext AS (
  SELECT e.extname AS extension, e.extversion AS version, n.nspname AS schema,
    CASE e.extname
      WHEN 'plpgsql' THEN 'supported (PL/pgSQL subset)'
      WHEN 'pg_stat_statements' THEN 'n/a: crdb_internal.statement_statistics'
      WHEN 'pgcrypto' THEN 'partial: gen_random_uuid, digest, hmac, crypt supported; pgp_* not'
      WHEN 'uuid-ossp' THEN 'replace uuid_generate_v4() with gen_random_uuid()'
      WHEN 'postgis' THEN 'supported: GEOMETRY/GEOGRAPHY and most ST_* functions'
      WHEN 'postgis_topology' THEN 'unsupported'
      WHEN 'postgis_raster' THEN 'unsupported'
      WHEN 'hstore' THEN 'convert columns to JSONB'
      WHEN 'citext' THEN 'unsupported: use case-insensitive collation or lower() expression index'
      WHEN 'ltree' THEN 'unsupported'
      WHEN 'pg_trgm' THEN 'partial: trigram inverted indexes and similarity supported'
      WHEN 'vector' THEN 'supported: VECTOR type and vector indexes (v24.2+/v25.2+)'
      WHEN 'pgvector' THEN 'supported: VECTOR type and vector indexes (v24.2+/v25.2+)'
      WHEN 'pg_cron' THEN 'unsupported: use external scheduler or CockroachDB scheduled jobs'
      WHEN 'timescaledb' THEN 'unsupported: hypertables have no equivalent'
      WHEN 'postgres_fdw' THEN 'unsupported'
      WHEN 'dblink' THEN 'unsupported'
      WHEN 'pglogical' THEN 'n/a: replaced by MOLT Replicator'
      WHEN 'wal2json' THEN 'n/a: replaced by MOLT Replicator'
      WHEN 'decoderbufs' THEN 'n/a'
      WHEN 'btree_gist' THEN 'partial: only needed for EXCLUDE which is unsupported'
      WHEN 'btree_gin' THEN 'partial: inverted indexes cover JSONB/array cases'
      WHEN 'intarray' THEN 'unsupported: array functions partially available natively'
      WHEN 'cube' THEN 'unsupported'
      WHEN 'earthdistance' THEN 'unsupported: use GEOGRAPHY ST_Distance'
      WHEN 'tablefunc' THEN 'unsupported: crosstab must be rewritten'
      WHEN 'pg_partman' THEN 'n/a: partition management differs'
      WHEN 'unaccent' THEN 'unsupported'
      WHEN 'fuzzystrmatch' THEN 'partial: levenshtein, soundex, difference supported'
      WHEN 'pgaudit' THEN 'n/a: use CockroachDB audit logging'
      WHEN 'pg_repack' THEN 'n/a'
      WHEN 'amcheck' THEN 'n/a'
      WHEN 'pg_buffercache' THEN 'n/a'
      WHEN 'pg_prewarm' THEN 'n/a'
      WHEN 'pg_visibility' THEN 'n/a'
      WHEN 'pgstattuple' THEN 'n/a'
      WHEN 'orafce' THEN 'unsupported'
      WHEN 'hypopg' THEN 'n/a'
      WHEN 'ip4r' THEN 'unsupported'
      WHEN 'lo' THEN 'unsupported: large objects'
      WHEN 'pgrouting' THEN 'unsupported'
      WHEN 'h3' THEN 'unsupported'
      WHEN 'rum' THEN 'unsupported'
      WHEN 'bloom' THEN 'unsupported'
      WHEN 'pg_hint_plan' THEN 'n/a: use index hints'
      WHEN 'plpython3u' THEN 'unsupported language'
      WHEN 'plperl' THEN 'unsupported language'
      WHEN 'plperlu' THEN 'unsupported language'
      WHEN 'plv8' THEN 'unsupported language'
      WHEN 'pltcl' THEN 'unsupported language'
      WHEN 'aws_s3' THEN 'n/a: use IMPORT/EXPORT with cloud storage'
      WHEN 'aws_commons' THEN 'n/a'
      WHEN 'aws_lambda' THEN 'unsupported'
      WHEN 'pg_bigm' THEN 'unsupported'
      WHEN 'pgroonga' THEN 'unsupported'
      WHEN 'age' THEN 'unsupported'
      WHEN 'pgmq' THEN 'unsupported'
      WHEN 'pg_search' THEN 'unsupported'
      WHEN 'pgsodium' THEN 'unsupported'
      WHEN 'pgtap' THEN 'n/a'
      WHEN 'pg_tle' THEN 'n/a'
      WHEN 'sslinfo' THEN 'n/a'
      WHEN 'xml2' THEN 'unsupported'
      WHEN 'isn' THEN 'unsupported'
      WHEN 'seg' THEN 'unsupported'
      WHEN 'pg_similarity' THEN 'unsupported'
      WHEN 'address_standardizer' THEN 'unsupported'
      WHEN 'tsm_system_rows' THEN 'unsupported'
      WHEN 'tsm_system_time' THEN 'unsupported'
      WHEN 'autoinc' THEN 'unsupported'
      WHEN 'moddatetime' THEN 'replace with trigger or application'
      WHEN 'insert_username' THEN 'unsupported'
      WHEN 'refint' THEN 'unsupported'
      WHEN 'adminpack' THEN 'n/a'
      WHEN 'file_fdw' THEN 'unsupported'
      WHEN 'pg_freespacemap' THEN 'n/a'
      WHEN 'pageinspect' THEN 'n/a'
      WHEN 'pg_walinspect' THEN 'n/a'
      WHEN 'old_snapshot' THEN 'n/a'
      WHEN 'dict_int' THEN 'unsupported'
      WHEN 'dict_xsyn' THEN 'unsupported'
      WHEN 'pg_surgery' THEN 'n/a'
      WHEN 'pg_trigram' THEN 'partial'
      ELSE 'review' END AS crdb_note
  FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
),
types AS (
  SELECT CASE t.typtype WHEN 'e' THEN 'enum' WHEN 'c' THEN 'composite' WHEN 'd' THEN 'domain' WHEN 'r' THEN 'range' WHEN 'm' THEN 'multirange' WHEN 'b' THEN 'base' ELSE t.typtype::text END AS kind, count(*) AS n
  FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
  WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND t.typtype IN ('e','c','d','r','m','b') AND (t.typtype <> 'c' OR EXISTS (SELECT 1 FROM pg_class c WHERE c.oid = t.typrelid AND c.relkind = 'c'))
    AND (t.typtype <> 'b' OR t.typelem = 0 OR NOT EXISTS (SELECT 1 FROM pg_type e WHERE e.oid = t.typelem AND e.typarray = t.oid))
    AND t.oid NOT IN (SELECT objid FROM pg_depend WHERE classid = 'pg_type'::regclass AND deptype = 'e')
  GROUP BY 1
),
enums AS (
  SELECT n.nspname || '.' || t.typname AS object, count(e.enumlabel) AS labels
  FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace LEFT JOIN pg_enum e ON e.enumtypid = t.oid
  WHERE t.typtype = 'e' AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%' GROUP BY 1
),
params AS (
  SELECT json_object_agg(name, setting) AS j FROM pg_settings WHERE name IN (
    'shared_buffers','work_mem','maintenance_work_mem','effective_cache_size','max_connections','max_worker_processes','max_parallel_workers',
    'max_parallel_workers_per_gather','autovacuum','autovacuum_max_workers','checkpoint_timeout','max_wal_size','min_wal_size','huge_pages','jit',
    'random_page_cost','effective_io_concurrency','timezone','TimeZone','DateStyle','IntervalStyle','standard_conforming_strings','bytea_output',
    'search_path','server_encoding','client_encoding','lc_messages','lc_monetary','lc_numeric','lc_time','password_encryption','ssl',
    'default_toast_compression','data_checksums','block_size','segment_size','wal_block_size','server_version','data_directory','shared_preload_libraries',
    'session_preload_libraries','temp_buffers','max_locks_per_transaction','max_pred_locks_per_transaction','statement_timeout','extra_float_digits',
    'array_nulls','backslash_quote','escape_string_warning','synchronize_seqscans','transform_null_equals','xmloption','plan_cache_mode')
),
tsconf AS (SELECT count(*) AS n FROM pg_ts_config c JOIN pg_namespace n ON n.oid = c.cfgnamespace WHERE n.nspname NOT IN ('pg_catalog','information_schema')),
casts AS (SELECT count(*) AS n FROM pg_cast c WHERE c.oid > 16384)
SELECT json_build_object(
  'extensions', (SELECT coalesce(json_agg(e ORDER BY extension), '[]') FROM ext e),
  'extension_count', (SELECT count(*) FROM ext),
  'shared_preload_libraries', (SELECT setting FROM pg_settings WHERE name = 'shared_preload_libraries'),
  'user_defined_types', (SELECT coalesce(json_agg(t), '[]') FROM types t),
  'enums', (SELECT coalesce(json_agg(e ORDER BY object), '[]') FROM enums e),
  'custom_text_search_configs', (SELECT n FROM tsconf),
  'custom_casts', (SELECT n FROM casts),
  'large_objects', (SELECT count(*) FROM pg_largeobject_metadata),
  'server_parameters', (SELECT j FROM params),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'UNSUPPORTED_EXTENSIONS' AS code,
             'Extensions with no CockroachDB equivalent; every column, index and function that depends on them needs a conversion decision' AS message,
             count(*) AS count, json_agg(extension) AS objects FROM ext WHERE crdb_note LIKE 'unsupported%' HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'PARTIAL_OR_CONVERT_EXTENSIONS',
             'Extensions partially supported or needing a conversion step',
             count(*), json_agg(extension) FROM ext WHERE crdb_note LIKE 'partial%' OR crdb_note LIKE 'convert%' OR crdb_note LIKE 'replace%' HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'UNKNOWN_EXTENSIONS',
             'Extensions not in the collector map; review manually',
             count(*), json_agg(extension) FROM ext WHERE crdb_note = 'review' HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'LARGE_OBJECTS_IN_USE',
             'pg_largeobject entries exist; large objects have no CockroachDB equivalent, move to BYTES or object storage',
             count(*), NULL FROM pg_largeobject_metadata HAVING count(*) > 0
      UNION ALL
      SELECT 'low', 'NON_UTC_SERVER_TIMEZONE',
             'Server timezone is ' || current_setting('TimeZone') || '; CockroachDB defaults to UTC and TIMESTAMP (without time zone) semantics differ from TIMESTAMPTZ. Verify application timezone handling',
             1, NULL WHERE lower(current_setting('TimeZone')) NOT IN ('utc','etc/utc','gmt')
  ) f)
);

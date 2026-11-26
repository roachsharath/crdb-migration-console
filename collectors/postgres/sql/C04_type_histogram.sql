WITH cols AS (
  SELECT n.nspname || '.' || c.relname || '.' || a.attname AS object,
         c.relkind, format_type(a.atttypid, a.atttypmod) AS data_type,
         t.typname, t.typtype, t.typcategory, t.typelem, a.atttypmod, a.attgenerated,
         et.typname AS elem_typname, et.typtype AS elem_typtype
  FROM pg_attribute a
  JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_type t ON t.oid = a.atttypid
  LEFT JOIN pg_type et ON et.oid = t.typelem AND t.typcategory = 'A'
  WHERE c.relkind IN ('r','p','m','f') AND a.attnum > 0 AND NOT a.attisdropped
    AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
cls AS (
  SELECT object, data_type, relkind, attgenerated,
    CASE
      WHEN typtype = 'd' THEN 'domain'
      WHEN typtype = 'e' THEN 'enum'
      WHEN typtype = 'r' THEN 'range'
      WHEN typtype = 'm' THEN 'multirange'
      WHEN typtype = 'c' THEN 'composite'
      WHEN typcategory = 'A' AND elem_typtype = 'c' THEN 'array_of_composite'
      WHEN typcategory = 'A' AND elem_typtype = 'd' THEN 'array_of_domain'
      WHEN typcategory = 'A' AND elem_typtype = 'e' THEN 'array_of_enum'
      WHEN typcategory = 'A' THEN 'array'
      WHEN typname = 'hstore' THEN 'hstore'
      WHEN typname IN ('tsvector','tsquery') THEN 'fulltext'
      WHEN typname = 'citext' THEN 'citext'
      WHEN typname = 'ltree' THEN 'ltree'
      WHEN typname = 'money' THEN 'money'
      WHEN typname = 'xml' THEN 'xml'
      WHEN typname = 'json' THEN 'json'
      WHEN typname = 'jsonb' THEN 'jsonb'
      WHEN typname IN ('geometry','geography') THEN 'spatial'
      WHEN typname IN ('vector','halfvec','sparsevec') THEN 'vector'
      WHEN typname = 'cube' THEN 'cube'
      WHEN typname IN ('point','line','lseg','box','path','polygon','circle') THEN 'geometric'
      WHEN typname IN ('cidr','macaddr','macaddr8') THEN 'network_other'
      WHEN typname = 'inet' THEN 'inet'
      WHEN typname IN ('pg_lsn','txid_snapshot','pg_snapshot','tid','xid','cid') THEN 'system_type'
      WHEN typname IN ('regclass','regproc','regtype','regoper','regconfig','regnamespace','regrole','regdictionary','oid') THEN 'oid_type'
      WHEN typname = 'int2' THEN 'int2'
      WHEN typname = 'int4' THEN 'int4'
      WHEN typname = 'int8' THEN 'int8'
      WHEN typname = 'numeric' AND atttypmod = -1 THEN 'numeric_unbounded'
      WHEN typname = 'numeric' THEN 'numeric'
      WHEN typname IN ('float4','float8') THEN 'float'
      WHEN typname = 'bpchar' THEN 'char_n'
      WHEN typname IN ('varchar','text','name') THEN 'string'
      WHEN typname = 'bool' THEN 'bool'
      WHEN typname = 'bytea' THEN 'bytea'
      WHEN typname = 'uuid' THEN 'uuid'
      WHEN typname IN ('timestamp','timestamptz') THEN 'timestamp'
      WHEN typname IN ('time','timetz') THEN 'time'
      WHEN typname = 'date' THEN 'date'
      WHEN typname = 'interval' THEN 'interval'
      WHEN typname IN ('bit','varbit') THEN 'bit'
      WHEN typname = 'lo' THEN 'large_object'
      ELSE 'other' END AS category
  FROM cols
),
support AS (
  SELECT category,
    CASE category
      WHEN 'domain' THEN 'unsupported' WHEN 'composite' THEN 'unsupported' WHEN 'array_of_composite' THEN 'unsupported'
      WHEN 'array_of_domain' THEN 'unsupported' WHEN 'range' THEN 'unsupported' WHEN 'multirange' THEN 'unsupported'
      WHEN 'citext' THEN 'unsupported' WHEN 'ltree' THEN 'unsupported' WHEN 'money' THEN 'unsupported'
      WHEN 'xml' THEN 'unsupported' WHEN 'cube' THEN 'unsupported' WHEN 'geometric' THEN 'unsupported'
      WHEN 'network_other' THEN 'unsupported' WHEN 'system_type' THEN 'unsupported' WHEN 'large_object' THEN 'unsupported'
      WHEN 'hstore' THEN 'convert' WHEN 'json' THEN 'convert'
      WHEN 'fulltext' THEN 'supported_with_notes' WHEN 'int4' THEN 'supported_with_notes' WHEN 'int2' THEN 'supported_with_notes'
      WHEN 'numeric_unbounded' THEN 'supported_with_notes' WHEN 'oid_type' THEN 'supported_with_notes'
      WHEN 'char_n' THEN 'supported_with_notes' WHEN 'array_of_enum' THEN 'supported_with_notes' WHEN 'other' THEN 'review'
      ELSE 'supported' END AS crdb_support,
    CASE category
      WHEN 'domain' THEN 'Inline the base type and add a CHECK constraint'
      WHEN 'composite' THEN 'Flatten into columns or store as JSONB'
      WHEN 'array_of_composite' THEN 'Store as JSONB array'
      WHEN 'array_of_domain' THEN 'Array of the base type plus CHECK'
      WHEN 'range' THEN 'Two columns (lower, upper) plus CHECK'
      WHEN 'multirange' THEN 'JSONB or child table'
      WHEN 'citext' THEN 'STRING with a case-insensitive collation or lower() expression index'
      WHEN 'ltree' THEN 'STRING path with prefix queries, or adjacency table'
      WHEN 'money' THEN 'DECIMAL(19,4)'
      WHEN 'xml' THEN 'STRING or JSONB; no XML functions'
      WHEN 'cube' THEN 'VECTOR or FLOAT8[]'
      WHEN 'geometric' THEN 'GEOMETRY (PostGIS-compatible) or JSONB'
      WHEN 'network_other' THEN 'INET or STRING'
      WHEN 'system_type' THEN 'Drop; no equivalent'
      WHEN 'large_object' THEN 'BYTES under 1 MB or object storage'
      WHEN 'hstore' THEN 'JSONB (hstore_to_jsonb at extract time)'
      WHEN 'json' THEN 'JSONB (key order and duplicate keys not preserved)'
      WHEN 'fulltext' THEN 'TSVECTOR/TSQUERY supported with inverted indexes; check text search configs'
      WHEN 'int4' THEN 'INT4 exists; INT defaults to INT8, SERIAL to INT8'
      WHEN 'int2' THEN 'INT2 supported; check drivers'
      WHEN 'numeric_unbounded' THEN 'DECIMAL supported; precision beyond 2^31 digits not, verify scale expectations'
      WHEN 'oid_type' THEN 'OID and reg* types exist but do not resolve to catalog objects the same way'
      WHEN 'char_n' THEN 'CHAR(n) pads; behavior matches, check trailing-space comparisons'
      WHEN 'array_of_enum' THEN 'Supported; enum must be created first'
      ELSE NULL END AS conversion
  FROM (SELECT DISTINCT category FROM cls) c
),
hist AS (
  SELECT cls.category, s.crdb_support, s.conversion, count(*) AS columns, count(DISTINCT split_part(cls.object, '.', 1) || '.' || split_part(cls.object, '.', 2)) AS tables
  FROM cls JOIN support s ON s.category = cls.category GROUP BY 1,2,3
),
flagged AS (
  SELECT cls.object, cls.data_type, cls.category, s.crdb_support
  FROM cls JOIN support s ON s.category = cls.category WHERE s.crdb_support <> 'supported'
)
SELECT json_build_object(
  'total_columns', (SELECT count(*) FROM cls),
  'generated_columns', (SELECT count(*) FROM cls WHERE attgenerated <> ''),
  'histogram', (SELECT coalesce(json_agg(h ORDER BY CASE crdb_support WHEN 'unsupported' THEN 0 WHEN 'convert' THEN 1 WHEN 'review' THEN 2 WHEN 'supported_with_notes' THEN 3 ELSE 4 END, columns DESC), '[]') FROM hist h),
  'raw_type_counts', (SELECT coalesce(json_agg(x ORDER BY columns DESC), '[]') FROM (SELECT data_type, count(*) AS columns FROM cls GROUP BY 1) x),
  'flagged_columns', (SELECT coalesce(json_agg(f ORDER BY crdb_support, object), '[]') FROM (SELECT * FROM flagged ORDER BY crdb_support, object LIMIT 1000) f),
  'flagged_column_count', (SELECT count(*) FROM flagged),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'UNSUPPORTED_COLUMN_TYPES' AS code,
             'Columns whose type has no CockroachDB equivalent; each needs a documented conversion before schema load' AS message,
             count(*) AS count, (SELECT json_agg(object) FROM (SELECT object FROM flagged WHERE crdb_support = 'unsupported' LIMIT 200) o) AS objects
      FROM flagged WHERE crdb_support = 'unsupported' HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'CONVERT_COLUMN_TYPES',
             'Columns with a direct but lossy or renamed CockroachDB type (json to JSONB, hstore to JSONB)',
             count(*), (SELECT json_agg(object) FROM (SELECT object FROM flagged WHERE crdb_support = 'convert' LIMIT 200) o)
      FROM flagged WHERE crdb_support = 'convert' HAVING count(*) > 0
  ) f)
);

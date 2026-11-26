-- C05 charset and collation: case-insensitive collations change equality/ordering semantics in CockroachDB.
SELECT JSON_OBJECT(
  'server_charset', @@character_set_server, 'server_collation', @@collation_server,
  'database_charset', (SELECT DEFAULT_CHARACTER_SET_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=DATABASE()),
  'database_collation', (SELECT DEFAULT_COLLATION_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME=DATABASE()),
  'table_collations', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('collation', c, 'tables', n)), JSON_ARRAY())
      FROM (SELECT TABLE_COLLATION c, COUNT(*) n FROM information_schema.TABLES
            WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY TABLE_COLLATION) g),
  'column_collations', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('charset', cs, 'collation', c, 'columns', n,
                          'kind', CASE WHEN c LIKE '%\_bin' THEN 'binary' WHEN c LIKE '%\_cs' THEN 'case_sensitive' WHEN c LIKE '%\_ci' THEN 'case_insensitive' ELSE 'other' END)), JSON_ARRAY())
      FROM (SELECT CHARACTER_SET_NAME cs, COLLATION_NAME c, COUNT(*) n FROM information_schema.COLUMNS
            WHERE COLLATION_NAME IS NOT NULL AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY CHARACTER_SET_NAME, COLLATION_NAME) g),
  'case_insensitive_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS
      WHERE COLLATION_NAME LIKE '%\_ci' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'utf8mb3_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS
      WHERE CHARACTER_SET_NAME IN ('utf8','utf8mb3') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'non_utf8_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS
      WHERE CHARACTER_SET_NAME IS NOT NULL AND CHARACTER_SET_NAME NOT IN ('utf8','utf8mb3','utf8mb4','ascii','binary')
        AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'tables_with_mixed_collations', (SELECT COALESCE(JSON_ARRAYAGG(o), JSON_ARRAY())
      FROM (SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME) o FROM information_schema.COLUMNS
            WHERE COLLATION_NAME IS NOT NULL AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY TABLE_SCHEMA, TABLE_NAME HAVING COUNT(DISTINCT COLLATION_NAME) > 1) g),
  'pk_string_columns_ci', (SELECT COALESCE(JSON_ARRAYAGG(CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME,'.',k.COLUMN_NAME)), JSON_ARRAY())
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
      WHERE k.CONSTRAINT_NAME='PRIMARY' AND c.COLLATION_NAME LIKE '%\_ci'
        AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','high','code','CI_COLLATION_ON_KEYS',
        'message','Case-insensitive collation on primary or unique key strings; CockroachDB compares STRING case-sensitively, duplicates may appear and MOLT Verify mismatches on ordering. Use COLLATE or lower() expression indexes',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME,'.',k.COLUMN_NAME))) f
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
      JOIN information_schema.TABLE_CONSTRAINTS tc ON tc.TABLE_SCHEMA=k.TABLE_SCHEMA AND tc.TABLE_NAME=k.TABLE_NAME AND tc.CONSTRAINT_NAME=k.CONSTRAINT_NAME
      WHERE tc.CONSTRAINT_TYPE IN ('PRIMARY KEY','UNIQUE') AND c.COLLATION_NAME LIKE '%\_ci'
        AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
      UNION ALL
      SELECT JSON_OBJECT('severity','medium','code','CI_COLLATION_COLUMNS',
        'message','Case-insensitive string columns; WHERE col = ? semantics change. Decide per column: COLLATE en_US_u_ks_level2 style collation, lower() index, or accept case-sensitive',
        'count',COUNT(*),'objects',JSON_ARRAY())
      FROM information_schema.COLUMNS
      WHERE COLLATION_NAME LIKE '%\_ci' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  ) x)
);

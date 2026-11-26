-- C03 primary key column types: AUTO_INCREMENT / temporal leading keys are CockroachDB write hotspots.
SELECT JSON_OBJECT(
  'tables_with_pk', (SELECT COUNT(DISTINCT CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME)) FROM information_schema.KEY_COLUMN_USAGE k
                     WHERE k.CONSTRAINT_NAME='PRIMARY' AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'by_key_kind', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('key_kind', kk, 'n', n)), JSON_ARRAY())
                  FROM (SELECT
                          CASE WHEN c.EXTRA LIKE '%auto_increment%' THEN 'auto_increment'
                               WHEN c.DATA_TYPE IN ('datetime','timestamp','date') THEN 'temporal'
                               WHEN c.DATA_TYPE IN ('tinyint','smallint','mediumint','int','bigint') THEN 'integer_app_assigned'
                               WHEN c.DATA_TYPE IN ('char','varchar') AND c.CHARACTER_MAXIMUM_LENGTH IN (32,36) THEN 'uuid_string'
                               WHEN c.DATA_TYPE IN ('binary','varbinary') AND c.CHARACTER_MAXIMUM_LENGTH=16 THEN 'uuid_binary'
                               WHEN c.DATA_TYPE IN ('char','varchar') THEN 'string' ELSE 'other' END kk, COUNT(*) n
                        FROM information_schema.KEY_COLUMN_USAGE k
                        JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
                        WHERE k.CONSTRAINT_NAME='PRIMARY' AND k.ORDINAL_POSITION=1
                          AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                        GROUP BY kk) g),
  'pk_all_columns', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME), 'column_name', k.COLUMN_NAME, 'position', k.ORDINAL_POSITION,
        'pk_columns', (SELECT COUNT(*) FROM information_schema.KEY_COLUMN_USAGE k2
                       WHERE k2.TABLE_SCHEMA=k.TABLE_SCHEMA AND k2.TABLE_NAME=k.TABLE_NAME AND k2.CONSTRAINT_NAME='PRIMARY'),
        'column_type', c.COLUMN_TYPE, 'data_type', c.DATA_TYPE,
        'is_auto_increment', c.EXTRA LIKE '%auto_increment%',
        'is_unsigned', c.COLUMN_TYPE LIKE '%unsigned%',
        'is_temporal', c.DATA_TYPE IN ('datetime','timestamp','date'),
        'est_rows', t.TABLE_ROWS)), JSON_ARRAY())
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
      JOIN information_schema.TABLES t ON t.TABLE_SCHEMA=k.TABLE_SCHEMA AND t.TABLE_NAME=k.TABLE_NAME
      WHERE k.CONSTRAINT_NAME='PRIMARY' AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'temporal_leading_indexes', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(s.TABLE_SCHEMA,'.',s.TABLE_NAME), 'index_name', s.INDEX_NAME, 'leading_column', s.COLUMN_NAME, 'data_type', c.DATA_TYPE)), JSON_ARRAY())
      FROM information_schema.STATISTICS s
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=s.TABLE_SCHEMA AND c.TABLE_NAME=s.TABLE_NAME AND c.COLUMN_NAME=s.COLUMN_NAME
      WHERE s.SEQ_IN_INDEX=1 AND s.INDEX_NAME<>'PRIMARY' AND c.DATA_TYPE IN ('datetime','timestamp','date')
        AND s.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','high','code','SEQUENTIAL_PK_HOTSPOT',
        'message','Primary keys led by AUTO_INCREMENT or a temporal column write to a single range in CockroachDB; use UUID, unique_rowid() or a hash-sharded primary key',
        'count', COUNT(*), 'objects', JSON_ARRAYAGG(CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME))) f
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
      WHERE k.CONSTRAINT_NAME='PRIMARY' AND k.ORDINAL_POSITION=1
        AND (c.EXTRA LIKE '%auto_increment%' OR c.DATA_TYPE IN ('datetime','timestamp','date'))
        AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*) > 0
      UNION ALL
      SELECT JSON_OBJECT('severity','medium','code','UNSIGNED_PK',
        'message','UNSIGNED integer primary keys; CockroachDB has no unsigned types, values above the signed max need INT8/DECIMAL',
        'count', COUNT(*), 'objects', JSON_ARRAYAGG(CONCAT(k.TABLE_SCHEMA,'.',k.TABLE_NAME)))
      FROM information_schema.KEY_COLUMN_USAGE k
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=k.TABLE_SCHEMA AND c.TABLE_NAME=k.TABLE_NAME AND c.COLUMN_NAME=k.COLUMN_NAME
      WHERE k.CONSTRAINT_NAME='PRIMARY' AND c.COLUMN_TYPE LIKE '%unsigned%'
        AND k.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*) > 0
  ) x)
);

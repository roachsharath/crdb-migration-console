-- C02 tables without a primary key, and whether a NOT NULL unique index could substitute.
-- MOLT Fetch and Replicator need a PK (or unique key) to shard and to apply changes.
SELECT JSON_OBJECT(
  'tables_without_pk', (SELECT COUNT(*) FROM information_schema.TABLES t
      WHERE t.TABLE_TYPE='BASE TABLE' AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND NOT EXISTS (SELECT 1 FROM information_schema.TABLE_CONSTRAINTS c
                        WHERE c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME AND c.CONSTRAINT_TYPE='PRIMARY KEY')),
  'tables', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
               'object', CONCAT(t.TABLE_SCHEMA,'.',t.TABLE_NAME), 'engine', t.ENGINE, 'est_rows', t.TABLE_ROWS,
               'data_bytes', t.DATA_LENGTH,
               'has_not_null_unique', EXISTS (
                   SELECT 1 FROM information_schema.STATISTICS s
                   WHERE s.TABLE_SCHEMA=t.TABLE_SCHEMA AND s.TABLE_NAME=t.TABLE_NAME AND s.NON_UNIQUE=0
                   GROUP BY s.INDEX_NAME HAVING SUM(s.NULLABLE='YES')=0),
               'candidate_unique_index', (
                   SELECT s.INDEX_NAME FROM information_schema.STATISTICS s
                   WHERE s.TABLE_SCHEMA=t.TABLE_SCHEMA AND s.TABLE_NAME=t.TABLE_NAME AND s.NON_UNIQUE=0
                   GROUP BY s.INDEX_NAME HAVING SUM(s.NULLABLE='YES')=0 ORDER BY COUNT(*) LIMIT 1))), JSON_ARRAY())
             FROM information_schema.TABLES t
             WHERE t.TABLE_TYPE='BASE TABLE' AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
               AND NOT EXISTS (SELECT 1 FROM information_schema.TABLE_CONSTRAINTS c
                               WHERE c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME AND c.CONSTRAINT_TYPE='PRIMARY KEY')),
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','high','code','NO_PRIMARY_KEY',
        'message','Tables without a primary key; MOLT Fetch cannot shard them and Replicator cannot apply updates/deletes. Add a PK or promote a NOT NULL unique index before migration',
        'count', COUNT(*), 'objects', JSON_ARRAYAGG(CONCAT(t.TABLE_SCHEMA,'.',t.TABLE_NAME))) f
      FROM information_schema.TABLES t
      WHERE t.TABLE_TYPE='BASE TABLE' AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND NOT EXISTS (SELECT 1 FROM information_schema.TABLE_CONSTRAINTS c
                        WHERE c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME AND c.CONSTRAINT_TYPE='PRIMARY KEY')
      HAVING COUNT(*) > 0) x)
);

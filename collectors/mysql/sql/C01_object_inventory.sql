-- C01 object inventory: tables, sizes, engines, object counts per schema.
SELECT JSON_OBJECT(
  'table_count', (SELECT COUNT(*) FROM information_schema.TABLES
                  WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'view_count', (SELECT COUNT(*) FROM information_schema.VIEWS
                 WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'routine_count', (SELECT COUNT(*) FROM information_schema.ROUTINES
                    WHERE ROUTINE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'trigger_count', (SELECT COUNT(*) FROM information_schema.TRIGGERS
                    WHERE TRIGGER_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'event_count', (SELECT COUNT(*) FROM information_schema.EVENTS
                  WHERE EVENT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'by_schema', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
                  'schema', s, 'tables', n, 'est_rows', r, 'data_bytes', d, 'index_bytes', i)), JSON_ARRAY())
                FROM (SELECT TABLE_SCHEMA s, COUNT(*) n, COALESCE(SUM(TABLE_ROWS),0) r,
                             COALESCE(SUM(DATA_LENGTH),0) d, COALESCE(SUM(INDEX_LENGTH),0) i
                      FROM information_schema.TABLES
                      WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                      GROUP BY TABLE_SCHEMA) t),
  'by_engine', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('engine', ENGINE, 'tables', n, 'data_bytes', b)), JSON_ARRAY())
                FROM (SELECT ENGINE, COUNT(*) n, COALESCE(SUM(DATA_LENGTH+INDEX_LENGTH),0) b FROM information_schema.TABLES
                      WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                      GROUP BY ENGINE) e),
  'tables', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
               'object', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME), 'engine', ENGINE, 'row_format', ROW_FORMAT,
               'est_rows', TABLE_ROWS, 'data_bytes', DATA_LENGTH, 'index_bytes', INDEX_LENGTH,
               'avg_row_bytes', AVG_ROW_LENGTH, 'create_time', CREATE_TIME, 'update_time', UPDATE_TIME,
               'table_collation', TABLE_COLLATION, 'is_innodb', ENGINE='InnoDB')), JSON_ARRAY())
             FROM information_schema.TABLES
             WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'lob_columns_by_table', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('object', o, 'lob_columns', n, 'types', t)), JSON_ARRAY())
             FROM (SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME) o, COUNT(*) n, GROUP_CONCAT(DISTINCT DATA_TYPE) t
                   FROM information_schema.COLUMNS
                   WHERE DATA_TYPE IN ('text','mediumtext','longtext','blob','mediumblob','longblob','json')
                     AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
                   GROUP BY TABLE_SCHEMA, TABLE_NAME) l),
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','medium','code','NON_INNODB_ENGINE',
        'message','Non-InnoDB tables (MyISAM/MEMORY/ARCHIVE) have no row-level locking or transactions; MOLT Fetch reads them but consistency snapshots differ',
        'count', COUNT(*), 'objects', JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME))) f
      FROM information_schema.TABLES
      WHERE TABLE_TYPE='BASE TABLE' AND ENGINE <> 'InnoDB'
        AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*) > 0
      UNION ALL
      SELECT JSON_OBJECT('severity','low','code','LARGE_LOB_TABLES',
        'message','Tables over 10 GB with TEXT/BLOB columns; plan Fetch sharding and consider object storage for values over 1 MB',
        'count', COUNT(*), 'objects', JSON_ARRAYAGG(CONCAT(t.TABLE_SCHEMA,'.',t.TABLE_NAME)))
      FROM information_schema.TABLES t
      WHERE t.TABLE_TYPE='BASE TABLE' AND t.DATA_LENGTH > 10*1024*1024*1024
        AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND EXISTS (SELECT 1 FROM information_schema.COLUMNS c WHERE c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME
                    AND c.DATA_TYPE IN ('text','mediumtext','longtext','blob','mediumblob','longblob'))
      HAVING COUNT(*) > 0
  ) x)
);

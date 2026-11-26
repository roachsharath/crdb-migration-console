-- C13 open transactions and DDL frequency proxy.
SELECT JSON_OBJECT(
  'open_transactions', (SELECT COUNT(*) FROM information_schema.INNODB_TRX),
  'oldest_open_transaction', (SELECT JSON_OBJECT(
      'age_seconds', TIMESTAMPDIFF(SECOND, trx_started, NOW()), 'state', trx_state,
      'rows_modified', trx_rows_modified, 'rows_locked', trx_rows_locked, 'tables_locked', trx_tables_locked,
      'isolation_level', trx_isolation_level)
    FROM information_schema.INNODB_TRX ORDER BY trx_started ASC LIMIT 1),
  'transactions_over_60s', (SELECT COUNT(*) FROM information_schema.INNODB_TRX WHERE trx_started < NOW() - INTERVAL 60 SECOND),
  'lock_waits_now', (SELECT COUNT(*) FROM information_schema.INNODB_TRX WHERE trx_state='LOCK WAIT'),
  'tables_changed_last_7d', (SELECT COUNT(*) FROM information_schema.TABLES
      WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND (CREATE_TIME >= NOW() - INTERVAL 7 DAY OR UPDATE_TIME >= NOW() - INTERVAL 7 DAY)),
  'tables_changed_last_30d', (SELECT COUNT(*) FROM information_schema.TABLES
      WHERE TABLE_TYPE='BASE TABLE' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND (CREATE_TIME >= NOW() - INTERVAL 30 DAY OR UPDATE_TIME >= NOW() - INTERVAL 30 DAY)),
  'tables_created_last_30d', (SELECT COALESCE(JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME)), JSON_ARRAY())
      FROM (SELECT TABLE_SCHEMA, TABLE_NAME FROM information_schema.TABLES
            WHERE TABLE_TYPE='BASE TABLE' AND CREATE_TIME >= NOW() - INTERVAL 30 DAY
              AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') LIMIT 100) c),
  'ddl_note', 'UPDATE_TIME reflects DML on InnoDB as well; CREATE_TIME changes on ALTER that rebuilds the table. Treat as a proxy.',
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('severity','medium','code','LONG_OPEN_TXN',
      'message','Open transactions older than 60s delay consistent snapshots and hold binlog positions','count', n)), JSON_ARRAY())
    FROM (SELECT COUNT(*) n FROM information_schema.INNODB_TRX WHERE trx_started < NOW() - INTERVAL 60 SECOND) f WHERE n > 0)
);

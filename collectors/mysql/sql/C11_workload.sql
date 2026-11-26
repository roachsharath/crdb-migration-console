-- C11 workload: shell object; parts carry the data (digest, tables, status). performance_schema required for parts.
SELECT JSON_OBJECT(
  'performance_schema_enabled', @@performance_schema,
  'statement_digest_consumer', (SELECT ENABLED FROM performance_schema.setup_consumers WHERE NAME='statements_digest'),
  'digest_lost_count', (SELECT VARIABLE_VALUE FROM performance_schema.global_status WHERE VARIABLE_NAME='Performance_schema_digest_lost'),
  'measurement_window_seconds', (SELECT CAST(VARIABLE_VALUE AS UNSIGNED) FROM performance_schema.global_status WHERE VARIABLE_NAME='Uptime'),
  'window_note', 'digest and table io counters accumulate since server start or last TRUNCATE of the summary table',
  'innodb_lock_waits_now', (SELECT COUNT(*) FROM information_schema.INNODB_TRX WHERE trx_state='LOCK WAIT'),
  'connections_now', (SELECT COUNT(*) FROM information_schema.PROCESSLIST),
  'connections_by_user', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('user', USER, 'connections', n)), JSON_ARRAY())
      FROM (SELECT USER, COUNT(*) n FROM information_schema.PROCESSLIST GROUP BY USER) u),
  '_flags', JSON_ARRAY()
);

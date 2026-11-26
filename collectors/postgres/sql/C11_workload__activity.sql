WITH a AS (SELECT * FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid())
SELECT json_build_object(
  'max_connections', current_setting('max_connections')::int,
  'superuser_reserved_connections', current_setting('superuser_reserved_connections')::int,
  'current_connections', (SELECT count(*) FROM a),
  'by_state', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT coalesce(state,'unknown') AS state, count(*) AS n FROM a GROUP BY 1) x),
  'by_wait_event_type', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT wait_event_type, count(*) AS n FROM a WHERE wait_event_type IS NOT NULL GROUP BY 1) x),
  'by_application', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT coalesce(nullif(application_name,''),'(none)') AS application_name, count(*) AS n FROM a GROUP BY 1 ORDER BY 2 DESC LIMIT 20) x),
  'by_database', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT datname, count(*) AS n FROM a GROUP BY 1) x),
  'distinct_client_hosts', (SELECT count(DISTINCT client_addr) FROM a),
  'distinct_users', (SELECT count(DISTINCT usename) FROM a),
  'longest_active_query_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - query_start))::numeric, 1) FROM a WHERE state = 'active'),
  'active_over_5_min', (SELECT count(*) FROM a WHERE state = 'active' AND now() - query_start > interval '5 minutes'),
  'longest_open_transaction_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - xact_start))::numeric, 1) FROM a WHERE xact_start IS NOT NULL),
  'idle_in_transaction', (SELECT count(*) FROM a WHERE state LIKE 'idle in transaction%'),
  'idle_in_transaction_max_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - state_change))::numeric, 1) FROM a WHERE state LIKE 'idle in transaction%'),
  'waiting_on_locks', (SELECT count(*) FROM a WHERE wait_event_type = 'Lock'),
  'backend_types', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT backend_type, count(*) AS n FROM pg_stat_activity GROUP BY 1) x)
);

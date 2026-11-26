SELECT json_build_object(
  'contended_tables', (SELECT coalesce(json_agg(json_build_object('object', schema_name || '.' || table_name, 'events', num_contention_events) ORDER BY num_contention_events DESC), '[]')
                       FROM crdb_internal.cluster_contended_tables WHERE database_name = current_database()),
  'contended_indexes', (SELECT coalesce(json_agg(json_build_object('object', schema_name || '.' || table_name, 'index_name', index_name, 'events', num_contention_events) ORDER BY num_contention_events DESC), '[]')
                        FROM (SELECT * FROM crdb_internal.cluster_contended_indexes WHERE database_name = current_database() LIMIT 25) x),
  'recent_events', (SELECT count(*) FROM crdb_internal.transaction_contention_events WHERE database_name = current_database()),
  'recent_events_by_type', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT contention_type, count(*) AS n, round(EXTRACT(EPOCH FROM avg(contention_duration))::NUMERIC * 1000, 1) AS avg_ms, round(EXTRACT(EPOCH FROM max(contention_duration))::NUMERIC * 1000, 1) AS max_ms
                                                                        FROM crdb_internal.transaction_contention_events WHERE database_name = current_database() GROUP BY 1) x),
  'locks_now', (SELECT json_build_object('total', count(*), 'waiting', count(*) FILTER (WHERE NOT granted), 'tables_with_locks', count(DISTINCT table_name)) FROM crdb_internal.cluster_locks WHERE database_name = current_database())
);

SELECT json_build_object(
  'sessions', (SELECT count(*) FROM crdb_internal.cluster_sessions),
  'by_application', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT coalesce(nullif(application_name,''),'(none)') AS application_name, count(*) AS n FROM crdb_internal.cluster_sessions GROUP BY 1 ORDER BY 2 DESC LIMIT 25) x),
  'by_status', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT status, count(*) AS n FROM crdb_internal.cluster_sessions GROUP BY 1) x),
  'distinct_users', (SELECT count(DISTINCT user_name) FROM crdb_internal.cluster_sessions),
  'distinct_client_hosts', (SELECT count(DISTINCT split_part(client_address, ':', 1)) FROM crdb_internal.cluster_sessions),
  'open_transactions', (SELECT count(*) FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%'),
  'longest_open_transaction_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - start))::NUMERIC, 1) FROM crdb_internal.cluster_transactions WHERE application_name NOT LIKE '$ internal%'),
  'active_queries', (SELECT count(*) FROM crdb_internal.cluster_queries WHERE application_name NOT LIKE '$ internal%'),
  'longest_active_query_seconds', (SELECT round(EXTRACT(EPOCH FROM max(now() - start))::NUMERIC, 1) FROM crdb_internal.cluster_queries WHERE application_name NOT LIKE '$ internal%')
);

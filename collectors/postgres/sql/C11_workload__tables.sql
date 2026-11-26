WITH t AS (
  SELECT to_jsonb(s) AS j FROM pg_stat_user_tables s
  WHERE s.schemaname NOT IN ('pg_catalog','information_schema') AND s.schemaname NOT LIKE 'pg\_%'
),
r AS (
  SELECT (j->>'schemaname') || '.' || (j->>'relname') AS object,
         (j->>'n_tup_ins')::bigint AS inserts, (j->>'n_tup_upd')::bigint AS updates, (j->>'n_tup_del')::bigint AS deletes,
         (j->>'n_tup_hot_upd')::bigint AS hot_updates, (j->>'n_live_tup')::bigint AS live_rows, (j->>'n_dead_tup')::bigint AS dead_rows,
         (j->>'seq_scan')::bigint AS seq_scans, (j->>'idx_scan')::bigint AS idx_scans,
         (j->>'n_tup_ins')::bigint + (j->>'n_tup_upd')::bigint + (j->>'n_tup_del')::bigint AS writes,
         (j->>'last_autovacuum')::timestamptz AS last_autovacuum, (j->>'last_analyze')::timestamptz AS last_analyze,
         (j->>'last_autoanalyze')::timestamptz AS last_autoanalyze
  FROM t
),
win AS (SELECT stats_reset, EXTRACT(EPOCH FROM (now() - stats_reset))/3600.0 AS hours FROM pg_stat_database WHERE datname = current_database())
SELECT json_build_object(
  'window_start', (SELECT stats_reset FROM win),
  'window_hours', (SELECT round(hours::numeric, 1) FROM win),
  'totals', (SELECT json_build_object('inserts', sum(inserts), 'updates', sum(updates), 'deletes', sum(deletes), 'hot_updates', sum(hot_updates),
              'seq_scans', sum(seq_scans), 'idx_scans', sum(idx_scans), 'live_rows', sum(live_rows), 'dead_rows', sum(dead_rows),
              'writes_per_hour', CASE WHEN (SELECT hours FROM win) > 0 THEN round((sum(writes) / (SELECT hours FROM win))::numeric, 0) END) FROM r),
  'top_write_tables', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT object, inserts, updates, deletes, hot_updates, live_rows, dead_rows,
        CASE WHEN (SELECT hours FROM win) > 0 THEN round((writes / (SELECT hours FROM win))::numeric, 1) END AS writes_per_hour,
        CASE WHEN live_rows > 0 THEN round((updates + deletes)::numeric / live_rows, 2) END AS churn_ratio
        FROM r ORDER BY writes DESC LIMIT 100) x),
  'top_seq_scan_tables', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT object, seq_scans, idx_scans, live_rows FROM r WHERE live_rows > 10000 ORDER BY seq_scans DESC LIMIT 25) x),
  'update_heavy_tables', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT object, updates, live_rows, round(updates::numeric / GREATEST(live_rows,1), 1) AS updates_per_row FROM r WHERE live_rows > 1000 AND updates > live_rows * 5 ORDER BY updates DESC LIMIT 25) x),
  'never_analyzed_tables', (SELECT count(*) FROM r WHERE last_analyze IS NULL AND last_autoanalyze IS NULL AND live_rows > 0),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'UPDATE_HEAVY_TABLES' AS code,
             'Tables updated many times per row; candidates for contention under SERIALIZABLE. Review for READ COMMITTED, SELECT FOR UPDATE ordering, or row splitting' AS message,
             count(*) AS count, json_agg(object) AS objects FROM r WHERE live_rows > 1000 AND updates > live_rows * 5 HAVING count(*) > 0
  ) f)
);

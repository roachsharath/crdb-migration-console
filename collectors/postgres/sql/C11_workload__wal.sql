WITH w AS (SELECT to_jsonb(s) AS j FROM pg_stat_wal s),
h AS (SELECT GREATEST(EXTRACT(EPOCH FROM (now() - (j->>'stats_reset')::timestamptz))/3600.0, 0.001) AS hours FROM w)
SELECT json_build_object(
  'available', true,
  'stats_reset', (SELECT j->>'stats_reset' FROM w),
  'window_hours', (SELECT round(hours::numeric, 1) FROM h),
  'wal_records', (SELECT (j->>'wal_records')::bigint FROM w),
  'wal_fpi', (SELECT (j->>'wal_fpi')::bigint FROM w),
  'wal_bytes', (SELECT (j->>'wal_bytes')::numeric FROM w),
  'wal_bytes_per_hour', (SELECT round((j->>'wal_bytes')::numeric / (SELECT hours FROM h), 0) FROM w),
  'wal_buffers_full', (SELECT (j->>'wal_buffers_full')::bigint FROM w),
  'current_wal_lsn', CASE WHEN pg_is_in_recovery() THEN pg_last_wal_replay_lsn()::text ELSE pg_current_wal_lsn()::text END,
  'wal_level', current_setting('wal_level'),
  'max_wal_size', current_setting('max_wal_size'),
  'checkpoint_timeout', current_setting('checkpoint_timeout')
);

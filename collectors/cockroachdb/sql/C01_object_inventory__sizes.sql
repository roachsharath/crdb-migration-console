WITH r AS (
  SELECT schema_name, table_name, range_id, range_size,
         (span_stats->>'live_bytes')::INT8 AS live_bytes, (span_stats->>'key_count')::INT8 AS key_count,
         (span_stats->>'approximate_disk_bytes')::INT8 AS approx_disk_bytes,
         (span_stats->>'intent_count')::INT8 AS intent_count
  FROM [SHOW RANGES FROM DATABASE :"DB" WITH TABLES, DETAILS]
),
per_table AS (
  SELECT schema_name || '.' || table_name AS object, count(*) AS ranges, sum(range_size) AS logical_bytes, sum(live_bytes) AS live_bytes,
         sum(approx_disk_bytes) AS approx_disk_bytes, sum(key_count) AS key_count, sum(intent_count) AS open_intents, max(range_size) AS largest_range_bytes
  FROM r WHERE table_name IS NOT NULL GROUP BY 1
)
SELECT json_build_object(
  'database_logical_bytes', (SELECT coalesce(sum(range_size),0) FROM r),
  'database_live_bytes', (SELECT coalesce(sum(live_bytes),0) FROM r),
  'database_approx_disk_bytes', (SELECT coalesce(sum(approx_disk_bytes),0) FROM r),
  'range_count', (SELECT count(*) FROM r),
  'tables', (SELECT coalesce(json_agg(p ORDER BY logical_bytes DESC), '[]') FROM per_table p),
  'largest_tables', (SELECT coalesce(json_agg(p), '[]') FROM (SELECT object, ranges, logical_bytes, key_count FROM per_table ORDER BY logical_bytes DESC LIMIT 25) p),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'OPEN_INTENTS_AT_COLLECTION' AS code,
             'Tables with open write intents at collection time; long-running or abandoned transactions will block a consistent BACKUP AS OF SYSTEM TIME or changefeed initial scan' AS message,
             count(*) AS count, json_agg(object) AS objects FROM per_table WHERE open_intents > 1000 HAVING count(*) > 0
  ) f)
);

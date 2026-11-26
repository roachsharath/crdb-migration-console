-- C11 part: top 25 digests by mean latency (long-running candidates), min 10 calls.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
  'schema', SCHEMA_NAME, 'digest', DIGEST, 'query', q, 'calls', COUNT_STAR,
  'mean_time_ms', ROUND(AVG_TIMER_WAIT/1e9, 3), 'max_time_ms', ROUND(MAX_TIMER_WAIT/1e9, 2),
  'total_time_ms', ROUND(SUM_TIMER_WAIT/1e9, 2), 'rows_examined', SUM_ROWS_EXAMINED, 'no_index_used', SUM_NO_INDEX_USED,
  'full_joins', SUM_SELECT_FULL_JOIN, 'full_scans', SUM_SELECT_SCAN)), JSON_ARRAY())
FROM (SELECT SCHEMA_NAME, DIGEST, LEFT(DIGEST_TEXT, 2000) q, COUNT_STAR, AVG_TIMER_WAIT, MAX_TIMER_WAIT, SUM_TIMER_WAIT,
             SUM_ROWS_EXAMINED, SUM_NO_INDEX_USED, SUM_SELECT_FULL_JOIN, SUM_SELECT_SCAN
      FROM performance_schema.events_statements_summary_by_digest
      WHERE COUNT_STAR >= 10
        AND (SCHEMA_NAME IS NULL OR SCHEMA_NAME NOT IN ('mysql','sys','performance_schema','information_schema'))
      ORDER BY AVG_TIMER_WAIT DESC LIMIT 25) d;

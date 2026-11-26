-- C11 part: top 25 statement digests by total latency (digest text is normalized by MySQL).
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
  'schema', SCHEMA_NAME, 'digest', DIGEST, 'query', q,
  'calls', COUNT_STAR, 'total_time_ms', ROUND(SUM_TIMER_WAIT/1e9, 2), 'mean_time_ms', ROUND(AVG_TIMER_WAIT/1e9, 3),
  'max_time_ms', ROUND(MAX_TIMER_WAIT/1e9, 2), 'rows_examined', SUM_ROWS_EXAMINED, 'rows_sent', SUM_ROWS_SENT,
  'rows_affected', SUM_ROWS_AFFECTED, 'no_index_used', SUM_NO_INDEX_USED, 'sort_rows', SUM_SORT_ROWS,
  'tmp_disk_tables', SUM_CREATED_TMP_DISK_TABLES, 'errors', SUM_ERRORS, 'first_seen', FIRST_SEEN, 'last_seen', LAST_SEEN)), JSON_ARRAY())
FROM (SELECT SCHEMA_NAME, DIGEST, LEFT(DIGEST_TEXT, 2000) q, COUNT_STAR, SUM_TIMER_WAIT, AVG_TIMER_WAIT, MAX_TIMER_WAIT,
             SUM_ROWS_EXAMINED, SUM_ROWS_SENT, SUM_ROWS_AFFECTED, SUM_NO_INDEX_USED, SUM_SORT_ROWS,
             SUM_CREATED_TMP_DISK_TABLES, SUM_ERRORS, FIRST_SEEN, LAST_SEEN
      FROM performance_schema.events_statements_summary_by_digest
      WHERE SCHEMA_NAME IS NULL OR SCHEMA_NAME NOT IN ('mysql','sys','performance_schema','information_schema')
      ORDER BY SUM_TIMER_WAIT DESC LIMIT 25) d;

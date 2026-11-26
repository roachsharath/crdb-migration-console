-- C11 part: top 25 statement digests by execution count.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
  'schema', SCHEMA_NAME, 'digest', DIGEST, 'query', q, 'calls', COUNT_STAR,
  'total_time_ms', ROUND(SUM_TIMER_WAIT/1e9, 2), 'mean_time_ms', ROUND(AVG_TIMER_WAIT/1e9, 3),
  'rows_examined', SUM_ROWS_EXAMINED, 'rows_sent', SUM_ROWS_SENT, 'rows_affected', SUM_ROWS_AFFECTED)), JSON_ARRAY())
FROM (SELECT SCHEMA_NAME, DIGEST, LEFT(DIGEST_TEXT, 2000) q, COUNT_STAR, SUM_TIMER_WAIT, AVG_TIMER_WAIT,
             SUM_ROWS_EXAMINED, SUM_ROWS_SENT, SUM_ROWS_AFFECTED
      FROM performance_schema.events_statements_summary_by_digest
      WHERE SCHEMA_NAME IS NULL OR SCHEMA_NAME NOT IN ('mysql','sys','performance_schema','information_schema')
      ORDER BY COUNT_STAR DESC LIMIT 25) d;

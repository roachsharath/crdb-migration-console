-- C11 part: per-table DML and read counters, top 50 by writes.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
  'table', CONCAT(OBJECT_SCHEMA,'.',OBJECT_NAME),
  'reads', COUNT_READ, 'inserts', COUNT_INSERT, 'updates', COUNT_UPDATE, 'deletes', COUNT_DELETE,
  'writes', COUNT_INSERT + COUNT_UPDATE + COUNT_DELETE,
  'read_time_ms', ROUND(SUM_TIMER_READ/1e9, 2), 'write_time_ms', ROUND(SUM_TIMER_WRITE/1e9, 2))), JSON_ARRAY())
FROM (SELECT OBJECT_SCHEMA, OBJECT_NAME, COUNT_READ, COUNT_INSERT, COUNT_UPDATE, COUNT_DELETE, SUM_TIMER_READ, SUM_TIMER_WRITE
      FROM performance_schema.table_io_waits_summary_by_table
      WHERE OBJECT_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
      ORDER BY (COUNT_INSERT + COUNT_UPDATE + COUNT_DELETE) DESC LIMIT 50) t;

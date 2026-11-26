-- C11 part awr: requires Diagnostics Pack licence. Wrapper runs this only when MM_ORACLE_AWR=1.
WITH snaps AS (SELECT MIN(snap_id) lo, MAX(snap_id) hi, MIN(begin_interval_time) b, MAX(end_interval_time) e
               FROM dba_hist_snapshot WHERE begin_interval_time > SYSTIMESTAMP - 7),
agg AS (
  SELECT s.sql_id, SUM(s.executions_delta) executions, ROUND(SUM(s.elapsed_time_delta)/1000) elapsed_ms,
         ROUND(SUM(s.cpu_time_delta)/1000) cpu_ms, SUM(s.buffer_gets_delta) buffer_gets, SUM(s.rows_processed_delta) rows_processed,
         MAX(s.parsing_schema_name) parsing_schema_name
  FROM dba_hist_sqlstat s, snaps WHERE s.snap_id BETWEEN snaps.lo AND snaps.hi GROUP BY s.sql_id)
SELECT JSON_OBJECT(
  'window' VALUE (SELECT TO_CHAR(b, 'YYYY-MM-DD HH24:MI')||' to '||TO_CHAR(e, 'YYYY-MM-DD HH24:MI') FROM snaps),
  'snapshots' VALUE (SELECT hi - lo + 1 FROM snaps),
  'top_by_elapsed_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE a.sql_id, 'executions' VALUE a.executions,
      'elapsed_ms' VALUE a.elapsed_ms, 'cpu_ms' VALUE a.cpu_ms, 'buffer_gets' VALUE a.buffer_gets, 'rows' VALUE a.rows_processed,
      'elapsed_per_exec_ms' VALUE CASE WHEN a.executions > 0 THEN ROUND(a.elapsed_ms / a.executions, 2) END,
      'schema' VALUE a.parsing_schema_name,
      'sql_text' VALUE CASE WHEN '&no_sql_text' = '1' THEN NULL ELSE DBMS_LOB.SUBSTR(t.sql_text, 1000, 1) END) RETURNING CLOB)
     FROM (SELECT * FROM agg ORDER BY elapsed_ms DESC FETCH FIRST 50 ROWS ONLY) a LEFT JOIN dba_hist_sqltext t ON t.sql_id = a.sql_id),
  'top_by_executions_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sql_id' VALUE sql_id, 'executions' VALUE executions,
      'elapsed_per_exec_ms' VALUE CASE WHEN executions > 0 THEN ROUND(elapsed_ms / executions, 2) END) RETURNING CLOB)
     FROM (SELECT * FROM agg ORDER BY executions DESC FETCH FIRST 50 ROWS ONLY)),
  'sysstat_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('stat' VALUE stat_name, 'delta' VALUE delta) RETURNING CLOB)
     FROM (SELECT s.stat_name, MAX(s.value) - MIN(s.value) delta FROM dba_hist_sysstat s, snaps
           WHERE s.snap_id BETWEEN snaps.lo AND snaps.hi
             AND s.stat_name IN ('redo size','user commits','user rollbacks','execute count','physical reads','physical writes','DB time')
           GROUP BY s.stat_name)),
  -- busiest snapshot interval per statistic, per second: the peak sizing uses instead of average x peak factor
  'peak_per_sec' VALUE (SELECT JSON_OBJECTAGG(stat_name VALUE peak RETURNING CLOB) FROM (
     SELECT stat_name, ROUND(MAX(d / secs), 2) peak FROM (
       SELECT s.stat_name, s.value - LAG(s.value) OVER (PARTITION BY s.dbid, s.instance_number, s.stat_name ORDER BY s.snap_id) d,
              (CAST(sn.end_interval_time AS DATE) - CAST(sn.begin_interval_time AS DATE)) * 86400 secs
       FROM dba_hist_sysstat s JOIN dba_hist_snapshot sn ON sn.snap_id = s.snap_id AND sn.dbid = s.dbid AND sn.instance_number = s.instance_number,
            snaps
       WHERE s.snap_id BETWEEN snaps.lo AND snaps.hi AND s.stat_name IN ('user commits', 'execute count'))
     WHERE d >= 0 AND secs > 0 GROUP BY stat_name)),
  'peak_active_sessions' VALUE (SELECT MAX(cnt) FROM (SELECT sample_time, COUNT(*) cnt FROM dba_hist_active_sess_history a, snaps
     WHERE a.snap_id BETWEEN snaps.lo AND snaps.hi GROUP BY sample_time)),
  'top_wait_classes_7d' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('wait_class' VALUE wait_class, 'samples' VALUE cnt) RETURNING CLOB)
     FROM (SELECT NVL(wait_class, 'CPU') wait_class, COUNT(*) cnt FROM dba_hist_active_sess_history a, snaps
           WHERE a.snap_id BETWEEN snaps.lo AND snaps.hi GROUP BY wait_class ORDER BY cnt DESC FETCH FIRST 10 ROWS ONLY))
  RETURNING CLOB) AS section
FROM dual;

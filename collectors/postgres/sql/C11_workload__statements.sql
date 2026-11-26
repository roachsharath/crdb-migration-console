\if :HAS_PSS
WITH s AS (
  SELECT to_jsonb(p) AS j FROM :"PSS_SCHEMA".pg_stat_statements p
  WHERE p.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
),
n AS (
  SELECT j->>'queryid' AS queryid, (j->>'calls')::bigint AS calls,
         coalesce(j->>'total_exec_time', j->>'total_time')::float8 AS total_ms,
         coalesce(j->>'mean_exec_time', j->>'mean_time')::float8 AS mean_ms,
         coalesce(j->>'max_exec_time', j->>'max_time')::float8 AS max_ms,
         (j->>'rows')::bigint AS rows_returned,
         coalesce((j->>'shared_blks_hit')::bigint,0) + coalesce((j->>'shared_blks_read')::bigint,0) AS shared_blks,
         coalesce((j->>'temp_blks_written')::bigint,0) AS temp_blks_written,
         CASE WHEN :NOSQL THEN NULL ELSE left(regexp_replace(j->>'query', '(password|secret|token|pwd)(\s*[=:]\s*)''[^'']*''', '\1\2''***''', 'gi'), 2000) END AS query,
         upper(split_part(ltrim(regexp_replace(j->>'query', '^\s*(/\*.*?\*/\s*)*', '')), ' ', 1)) AS kind,
         j->>'query' AS rawq
  FROM s
)
SELECT json_build_object(
  'available', true,
  'statement_count', (SELECT count(*) FROM n),
  'total_calls', (SELECT sum(calls) FROM n),
  'total_time_ms', (SELECT round(sum(total_ms)::numeric, 0) FROM n),
  'by_kind', (SELECT coalesce(json_agg(x ORDER BY calls DESC), '[]') FROM (SELECT kind, count(*) AS statements, sum(calls) AS calls, round(sum(total_ms)::numeric,0) AS total_ms FROM n GROUP BY 1) x),
  'top_by_total_time', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT queryid, calls, round(total_ms::numeric,1) AS total_ms, round(mean_ms::numeric,3) AS mean_ms, round(max_ms::numeric,1) AS max_ms, rows_returned, query FROM n ORDER BY total_ms DESC LIMIT 25) x),
  'top_by_calls', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT queryid, calls, round(total_ms::numeric,1) AS total_ms, round(mean_ms::numeric,3) AS mean_ms, query FROM n ORDER BY calls DESC LIMIT 25) x),
  'top_by_mean_time', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT queryid, calls, round(mean_ms::numeric,1) AS mean_ms, round(max_ms::numeric,1) AS max_ms, query FROM n WHERE calls >= 10 ORDER BY mean_ms DESC LIMIT 25) x),
  'top_by_temp', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT queryid, calls, temp_blks_written, query FROM n WHERE temp_blks_written > 0 ORDER BY temp_blks_written DESC LIMIT 10) x),
  'long_running_over_1s_count', (SELECT count(*) FROM n WHERE mean_ms > 1000),
  'feature_usage', json_build_object(
      'ddl_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind IN ('CREATE','ALTER','DROP','TRUNCATE')),
      'advisory_lock_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* 'pg_(try_)?advisory'),
      'listen_notify_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind IN ('LISTEN','NOTIFY','UNLISTEN') OR rawq ~* '\mpg_notify\M'),
      'temp_table_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mcreate\s+(global\s+|local\s+)?temp(orary)?\M'),
      'savepoint_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind IN ('SAVEPOINT','RELEASE')),
      'cursor_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind IN ('DECLARE','FETCH','MOVE','CLOSE')),
      'prepared_transaction_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mprepare\s+transaction\M'),
      'select_for_update_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mfor\s+(update|share|no\s+key\s+update|key\s+share)\M'),
      'skip_locked_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mskip\s+locked\M'),
      'explicit_isolation_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* 'isolation\s+level'),
      'lock_table_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind = 'LOCK'),
      'copy_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind = 'COPY'),
      'upsert_on_conflict_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mon\s+conflict\M'),
      'returning_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mreturning\M'),
      'cte_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE kind = 'WITH'),
      'window_function_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mover\s*\('),
      'lateral_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mlateral\M'),
      'xml_function_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(xpath|xmlagg|xmlelement|xmltable|xmlparse)\M'),
      'array_agg_string_agg_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(array_agg|string_agg)\M'),
      'distinct_on_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\mdistinct\s+on\M'),
      'ilike_regex_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\milike\M|\s~\*?\s|\ssimilar\s+to\s'),
      'fulltext_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(to_tsvector|to_tsquery|plainto_tsquery|websearch_to_tsquery)\M|@@'),
      'json_ops_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '->>?|#>>?|\mjsonb?_' ),
      'set_returning_function_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(generate_series|unnest|regexp_split_to_table|json(b)?_array_elements|json(b)?_each)\M'),
      'sequence_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(nextval|currval|lastval|setval)\M'),
      'analytic_grouping_calls', (SELECT coalesce(sum(calls),0) FROM n WHERE rawq ~* '\m(grouping\s+sets|rollup|cube)\s*\(')
  )
) FROM n LIMIT 1;
\else
SELECT json_build_object('available', false, 'reason', 'pg_stat_statements extension is not installed in this database');
\endif

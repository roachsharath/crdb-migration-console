WITH b AS (SELECT to_jsonb(s) AS j FROM pg_stat_bgwriter s)
SELECT json_build_object(
  'bgwriter', (SELECT j FROM b),
  'checkpointer', (SELECT to_jsonb(c) FROM pg_stat_checkpointer c)
);

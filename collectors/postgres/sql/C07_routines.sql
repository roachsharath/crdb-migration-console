WITH ext_member AS (
  SELECT objid FROM pg_depend WHERE classid = 'pg_proc'::regclass AND deptype = 'e'
),
r AS (
  SELECT n.nspname || '.' || p.proname AS object,
         CASE p.prokind WHEN 'f' THEN 'function' WHEN 'p' THEN 'procedure' WHEN 'a' THEN 'aggregate' WHEN 'w' THEN 'window' END AS kind,
         l.lanname AS language, format_type(p.prorettype, NULL) AS returns,
         p.prorettype = 'trigger'::regtype AS returns_trigger, p.prorettype = 'event_trigger'::regtype AS returns_event_trigger,
         p.proretset AS returns_set, p.provolatile::text AS volatility, p.prosecdef AS security_definer, p.pronargs AS args,
         CASE WHEN l.lanname IN ('c','internal') THEN 0 ELSE coalesce(array_length(string_to_array(p.prosrc, E'\n'), 1), 0) END AS lines,
         p.prosrc ~* '\m(commit|rollback)\M' AS has_txn_control,
         p.prosrc ~* '\mexecute\M' AS has_dynamic_sql,
         p.prosrc ~* '\m(raise|exception)\M' AS has_exception_handling,
         p.prosrc ~* '\m(refcursor|open|fetch)\M' AS has_cursors
  FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace JOIN pg_language l ON l.oid = p.prolang
  WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND p.oid NOT IN (SELECT objid FROM ext_member)
),
trg AS (
  SELECT n.nspname || '.' || c.relname AS object, t.tgname AS trigger_name,
         CASE WHEN (t.tgtype & 2) > 0 THEN 'before' WHEN (t.tgtype & 64) > 0 THEN 'instead of' ELSE 'after' END AS timing,
         concat_ws(',', CASE WHEN (t.tgtype & 4) > 0 THEN 'insert' END, CASE WHEN (t.tgtype & 8) > 0 THEN 'delete' END,
                        CASE WHEN (t.tgtype & 16) > 0 THEN 'update' END, CASE WHEN (t.tgtype & 32) > 0 THEN 'truncate' END) AS events,
         CASE WHEN (t.tgtype & 1) > 0 THEN 'row' ELSE 'statement' END AS level,
         pn.nspname || '.' || p.proname AS function, t.tgenabled <> 'D' AS enabled, t.tgconstraint <> 0 AS is_constraint_trigger,
         t.tgoldtable IS NOT NULL OR t.tgnewtable IS NOT NULL AS uses_transition_tables
  FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
  JOIN pg_proc p ON p.oid = t.tgfoid JOIN pg_namespace pn ON pn.oid = p.pronamespace
  WHERE NOT t.tgisinternal AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
rules AS (
  SELECT n.nspname || '.' || c.relname AS object, r.rulename AS rule_name,
         CASE r.ev_type WHEN '1' THEN 'select' WHEN '2' THEN 'update' WHEN '3' THEN 'insert' WHEN '4' THEN 'delete' END AS event,
         r.is_instead
  FROM pg_rewrite r JOIN pg_class c ON c.oid = r.ev_class JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE r.rulename <> '_RETURN' AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
evt AS (SELECT evtname AS name, evtevent AS event, evtenabled <> 'D' AS enabled FROM pg_event_trigger),
ops AS (
  SELECT count(*) AS n FROM pg_operator o JOIN pg_namespace n ON n.oid = o.oprnamespace
  WHERE n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
    AND o.oid NOT IN (SELECT objid FROM pg_depend WHERE classid = 'pg_operator'::regclass AND deptype = 'e')
)
SELECT json_build_object(
  'summary', (SELECT coalesce(json_agg(s ORDER BY total_lines DESC), '[]') FROM (
      SELECT language, kind, count(*) AS routines, sum(lines) AS total_lines,
             count(*) FILTER (WHERE returns_trigger) AS trigger_functions,
             count(*) FILTER (WHERE has_txn_control) AS with_txn_control,
             count(*) FILTER (WHERE has_dynamic_sql) AS with_dynamic_sql,
             count(*) FILTER (WHERE security_definer) AS security_definer
      FROM r GROUP BY 1,2) s),
  'routine_count', (SELECT count(*) FROM r),
  'total_lines', (SELECT coalesce(sum(lines),0) FROM r),
  'routines', (SELECT coalesce(json_agg(x ORDER BY lines DESC), '[]') FROM (SELECT * FROM r ORDER BY lines DESC LIMIT 1000) x),
  'triggers', (SELECT coalesce(json_agg(t ORDER BY object), '[]') FROM trg t),
  'trigger_count', (SELECT count(*) FROM trg),
  'rules', (SELECT coalesce(json_agg(x ORDER BY object), '[]') FROM rules x),
  'event_triggers', (SELECT coalesce(json_agg(e), '[]') FROM evt e),
  'custom_operators', (SELECT n FROM ops),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'ROUTINES_IN_UNSUPPORTED_LANGUAGE' AS code,
             'Routines written in a language CockroachDB does not run (PL/Python, PL/Perl, PL/V8, C); rewrite in SQL/PL/pgSQL or move to the application' AS message,
             count(*) AS count, json_agg(object) AS objects FROM r WHERE language NOT IN ('sql','plpgsql','internal') HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'PLPGSQL_ROUTINES_NEED_REVIEW',
             'PL/pgSQL functions and procedures; CockroachDB supports a PL/pgSQL subset, each routine must be converted and tested (Continuum Migration Assistant or manual)',
             count(*), (SELECT json_agg(object) FROM (SELECT object FROM r WHERE language = 'plpgsql' ORDER BY lines DESC LIMIT 200) o)
      FROM r WHERE language = 'plpgsql' HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'ROUTINES_WITH_TRANSACTION_CONTROL',
             'Procedures containing COMMIT or ROLLBACK; CockroachDB procedures support transaction control only in limited forms',
             count(*), json_agg(object) FROM r WHERE has_txn_control HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'TRIGGERS_PRESENT',
             'Row and statement triggers; CockroachDB supports triggers (v25.1+) with restrictions (no transition tables, no INSTEAD OF on views before v25.2, no truncate events)',
             count(*), json_agg(object || ' (' || trigger_name || ')') FROM trg HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'RULES_UNSUPPORTED',
             'Rewrite rules are not supported in CockroachDB; replace with triggers, views or application logic',
             count(*), json_agg(object || ' (' || rule_name || ')') FROM rules HAVING count(*) > 0
      UNION ALL
      SELECT 'high', 'EVENT_TRIGGERS_UNSUPPORTED',
             'Event triggers are not supported in CockroachDB',
             count(*), json_agg(name) FROM evt HAVING count(*) > 0
  ) f)
);

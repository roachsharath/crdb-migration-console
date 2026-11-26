-- C07_routines: procs, functions, triggers with size and a T-SQL complexity heuristic (A/B/C).
SET NOCOUNT ON;
WITH mods AS (
  SELECT o.object_id, s.name + '.' + o.name AS object, o.type, o.type_desc,
         def = m.definition, m.uses_ansi_nulls, m.is_schema_bound,
         is_clr = CASE WHEN am.object_id IS NOT NULL THEN 1 ELSE 0 END,
         lines = LEN(m.definition) - LEN(REPLACE(m.definition, CHAR(10), '')) + 1,
         chars = LEN(m.definition), o.create_date, o.modify_date,
         parent_table = OBJECT_SCHEMA_NAME(o.parent_object_id) + '.' + OBJECT_NAME(o.parent_object_id)
  FROM sys.objects o JOIN sys.schemas s ON s.schema_id = o.schema_id
  LEFT JOIN sys.sql_modules m ON m.object_id = o.object_id
  LEFT JOIN sys.assembly_modules am ON am.object_id = o.object_id
  WHERE o.type IN ('P','PC','FN','IF','TF','AF','FS','FT','TR','TA') AND o.is_ms_shipped = 0
),
feat AS (
  SELECT object_id, object, type, type_desc, is_clr, lines, chars, create_date, modify_date, parent_table,
    d = UPPER(ISNULL(def, '')),
    declare_count= (LEN(UPPER(ISNULL(def,''))) - LEN(REPLACE(UPPER(ISNULL(def,'')), 'DECLARE ', ''))) / 8,
    dynamic_sql  = CASE WHEN UPPER(def) LIKE '%SP_EXECUTESQL%' OR UPPER(def) LIKE '%EXEC(%' OR UPPER(def) LIKE '%EXEC (%' OR UPPER(def) LIKE '%EXECUTE(%' THEN 1 ELSE 0 END,
    temp_tables  = CASE WHEN def LIKE '%#%' AND def NOT LIKE '%##%' THEN 1 WHEN def LIKE '%##%' THEN 2 ELSE 0 END,
    table_vars   = CASE WHEN UPPER(def) LIKE '%DECLARE @% TABLE%' THEN 1 ELSE 0 END,
    merge_stmt   = CASE WHEN UPPER(def) LIKE '%MERGE %INTO%' OR UPPER(def) LIKE '%MERGE INTO%' THEN 1 ELSE 0 END,
    output_cl    = CASE WHEN UPPER(def) LIKE '%OUTPUT INSERTED%' OR UPPER(def) LIKE '%OUTPUT DELETED%' THEN 1 ELSE 0 END,
    try_catch    = CASE WHEN UPPER(def) LIKE '%BEGIN TRY%' THEN 1 ELSE 0 END,
    explicit_tran= CASE WHEN UPPER(def) LIKE '%BEGIN TRAN%' THEN 1 ELSE 0 END,
    xact_abort   = CASE WHEN UPPER(def) LIKE '%XACT_ABORT%' THEN 1 ELSE 0 END,
    three_part   = CASE WHEN def LIKE '%].[%].[%' OR def LIKE '%..%' THEN 1 ELSE 0 END,
    linked_srv   = CASE WHEN UPPER(def) LIKE '%OPENQUERY%' OR UPPER(def) LIKE '%OPENROWSET%' OR UPPER(def) LIKE '%OPENDATASOURCE%' THEN 1 ELSE 0 END,
    xp_cmdshell  = CASE WHEN UPPER(def) LIKE '%XP_CMDSHELL%' THEN 1 ELSE 0 END,
    sp_system    = CASE WHEN UPPER(def) LIKE '%EXEC SP_%' OR UPPER(def) LIKE '%EXEC XP_%' OR UPPER(def) LIKE '%MSDB.%' THEN 1 ELSE 0 END,
    pivot_stmt   = CASE WHEN UPPER(def) LIKE '%PIVOT%(%' THEN 1 ELSE 0 END,
    recursive_cte= CASE WHEN UPPER(def) LIKE '%WITH %AS%UNION ALL%' THEN 1 ELSE 0 END,
    raise_throw  = CASE WHEN UPPER(def) LIKE '%RAISERROR%' OR UPPER(def) LIKE '%THROW %' THEN 1 ELSE 0 END,
    waitfor      = CASE WHEN UPPER(def) LIKE '%WAITFOR%' THEN 1 ELSE 0 END,
    goto_stmt    = CASE WHEN UPPER(def) LIKE '%GOTO %' THEN 1 ELSE 0 END,
    identity_fn  = CASE WHEN UPPER(def) LIKE '%@@IDENTITY%' OR UPPER(def) LIKE '%SCOPE_IDENTITY%' OR UPPER(def) LIKE '%IDENT_CURRENT%' THEN 1 ELSE 0 END,
    nolock       = CASE WHEN UPPER(def) LIKE '%NOLOCK%' OR UPPER(def) LIKE '%READUNCOMMITTED%' THEN 1 ELSE 0 END,
    tvp_param    = CASE WHEN UPPER(def) LIKE '%READONLY%' THEN 1 ELSE 0 END,
    hints        = CASE WHEN UPPER(def) LIKE '%OPTION (%' OR UPPER(def) LIKE '%WITH (INDEX%' THEN 1 ELSE 0 END,
    cursor_kw    = CASE WHEN UPPER(def) LIKE '%CURSOR%' THEN 1 ELSE 0 END,
    while_loop   = CASE WHEN UPPER(def) LIKE '%WHILE %' THEN 1 ELSE 0 END,
    dependencies = (SELECT COUNT(*) FROM sys.sql_expression_dependencies dd WHERE dd.referencing_id = feat0.object_id),
    dependents   = (SELECT COUNT(*) FROM sys.sql_expression_dependencies dd WHERE dd.referenced_id = feat0.object_id),
    cross_db_refs= (SELECT COUNT(*) FROM sys.sql_expression_dependencies dd WHERE dd.referencing_id = feat0.object_id AND dd.referenced_database_name IS NOT NULL AND dd.referenced_database_name <> DB_NAME())
  FROM mods feat0
),
scored AS (
  SELECT *,
    score_points = cursor_kw*3 + dynamic_sql*3 + temp_tables*2 + table_vars*1 + merge_stmt*2 + output_cl*2 + try_catch*1
                 + explicit_tran*2 + xact_abort*1 + three_part*2 + linked_srv*4 + xp_cmdshell*5 + sp_system*3 + pivot_stmt*2
                 + recursive_cte*1 + raise_throw*1 + waitfor*3 + goto_stmt*3 + identity_fn*2 + nolock*1 + tvp_param*2 + hints*2
                 + while_loop*1 + is_clr*6 + cross_db_refs*3
                 + CASE WHEN lines > 500 THEN 6 WHEN lines > 100 THEN 3 WHEN lines > 30 THEN 1 ELSE 0 END
  FROM feat
),
graded AS (
  SELECT *, complexity = CASE WHEN is_clr = 1 OR linked_srv = 1 OR xp_cmdshell = 1 OR score_points >= 12 THEN 'C'
                              WHEN score_points >= 4 THEN 'B' ELSE 'A' END
  FROM scored
)
SELECT
  (SELECT type_desc, cnt = COUNT(*), total_lines = SUM(lines), clr = SUM(is_clr) FROM graded GROUP BY type_desc ORDER BY cnt DESC FOR JSON PATH) AS by_type,
  (SELECT complexity, cnt = COUNT(*), total_lines = SUM(lines) FROM graded GROUP BY complexity ORDER BY complexity FOR JSON PATH) AS by_complexity,
  (SELECT COUNT(*) FROM graded)                                         AS routine_count,
  (SELECT SUM(lines) FROM graded)                                       AS total_lines,
  (SELECT COUNT(*) FROM graded WHERE is_clr = 1)                        AS clr_modules,
  (SELECT COUNT(*) FROM graded WHERE type IN ('TR','TA'))               AS trigger_count,
  (SELECT COUNT(*) FROM sys.triggers tr WHERE tr.parent_class = 0 AND tr.is_ms_shipped = 0) AS ddl_trigger_count,
  (SELECT COUNT(*) FROM sys.triggers tr WHERE tr.is_instead_of_trigger = 1 AND tr.is_ms_shipped = 0) AS instead_of_trigger_count,
  (SELECT COUNT(*) FROM sys.triggers tr WHERE tr.is_disabled = 1 AND tr.is_ms_shipped = 0) AS disabled_trigger_count,
  (SELECT COUNT(*) FROM graded WHERE cross_db_refs > 0)                 AS routines_with_cross_db_refs,
  (SELECT COUNT(*) FROM graded WHERE dynamic_sql = 1)                   AS routines_with_dynamic_sql,
  (SELECT COUNT(*) FROM graded WHERE cursor_kw = 1)                     AS routines_with_cursors,
  (SELECT object, type_desc, parent_table, is_clr, lines, chars, complexity, score_points,
          declare_count, cursor_kw, dynamic_sql, temp_tables, table_vars, merge_stmt, output_cl, try_catch, explicit_tran, xact_abort,
          three_part, linked_srv, xp_cmdshell, sp_system, pivot_stmt, recursive_cte, raise_throw, waitfor, goto_stmt,
          identity_fn, nolock, tvp_param, hints, while_loop, dependencies, dependents, cross_db_refs, create_date, modify_date
   FROM graded ORDER BY complexity DESC, lines DESC FOR JSON PATH)      AS routines,
  (SELECT object = OBJECT_SCHEMA_NAME(tr.object_id) + '.' + tr.name, parent_table = OBJECT_SCHEMA_NAME(tr.parent_id) + '.' + OBJECT_NAME(tr.parent_id),
          tr.is_instead_of_trigger, tr.is_disabled, tr.is_not_for_replication,
          events = (SELECT STRING_AGG(te.type_desc, ',') FROM sys.trigger_events te WHERE te.object_id = tr.object_id) -- requires 2017+ (STRING_AGG)
   FROM sys.triggers tr WHERE tr.parent_class = 1 AND tr.is_ms_shipped = 0 ORDER BY parent_table FOR JSON PATH) AS dml_triggers
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

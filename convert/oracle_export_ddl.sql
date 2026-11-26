-- Oracle DDL export for the Convert phase. Read-only (DBMS_METADATA).
-- Substitution variable &schema = the application schema (upper case).
-- Storage, tablespace and segment clauses are stripped; constraints are kept
-- inline so molt convert sees PKs, FKs and CHECKs.
SET LONG 20000000 LONGCHUNKSIZE 32767 PAGESIZE 0 LINESIZE 32767 TRIMSPOOL ON TRIMOUT ON
SET FEEDBACK OFF HEADING OFF VERIFY OFF ECHO OFF TAB OFF
BEGIN
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'STORAGE', FALSE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'TABLESPACE', FALSE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'SEGMENT_ATTRIBUTES', FALSE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'PARTITIONING', FALSE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'SQLTERMINATOR', TRUE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'PRETTY', TRUE);
  DBMS_METADATA.SET_TRANSFORM_PARAM(DBMS_METADATA.SESSION_TRANSFORM, 'EMIT_SCHEMA', FALSE);
END;
/
PROMPT -- MM:SECTION sequences
SELECT DBMS_METADATA.GET_DDL('SEQUENCE', sequence_name, '&schema') FROM dba_sequences
 WHERE sequence_owner = '&schema' AND sequence_name NOT LIKE 'ISEQ$$%' ORDER BY sequence_name;
PROMPT -- MM:SECTION tables
SELECT DBMS_METADATA.GET_DDL('TABLE', t.table_name, '&schema') FROM dba_tables t
 WHERE t.owner = '&schema' AND t.nested = 'NO' AND t.secondary = 'N'
   AND t.table_name <> 'REPLICATOR_SENTINEL'   -- Replicator's marker, source-only
   AND NOT EXISTS (SELECT 1 FROM dba_mviews m WHERE m.owner = t.owner AND m.container_name = t.table_name)
 ORDER BY t.table_name;
PROMPT -- MM:SECTION indexes
SELECT DBMS_METADATA.GET_DDL('INDEX', i.index_name, '&schema') FROM dba_indexes i
 WHERE i.owner = '&schema' AND i.index_type NOT IN ('LOB', 'IOT - TOP')
   AND NOT EXISTS (SELECT 1 FROM dba_constraints c WHERE c.owner = i.owner AND c.index_name = i.index_name AND c.constraint_type IN ('P', 'U'))
   AND NOT EXISTS (SELECT 1 FROM dba_mviews m WHERE m.owner = i.table_owner AND m.container_name = i.table_name)
 ORDER BY i.table_name, i.index_name;
PROMPT -- MM:SECTION views
SELECT DBMS_METADATA.GET_DDL('VIEW', view_name, '&schema') FROM dba_views WHERE owner = '&schema' ORDER BY view_name;
EXIT

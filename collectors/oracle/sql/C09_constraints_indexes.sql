-- C09: constraints and indexes. fallback: ALL_ views
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'constraint_counts' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('constraint_type' VALUE constraint_type, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT constraint_type, COUNT(*) cnt FROM dba_constraints WHERE owner IN (SELECT username FROM app) GROUP BY constraint_type)),
  'foreign_keys' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT(
      'object' VALUE c.owner||'.'||c.table_name, 'constraint' VALUE c.constraint_name,
      'references' VALUE r.owner||'.'||r.table_name, 'delete_rule' VALUE c.delete_rule,
      'deferrable' VALUE c.deferrable, 'deferred' VALUE c.deferred, 'status' VALUE c.status, 'validated' VALUE c.validated,
      'cross_schema' VALUE CASE WHEN c.owner <> r.owner THEN 'Y' ELSE 'N' END) RETURNING CLOB)
     FROM dba_constraints c JOIN dba_constraints r ON r.owner = c.r_owner AND r.constraint_name = c.r_constraint_name
     WHERE c.constraint_type = 'R' AND c.owner IN (SELECT username FROM app)),
  'fk_summary' VALUE JSON_OBJECT(
     'total' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND owner IN (SELECT username FROM app)),
     'deferrable' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND deferrable='DEFERRABLE' AND owner IN (SELECT username FROM app)),
     'cascade_delete' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND delete_rule='CASCADE' AND owner IN (SELECT username FROM app)),
     'set_null' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND delete_rule='SET NULL' AND owner IN (SELECT username FROM app)),
     'disabled' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND status='DISABLED' AND owner IN (SELECT username FROM app)),
     'cross_schema' VALUE (SELECT COUNT(*) FROM dba_constraints c WHERE c.constraint_type='R' AND c.owner <> c.r_owner AND c.owner IN (SELECT username FROM app))),
  'check_constraints' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='C' AND generated='USER NAME' AND owner IN (SELECT username FROM app)),
  'not_null_constraints' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='C' AND generated='GENERATED NAME' AND search_condition_vc LIKE '%IS NOT NULL' AND owner IN (SELECT username FROM app)),
  'index_types' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('index_type' VALUE index_type, 'uniqueness' VALUE uniqueness, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT index_type, uniqueness, COUNT(*) cnt FROM dba_indexes WHERE owner IN (SELECT username FROM app) GROUP BY index_type, uniqueness)),
  'special_indexes' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||index_name, 'table' VALUE table_owner||'.'||table_name,
      'index_type' VALUE index_type, 'ityp' VALUE ityp_name, 'visibility' VALUE visibility, 'status' VALUE status,
      'compression' VALUE compression, 'partitioned' VALUE partitioned) RETURNING CLOB)
     FROM dba_indexes WHERE owner IN (SELECT username FROM app)
       AND (index_type NOT IN ('NORMAL','LOB') OR visibility = 'INVISIBLE' OR status = 'UNUSABLE' OR compression <> 'DISABLED')),
  'function_based_index_count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type LIKE 'FUNCTION-BASED%' AND owner IN (SELECT username FROM app)),
  'bitmap_index_count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type LIKE 'BITMAP%' AND owner IN (SELECT username FROM app)),
  'reverse_index_count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type LIKE '%REV' AND owner IN (SELECT username FROM app)),
  'domain_index_count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type = 'DOMAIN' AND owner IN (SELECT username FROM app)),
  'virtual_columns' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE owner||'.'||table_name||'.'||column_name,
      'expression' VALUE SUBSTR(XMLCAST(XMLQUERY('/ROWSET/ROW/D/text()' PASSING DBMS_XMLGEN.GETXMLTYPE('SELECT data_default D FROM dba_tab_cols WHERE owner='''||REPLACE(owner,'''','''''')||''' AND table_name='''||REPLACE(table_name,'''','''''')||''' AND column_name='''||REPLACE(column_name,'''','''''')||'''') RETURNING CONTENT) AS VARCHAR2(4000)), 1, 200)) RETURNING CLOB)
     FROM dba_tab_cols WHERE virtual_column = 'YES' AND hidden_column = 'NO' AND owner IN (SELECT username FROM app)),
  'indexes_per_table' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('index_count' VALUE idx, 'table_count' VALUE tabs) ORDER BY idx RETURNING CLOB)
     FROM (SELECT idx, COUNT(*) tabs FROM (SELECT table_owner, table_name, COUNT(*) idx FROM dba_indexes
           WHERE table_owner IN (SELECT username FROM app) GROUP BY table_owner, table_name) GROUP BY idx)),
  'most_indexed_tables' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE t, 'index_count' VALUE idx) RETURNING CLOB)
     FROM (SELECT table_owner||'.'||table_name t, COUNT(*) idx FROM dba_indexes WHERE table_owner IN (SELECT username FROM app)
           GROUP BY table_owner, table_name ORDER BY idx DESC FETCH FIRST 25 ROWS ONLY)),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'BITMAP_INDEXES', 'message' VALUE 'Bitmap indexes are unsupported; use regular or inverted indexes',
       'count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type LIKE 'BITMAP%' AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'DOMAIN_INDEXES', 'message' VALUE 'Domain (Text/Spatial) indexes need rewrite',
       'count' VALUE (SELECT COUNT(*) FROM dba_indexes WHERE index_type = 'DOMAIN' AND owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'DEFERRABLE_FKS', 'message' VALUE 'Deferrable constraints are unsupported in CockroachDB',
       'count' VALUE (SELECT COUNT(*) FROM dba_constraints WHERE constraint_type='R' AND deferrable='DEFERRABLE' AND owner IN (SELECT username FROM app)))
  ) RETURNING CLOB) AS section
FROM dual;

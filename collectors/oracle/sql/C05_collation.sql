-- C05_collation: NLS sort/comparison and identifier hygiene (case, length). Column collation is in C05_collation__12c.sql.
-- fallback: ALL_OBJECTS / ALL_TAB_COLUMNS.
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
names AS (
  SELECT o.owner || '.' || o.object_name AS object, o.object_type, o.object_name AS name
  FROM dba_objects o JOIN app ON app.owner = o.owner
  WHERE o.object_type IN ('TABLE','VIEW','SEQUENCE','INDEX','PROCEDURE','FUNCTION','PACKAGE','TRIGGER','TYPE','MATERIALIZED VIEW','SYNONYM')
  UNION ALL
  SELECT tc.owner || '.' || tc.table_name || '.' || tc.column_name, 'COLUMN', tc.column_name
  FROM dba_tab_columns tc JOIN app ON app.owner = tc.owner
),
mixed AS (SELECT * FROM names WHERE name <> UPPER(name)),
long30 AS (SELECT * FROM names WHERE LENGTH(name) > 30),
long63 AS (SELECT * FROM names WHERE LENGTH(name) > 63),
reserved AS (
  SELECT n.* FROM names n WHERE UPPER(n.name) IN
    ('USER','ORDER','GROUP','LIMIT','OFFSET','SELECT','TABLE','INDEX','CHECK','DEFAULT','PRIMARY','REFERENCES',
     'UNIQUE','WHERE','FROM','WINDOW','WITH','ANALYSE','ANALYZE','ARRAY','ASYMMETRIC','BOTH','CAST','COLLATE',
     'COLUMN','CONSTRAINT','CURRENT_DATE','CURRENT_TIME','CURRENT_TIMESTAMP','CURRENT_USER','DEFERRABLE','DESC',
     'DISTINCT','DO','ELSE','END','EXCEPT','FALSE','FETCH','FOR','FOREIGN','GRANT','HAVING','IN','INITIALLY',
     'INTERSECT','INTO','LATERAL','LEADING','LOCALTIME','LOCALTIMESTAMP','NOT','NULL','ONLY','OR','PLACING',
     'RETURNING','SESSION_USER','SOME','SYMMETRIC','THEN','TO','TRAILING','TRUE','UNION','USING','VARIADIC','WHEN')
)
SELECT JSON_OBJECT(
  'nls_sort'        VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_SORT'),
  'nls_comp'        VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_COMP'),
  'nls_characterset' VALUE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_CHARACTERSET'),
  'session_nls_sort' VALUE (SELECT value FROM nls_session_parameters WHERE parameter = 'NLS_SORT'),
  'session_nls_comp' VALUE (SELECT value FROM nls_session_parameters WHERE parameter = 'NLS_COMP'),
  'case_insensitive_default' VALUE CASE WHEN (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_COMP') = 'LINGUISTIC'
                                       AND (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_SORT') LIKE '%_CI' THEN 'Y' ELSE 'N' END,
  'identifiers_total'       VALUE (SELECT COUNT(*) FROM names),
  'mixed_case_identifiers'  VALUE (SELECT COUNT(*) FROM mixed),
  'identifiers_over_30'     VALUE (SELECT COUNT(*) FROM long30),
  'identifiers_over_63'     VALUE (SELECT COUNT(*) FROM long63),
  'reserved_word_identifiers' VALUE (SELECT COUNT(*) FROM reserved),
  'mixed_case_list'  VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'object_type' VALUE object_type) RETURNING CLOB) FROM mixed WHERE ROWNUM <= 500),
  'over_30_list'     VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'object_type' VALUE object_type, 'length' VALUE LENGTH(name)) RETURNING CLOB) FROM long30 WHERE ROWNUM <= 500),
  'reserved_list'    VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'object_type' VALUE object_type) RETURNING CLOB) FROM reserved WHERE ROWNUM <= 500),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'MIXED_CASE_IDENTIFIERS',
            'message' VALUE 'Quoted mixed-case identifiers must stay quoted in CockroachDB; unquoted names fold to lowercase (Oracle folds to uppercase). Decide casing policy in Convert',
            'count' VALUE COUNT(*), 'objects' VALUE NULL RETURNING CLOB) AS j FROM mixed HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'high', 'code' VALUE 'IDENTIFIER_OVER_30',
            'message' VALUE 'MOLT Replicator (LogMiner) does not support object names longer than 30 characters; rename or exclude from replication',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) FROM long30 HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'LINGUISTIC_CI_COMPARISON',
            'message' VALUE 'Database compares strings case-insensitively (NLS_COMP=LINGUISTIC, NLS_SORT=*_CI); CockroachDB is case-sensitive by default, use COLLATE or lower() indexes',
            'count' VALUE 1, 'objects' VALUE NULL RETURNING CLOB) FROM dual
     WHERE (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_COMP') = 'LINGUISTIC'
       AND (SELECT value FROM nls_database_parameters WHERE parameter = 'NLS_SORT') LIKE '%_CI'
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'RESERVED_WORD_IDENTIFIERS',
            'message' VALUE 'Identifiers that are reserved words in PostgreSQL/CockroachDB must be quoted after conversion',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) FROM reserved HAVING COUNT(*) > 0
  ))
  RETURNING CLOB)
FROM dual;

-- C01_object_inventory: objects, segment sizes, LOBs, table stats for application schemas.
-- fallback: ALL_OBJECTS / ALL_TABLES / ALL_LOBS (segment sizes need DBA_SEGMENTS or USER_SEGMENTS).
WITH app AS (
  SELECT username AS owner FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')
),
obj AS (
  SELECT o.owner, o.object_type, COUNT(*) AS n,
         SUM(CASE WHEN o.status <> 'VALID' THEN 1 ELSE 0 END) AS invalid
  FROM dba_objects o JOIN app ON app.owner = o.owner
  GROUP BY o.owner, o.object_type
),
seg AS (
  SELECT s.owner, SUM(s.bytes) AS bytes, COUNT(*) AS segments
  FROM dba_segments s JOIN app ON app.owner = s.owner
  GROUP BY s.owner
),
top AS (
  SELECT * FROM (
    SELECT s.owner || '.' || s.segment_name AS object, s.segment_type, s.tablespace_name, s.bytes
    FROM dba_segments s JOIN app ON app.owner = s.owner
    ORDER BY s.bytes DESC
  ) WHERE ROWNUM <= 50
),
lobs AS (
  SELECT l.owner || '.' || l.table_name || '.' || l.column_name AS object,
         l.segment_name, l.securefile, l.compression, l.deduplication, l.encrypt, l.in_row,
         NVL(s.bytes, 0) AS bytes
  FROM dba_lobs l JOIN app ON app.owner = l.owner
  LEFT JOIN dba_segments s ON s.owner = l.owner AND s.segment_name = l.segment_name
),
tabs AS (
  SELECT t.owner || '.' || t.table_name AS object, t.num_rows, t.blocks, t.avg_row_len,
         t.last_analyzed, t.partitioned, t.temporary, t.iot_type, t.compression, t.nested
  FROM dba_tables t JOIN app ON app.owner = t.owner
)
SELECT JSON_OBJECT(
  'application_schema_count' VALUE (SELECT COUNT(*) FROM app),
  'objects_by_owner_type'    VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('owner' VALUE owner, 'object_type' VALUE object_type,
                                      'count' VALUE n, 'invalid' VALUE invalid) ORDER BY owner, object_type RETURNING CLOB) FROM obj),
  'object_totals'            VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object_type' VALUE object_type, 'count' VALUE SUM(n))
                                      ORDER BY SUM(n) DESC RETURNING CLOB) FROM obj GROUP BY object_type),
  'segment_bytes_by_owner'   VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('owner' VALUE owner, 'bytes' VALUE bytes,
                                      'segments' VALUE segments) ORDER BY bytes DESC RETURNING CLOB) FROM seg),
  'total_application_bytes'  VALUE (SELECT NVL(SUM(bytes),0) FROM seg),
  'table_count'              VALUE (SELECT COUNT(*) FROM tabs),
  'total_est_rows'           VALUE (SELECT NVL(SUM(num_rows),0) FROM tabs),
  'top_segments'             VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'segment_type' VALUE segment_type,
                                      'tablespace' VALUE tablespace_name, 'bytes' VALUE bytes) ORDER BY bytes DESC RETURNING CLOB) FROM top),
  'lob_column_count'         VALUE (SELECT COUNT(*) FROM lobs),
  'lob_total_bytes'          VALUE (SELECT NVL(SUM(bytes),0) FROM lobs),
  'lob_segments'             VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'securefile' VALUE securefile,
                                      'compression' VALUE compression, 'deduplication' VALUE deduplication, 'encrypt' VALUE encrypt,
                                      'in_row' VALUE in_row, 'bytes' VALUE bytes) ORDER BY bytes DESC RETURNING CLOB) FROM lobs),
  'tables'                   VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('object' VALUE object, 'est_rows' VALUE num_rows,
                                      'blocks' VALUE blocks, 'avg_row_len' VALUE avg_row_len,
                                      'last_analyzed' VALUE TO_CHAR(last_analyzed, 'YYYY-MM-DD"T"HH24:MI:SS'),
                                      'partitioned' VALUE partitioned, 'temporary' VALUE temporary, 'iot_type' VALUE iot_type,
                                      'compression' VALUE compression, 'nested' VALUE nested)
                                      ORDER BY num_rows DESC NULLS LAST RETURNING CLOB) FROM tabs),
  '_flags' VALUE (SELECT JSON_ARRAYAGG(j RETURNING CLOB) FROM (
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'STALE_OR_MISSING_STATS',
            'message' VALUE 'Tables never analyzed or analyzed more than 30 days ago; row estimates used for sizing are unreliable',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB) AS j
     FROM tabs WHERE last_analyzed IS NULL OR last_analyzed < SYSDATE - 30 HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'LARGE_LOB_SEGMENTS',
            'message' VALUE 'LOB columns above 1 GB; consider object storage with pointers and expect slower MOLT Fetch throughput',
            'count' VALUE COUNT(*), 'objects' VALUE JSON_ARRAYAGG(object RETURNING CLOB) RETURNING CLOB)
     FROM lobs WHERE bytes > 1073741824 HAVING COUNT(*) > 0
     UNION ALL
     SELECT JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'INVALID_OBJECTS',
            'message' VALUE 'Invalid objects in application schemas; exclude or fix before conversion',
            'count' VALUE SUM(invalid), 'objects' VALUE JSON_ARRAYAGG(owner || ':' || object_type RETURNING CLOB) RETURNING CLOB)
     FROM obj WHERE invalid > 0 HAVING SUM(invalid) > 0
  ))
  RETURNING CLOB)
FROM dual;

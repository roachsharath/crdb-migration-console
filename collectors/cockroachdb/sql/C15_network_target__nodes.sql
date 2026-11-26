WITH n AS (SELECT node_id, locality, server_version, started_at, updated_at, (metrics->>'sql.conns')::FLOAT8 AS sql_conns, (metrics->>'sys.cpu.combined.percent-normalized')::FLOAT8 AS cpu_normalized,
                  (metrics->>'capacity')::FLOAT8 AS capacity_bytes, (metrics->>'capacity.used')::FLOAT8 AS used_bytes, (metrics->>'ranges')::FLOAT8 AS ranges, (metrics->>'replicas')::FLOAT8 AS replicas,
                  (metrics->>'liveness.livenodes')::FLOAT8 AS live_nodes, (metrics->>'sys.totalmem')::FLOAT8 AS total_mem_bytes, (metrics->>'sys.cpu.host.combined.percent-normalized')::FLOAT8 AS host_cpu
           FROM crdb_internal.kv_node_status)
SELECT json_build_object(
  'available', true,
  'node_count', (SELECT count(*) FROM n),
  'live_nodes', (SELECT max(live_nodes) FROM n),
  'distinct_server_versions', (SELECT coalesce(json_agg(DISTINCT server_version), '[]') FROM n),
  'localities', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT locality, count(*) AS nodes FROM n GROUP BY 1) x),
  'regions', (SELECT coalesce(json_agg(DISTINCT substring(locality FROM 'region=([^,]+)')), '[]') FROM n),
  'nodes', (SELECT coalesce(json_agg(json_build_object('node_id', node_id, 'locality', locality, 'server_version', server_version, 'started_at', started_at, 'sql_conns', sql_conns, 'cpu_normalized', cpu_normalized, 'ranges', ranges, 'replicas', replicas, 'capacity_bytes', capacity_bytes, 'used_bytes', used_bytes, 'total_mem_bytes', total_mem_bytes) ORDER BY node_id), '[]') FROM n),
  'total_capacity_bytes', (SELECT sum(capacity_bytes) FROM n),
  'total_used_bytes', (SELECT sum(used_bytes) FROM n),
  'total_sql_connections', (SELECT sum(sql_conns) FROM n),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'MIXED_NODE_VERSIONS' AS code, 'Nodes run different binary versions; finish the rolling upgrade before taking the migration BACKUP' AS message,
             count(DISTINCT server_version) AS count, NULL::json AS objects FROM n HAVING count(DISTINCT server_version) > 1
  ) f)
);

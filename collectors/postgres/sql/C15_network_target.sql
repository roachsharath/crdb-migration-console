SELECT json_build_object(
  'server_version', current_setting('server_version'),
  'server_version_num', current_setting('server_version_num')::int,
  'flavor', CASE
     WHEN EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'aurora_version') THEN 'aurora'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'rds.%') THEN 'rds'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'alloydb.%') THEN 'alloydb'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'cloudsql.%') THEN 'cloudsql'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'azure.%') THEN 'azure'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'neon.%') THEN 'neon'
     ELSE 'vanilla' END,
  'in_recovery', pg_is_in_recovery(),
  'listen_addresses', (SELECT setting FROM pg_settings WHERE name = 'listen_addresses'),
  'port', (SELECT setting FROM pg_settings WHERE name = 'port'),
  'ssl_enabled', current_setting('ssl'),
  'this_session_ssl', (SELECT ssl FROM pg_stat_ssl WHERE pid = pg_backend_pid()),
  'this_session_ssl_version', (SELECT version FROM pg_stat_ssl WHERE pid = pg_backend_pid()),
  'connected_via_unix_socket', inet_server_addr() IS NULL,
  'max_connections', current_setting('max_connections')::int,
  'current_connections', (SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend'),
  'database_bytes', pg_database_size(current_database()),
  'database_count', (SELECT count(*) FROM pg_database WHERE NOT datistemplate),
  'tablespace_count', (SELECT count(*) FROM pg_tablespace),
  'data_checksums', current_setting('data_checksums'),
  'block_size', current_setting('block_size')::int,
  'timezone', current_setting('TimeZone'),
  'molt_fetch_supported_version', current_setting('server_version_num')::int BETWEEN 110000 AND 179999,
  'molt_fetch_version_note', CASE WHEN current_setting('server_version_num')::int >= 180000 THEN 'PostgreSQL 18 is newer than the MOLT Fetch documented support range (11-17); confirm with current MOLT release notes'
                                  WHEN current_setting('server_version_num')::int < 110000 THEN 'PostgreSQL older than 11 is outside MOLT Fetch support; upgrade source or use pg_dump path' END,
  'target', json_build_object(
      'note', 'Filled by Intake, not by the collector',
      'target_deployment', NULL, 'target_tier', NULL, 'target_version', NULL, 'target_region', NULL,
      'network_path', NULL, 'staging_bucket', NULL, 'private_connectivity_required', NULL)
);

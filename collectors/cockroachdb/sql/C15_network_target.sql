SELECT json_build_object(
  'version', version(),
  'cluster_version_setting', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'version'),
  'cluster_id', crdb_internal.cluster_id()::TEXT,
  'organization_set', (SELECT value <> '' FROM crdb_internal.cluster_settings WHERE variable = 'cluster.organization'),
  'flavor', CASE WHEN (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'cluster.organization') ILIKE '%cockroach%cloud%'
                   OR (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'cluster.organization') ILIKE '%crl%prod%' THEN 'crdb-cloud'
                 ELSE 'crdb-selfhosted' END,
  'database', current_database(),
  'database_count', (SELECT count(*) FROM crdb_internal.databases WHERE name NOT IN ('system','postgres','defaultdb')),
  'databases', (SELECT coalesce(json_agg(json_build_object('database', name, 'owner', owner, 'primary_region', primary_region) ORDER BY name), '[]') FROM crdb_internal.databases WHERE name NOT IN ('system')),
  'this_session_ssl', (SELECT ssl FROM pg_catalog.pg_stat_ssl WHERE pid = pg_backend_pid()),
  'target', json_build_object(
      'note', 'Filled by Intake, not by the collector',
      'target_deployment', NULL, 'target_tier', NULL, 'target_version', NULL, 'target_regions', NULL,
      'network_path', NULL, 'staging_bucket', NULL, 'private_connectivity_required', NULL)
);

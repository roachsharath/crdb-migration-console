SELECT json_build_object(
  'engine', 'cockroachdb',
  'version', version(),
  'version_num', (substring(version() FROM 'v(\d+)\.')::INT * 10000) + (substring(version() FROM 'v\d+\.(\d+)\.')::INT * 100) + substring(version() FROM 'v\d+\.\d+\.(\d+)')::INT,
  'cluster_version_setting', (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'version'),
  'database', current_database(),
  'collected_by', current_user,
  'is_superuser', current_setting('is_superuser') = 'on',
  'cluster_id', crdb_internal.cluster_id()::TEXT,
  'flavor', CASE WHEN (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'cluster.organization') ILIKE '%cockroach%cloud%'
                   OR (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'cluster.organization') ILIKE '%crl%prod%' THEN 'crdb-cloud'
                 ELSE 'crdb-selfhosted' END
);

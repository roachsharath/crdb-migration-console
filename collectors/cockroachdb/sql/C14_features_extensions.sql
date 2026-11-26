WITH fu AS (SELECT feature_name, usage_count FROM crdb_internal.feature_usage WHERE usage_count > 0),
nondefault AS (
  SELECT variable, value, default_value FROM crdb_internal.cluster_settings
  WHERE origin <> 'default' AND NOT sensitive AND public AND variable NOT IN ('version','cluster.organization','enterprise.license','cluster.secret')
),
types AS (SELECT schema_name || '.' || descriptor_name AS object, CASE WHEN create_statement LIKE 'CREATE TYPE % AS ENUM%' THEN 'enum' ELSE 'composite' END AS kind FROM crdb_internal.create_type_statements WHERE database_name = current_database())
SELECT json_build_object(
  'enterprise_or_notable_feature_usage', (SELECT coalesce(json_agg(json_build_object('feature', feature_name, 'usage_count', usage_count) ORDER BY usage_count DESC), '[]')
       FROM fu WHERE feature_name ~* 'changefeed|backup|restore|import|export|multiregion|multi_region|ttl|partition|follower|replication|ldr|pcr|vector|trigger|udf|function|procedure|plpgsql|as_of_system_time|hash_sharded|inverted|geospatial|spatial|rls|row_level'),
  'non_default_cluster_settings', (SELECT coalesce(json_agg(n ORDER BY variable), '[]') FROM nondefault n),
  'non_default_cluster_setting_count', (SELECT count(*) FROM nondefault),
  'user_defined_types', (SELECT coalesce(json_agg(t ORDER BY object), '[]') FROM types t),
  'user_defined_type_counts', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT kind, count(*) AS n FROM types GROUP BY 1) x),
  'license_type', (SELECT CASE WHEN value = '' OR value IS NULL THEN 'none/free' ELSE 'present' END FROM crdb_internal.cluster_settings WHERE variable = 'enterprise.license'),
  'tier_compatibility_checks', json_build_object(
      'note', 'Assess phase compares these against the chosen target tier (self-hosted, Advanced, Standard, Basic)',
      'custom_zone_configs', (SELECT count(*) FROM crdb_internal.zones WHERE database_name = current_database() AND raw_config_sql IS NOT NULL),
      'multi_region', (SELECT primary_region IS NOT NULL FROM crdb_internal.databases WHERE name = current_database()),
      'partitioned_tables', (SELECT count(DISTINCT p.table_id) FROM crdb_internal.partitions p JOIN crdb_internal.tables t ON t.table_id = p.table_id WHERE t.database_name = current_database()),
      'changefeeds', (SELECT count(*) FROM crdb_internal.jobs WHERE job_type = 'CHANGEFEED' AND status IN ('running','paused')),
      'vector_indexes', (SELECT count(*) FROM crdb_internal.table_indexes i JOIN crdb_internal.tables t ON t.table_id = i.descriptor_id WHERE t.database_name = current_database() AND i.create_statement ~* 'VECTOR INDEX|cspann'),
      'row_level_ttl_tables', (SELECT count(*) FROM crdb_internal.create_statements WHERE database_name = current_database() AND descriptor_type = 'table' AND create_statement ~ 'ttl_expire_after|ttl_expiration_expression'),
      'non_default_cluster_settings', (SELECT count(*) FROM nondefault)),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'NON_DEFAULT_CLUSTER_SETTINGS' AS code,
             'Cluster settings changed from default; most are not settable on Cloud Standard/Basic and are not carried by BACKUP. Review each for the target' AS message,
             count(*) AS count, json_agg(variable) AS objects FROM nondefault HAVING count(*) > 0
  ) f)
);

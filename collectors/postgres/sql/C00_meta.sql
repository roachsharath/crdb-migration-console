SELECT json_build_object(
  'engine', 'postgresql',
  'version', version(),
  'version_num', current_setting('server_version_num')::int,
  'database', current_database(),
  'collected_by', current_user,
  'is_superuser', (SELECT rolsuper FROM pg_roles WHERE rolname = current_user),
  'flavor', CASE
     WHEN EXISTS (SELECT 1 FROM pg_proc WHERE proname = 'aurora_version') THEN 'aurora'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'rds.%') THEN 'rds'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'alloydb.%') THEN 'alloydb'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'cloudsql.%') THEN 'cloudsql'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'azure.%') THEN 'azure'
     WHEN EXISTS (SELECT 1 FROM pg_settings WHERE name LIKE 'neon.%') THEN 'neon'
     ELSE 'vanilla' END,
  'in_recovery', pg_is_in_recovery()
);

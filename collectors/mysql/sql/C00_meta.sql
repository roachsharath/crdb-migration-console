-- C00 meta: server identity and sizing basics. MySQL 5.7.22+ / 8.x.
SELECT JSON_OBJECT(
  'version', @@version,
  'version_comment', @@version_comment,
  'version_num', CAST(SUBSTRING_INDEX(@@version,'.',1) AS UNSIGNED)*10000
               + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(@@version,'.',2),'.',-1) AS UNSIGNED)*100
               + CAST(SUBSTRING_INDEX(SUBSTRING_INDEX(@@version,'.',3),'.',-1) AS UNSIGNED), -- '14-log' casts to 14 on 5.7 and 8.x
  'flavor', CASE
              WHEN @@version_comment LIKE '%Aurora%' OR @@version LIKE '%aurora%' THEN 'aurora'
              WHEN @@version_comment LIKE '%Source distribution%' AND @@hostname LIKE 'ip-%' THEN 'rds'
              WHEN @@version_comment LIKE '%Google%' THEN 'cloudsql'
              WHEN @@version_comment LIKE '%Azure%' THEN 'azure'
              WHEN @@version_comment LIKE '%MariaDB%' THEN 'mariadb'
              ELSE 'vanilla' END,
  'hostname', @@hostname,
  'port', @@port,
  'database', COALESCE(DATABASE(), ''),
  'collected_by', CURRENT_USER(),
  'collected_at', DATE_FORMAT(UTC_TIMESTAMP(), '%Y-%m-%dT%H:%i:%sZ'),
  'collector_version', '0.1.0',
  'sql_mode', @@sql_mode,
  'lower_case_table_names', @@lower_case_table_names,
  'character_set_server', @@character_set_server,
  'collation_server', @@collation_server,
  'innodb_buffer_pool_size_bytes', @@innodb_buffer_pool_size,
  'max_connections', @@max_connections,
  'datadir', @@datadir,
  'time_zone', @@time_zone,
  'system_time_zone', @@system_time_zone,
  'uptime_seconds', (SELECT VARIABLE_VALUE FROM performance_schema.global_status WHERE VARIABLE_NAME='Uptime'),
  'total_data_bytes', (SELECT COALESCE(SUM(DATA_LENGTH),0) FROM information_schema.TABLES
                        WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'total_index_bytes', (SELECT COALESCE(SUM(INDEX_LENGTH),0) FROM information_schema.TABLES
                        WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'user_schemas', (SELECT COALESCE(JSON_ARRAYAGG(SCHEMA_NAME),JSON_ARRAY()) FROM information_schema.SCHEMATA
                   WHERE SCHEMA_NAME NOT IN ('mysql','sys','performance_schema','information_schema'))
);

-- C14 features, plugins and server modes that shape the CockroachDB conversion.
SELECT JSON_OBJECT(
  'plugins_active', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('name', PLUGIN_NAME, 'type', PLUGIN_TYPE)), JSON_ARRAY())
      FROM information_schema.PLUGINS WHERE PLUGIN_STATUS='ACTIVE'
        AND PLUGIN_TYPE NOT IN ('INFORMATION SCHEMA','DAEMON')),
  'storage_engines_in_use', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('engine', ENGINE, 'tables', n)), JSON_ARRAY())
      FROM (SELECT ENGINE, COUNT(*) n FROM information_schema.TABLES WHERE TABLE_TYPE='BASE TABLE'
            AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') GROUP BY ENGINE) e),
  'event_scheduler', @@event_scheduler,
  'events_defined', (SELECT COUNT(*) FROM information_schema.EVENTS),
  'spatial_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS
      WHERE DATA_TYPE IN ('geometry','point','linestring','polygon','multipoint','multilinestring','multipolygon','geometrycollection')
        AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'fulltext_indexes', (SELECT COUNT(DISTINCT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME)) FROM information_schema.STATISTICS
      WHERE INDEX_TYPE='FULLTEXT' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'json_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS WHERE DATA_TYPE='json'
      AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'sql_mode', @@sql_mode,
  'sql_mode_flags', JSON_OBJECT(
      'strict_trans_tables', FIND_IN_SET('STRICT_TRANS_TABLES', @@sql_mode) > 0,
      'strict_all_tables', FIND_IN_SET('STRICT_ALL_TABLES', @@sql_mode) > 0,
      'only_full_group_by', FIND_IN_SET('ONLY_FULL_GROUP_BY', @@sql_mode) > 0,
      'no_zero_date', FIND_IN_SET('NO_ZERO_DATE', @@sql_mode) > 0,
      'no_zero_in_date', FIND_IN_SET('NO_ZERO_IN_DATE', @@sql_mode) > 0,
      'ansi_quotes', FIND_IN_SET('ANSI_QUOTES', @@sql_mode) > 0,
      'pipes_as_concat', FIND_IN_SET('PIPES_AS_CONCAT', @@sql_mode) > 0,
      'no_auto_value_on_zero', FIND_IN_SET('NO_AUTO_VALUE_ON_ZERO', @@sql_mode) > 0),
  'innodb_strict_mode', @@innodb_strict_mode,
  'foreign_key_checks', @@foreign_key_checks,
  'character_set_server', @@character_set_server,
  'collation_server', @@collation_server,
  'transaction_isolation', @@transaction_isolation,
  'autocommit', @@autocommit,
  'lower_case_table_names', @@lower_case_table_names,
  'explicit_defaults_for_timestamp', @@explicit_defaults_for_timestamp,
  'group_concat_max_len', @@group_concat_max_len,
  'xa_note', 'wrapper runs XA RECOVER as part xa_recover (needs XA_RECOVER_ADMIN on 8.0+)',
  '_flags', JSON_ARRAY_APPEND(
    CASE WHEN FIND_IN_SET('STRICT_TRANS_TABLES', @@sql_mode) = 0 AND FIND_IN_SET('STRICT_ALL_TABLES', @@sql_mode) = 0
         THEN JSON_ARRAY(JSON_OBJECT('severity','medium','code','NON_STRICT_SQL_MODE',
              'message','Non-strict sql_mode allows silent truncation and zero dates; CockroachDB rejects both, expect data fixes before load'))
         ELSE JSON_ARRAY() END,
    '$', JSON_OBJECT('severity','info','code','ISOLATION_LEVEL',
         'message', CONCAT('Source default isolation is ', @@transaction_isolation, '; CockroachDB defaults to SERIALIZABLE, consider READ COMMITTED for lift-and-shift')))
);

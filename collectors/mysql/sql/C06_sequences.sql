-- C06 AUTO_INCREMENT state (MySQL has no sequences before 8.0 and MOLT Fetch does not carry counters; setval on the target at Finalize).
SELECT JSON_OBJECT(
  'auto_increment_tables', (SELECT COUNT(*) FROM information_schema.TABLES
      WHERE AUTO_INCREMENT IS NOT NULL AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'tables', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
        'object', CONCAT(t.TABLE_SCHEMA,'.',t.TABLE_NAME), 'column_name', c.COLUMN_NAME, 'column_type', c.COLUMN_TYPE,
        'next_value', t.AUTO_INCREMENT,
        'max_value', CASE
            WHEN c.DATA_TYPE='tinyint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 255, 127)
            WHEN c.DATA_TYPE='smallint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 65535, 32767)
            WHEN c.DATA_TYPE='mediumint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 16777215, 8388607)
            WHEN c.DATA_TYPE='int' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 4294967295, 2147483647)
            WHEN c.DATA_TYPE='bigint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 18446744073709551615, 9223372036854775807)
            ELSE NULL END,
        'pct_used', ROUND(100 * t.AUTO_INCREMENT / CASE
            WHEN c.DATA_TYPE='tinyint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 255, 127)
            WHEN c.DATA_TYPE='smallint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 65535, 32767)
            WHEN c.DATA_TYPE='mediumint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 16777215, 8388607)
            WHEN c.DATA_TYPE='int' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 4294967295, 2147483647)
            WHEN c.DATA_TYPE='bigint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 18446744073709551615, 9223372036854775807)
            ELSE NULL END, 4),
        'exceeds_int8', c.DATA_TYPE='bigint' AND c.COLUMN_TYPE LIKE '%unsigned%' AND t.AUTO_INCREMENT > 9223372036854775807)), JSON_ARRAY())
      FROM information_schema.TABLES t
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME AND c.EXTRA LIKE '%auto_increment%'
      WHERE t.AUTO_INCREMENT IS NOT NULL AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'auto_increment_increment', @@auto_increment_increment,
  'auto_increment_offset', @@auto_increment_offset,
  '_flags', (SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
      SELECT JSON_OBJECT('severity','info','code','AUTO_INCREMENT_CARRYOVER',
        'message','AUTO_INCREMENT counters are not migrated by MOLT Fetch; at Finalize create sequences or unique_rowid() defaults and set start values above these next_value figures re-read at cutover',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME))) f
      FROM information_schema.TABLES WHERE AUTO_INCREMENT IS NOT NULL
        AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
      UNION ALL
      SELECT JSON_OBJECT('severity','high','code','AUTO_INCREMENT_NEAR_LIMIT',
        'message','AUTO_INCREMENT above 80% of its type range; widen to INT8 during conversion',
        'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(t.TABLE_SCHEMA,'.',t.TABLE_NAME)))
      FROM information_schema.TABLES t
      JOIN information_schema.COLUMNS c ON c.TABLE_SCHEMA=t.TABLE_SCHEMA AND c.TABLE_NAME=t.TABLE_NAME AND c.EXTRA LIKE '%auto_increment%'
      WHERE t.AUTO_INCREMENT IS NOT NULL AND t.TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
        AND t.AUTO_INCREMENT > 0.8 * CASE
            WHEN c.DATA_TYPE='tinyint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 255, 127)
            WHEN c.DATA_TYPE='smallint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 65535, 32767)
            WHEN c.DATA_TYPE='mediumint' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 16777215, 8388607)
            WHEN c.DATA_TYPE='int' THEN IF(c.COLUMN_TYPE LIKE '%unsigned%', 4294967295, 2147483647)
            ELSE 9223372036854775807 END HAVING COUNT(*)>0
  ) x)
);

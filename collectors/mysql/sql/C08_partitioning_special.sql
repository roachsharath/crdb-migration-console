-- C08 partitioning and special table features. MySQL 5.7.22+ / 8.x.
SELECT JSON_OBJECT(
  'partitioned_tables', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'table', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME),
      'partition_method', partition_method, 'subpartition_method', subpartition_method,
      'partition_expression', partition_expression, 'partition_count', partition_count,
      'subpartition_count', subpartition_count, 'total_rows', total_rows)), JSON_ARRAY())
    FROM (SELECT TABLE_SCHEMA, TABLE_NAME, MAX(PARTITION_METHOD) partition_method,
                 MAX(SUBPARTITION_METHOD) subpartition_method, MAX(PARTITION_EXPRESSION) partition_expression,
                 COUNT(DISTINCT PARTITION_NAME) partition_count,
                 COUNT(DISTINCT SUBPARTITION_NAME) subpartition_count, SUM(TABLE_ROWS) total_rows
          FROM information_schema.PARTITIONS
          WHERE PARTITION_NAME IS NOT NULL
            AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY TABLE_SCHEMA, TABLE_NAME) p),
  'views', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'view', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME), 'check_option', CHECK_OPTION,
      'is_updatable', IS_UPDATABLE, 'security_type', SECURITY_TYPE,
      'definition_length', CHAR_LENGTH(VIEW_DEFINITION))), JSON_ARRAY())
    FROM information_schema.VIEWS
    WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'generated_columns', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'column', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME),
      'kind', CASE WHEN EXTRA LIKE '%STORED GENERATED%' THEN 'stored' ELSE 'virtual' END,
      'expression', LEFT(GENERATION_EXPRESSION, 500), 'data_type', COLUMN_TYPE)), JSON_ARRAY())
    FROM information_schema.COLUMNS
    WHERE EXTRA LIKE '%GENERATED%'
      AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'fulltext_spatial_tables', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
      'table', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME), 'index_type', INDEX_TYPE, 'index_count', n)), JSON_ARRAY())
    FROM (SELECT TABLE_SCHEMA, TABLE_NAME, INDEX_TYPE, COUNT(DISTINCT INDEX_NAME) n
          FROM information_schema.STATISTICS
          WHERE INDEX_TYPE IN ('FULLTEXT','SPATIAL')
            AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY TABLE_SCHEMA, TABLE_NAME, INDEX_TYPE) x),
  'row_formats', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('row_format', ROW_FORMAT, 'engine', ENGINE, 'tables', n)), JSON_ARRAY())
    FROM (SELECT ROW_FORMAT, ENGINE, COUNT(*) n FROM information_schema.TABLES
          WHERE TABLE_TYPE='BASE TABLE'
            AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY ROW_FORMAT, ENGINE) r),
  'compressed_tables', (
    SELECT COUNT(*) FROM information_schema.TABLES
    WHERE TABLE_TYPE='BASE TABLE' AND (ROW_FORMAT='Compressed' OR CREATE_OPTIONS LIKE '%COMPRESSION%')
      AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'tables_with_comments', (
    SELECT COUNT(*) FROM information_schema.TABLES
    WHERE TABLE_TYPE='BASE TABLE' AND TABLE_COMMENT <> ''
      AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'temporary_tables_note', 'session temp tables are not visible in the catalog; ask the app team',
  'innodb_file_per_table', @@innodb_file_per_table,
  '_flags', JSON_ARRAY()
);

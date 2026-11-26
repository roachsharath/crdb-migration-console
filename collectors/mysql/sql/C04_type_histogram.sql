-- C04 data type histogram across user schemas.
SELECT JSON_OBJECT(
  'total_columns', (SELECT COUNT(*) FROM information_schema.COLUMNS
                    WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'by_data_type', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('data_type', dt, 'columns', n, 'tables', t, 'unsigned_columns', u)), JSON_ARRAY())
      FROM (SELECT DATA_TYPE dt, COUNT(*) n, COUNT(DISTINCT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME)) t,
                   SUM(COLUMN_TYPE LIKE '%unsigned%') u
            FROM information_schema.COLUMNS
            WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY DATA_TYPE) g),
  'decimal_precision', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('precision', p, 'scale', s, 'columns', n)), JSON_ARRAY())
      FROM (SELECT NUMERIC_PRECISION p, NUMERIC_SCALE s, COUNT(*) n FROM information_schema.COLUMNS
            WHERE DATA_TYPE='decimal' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY NUMERIC_PRECISION, NUMERIC_SCALE) g),
  'datetime_precision', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('data_type', dt, 'fsp', f, 'columns', n)), JSON_ARRAY())
      FROM (SELECT DATA_TYPE dt, DATETIME_PRECISION f, COUNT(*) n FROM information_schema.COLUMNS
            WHERE DATA_TYPE IN ('datetime','timestamp','time') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY DATA_TYPE, DATETIME_PRECISION) g),
  'string_lengths', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('data_type', dt, 'bucket', b, 'columns', n)), JSON_ARRAY())
      FROM (SELECT DATA_TYPE dt,
                   CASE WHEN CHARACTER_MAXIMUM_LENGTH <= 255 THEN '<=255' WHEN CHARACTER_MAXIMUM_LENGTH <= 4000 THEN '256-4000' ELSE '>4000' END b,
                   COUNT(*) n
            FROM information_schema.COLUMNS
            WHERE DATA_TYPE IN ('char','varchar','binary','varbinary') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
            GROUP BY DATA_TYPE, b) g),
  'generated_columns', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('object', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME),
                          'kind', CASE WHEN EXTRA LIKE '%STORED%' THEN 'stored' ELSE 'virtual' END, 'data_type', DATA_TYPE)), JSON_ARRAY())
      FROM information_schema.COLUMNS
      WHERE EXTRA LIKE '%GENERATED%' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'enum_set_columns', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('object', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME),
                          'data_type', DATA_TYPE, 'values', LENGTH(COLUMN_TYPE) - LENGTH(REPLACE(COLUMN_TYPE, ',', '')) + 1)), JSON_ARRAY())
      FROM information_schema.COLUMNS
      WHERE DATA_TYPE IN ('enum','set') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema'))
);

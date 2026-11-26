-- C04 part "flags": MySQL-specific type constructs that need a CockroachDB decision.
SELECT COALESCE(JSON_ARRAYAGG(f), JSON_ARRAY()) FROM (
  SELECT JSON_OBJECT('severity','high','code','UNSIGNED_INT','message','UNSIGNED integers; CockroachDB has no unsigned types. Widen to next INT size or DECIMAL',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME))) f
  FROM information_schema.COLUMNS WHERE COLUMN_TYPE LIKE '%unsigned%' AND DATA_TYPE IN ('tinyint','smallint','mediumint','int','bigint')
    AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','high','code','SET_TYPE','message','SET columns are unsupported; convert to STRING[] or a join table',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE='set' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','ENUM_TYPE','message','ENUM columns become CockroachDB ENUM types (one CREATE TYPE per distinct value list) or STRING + CHECK',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE='enum' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','TINYINT1_BOOL','message','TINYINT(1) is usually a boolean; decide BOOL vs INT2 per column and align the application driver',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE COLUMN_TYPE LIKE 'tinyint(1)%' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','ZERO_DATE_DEFAULT','message','Zero-date defaults (0000-00-00) are invalid in CockroachDB; rewrite defaults and clean data before load',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE COLUMN_DEFAULT LIKE '0000-00-00%' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','ON_UPDATE_TIMESTAMP','message','ON UPDATE CURRENT_TIMESTAMP has no CockroachDB equivalent; use ON UPDATE now() (supported) or application logic',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE EXTRA LIKE '%on update%' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','YEAR_BIT_MEDIUMINT','message','YEAR, BIT and MEDIUMINT have no direct type; map to INT2/INT4, BIT(n) to BIT or BOOL',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE IN ('year','bit','mediumint') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','high','code','SPATIAL_TYPE','message','Spatial columns; CockroachDB supports GEOMETRY/GEOGRAPHY but MOLT Fetch does not move them. Plan a separate load',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE IN ('geometry','point','linestring','polygon','multipoint','multilinestring','multipolygon','geometrycollection','geomcollection')
    AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','low','code','FLOAT_DOUBLE','message','FLOAT/DOUBLE map to FLOAT4/FLOAT8; verify rounding-sensitive columns are not money',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE IN ('float','double') AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','low','code','JSON_COLUMNS','message','JSON columns map to JSONB; key order and duplicate keys are normalized, check application assumptions',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE DATA_TYPE='json' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
  UNION ALL
  SELECT JSON_OBJECT('severity','medium','code','GENERATED_COLUMNS','message','Generated columns need a MOLT transformations file or exclusion; virtual columns are computed in CockroachDB but expressions may differ',
    'count',COUNT(*),'objects',JSON_ARRAYAGG(CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',COLUMN_NAME)))
  FROM information_schema.COLUMNS WHERE EXTRA LIKE '%GENERATED%' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema') HAVING COUNT(*)>0
) x;

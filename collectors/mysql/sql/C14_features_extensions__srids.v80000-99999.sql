-- C14 part (8.0+): SRIDs used by geometry columns.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('table', CONCAT(TABLE_SCHEMA,'.',TABLE_NAME), 'column', COLUMN_NAME, 'srid', SRS_ID, 'geometry_type', GEOMETRY_TYPE_NAME)), JSON_ARRAY())
FROM information_schema.ST_GEOMETRY_COLUMNS
WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema');

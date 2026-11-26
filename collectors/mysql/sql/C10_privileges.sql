-- C10 privileges (information_schema only; mysql.user is an __opt_ part).
SELECT JSON_OBJECT(
  'column_privileges', (SELECT COUNT(*) FROM information_schema.COLUMN_PRIVILEGES
                         WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')),
  'table_privileges_per_grantee', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('grantee', GRANTEE, 'grants', n, 'tables', t)), JSON_ARRAY())
    FROM (SELECT GRANTEE, COUNT(*) n, COUNT(DISTINCT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME)) t
          FROM information_schema.TABLE_PRIVILEGES
          WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY GRANTEE) x),
  'schema_privileges_per_grantee', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('grantee', GRANTEE, 'schema', TABLE_SCHEMA, 'privileges', p)), JSON_ARRAY())
    FROM (SELECT GRANTEE, TABLE_SCHEMA, GROUP_CONCAT(PRIVILEGE_TYPE ORDER BY PRIVILEGE_TYPE) p
          FROM information_schema.SCHEMA_PRIVILEGES
          WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')
          GROUP BY GRANTEE, TABLE_SCHEMA) y),
  'global_privileges_of_interest', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('grantee', GRANTEE, 'privilege', PRIVILEGE_TYPE)), JSON_ARRAY())
    FROM information_schema.USER_PRIVILEGES
    WHERE PRIVILEGE_TYPE IN ('SUPER','REPLICATION SLAVE','REPLICATION CLIENT','FILE','PROCESS','BINLOG ADMIN','REPLICATION_SLAVE_ADMIN')),
  'distinct_grantees', (SELECT COUNT(DISTINCT GRANTEE) FROM information_schema.USER_PRIVILEGES),
  '_flags', (
    SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('severity','medium','code','COLUMN_PRIVILEGES',
      'message','Column-level privileges are not supported in CockroachDB; redesign as views or table grants','count', n)), JSON_ARRAY())
    FROM (SELECT COUNT(*) n FROM information_schema.COLUMN_PRIVILEGES
          WHERE TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')) f WHERE n > 0)
);

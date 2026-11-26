WITH roles AS (
  SELECT r.rolname AS role, r.rolsuper AS superuser, r.rolinherit AS inherit, r.rolcreaterole AS createrole, r.rolcreatedb AS createdb,
         r.rolcanlogin AS login, r.rolreplication AS replication, r.rolbypassrls AS bypassrls, r.rolconnlimit AS conn_limit,
         (SELECT coalesce(json_agg(g.rolname), '[]') FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid WHERE m.member = r.oid) AS member_of
  FROM pg_roles r WHERE r.rolname NOT LIKE 'pg\_%' AND r.rolname NOT IN ('rdsadmin','rdsrepladmin','rds_superuser','cloudsqladmin','azure_pg_admin','azuresu')
),
usr AS (SELECT oid, nspname FROM pg_namespace WHERE nspname NOT IN ('pg_catalog','information_schema') AND nspname NOT LIKE 'pg\_%'),
colpriv AS (
  SELECT table_schema || '.' || table_name || '.' || column_name AS object, grantee, privilege_type
  FROM information_schema.column_privileges cp
  WHERE table_schema IN (SELECT nspname FROM usr)
    AND grantee <> (SELECT pg_get_userbyid(c.relowner) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = cp.table_schema AND c.relname = cp.table_name)
    AND NOT EXISTS (SELECT 1 FROM information_schema.table_privileges tp WHERE tp.table_schema = cp.table_schema AND tp.table_name = cp.table_name AND tp.grantee = cp.grantee AND tp.privilege_type = cp.privilege_type)
),
owners AS (
  SELECT pg_get_userbyid(c.relowner) AS owner, count(*) AS relations
  FROM pg_class c WHERE c.relnamespace IN (SELECT oid FROM usr) AND c.relkind IN ('r','p','v','m','S','f') GROUP BY 1
),
schema_acl AS (
  SELECT n.nspname AS schema, pg_get_userbyid(n.nspowner) AS owner, coalesce(array_to_json(n.nspacl)::json, '[]'::json) AS acl
  FROM pg_namespace n WHERE n.oid IN (SELECT oid FROM usr)
),
defacl AS (SELECT count(*) AS n FROM pg_default_acl)
SELECT json_build_object(
  'roles', (SELECT coalesce(json_agg(r ORDER BY role), '[]') FROM roles r),
  'role_count', (SELECT count(*) FROM roles),
  'login_roles', (SELECT count(*) FROM roles WHERE login),
  'superuser_roles', (SELECT coalesce(json_agg(role), '[]') FROM roles WHERE superuser),
  'object_owners', (SELECT coalesce(json_agg(o ORDER BY relations DESC), '[]') FROM owners o),
  'schema_owners', (SELECT coalesce(json_agg(s), '[]') FROM schema_acl s),
  'default_privileges_count', (SELECT n FROM defacl),
  'column_privileges_count', (SELECT count(*) FROM colpriv),
  'column_privileges', (SELECT coalesce(json_agg(c), '[]') FROM (SELECT * FROM colpriv LIMIT 300) c),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'COLUMN_LEVEL_PRIVILEGES' AS code,
             'Column-level GRANTs are not supported in CockroachDB; use views or table-level grants' AS message,
             count(*) AS count, (SELECT json_agg(object) FROM (SELECT DISTINCT object FROM colpriv LIMIT 100) o) AS objects FROM colpriv HAVING count(*) > 0
      UNION ALL
      SELECT 'info', 'ROLES_NOT_IN_DUMP',
             'Roles and passwords are not carried by MOLT or pg_dump; recreate users and grants on the target in Prepare',
             count(*), json_agg(role) FROM roles WHERE login HAVING count(*) > 0
  ) f)
);

WITH u AS (SELECT username, options, member_of FROM [SHOW USERS]),
grants AS (
  SELECT grantee, count(*) AS table_grants, count(DISTINCT table_schema || '.' || table_name) AS tables
  FROM information_schema.role_table_grants WHERE table_catalog = current_database() AND grantee NOT IN ('admin','root','public') GROUP BY 1
),
dbgrants AS (SELECT grantee, privilege_type FROM [SHOW GRANTS ON DATABASE :"DB"] WHERE grantee NOT IN ('admin','root'))
SELECT json_build_object(
  'users', (SELECT coalesce(json_agg(json_build_object('username', username, 'options', options, 'member_of', member_of) ORDER BY username), '[]') FROM u),
  'user_count', (SELECT count(*) FROM u),
  'admin_members', (SELECT coalesce(json_agg(username), '[]') FROM u WHERE 'admin' = ANY(member_of) OR username = 'root'),
  'table_grants_by_role', (SELECT coalesce(json_agg(g ORDER BY table_grants DESC), '[]') FROM grants g),
  'database_grants', (SELECT coalesce(json_agg(d), '[]') FROM dbgrants d),
  'default_privileges', (SELECT coalesce(json_agg(json_build_object('role', role, 'for_all_roles', for_all_roles, 'object_type', object_type, 'grantee', grantee, 'privilege_type', privilege_type)), '[]') FROM crdb_internal.default_privileges WHERE database_name = current_database()),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'info' AS severity, 'USERS_NOT_IN_DATABASE_BACKUP' AS code,
             'SQL users, passwords and role options are carried only by a full-cluster BACKUP (or Cloud SQL user management), not by database-level BACKUP, IMPORT or LDR. Recreate in Prepare' AS message,
             count(*) AS count, json_agg(username) AS objects FROM u WHERE username NOT IN ('root','admin','public') HAVING count(*) > 0
  ) f)
);

-- C10_privileges: users, logins, roles, column-level and object grants. Login mapping part in C10__logins.sql (server scope).
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.database_principals WHERE type IN ('S','U','G','E','X','C','K') AND principal_id > 4 AND name NOT LIKE '##%') AS database_users,
  (SELECT (SELECT name, type_desc, authentication_type_desc, default_schema_name, create_date
           FROM sys.database_principals WHERE type IN ('S','U','G','E','X','C','K') AND principal_id > 4 AND name NOT LIKE '##%'
           FOR JSON PATH)) AS user_list,
  (SELECT COUNT(*) FROM sys.database_principals WHERE type = 'A') AS application_roles,
  (SELECT COUNT(*) FROM sys.database_principals WHERE type = 'R' AND is_fixed_role = 0 AND principal_id > 0) AS custom_roles,
  (SELECT (SELECT role_name = r.name, member = m.name
           FROM sys.database_role_members rm
           JOIN sys.database_principals r ON r.principal_id = rm.role_principal_id
           JOIN sys.database_principals m ON m.principal_id = rm.member_principal_id
           FOR JSON PATH)) AS role_memberships,
  (SELECT COUNT(*) FROM sys.database_principals WHERE authentication_type = 2) AS contained_users,
  (SELECT CASE WHEN EXISTS (SELECT 1 FROM sys.database_permissions p JOIN sys.database_principals u ON u.principal_id = p.grantee_principal_id
                            WHERE u.name = 'guest' AND p.permission_name = 'CONNECT' AND p.state = 'G') THEN 1 ELSE 0 END) AS guest_connect_enabled,
  (SELECT COUNT(*) FROM sys.database_permissions WHERE class = 1 AND minor_id > 0) AS column_level_permissions,
  (SELECT (SELECT grantee = pr.name, permission = p.permission_name, state = p.state_desc, class = p.class_desc, count = COUNT(*)
           FROM sys.database_permissions p JOIN sys.database_principals pr ON pr.principal_id = p.grantee_principal_id
           WHERE pr.name NOT IN ('public') OR p.class <> 0
           GROUP BY pr.name, p.permission_name, p.state_desc, p.class_desc
           ORDER BY pr.name, p.class_desc, p.permission_name FOR JSON PATH)) AS permission_summary,
  (SELECT (SELECT severity, code, message, count FROM (
     SELECT 'medium' AS severity, 'COLUMN_LEVEL_PERMISSIONS' AS code, 'CockroachDB has no column-level privileges; use views or application-level filtering' AS message,
            COUNT(*) AS count FROM sys.database_permissions WHERE class = 1 AND minor_id > 0 HAVING COUNT(*) > 0
     UNION ALL SELECT 'medium', 'APPLICATION_ROLES', 'Application roles have no equivalent; map to SQL users/roles', COUNT(*) FROM sys.database_principals WHERE type = 'A' HAVING COUNT(*) > 0
     UNION ALL SELECT 'low', 'WINDOWS_AUTH_PRINCIPALS', 'Windows/AD users and groups need SQL, cert or SSO identities on CockroachDB', COUNT(*) FROM sys.database_principals WHERE type IN ('U','G') HAVING COUNT(*) > 0
  ) f FOR JSON PATH)) AS _flags
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

-- C10 part "logins": user-to-login mapping and orphans. sys.server_principals is limited on Azure SQL DB; blanked on failure.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.database_principals dp LEFT JOIN sys.server_principals sp ON sp.sid = dp.sid
   WHERE dp.type IN ('S','U','G') AND dp.principal_id > 4 AND dp.authentication_type <> 2 AND sp.sid IS NULL AND dp.name NOT LIKE '##%') AS orphaned_users,
  (SELECT (SELECT db_user = dp.name, login = sp.name, login_type = sp.type_desc, sp.is_disabled
           FROM sys.database_principals dp LEFT JOIN sys.server_principals sp ON sp.sid = dp.sid
           WHERE dp.type IN ('S','U','G') AND dp.principal_id > 4 AND dp.name NOT LIKE '##%' FOR JSON PATH)) AS user_login_map,
  (SELECT (SELECT role_name = r.name, login = m.name
           FROM sys.server_role_members rm JOIN sys.server_principals r ON r.principal_id = rm.role_principal_id
           JOIN sys.server_principals m ON m.principal_id = rm.member_principal_id
           WHERE m.sid IN (SELECT sid FROM sys.database_principals) FOR JSON PATH)) AS server_roles_of_db_logins
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

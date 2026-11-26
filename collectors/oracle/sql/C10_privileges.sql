-- C10: users, roles, grants. fallback: ALL_ views give a partial picture only
WITH app AS (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB'))
SELECT JSON_OBJECT(
  'users' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('username' VALUE username, 'account_status' VALUE account_status,
      'profile' VALUE profile, 'default_tablespace' VALUE default_tablespace, 'authentication_type' VALUE authentication_type,
      'created' VALUE TO_CHAR(created, 'YYYY-MM-DD')) RETURNING CLOB)
     FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN', 'RDSSEC', 'RDS_DATAGUARD', 'RDSCRYPTO', 'OPS$RDSDB')),
  'user_count' VALUE (SELECT COUNT(*) FROM app),
  'role_count' VALUE (SELECT COUNT(*) FROM dba_roles WHERE oracle_maintained = 'N'),
  'roles' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('role' VALUE role, 'authentication_type' VALUE authentication_type) RETURNING CLOB)
     FROM dba_roles WHERE oracle_maintained = 'N'),
  'column_privilege_count' VALUE (SELECT COUNT(*) FROM dba_col_privs WHERE owner IN (SELECT username FROM app)),
  'table_privileges_by_grantee' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('grantee' VALUE grantee, 'privilege' VALUE privilege, 'count' VALUE cnt) RETURNING CLOB)
     FROM (SELECT grantee, privilege, COUNT(*) cnt FROM dba_tab_privs WHERE owner IN (SELECT username FROM app)
           GROUP BY grantee, privilege ORDER BY cnt DESC FETCH FIRST 100 ROWS ONLY)),
  'system_privileges' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('grantee' VALUE grantee, 'privilege' VALUE privilege, 'admin_option' VALUE admin_option) RETURNING CLOB)
     FROM dba_sys_privs WHERE grantee IN (SELECT username FROM app)),
  'role_grants' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('grantee' VALUE grantee, 'granted_role' VALUE granted_role, 'default_role' VALUE default_role) RETURNING CLOB)
     FROM dba_role_privs WHERE grantee IN (SELECT username FROM app)),
  'proxy_users' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('proxy' VALUE proxy, 'client' VALUE client, 'authentication' VALUE authentication) RETURNING CLOB)
     FROM dba_proxies),
  'profiles' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('profile' VALUE profile, 'resource' VALUE resource_name, 'limit' VALUE limit) RETURNING CLOB)
     FROM dba_profiles WHERE resource_type = 'PASSWORD' AND profile IN (SELECT DISTINCT profile FROM app a JOIN dba_users u ON u.username = a.username)),
  '_flags' VALUE JSON_ARRAY(
     JSON_OBJECT('severity' VALUE 'medium', 'code' VALUE 'COLUMN_PRIVILEGES', 'message' VALUE 'Column-level privileges are unsupported; use views or table grants',
       'count' VALUE (SELECT COUNT(*) FROM dba_col_privs WHERE owner IN (SELECT username FROM app))),
     JSON_OBJECT('severity' VALUE 'low', 'code' VALUE 'PROXY_USERS', 'message' VALUE 'Proxy authentication has no equivalent; map to roles',
       'count' VALUE (SELECT COUNT(*) FROM dba_proxies))
  ) RETURNING CLOB) AS section
FROM dual;

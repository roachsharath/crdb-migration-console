-- C10 opt part: accounts from mysql.user (needs SELECT ON mysql.*; skipped silently otherwise). No hashes.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT(
  'user', User, 'host', Host, 'plugin', plugin,
  'account_locked', account_locked, 'password_expired', password_expired)), JSON_ARRAY())
FROM mysql.user
WHERE User NOT IN ('mysql.sys','mysql.session','mysql.infoschema','rdsadmin','rdsrepladmin');

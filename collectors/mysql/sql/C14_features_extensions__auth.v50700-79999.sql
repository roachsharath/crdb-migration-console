-- C14 part (5.7): default authentication plugin.
SELECT JSON_OBJECT('default_authentication_plugin', @@default_authentication_plugin, 'old_passwords', @@old_passwords);

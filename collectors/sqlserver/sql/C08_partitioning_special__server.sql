-- C08 part "server": linked servers (server scope; fails on Azure SQL DB, blanked by the wrapper).
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.servers WHERE is_linked = 1) AS linked_servers,
  (SELECT (SELECT name, product, provider, data_source, is_remote_login_enabled, is_rpc_out_enabled
           FROM sys.servers WHERE is_linked = 1 FOR JSON PATH)) AS linked_server_list
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

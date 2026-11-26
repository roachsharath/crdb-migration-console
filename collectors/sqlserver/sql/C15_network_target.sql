-- C15_network_target: connectivity facts for the Prepare phase. target_tier is filled by the migrate skill from the Blueprint.
SET NOCOUNT ON;
SELECT
  @@SERVERNAME AS server_name,
  CAST(SERVERPROPERTY('MachineName') AS nvarchar(128)) AS machine_name,
  CAST(SERVERPROPERTY('InstanceName') AS nvarchar(128)) AS instance_name,
  CAST(SERVERPROPERTY('EngineEdition') AS int) AS engine_edition,
  CASE CAST(SERVERPROPERTY('EngineEdition') AS int) WHEN 5 THEN 'azure-sqldb' WHEN 8 THEN 'azure-mi'
       ELSE CASE WHEN DB_ID('rdsadmin') IS NOT NULL THEN 'rds' ELSE 'onprem-or-vm' END END AS hosting,
  (SELECT TOP 1 local_tcp_port FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS local_tcp_port,
  (SELECT TOP 1 local_net_address FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS local_net_address,
  (SELECT TOP 1 net_transport FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS net_transport,
  (SELECT TOP 1 protocol_type FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS protocol_type,
  (SELECT TOP 1 protocol_version FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS tds_version,
  (SELECT TOP 1 encrypt_option FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS encrypt_option,
  (SELECT TOP 1 auth_scheme FROM sys.dm_exec_connections WHERE session_id = @@SPID) AS auth_scheme,
  CAST(SERVERPROPERTY('IsHadrEnabled') AS int) AS is_hadr_enabled,
  (SELECT COUNT(*) FROM sys.availability_databases_cluster) AS ag_databases,
  (SELECT SUM(CAST(size AS bigint)) * 8192 FROM sys.database_files WHERE type_desc = 'ROWS') AS data_bytes_to_move,
  NULL AS target_tier,
  NULL AS target_region,
  NULL AS staging_bucket,
  'DMS/Striim/Qlik path: CockroachDB is the target as a PostgreSQL endpoint; source needs reachability from the replication instance' AS path_note
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

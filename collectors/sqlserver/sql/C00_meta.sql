-- C00_meta: server + database facts. Works on 2016+; Azure SQL DB returns NULL for os info.
SET NOCOUNT ON;
SELECT
  'sqlserver'                                                  AS engine,
  CAST(SERVERPROPERTY('ProductVersion') AS nvarchar(128))      AS version,
  CAST(SERVERPROPERTY('ProductLevel') AS nvarchar(128))        AS product_level,
  CAST(SERVERPROPERTY('Edition') AS nvarchar(128))             AS edition,
  CAST(SERVERPROPERTY('EngineEdition') AS int)                 AS engine_edition,
  CASE CAST(SERVERPROPERTY('EngineEdition') AS int)
       WHEN 5 THEN 'azure-sqldb' WHEN 8 THEN 'azure-mi'
       WHEN 9 THEN 'azure-edge'
       ELSE CASE WHEN DB_ID('rdsadmin') IS NOT NULL THEN 'rds' ELSE 'vanilla' END END AS flavor,
  CAST(SERVERPROPERTY('IsHadrEnabled') AS int)                 AS is_hadr_enabled,
  CAST(SERVERPROPERTY('IsClustered') AS int)                   AS is_clustered,
  CAST(SERVERPROPERTY('Collation') AS nvarchar(128))           AS server_collation,
  CAST(SERVERPROPERTY('InstanceName') AS nvarchar(128))        AS instance_name,
  CAST(SERVERPROPERTY('MachineName') AS nvarchar(128))         AS machine_name,
  DB_NAME()                                                    AS [database],
  ORIGINAL_LOGIN()                                             AS collected_by,
  IS_SRVROLEMEMBER('sysadmin')                                 AS is_sysadmin,
  (SELECT d.recovery_model_desc FROM sys.databases d WHERE d.database_id = DB_ID())            AS recovery_model,
  (SELECT d.compatibility_level FROM sys.databases d WHERE d.database_id = DB_ID())            AS compatibility_level,
  (SELECT d.collation_name FROM sys.databases d WHERE d.database_id = DB_ID())                 AS database_collation,
  (SELECT d.is_read_committed_snapshot_on FROM sys.databases d WHERE d.database_id = DB_ID())  AS is_rcsi_on,
  (SELECT d.snapshot_isolation_state_desc FROM sys.databases d WHERE d.database_id = DB_ID())  AS snapshot_isolation,
  (SELECT d.is_cdc_enabled FROM sys.databases d WHERE d.database_id = DB_ID())                 AS is_cdc_enabled,
  (SELECT d.is_broker_enabled FROM sys.databases d WHERE d.database_id = DB_ID())              AS is_broker_enabled,
  (SELECT d.containment_desc FROM sys.databases d WHERE d.database_id = DB_ID())               AS containment,
  (SELECT d.is_encrypted FROM sys.databases d WHERE d.database_id = DB_ID())                   AS is_tde_encrypted,
  CASE WHEN EXISTS (SELECT 1 FROM sys.change_tracking_databases WHERE database_id = DB_ID())
       THEN 1 ELSE 0 END                                       AS is_change_tracking_enabled,
  (SELECT SUM(CAST(size AS bigint)) * 8 / 1024 FROM sys.database_files WHERE type_desc = 'ROWS') AS data_mb,
  (SELECT SUM(CAST(size AS bigint)) * 8 / 1024 FROM sys.database_files WHERE type_desc = 'LOG')  AS log_mb,
  (SELECT COUNT(*) FROM sys.database_files WHERE type_desc = 'FILESTREAM')                       AS filestream_files,
  (SELECT (SELECT f.name, f.type_desc, size_mb = CAST(f.size AS bigint) * 8 / 1024,
                  max_size = f.max_size, growth = f.growth, is_percent_growth = f.is_percent_growth
           FROM sys.database_files f FOR JSON PATH))           AS files,
  -- sys.dm_os_sys_info needs VIEW SERVER STATE; NULL on Azure SQL DB without it
  (SELECT TOP 1 cpu_count FROM sys.dm_os_sys_info)             AS cpu_count,
  (SELECT TOP 1 physical_memory_kb / 1024 FROM sys.dm_os_sys_info) AS physical_memory_mb,
  (SELECT TOP 1 sqlserver_start_time FROM sys.dm_os_sys_info)  AS sqlserver_start_time,
  SYSUTCDATETIME()                                             AS collected_at_utc
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

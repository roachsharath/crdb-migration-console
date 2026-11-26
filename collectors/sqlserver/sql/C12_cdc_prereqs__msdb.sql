-- C12 part "msdb": backup cadence and SQL Agent. Needs read on msdb and VIEW SERVER STATE; absent on Azure SQL DB; blanked on failure.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM msdb.dbo.backupset WHERE database_name = DB_NAME() AND type = 'L' AND backup_finish_date >= DATEADD(HOUR, -24, GETDATE())) AS log_backups_last_24h,
  (SELECT MAX(backup_finish_date) FROM msdb.dbo.backupset WHERE database_name = DB_NAME() AND type = 'L') AS last_log_backup,
  (SELECT MAX(backup_finish_date) FROM msdb.dbo.backupset WHERE database_name = DB_NAME() AND type = 'D') AS last_full_backup,
  (SELECT SUM(backup_size) FROM msdb.dbo.backupset WHERE database_name = DB_NAME() AND type = 'L' AND backup_finish_date >= DATEADD(HOUR, -24, GETDATE())) AS log_bytes_last_24h,
  (SELECT (SELECT servicename, status_desc, startup_type_desc FROM sys.dm_server_services FOR JSON PATH)) AS services,
  (SELECT TOP 1 status_desc FROM sys.dm_server_services WHERE servicename LIKE 'SQL Server Agent%') AS agent_status
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

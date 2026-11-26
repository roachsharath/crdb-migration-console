-- C12 part "log": VLF count and active log. sys.dm_db_log_info needs 2016 SP2+ / 2017+; blanked otherwise.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(*) FROM sys.dm_db_log_info(DB_ID())) AS vlf_count,
  (SELECT COUNT(*) FROM sys.dm_db_log_info(DB_ID()) WHERE vlf_active = 1) AS active_vlfs,
  (SELECT SUM(vlf_size_mb) FROM sys.dm_db_log_info(DB_ID()) WHERE vlf_active = 1) AS active_log_mb,
  (SELECT recovery_model, log_truncation_holdup_reason, total_log_size_mb, active_log_size_mb, log_backup_time, log_since_last_log_backup_mb
   FROM sys.dm_db_log_stats(DB_ID()) FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) AS log_stats
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

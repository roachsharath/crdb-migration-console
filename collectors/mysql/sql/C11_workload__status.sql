-- C11 part: global status counters relevant to sizing and write rate (since Uptime).
SELECT JSON_OBJECTAGG(VARIABLE_NAME, CAST(VARIABLE_VALUE AS UNSIGNED))
FROM performance_schema.global_status
WHERE VARIABLE_NAME IN (
  'Uptime','Questions','Com_select','Com_insert','Com_update','Com_delete','Com_commit','Com_rollback',
  'Com_insert_select','Com_replace','Innodb_rows_read','Innodb_rows_inserted','Innodb_rows_updated','Innodb_rows_deleted',
  'Threads_connected','Threads_running','Max_used_connections','Connections','Aborted_connects',
  'Innodb_data_written','Innodb_data_read','Innodb_os_log_written','Innodb_log_writes','Innodb_buffer_pool_read_requests',
  'Innodb_buffer_pool_reads','Innodb_row_lock_waits','Innodb_row_lock_time','Innodb_row_lock_time_max','Innodb_deadlocks',
  'Bytes_sent','Bytes_received','Created_tmp_disk_tables','Select_full_join','Select_scan','Slow_queries','Sort_merge_passes',
  'Table_locks_waited','Handler_read_rnd_next','Binlog_cache_disk_use');

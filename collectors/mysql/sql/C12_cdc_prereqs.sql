-- C12 CDC prerequisites for MOLT Replicator (mylogical) / binlog-based replication. Version-specific vars are parts.
SELECT JSON_OBJECT(
  'log_bin', @@log_bin,
  'binlog_format', @@binlog_format,
  'binlog_row_image', @@binlog_row_image,
  'gtid_mode', @@gtid_mode,
  'enforce_gtid_consistency', @@enforce_gtid_consistency,
  'gtid_executed', @@global.gtid_executed,
  'server_id', @@server_id,
  'server_uuid', @@server_uuid,
  'binlog_checksum', @@binlog_checksum,
  'sync_binlog', @@sync_binlog,
  'innodb_flush_log_at_trx_commit', @@innodb_flush_log_at_trx_commit,
  'read_only', @@read_only,
  'super_read_only', @@super_read_only,
  'binlog_rows_query_log_events', @@binlog_rows_query_log_events,
  'max_binlog_size', @@max_binlog_size,
  'binlog_cache_size', @@binlog_cache_size,
  'log_bin_basename', @@log_bin_basename,
  'binlog_status_note', 'wrapper captures SHOW MASTER STATUS / SHOW BINARY LOG STATUS as part binlog_status',
  '_flags', JSON_ARRAY_APPEND(JSON_ARRAY(), '$', JSON_OBJECT('severity', 'info', 'code', 'CDC_CHECKLIST',
     'message', 'Replicator needs log_bin=ON, binlog_format=ROW, binlog_row_image=FULL, gtid_mode=ON, enforce_gtid_consistency=ON and binlog retention longer than the initial load'))
);

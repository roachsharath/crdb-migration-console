WITH st AS (
  SELECT variable, value FROM crdb_internal.cluster_settings
  WHERE variable IN ('kv.rangefeed.enabled','kv.closed_timestamp.target_duration','kv.closed_timestamp.side_transport_interval','changefeed.min_highwater_advance','changefeed.aggregator.flush_jitter',
                     'kv.protectedts.max_bytes','kv.protectedts.max_spans','changefeed.protect_timestamp_interval','cluster.preserve_downgrade_option','version','kv.bulk_io_write.max_rate',
                     'kv.snapshot_rebalance.max_rate','sql.defaults.experimental_enable_unique_without_index_constraints.enabled','physical_replication.enabled','physical_cluster_replication.enabled','logical_replication.consumer.mode','bulkio.backup.file_size','bulkio.restore.use_simple_import_spans')
    AND NOT sensitive
),
cf AS (SELECT job_id, status, running_status, created, high_water_timestamp, sink_uri, full_table_names, format FROM [SHOW CHANGEFEED JOBS]),
jobs AS (
  SELECT job_type, status, count(*) AS n FROM crdb_internal.jobs
  WHERE job_type IN ('CHANGEFEED','BACKUP','RESTORE','IMPORT','SCHEMA CHANGE','ROW LEVEL TTL','LOGICAL REPLICATION','REPLICATION STREAM PRODUCER','REPLICATION STREAM INGESTION','NEW SCHEMA CHANGE','AUTO CREATE STATS')
    AND (status IN ('running','paused','pending') OR created > now() - INTERVAL '7 days') GROUP BY 1,2
),
sched AS (SELECT label, schedule_status, recurrence, next_run, command FROM [SHOW SCHEDULES] WHERE command::STRING ~* 'BACKUP|CHANGEFEED'),
pts AS (SELECT count(*) AS n FROM crdb_internal.kv_protected_ts_records)
SELECT json_build_object(
  'settings', (SELECT coalesce(json_object_agg(variable, value), '{}') FROM st),
  'rangefeed_enabled', (SELECT value = 'true' FROM crdb_internal.cluster_settings WHERE variable = 'kv.rangefeed.enabled'),
  'changefeeds', (SELECT coalesce(json_agg(json_build_object('job_id', job_id, 'status', status, 'running_status', running_status, 'created', created, 'format', format, 'tables', full_table_names,
                     'sink_scheme', split_part(sink_uri, ':', 1), 'high_water_age_seconds', round(EXTRACT(EPOCH FROM (now() - crdb_internal.approximate_timestamp(high_water_timestamp)::TIMESTAMPTZ))::NUMERIC, 1)) ORDER BY created DESC), '[]') FROM cf),
  'changefeed_count', (SELECT count(*) FROM cf),
  'recent_or_active_jobs', (SELECT coalesce(json_agg(j ORDER BY job_type, status), '[]') FROM jobs j),
  'backup_and_changefeed_schedules', (SELECT coalesce(json_agg(json_build_object('label', label, 'status', schedule_status, 'recurrence', recurrence, 'next_run', next_run, 'command', left(regexp_replace(command::STRING, '(AWS_SECRET_ACCESS_KEY|SECRET|TOKEN|PASSWORD)=[^&''"\s]+', '\1=***', 'gi'), 300))), '[]') FROM sched),
  'protected_timestamp_records', (SELECT n FROM pts),
  'last_full_backup', (SELECT max(finished) FROM crdb_internal.jobs WHERE job_type = 'BACKUP' AND status = 'succeeded'),
  'paths', json_build_object(
      'backup_restore', 'Any tier that accepts self-managed backups; target must be same or next major version',
      'physical_cluster_replication', 'Self-hosted (virtualized) or Cloud Advanced to Advanced; needs kv.rangefeed.enabled',
      'logical_data_replication', 'Self-hosted v24.3+, tables without sequences/triggers/UDF dependencies; needs kv.rangefeed.enabled',
      'changefeed_to_target', 'Any tier; CREATE CHANGEFEED with a webhook/Kafka sink consumed by MOLT Replicator or custom applier',
      'export_import', 'Any tier; offline; loses sequences, TTL, zone configs, users'),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'RANGEFEED_DISABLED' AS code,
             'kv.rangefeed.enabled is false; changefeeds, LDR and PCR all require it. Enabling it is online but adds CPU' AS message,
             1 AS count, NULL::json AS objects WHERE (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'kv.rangefeed.enabled') <> 'true'
      UNION ALL
      SELECT 'high', 'CLUSTER_VERSION_FINALIZATION_PENDING',
             'cluster.preserve_downgrade_option is set or the cluster version lags the binary; finalize the upgrade before BACKUP so the target can RESTORE it',
             1, NULL WHERE (SELECT value FROM crdb_internal.cluster_settings WHERE variable = 'cluster.preserve_downgrade_option') <> ''
      UNION ALL
      SELECT 'medium', 'EXISTING_CHANGEFEEDS',
             'Changefeeds already running; each must be re-created on the target after cutover with a matching cursor, and their sinks may need duplicate handling during the switch',
             count(*), json_agg(job_id::TEXT) FROM cf WHERE status IN ('running','paused') HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'MANY_PROTECTED_TIMESTAMPS',
             'Many protected timestamp records (paused changefeeds, long backups); garbage collection is held back and BACKUP AS OF SYSTEM TIME windows are affected',
             n, NULL FROM pts WHERE n > 20
  ) f)
);

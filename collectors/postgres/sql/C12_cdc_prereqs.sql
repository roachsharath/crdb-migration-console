WITH st AS (
  SELECT name, setting FROM pg_settings
  WHERE name IN ('wal_level','max_replication_slots','max_wal_senders','max_logical_replication_workers','max_worker_processes',
                 'wal_keep_size','wal_keep_segments','max_slot_wal_keep_size','wal_sender_timeout','track_commit_timestamp',
                 'archive_mode','hot_standby','synchronous_commit','logical_decoding_work_mem','wal_receiver_status_interval',
                 'max_sync_workers_per_subscription','rds.logical_replication','cloudsql.logical_decoding','azure.replication_support')
     OR name LIKE 'rds.%' OR name LIKE 'aurora.%'
),
slots AS (SELECT to_jsonb(s) AS j FROM pg_replication_slots s),
slot_rows AS (
  SELECT j->>'slot_name' AS slot_name, j->>'plugin' AS plugin, j->>'slot_type' AS slot_type, j->>'database' AS database,
         (j->>'active')::bool AS active, j->>'wal_status' AS wal_status, (j->>'temporary')::bool AS temporary,
         CASE WHEN pg_is_in_recovery() OR (j->>'restart_lsn') IS NULL THEN NULL
              ELSE pg_wal_lsn_diff(pg_current_wal_lsn(), (j->>'restart_lsn')::pg_lsn) END AS retained_wal_bytes
  FROM slots
),
pubs AS (
  SELECT p.pubname, p.puballtables, p.pubinsert, p.pubupdate, p.pubdelete, p.pubtruncate,
         (SELECT count(*) FROM pg_publication_tables t WHERE t.pubname = p.pubname) AS tables
  FROM pg_publication p
),
ri AS (
  SELECT n.nspname || '.' || c.relname AS object, c.relreplident AS ri,
         EXISTS (SELECT 1 FROM pg_constraint k WHERE k.conrelid = c.oid AND k.contype = 'p') AS has_pk
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
  WHERE c.relkind IN ('r','p') AND NOT c.relispartition AND n.nspname NOT IN ('pg_catalog','information_schema') AND n.nspname NOT LIKE 'pg\_%'
),
not_repl AS (SELECT object FROM ri WHERE ri = 'n' OR (ri = 'd' AND NOT has_pk))
SELECT json_build_object(
  'settings', (SELECT coalesce(json_object_agg(name, setting), '{}') FROM st),
  'wal_level_logical', current_setting('wal_level') = 'logical',
  'in_recovery', pg_is_in_recovery(),
  'current_role_has_replication', (SELECT rolreplication FROM pg_roles WHERE rolname = current_user),
  'current_role_is_superuser', (SELECT rolsuper FROM pg_roles WHERE rolname = current_user),
  'replication_slots', (SELECT coalesce(json_agg(s), '[]') FROM slot_rows s),
  'slots_used', (SELECT count(*) FROM slot_rows),
  'slots_free', current_setting('max_replication_slots')::int - (SELECT count(*) FROM slot_rows),
  'publications', (SELECT coalesce(json_agg(p), '[]') FROM pubs p),
  'subscriptions_count', (SELECT count(*) FROM pg_subscription),
  'replica_identity_counts', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT CASE ri WHEN 'd' THEN 'default' WHEN 'n' THEN 'nothing' WHEN 'f' THEN 'full' WHEN 'i' THEN 'index' END AS replica_identity, count(*) AS tables FROM ri GROUP BY 1) x),
  'tables_update_delete_not_replicable', (SELECT coalesce(json_agg(object), '[]') FROM not_repl),
  'wal_senders_active', (SELECT count(*) FROM pg_stat_replication),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'high' AS severity, 'WAL_LEVEL_NOT_LOGICAL' AS code,
             'wal_level is not logical; MOLT Replicator (pglogical mode) cannot stream changes until it is set (restart required; on RDS/Aurora set rds.logical_replication=1)' AS message,
             1 AS count, NULL::json AS objects WHERE current_setting('wal_level') <> 'logical'
      UNION ALL
      SELECT 'high', 'UPDATES_DELETES_NOT_REPLICABLE',
             'Tables with no PK and default replica identity, or REPLICA IDENTITY NOTHING; logical decoding cannot emit UPDATE/DELETE for them',
             count(*), json_agg(object) FROM not_repl HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'NO_FREE_REPLICATION_SLOTS',
             'All replication slots are in use; raise max_replication_slots before starting Replicator',
             1, NULL WHERE current_setting('max_replication_slots')::int - (SELECT count(*) FROM slot_rows) < 1
      UNION ALL
      SELECT 'medium', 'INACTIVE_SLOTS_RETAINING_WAL',
             'Inactive replication slots retaining WAL; they will fill the disk during a long migration',
             count(*), json_agg(slot_name) FROM slot_rows WHERE NOT active HAVING count(*) > 0
      UNION ALL
      SELECT 'medium', 'COLLECTED_FROM_REPLICA',
             'Collector ran on a standby; logical replication must be configured on the primary (or PG16+ standby with logical decoding)',
             1, NULL WHERE pg_is_in_recovery()
  ) f)
);

-- C12 part (8.0.26+): replica terminology.
SELECT JSON_OBJECT('log_replica_updates', @@log_replica_updates, 'replica_parallel_workers', @@replica_parallel_workers);

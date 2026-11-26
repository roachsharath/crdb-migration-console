-- C12 part (5.7 to 8.0.25): legacy terminology.
SELECT JSON_OBJECT('log_slave_updates', @@log_slave_updates, 'slave_parallel_workers', @@slave_parallel_workers);

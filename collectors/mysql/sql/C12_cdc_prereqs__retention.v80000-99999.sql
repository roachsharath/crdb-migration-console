-- C12 part (8.0+): binlog retention.
SELECT JSON_OBJECT('binlog_expire_logs_seconds', @@binlog_expire_logs_seconds,
                   'binlog_expire_logs_days_equivalent', ROUND(@@binlog_expire_logs_seconds/86400, 2),
                   'binlog_transaction_dependency_tracking_note', 'not required by Replicator');

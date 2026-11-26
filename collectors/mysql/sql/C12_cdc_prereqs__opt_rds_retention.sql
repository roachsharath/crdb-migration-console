-- C12 part (RDS/Aurora only; fails elsewhere and is skipped): binlog retention hours set via mysql.rds_set_configuration.
SELECT JSON_OBJECT('rds_binlog_retention_hours', (SELECT value FROM mysql.rds_configuration WHERE name='binlog retention hours'));

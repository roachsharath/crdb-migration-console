-- C12 part (8.0.14+): binlog row metadata (FULL helps schema-aware consumers).
SELECT JSON_OBJECT('binlog_row_metadata', @@binlog_row_metadata, 'binlog_row_value_options', @@binlog_row_value_options);

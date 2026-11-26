-- C00 meta part: Aurora-only. Fails (and is skipped) on non-Aurora servers.
SELECT JSON_OBJECT('aurora_version', AURORA_VERSION(), 'aurora_server_id', @@aurora_server_id);

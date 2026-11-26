-- C15 network and connection settings; target tier is filled in by the migrate skill from the Blueprint.
SELECT JSON_OBJECT(
  'hostname', @@hostname,
  'port', @@port,
  'bind_address', @@bind_address,
  'require_secure_transport', @@require_secure_transport,
  'tls_version', @@tls_version,
  'max_allowed_packet', @@max_allowed_packet,
  'wait_timeout', @@wait_timeout,
  'interactive_timeout', @@interactive_timeout,
  'net_read_timeout', @@net_read_timeout,
  'net_write_timeout', @@net_write_timeout,
  'max_connections', @@max_connections,
  'connection_encrypted_now', (SELECT VARIABLE_VALUE FROM performance_schema.session_status WHERE VARIABLE_NAME='Ssl_cipher'),
  'target', JSON_OBJECT('tier', NULL, 'reachability', NULL, 'staging_bucket', NULL, 'private_connectivity', NULL),
  '_flags', JSON_ARRAY()
);

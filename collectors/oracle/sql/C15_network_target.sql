-- C15: connectivity facts for the Prepare phase. target_tier is filled in later by the migrate skill.
SELECT JSON_OBJECT(
  'host_name' VALUE (SELECT host_name FROM v$instance),
  'instance_name' VALUE (SELECT instance_name FROM v$instance),
  'instance_count' VALUE (SELECT COUNT(*) FROM gv$instance),
  'db_name' VALUE (SELECT name FROM v$database),
  'db_unique_name' VALUE (SELECT db_unique_name FROM v$database),
  'container' VALUE SYS_CONTEXT('USERENV', 'CON_NAME'),
  'service_names_param' VALUE (SELECT value FROM v$parameter WHERE name = 'service_names'),
  'local_listener' VALUE (SELECT value FROM v$parameter WHERE name = 'local_listener'),
  'services' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('name' VALUE name, 'network_name' VALUE network_name, 'pdb' VALUE pdb) RETURNING CLOB)
     FROM v$services),
  'session_protocol' VALUE SYS_CONTEXT('USERENV', 'NETWORK_PROTOCOL'),
  'session_server_host' VALUE SYS_CONTEXT('USERENV', 'SERVER_HOST'),
  'session_ip' VALUE SYS_CONTEXT('USERENV', 'IP_ADDRESS'),
  'encryption_hint' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('sid' VALUE sid, 'network_service_banner' VALUE network_service_banner) RETURNING CLOB)
     FROM v$session_connect_info WHERE sid = SYS_CONTEXT('USERENV', 'SID') AND (network_service_banner LIKE '%Encryption%' OR network_service_banner LIKE '%Crypto%')),
  'wallet' VALUE (SELECT JSON_ARRAYAGG(JSON_OBJECT('type' VALUE wrl_type, 'status' VALUE status, 'wallet_type' VALUE wallet_type) RETURNING CLOB)
     FROM v$encryption_wallet),
  'timezone' VALUE JSON_OBJECT('db' VALUE DBTIMEZONE, 'session' VALUE SESSIONTIMEZONE),
  'target_tier' VALUE NULL,
  'target_notes' VALUE 'Filled by /migrate prepare: selfhosted | advanced | standard | basic; staging bucket required for Cloud targets'
  RETURNING CLOB) AS section
FROM dual;

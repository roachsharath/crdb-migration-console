SELECT json_build_object(
  'count', count(*),
  'triggers', coalesce(json_agg(json_build_object('object', schema_name || '.' || table_name, 'trigger_name', trigger_name,
                 'timing', substring(create_statement FROM '(BEFORE|AFTER|INSTEAD OF)'), 'events', substring(create_statement FROM '(?:BEFORE|AFTER|INSTEAD OF) ([A-Z ]+?) ON'),
                 'level', substring(create_statement FROM 'FOR EACH (ROW|STATEMENT)')) ORDER BY schema_name, table_name, trigger_name), '[]'),
  '_flags', (SELECT coalesce(json_agg(f), '[]') FROM (
      SELECT 'medium' AS severity, 'TRIGGERS_PRESENT' AS code,
             'Triggers exist; LDR does not replicate tables with triggers and IMPORT INTO fires no triggers. Disable during load, re-enable in Finalize' AS message,
             count(*) AS count, json_agg(schema_name || '.' || table_name || ' (' || trigger_name || ')') AS objects
      FROM crdb_internal.create_trigger_statements WHERE database_name = current_database() HAVING count(*) > 0
  ) f)
) FROM crdb_internal.create_trigger_statements WHERE database_name = current_database();

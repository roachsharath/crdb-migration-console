SELECT json_build_object(
  'count', count(*),
  'total_lines', coalesce(sum(array_length(string_to_array(create_statement, e'\n'), 1)), 0),
  'procedures', coalesce(json_agg(json_build_object('object', schema_name || '.' || procedure_name, 'language', upper(substring(create_statement FROM 'LANGUAGE (\w+)')),
                 'lines', array_length(string_to_array(create_statement, e'\n'), 1), 'has_txn_control', create_statement ~* '\b(COMMIT|ROLLBACK)\b') ORDER BY schema_name, procedure_name), '[]')
) FROM crdb_internal.create_procedure_statements WHERE database_name = current_database();

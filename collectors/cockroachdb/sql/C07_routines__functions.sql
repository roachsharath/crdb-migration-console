SELECT json_build_object(
  'count', count(*),
  'total_lines', coalesce(sum(array_length(string_to_array(create_statement, e'\n'), 1)), 0),
  'by_language', (SELECT coalesce(json_agg(x), '[]') FROM (SELECT coalesce(upper(substring(f2.create_statement FROM 'LANGUAGE (\w+)')), 'UNKNOWN') AS language, count(*) AS n FROM crdb_internal.create_function_statements f2 WHERE f2.database_name = current_database() GROUP BY 1) x),
  'functions', coalesce(json_agg(json_build_object('object', schema_name || '.' || function_name, 'language', upper(substring(create_statement FROM 'LANGUAGE (\w+)')),
                 'lines', array_length(string_to_array(create_statement, e'\n'), 1), 'volatility', substring(create_statement FROM '(IMMUTABLE|STABLE|VOLATILE)'),
                 'returns_trigger', create_statement ~* 'RETURNS TRIGGER') ORDER BY schema_name, function_name), '[]')
) FROM crdb_internal.create_function_statements WHERE database_name = current_database();

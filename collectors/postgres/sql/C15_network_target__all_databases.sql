SELECT coalesce(json_agg(json_build_object('database', datname, 'bytes', pg_database_size(datname), 'encoding', pg_encoding_to_char(encoding), 'collate', datcollate, 'allow_conn', datallowconn) ORDER BY pg_database_size(datname) DESC), '[]')
FROM pg_database WHERE NOT datistemplate;

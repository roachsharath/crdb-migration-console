SELECT json_build_object(
  'user_defined_types', (SELECT count(*) FROM crdb_internal.create_type_statements WHERE database_name = current_database()),
  'note', 'Functions, procedures and triggers are in the parts; each is carried by BACKUP/RESTORE and PCR, must be re-created for EXPORT/IMPORT, and blocks LDR on the tables that reference them'
);

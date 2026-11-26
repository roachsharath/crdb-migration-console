SELECT json_build_object(
  'large_object_count', (SELECT count(*) FROM pg_largeobject_metadata),
  'large_object_bytes', (SELECT coalesce(sum(octet_length(data)), 0) FROM pg_largeobject)
);

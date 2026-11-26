-- C08 part (8.0+): general tablespaces in use by user tables.
SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('tablespace', name, 'tables', n)), JSON_ARRAY())
FROM (SELECT ts.NAME name, COUNT(*) n
      FROM information_schema.INNODB_TABLESPACES ts
      JOIN information_schema.INNODB_TABLES t ON t.SPACE = ts.SPACE
      WHERE ts.SPACE_TYPE = 'General'
      GROUP BY ts.NAME) x;

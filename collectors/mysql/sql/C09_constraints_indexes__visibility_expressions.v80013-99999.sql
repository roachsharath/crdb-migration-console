-- C09 part (8.0.13+): invisible indexes and functional (expression) index parts.
SELECT JSON_OBJECT(
  'invisible_indexes', (SELECT COALESCE(JSON_ARRAYAGG(idx), JSON_ARRAY()) FROM (
      SELECT DISTINCT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME) idx FROM information_schema.STATISTICS
      WHERE IS_VISIBLE='NO' AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')) a),
  'expression_indexes', (SELECT COALESCE(JSON_ARRAYAGG(JSON_OBJECT('index', idx, 'expression', LEFT(EXPRESSION,300))), JSON_ARRAY()) FROM (
      SELECT CONCAT(TABLE_SCHEMA,'.',TABLE_NAME,'.',INDEX_NAME) idx, EXPRESSION FROM information_schema.STATISTICS
      WHERE EXPRESSION IS NOT NULL AND TABLE_SCHEMA NOT IN ('mysql','sys','performance_schema','information_schema')) b));

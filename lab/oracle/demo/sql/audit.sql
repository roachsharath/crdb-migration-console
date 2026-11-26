-- AUDIT: an append-only event log WITHOUT a primary key (common in Oracle estates), plus an archive table.
CREATE TABLE audit_events (
  event_time   TIMESTAMP DEFAULT SYSTIMESTAMP NOT NULL,
  actor        VARCHAR2(40) NOT NULL,
  action       VARCHAR2(30) NOT NULL,
  object_name  VARCHAR2(60),
  detail       VARCHAR2(400));
CREATE TABLE audit_archive (
  archive_id   NUMBER(12) PRIMARY KEY,
  archived_on  DATE NOT NULL,
  events       NUMBER(10) NOT NULL);
INSERT /*+ APPEND */ INTO audit_events
SELECT TIMESTAMP '2025-01-01 00:00:00' + NUMTODSINTERVAL(MOD(id * 7919, 26000000), 'SECOND'), 'user' || MOD(id, 500),
       DECODE(MOD(id, 4), 0, 'LOGIN', 1, 'UPDATE', 2, 'EXPORT', 'DELETE'), 'OBJECT_' || MOD(id, 300), 'Event detail ' || id
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 1000 * &scale_k;
COMMIT;
INSERT INTO audit_archive SELECT n, DATE '2024-01-01' + n, 1000 + n FROM gen1k WHERE n <= 300;
COMMIT;

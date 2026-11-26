-- Row generator used by every schema script: GEN1K has 1,000 rows (n = 1..1000).
-- Cross joins of it give millions of rows set-based, without PL/SQL loops.
CREATE OR REPLACE VIEW gen1k AS SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 1000;

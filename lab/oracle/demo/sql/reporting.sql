-- REPORTING: daily summaries, a materialized view (leftover), and a reporting view with Oracle idioms.
CREATE TABLE daily_summary (
  day          DATE NOT NULL,
  region       VARCHAR2(10) NOT NULL,
  orders       NUMBER(10) NOT NULL,
  revenue      NUMBER(14,2) NOT NULL,
  payments     NUMBER(10) NOT NULL,
  CONSTRAINT daily_summary_pk PRIMARY KEY (day, region));
INSERT INTO daily_summary
SELECT CASE WHEN id <= 3000 THEN DATE '2024-01-01' + TRUNC((id - 1) / 4)       -- 2024-01-01 onward
            ELSE DATE '2023-12-31' - TRUNC((id - 3001) / 4) END,                 -- older history, back to 2017-11
       DECODE(MOD(id, 4), 0, 'us-east', 1, 'us-west', 2, 'eu-west', 'ap-south'),
       1000 + MOD(id * 7, 500), ROUND(50000 + MOD(id * 7919, 900000) / 10, 2), 900 + MOD(id * 11, 400)
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 200 * LEAST(&scale_k, 60);
COMMIT;
CREATE MATERIALIZED VIEW mv_monthly_revenue BUILD IMMEDIATE REFRESH COMPLETE ON DEMAND AS
  SELECT TRUNC(day, 'MM') AS month, region, SUM(revenue) AS revenue, SUM(orders) AS orders FROM daily_summary GROUP BY TRUNC(day, 'MM'), region;
CREATE OR REPLACE VIEW v_region_kpi AS
  SELECT region, TO_CHAR(TRUNC(day, 'MM'), 'YYYY-MM') AS month, SUM(revenue) AS revenue,
         ROUND(SUM(revenue) / NULLIF(SUM(orders), 0), 2) AS avg_order, DECODE(region, 'eu-west', 'EMEA', 'ap-south', 'APAC', 'AMER') AS geo
  FROM daily_summary GROUP BY region, TRUNC(day, 'MM');

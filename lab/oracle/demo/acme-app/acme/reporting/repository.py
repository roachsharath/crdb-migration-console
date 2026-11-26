"""Reporting (schema ACME_REPORTING)."""
from acme.db import one, rows


def kpis(conn):
    return rows(conn, "SELECT region, month, revenue, avg_order, geo FROM v_region_kpi WHERE month LIKE '2024%' ORDER BY region, month")


def refresh(conn):
    with conn.cursor() as cur:
        cur.execute("BEGIN DBMS_MVIEW.REFRESH('MV_MONTHLY_REVENUE'); END;")


def monthly(conn):
    return rows(conn, "SELECT TO_CHAR(month, 'YYYY-MM') AS month, region, revenue FROM mv_monthly_revenue ORDER BY month, region")


def revenue_pivot(conn):
    return rows(conn, "SELECT * FROM (SELECT region, TO_CHAR(day, 'YYYY') AS yr, revenue FROM daily_summary) "
                      "PIVOT (SUM(revenue) FOR region IN ('us-east' AS us_east, 'us-west' AS us_west, 'eu-west' AS eu_west, 'ap-south' AS ap_south)) ORDER BY yr")


def running_total(conn):
    return rows(conn, "SELECT day, region, SUM(revenue) OVER (PARTITION BY region ORDER BY day) AS running FROM daily_summary "
                      "WHERE day < DATE '2024-02-01' ORDER BY region, day")


def export_xml(conn):
    return one(conn, "SELECT DBMS_XMLGEN.GETXML('SELECT region, revenue FROM daily_summary WHERE day = DATE ''2024-01-01''') FROM DUAL")

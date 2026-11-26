"""Nightly revenue report (cron)."""
import oracledb

SQL_REGION_TOTALS = """
    SELECT region, COUNT(*) AS orders, SUM(amount) AS revenue
    FROM orders
    GROUP BY region
    ORDER BY region
"""

SQL_TOP_CUSTOMERS = """
    SELECT * FROM (
        SELECT c.customer_id, c.full_name, SUM(o.amount) AS spent
        FROM customers c JOIN orders o ON o.customer_id = c.customer_id
        GROUP BY c.customer_id, c.full_name
        ORDER BY spent DESC, c.customer_id
    ) WHERE ROWNUM <= :n
"""

SQL_YEARLY = "SELECT EXTRACT(YEAR FROM order_date) AS yr, COUNT(*) AS n FROM orders GROUP BY EXTRACT(YEAR FROM order_date) ORDER BY 1"


def run(dsn):
    with oracledb.connect(dsn=dsn) as conn:
        cur = conn.cursor()
        cur.execute(SQL_REGION_TOTALS)
        cur.execute(SQL_TOP_CUSTOMERS, n=10)
        cur.execute(SQL_YEARLY)
        cur.execute("INSERT INTO audit_log (logged_at, actor, action, detail) VALUES (SYSTIMESTAMP, USER, 'REPORT', 'nightly')")
        conn.commit()

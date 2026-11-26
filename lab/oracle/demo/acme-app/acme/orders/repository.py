"""Orders (schema ACME_ORDERS). Live traffic: new orders, lines, shipping."""
from acme.db import one, rows


def create(conn, customer_id, region):
    with conn.cursor() as cur:
        oid = cur.var(int)
        cur.execute("INSERT INTO orders (order_id, customer_id, order_date, status, region, total) "
                    "VALUES (order_seq.NEXTVAL, :customer_id, SYSDATE, 'NEW', :region, 0) RETURNING order_id INTO :oid",
                    customer_id=customer_id, region=region, oid=oid)
        return oid.getvalue()[0]


def add_line(conn, order_id, line_no, product_id, qty, unit_price):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO order_items (order_id, line_no, product_id, qty, unit_price) VALUES (:order_id, :line_no, :product_id, :qty, :unit_price)",
                    order_id=order_id, line_no=line_no, product_id=product_id, qty=qty, unit_price=unit_price)
        cur.execute("UPDATE orders o SET total = (SELECT NVL(SUM(qty * unit_price), 0) FROM order_items i WHERE i.order_id = o.order_id) "
                    "WHERE o.order_id = :order_id", order_id=order_id)


def ship(conn, order_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE orders SET status = 'SHIPPED', shipped_at = SYSDATE WHERE order_id = :order_id", order_id=order_id)


def oldest_new(conn):
    return rows(conn, "SELECT order_id FROM (SELECT order_id FROM orders WHERE status = 'NEW' ORDER BY order_date, order_id) WHERE ROWNUM <= 5")


def with_lines(conn, order_id):
    return one(conn, "SELECT o.order_id, LISTAGG(i.product_id, ',') WITHIN GROUP (ORDER BY i.line_no) AS products, SUM(i.qty * i.unit_price) AS total "
                     "FROM orders o, order_items i WHERE i.order_id = o.order_id AND o.order_id = :order_id GROUP BY o.order_id", order_id=order_id)


def revenue_by_region(conn):
    return rows(conn, "SELECT TO_CHAR(TRUNC(order_date, 'MM'), 'YYYY-MM') AS month, region, SUM(total) AS revenue FROM orders "
                      "WHERE order_date >= DATE '2025-01-01' AND order_date < DATE '2025-07-01' GROUP BY TRUNC(order_date, 'MM'), region ORDER BY 1, 2")


def top_customers(conn):
    return rows(conn, "SELECT * FROM (SELECT customer_id, SUM(total) AS spent FROM orders GROUP BY customer_id ORDER BY spent DESC, customer_id) WHERE ROWNUM <= 10")


def late(conn):
    return one(conn, "SELECT COUNT(*) FROM orders WHERE status = 'NEW' AND order_date < SYSDATE - 3")

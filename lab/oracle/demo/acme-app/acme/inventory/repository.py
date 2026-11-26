"""Inventory (schema ACME_INVENTORY)."""
from acme.db import one, rows


def category_tree(conn):
    return rows(conn, "SELECT LEVEL AS depth, category_id, name FROM categories START WITH parent_id IS NULL "
                      "CONNECT BY PRIOR category_id = parent_id ORDER BY depth, category_id")


def low_stock(conn):
    return rows(conn, "SELECT p.sku, w.code, s.on_hand FROM stock s, products p, warehouses w WHERE s.product_id = p.product_id "
                      "AND s.warehouse_id = w.warehouse_id AND s.on_hand < s.reorder_at AND ROWNUM <= 50")


def on_hand(conn, product_id):
    return one(conn, "SELECT p.sku, NVL(SUM(s.on_hand), 0) AS on_hand FROM products p, stock s WHERE p.product_id = s.product_id (+) "
                     "AND p.product_id = :product_id GROUP BY p.sku", product_id=product_id)


def reserve(conn, product_id, warehouse_id, qty):
    with conn.cursor() as cur:
        cur.execute("UPDATE stock SET on_hand = on_hand - :qty WHERE product_id = :product_id AND warehouse_id = :warehouse_id",
                    qty=qty, product_id=product_id, warehouse_id=warehouse_id)


def price_list(conn, category_id):
    return rows(conn, "SELECT sku, list_price, DECODE(discontinued, 1, 'Discontinued', 'Active') AS state FROM products "
                      "WHERE category_id = :category_id ORDER BY sku", category_id=category_id)


def never_stocked(conn):
    return rows(conn, "SELECT product_id FROM products MINUS SELECT product_id FROM stock WHERE on_hand > 0")

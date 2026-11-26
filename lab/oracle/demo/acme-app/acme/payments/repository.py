"""Payments (schema ACME_PAYMENTS). Live traffic: new payments and settlements."""
from acme.db import one, rows


def create(conn, account_id, payee_id, method_code, amount, currency, reference):
    with conn.cursor() as cur:
        # payment_id comes from the payments_bi trigger (sequence payment_seq)
        cur.execute("INSERT INTO payments (account_id, payee_id, method_code, amount, currency, status, reference, created_at) "
                    "VALUES (:account_id, :payee_id, :method_code, :amount, :currency, 'PENDING', :reference, SYSDATE)",
                    account_id=account_id, payee_id=payee_id, method_code=method_code, amount=amount, currency=currency, reference=reference)


def settle(conn, payment_id):
    with conn.cursor() as cur:
        cur.execute("UPDATE payments SET status = 'SETTLED', settled_at = SYSDATE WHERE payment_id = :payment_id", payment_id=payment_id)


def oldest_pending(conn):
    return rows(conn, "SELECT payment_id FROM (SELECT payment_id FROM payments WHERE status = 'PENDING' ORDER BY created_at, payment_id) WHERE ROWNUM <= 5")


def stuck(conn):
    return one(conn, "SELECT COUNT(*) FROM payments WHERE status = 'PENDING' AND created_at < SYSDATE - 2")


def daily_volume(conn):
    return rows(conn, "SELECT TO_CHAR(TRUNC(created_at), 'YYYY-MM-DD') AS day, method_code, COUNT(*) AS payments, SUM(amount) AS amount "
                      "FROM payments WHERE created_at >= DATE '2025-06-01' AND created_at < DATE '2025-07-01' "
                      "GROUP BY TRUNC(created_at), method_code ORDER BY 1, 2")


def upsert_payee(conn, payee_id, name, country):
    with conn.cursor() as cur:
        cur.execute("MERGE INTO payees p USING (SELECT :payee_id AS payee_id, :name AS name, :country AS country FROM DUAL) s "
                    "ON (p.payee_id = s.payee_id) WHEN MATCHED THEN UPDATE SET p.name = s.name "
                    "WHEN NOT MATCHED THEN INSERT (payee_id, name, country, created_at) VALUES (s.payee_id, s.name, s.country, SYSDATE)",
                    payee_id=payee_id, name=name, country=country)


def recent_for_account(conn, account_id):
    return rows(conn, "SELECT * FROM (SELECT payment_id, amount, status FROM payments WHERE account_id = :account_id "
                      "ORDER BY created_at DESC, payment_id DESC) WHERE ROWNUM <= 10", account_id=account_id)


def fees(conn, payment_id):
    return one(conn, "SELECT p.payment_id, ROUND(p.amount * NVL(m.fee_pct, 0) / 100, 2) AS fee FROM payments p, payment_methods m "
                     "WHERE m.method_code = p.method_code AND p.payment_id = :payment_id", payment_id=payment_id)


def failure_rate(conn):
    return one(conn, "SELECT ROUND(SUM(DECODE(status, 'FAILED', 1, 0)) / COUNT(*) * 100, 2) AS failed_pct FROM payments")


def invoice_payments(conn, account_id):
    return rows(conn, "SELECT payment_id FROM payments WHERE account_id = :account_id AND REGEXP_LIKE(reference, '^INV-[0-9]+$') ORDER BY payment_id",
                account_id=account_id)

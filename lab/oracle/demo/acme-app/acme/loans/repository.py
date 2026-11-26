"""Lending (schema ACME_LOANS). Business rules live in the PL/SQL package loan_pkg."""
from acme.db import one, rows


def monthly_payment(conn, loan_id):
    return one(conn, "SELECT loan_id, loan_pkg.monthly_payment(principal, rate_pct, term_months) AS payment FROM loans WHERE loan_id = :loan_id",
               loan_id=loan_id)


def close(conn, loan_id):
    with conn.cursor() as cur:
        cur.execute("BEGIN loan_pkg.close_loan(:loan_id); END;", loan_id=loan_id)


def overdue(conn):
    return one(conn, "SELECT COUNT(*) FROM loan_schedules WHERE paid_on IS NULL AND due_date < TRUNC(SYSDATE)")


def schedule(conn, loan_id):
    return rows(conn, "SELECT installment, TO_CHAR(due_date, 'YYYY-MM-DD') AS due, amount, NVL2(paid_on, 'PAID', 'OPEN') AS state "
                      "FROM loan_schedules WHERE loan_id = :loan_id ORDER BY installment", loan_id=loan_id)


def portfolio(conn):
    return rows(conn, "SELECT product, COUNT(*) AS loans, SUM(principal) AS principal, ROUND(AVG(rate_pct), 3) AS avg_rate "
                      "FROM loans WHERE status = 'ACTIVE' GROUP BY product ORDER BY product")


def age_in_months(conn, loan_id):
    return one(conn, "SELECT loan_id, TRUNC(MONTHS_BETWEEN(DATE '2026-11-01', originated)) AS months FROM loans WHERE loan_id = :loan_id",
               loan_id=loan_id)


def next_due(conn, loan_id):
    return one(conn, "SELECT MIN(due_date) FROM loan_schedules WHERE loan_id = :loan_id AND paid_on IS NULL", loan_id=loan_id)

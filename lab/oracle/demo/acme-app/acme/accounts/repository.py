"""Deposit accounts (schema ACME_ACCOUNTS)."""
from acme.db import one, rows


def totals_by_type(conn):
    return rows(conn, "SELECT t.type_code, t.name, COUNT(a.account_id) AS accounts, NVL(SUM(a.balance), 0) AS total "
                      "FROM account_types t, accounts a WHERE t.type_code = a.type_code (+) GROUP BY t.type_code, t.name ORDER BY t.type_code")


def account(conn, account_id):
    return one(conn, "SELECT account_id, iban, balance, DECODE(is_joint, 1, 'Joint', 'Individual') AS holder "
                     "FROM accounts WHERE account_id = :account_id", account_id=account_id)


def open_accounts(conn, customer_id):
    return rows(conn, "SELECT account_id, type_code, balance FROM accounts WHERE customer_id = :customer_id AND closed_on IS NULL "
                      "ORDER BY opened_on, account_id", customer_id=customer_id)


def monthly_interest(conn, account_id):
    return one(conn, "SELECT a.account_id, ROUND(a.balance * t.interest_rate / 100 / 12, 2) AS monthly_interest "
                     "FROM accounts a JOIN account_types t ON t.type_code = a.type_code WHERE a.account_id = :account_id", account_id=account_id)


def long_open(conn):
    return one(conn, "SELECT COUNT(*) FROM accounts WHERE opened_on < ADD_MONTHS(SYSDATE, -60) AND closed_on IS NULL")


def deposit(conn, account_id, amount):
    with conn.cursor() as cur:
        cur.execute("UPDATE accounts SET balance = balance + :amount WHERE account_id = :account_id", amount=amount, account_id=account_id)


def largest(conn):
    return rows(conn, "SELECT * FROM (SELECT account_id, balance FROM accounts ORDER BY balance DESC, account_id) WHERE ROWNUM <= 10")


def opened_per_year(conn):
    return rows(conn, "SELECT EXTRACT(YEAR FROM opened_on) AS yr, COUNT(*) AS opened FROM accounts GROUP BY EXTRACT(YEAR FROM opened_on) ORDER BY yr")

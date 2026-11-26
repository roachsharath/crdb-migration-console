"""Cards (schema ACME_CARDS). Card tokens are RAW(16) from SYS_GUID()."""
from acme.db import one, rows


def card(conn, card_id):
    return one(conn, "SELECT card_id, RAWTOHEX(token) AS token, '**** ' || last4 AS masked, network FROM cards WHERE card_id = :card_id",
               card_id=card_id)


def expiring(conn):
    return one(conn, "SELECT COUNT(*) FROM cards WHERE expires BETWEEN DATE '2026-11-01' AND ADD_MONTHS(DATE '2026-11-01', 2)")


def monthly_spend(conn, card_id):
    return rows(conn, "SELECT TO_CHAR(txn_time, 'YYYY-MM') AS month, SUM(amount) AS spend FROM card_txns WHERE card_id = :card_id "
                      "AND declined = 0 GROUP BY TO_CHAR(txn_time, 'YYYY-MM') ORDER BY 1", card_id=card_id)


def decline_rate(conn):
    return rows(conn, "SELECT network, ROUND(SUM(DECODE(t.declined, 1, 1, 0)) / COUNT(*) * 100, 2) AS declined_pct "
                      "FROM cards c, card_txns t WHERE t.card_id = c.card_id GROUP BY network ORDER BY network")


def top_merchants(conn):
    return rows(conn, "SELECT * FROM (SELECT merchant, SUM(amount) AS spend FROM card_txns GROUP BY merchant ORDER BY spend DESC, merchant) WHERE ROWNUM <= 10")


def transactions(conn, card_id):
    return rows(conn, "SELECT txn_id, merchant, amount, TO_CHAR(txn_time, 'YYYY-MM-DD HH24:MI') AS at FROM card_txns "
                      "WHERE card_id = :card_id ORDER BY txn_time, txn_id", card_id=card_id)

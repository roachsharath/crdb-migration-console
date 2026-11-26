"""Customer data access (schema ACME_CRM)."""
from acme.db import one, rows


def next_customer_id(conn):
    return one(conn, "SELECT customer_seq.NEXTVAL FROM DUAL")[0]


def customer(conn, customer_id):
    return one(conn, "SELECT customer_id, first_name || ' ' || last_name AS full_name, NVL(email, 'n/a') AS email, "
                     "DECODE(status, 'A', 'Active', 'I', 'Inactive', 'S', 'Suspended') AS status "
                     "FROM customers WHERE customer_id = :customer_id", customer_id=customer_id)


def search_page(conn, segment_code):
    # classic ROWNUM paging: rows 11-20 of the segment, by name
    return rows(conn, "SELECT * FROM (SELECT a.*, ROWNUM rn FROM (SELECT customer_id, last_name FROM customers "
                      "WHERE segment_code = :segment_code ORDER BY last_name, customer_id) a WHERE ROWNUM <= 20) WHERE rn > 10",
                segment_code=segment_code)


def without_email(conn):
    return rows(conn, "SELECT customer_id FROM customers WHERE (email IS NULL OR email = '') AND customer_id <= 5000 ORDER BY customer_id")


def recent_signups(conn):
    return one(conn, "SELECT COUNT(*) FROM customers WHERE created_at >= ADD_MONTHS(TRUNC(SYSDATE, 'MM'), -40)")


def contact_channels(conn, customer_id):
    return rows(conn, "SELECT c.customer_id, LISTAGG(k.channel, ',') WITHIN GROUP (ORDER BY k.contacted_at, k.contact_id) AS channels "
                      "FROM customers c, contacts k WHERE k.customer_id = c.customer_id AND c.customer_id = :customer_id "
                      "GROUP BY c.customer_id", customer_id=customer_id)


def upsert(conn, customer_id, first_name, last_name, email):
    with conn.cursor() as cur:
        cur.execute("MERGE INTO customers c USING (SELECT :customer_id AS customer_id, :first_name AS first_name, "
                    ":last_name AS last_name, :email AS email FROM DUAL) s ON (c.customer_id = s.customer_id) "
                    "WHEN MATCHED THEN UPDATE SET c.email = s.email "
                    "WHEN NOT MATCHED THEN INSERT (customer_id, first_name, last_name, email, created_at) "
                    "VALUES (s.customer_id, s.first_name, s.last_name, s.email, SYSDATE)",
                    customer_id=customer_id, first_name=first_name, last_name=last_name, email=email)


def summary(conn, customer_id):
    return one(conn, "SELECT full_name, email, status_label, contacts FROM v_customer_summary WHERE customer_id = :customer_id",
               customer_id=customer_id)


def by_segment(conn):
    return rows(conn, "SELECT segment_code, COUNT(*) AS customers, ROUND(AVG(credit_score)) AS avg_score FROM customers GROUP BY segment_code ORDER BY segment_code")

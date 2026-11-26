"""Audit trail (schema ACME_AUDIT): append-only, no primary key."""
from acme.db import one, rows


def record(conn, actor, action, object_name, detail):
    with conn.cursor() as cur:
        cur.execute("INSERT INTO audit_events (event_time, actor, action, object_name, detail) VALUES (SYSTIMESTAMP, :actor, :action, :object_name, :detail)",
                    actor=actor, action=action, object_name=object_name, detail=detail)


def by_action(conn):
    return rows(conn, "SELECT action, COUNT(*) AS events FROM audit_events WHERE event_time >= TIMESTAMP '2025-06-01 00:00:00' GROUP BY action ORDER BY action")


def search(conn, actor):
    return rows(conn, "SELECT * FROM (SELECT event_time, action, object_name FROM audit_events WHERE actor = :actor "
                      "ORDER BY event_time DESC) WHERE ROWNUM <= 20", actor=actor)


def purge(conn, days):
    with conn.cursor() as cur:
        cur.execute("BEGIN EXECUTE IMMEDIATE 'DELETE FROM audit_events WHERE event_time < SYSTIMESTAMP - NUMTODSINTERVAL(:d, ''DAY'')' USING :days; END;",
                    days=days)


def busiest_actors(conn):
    return rows(conn, "SELECT * FROM (SELECT actor, COUNT(*) AS events FROM audit_events GROUP BY actor ORDER BY events DESC, actor) WHERE ROWNUM <= 10")

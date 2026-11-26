"""Connections: each domain package talks to its own schema (ACME_<DOMAIN>) as that schema's owner."""
import os
import oracledb


def connect(domain):
    return oracledb.connect(user=f"ACME_{domain.upper()}", password=os.environ["ACME_PASSWORD"], dsn=os.environ["ACME_DB"])


def rows(conn, sql, **binds):
    with conn.cursor() as cur:
        cur.execute(sql, binds)
        return cur.fetchall()


def one(conn, sql, **binds):
    r = rows(conn, sql, **binds)
    return r[0] if r else None

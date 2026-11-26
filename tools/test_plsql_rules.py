#!/usr/bin/env python3
"""Checks for app/plsql_rules.py (rule-based PL/SQL translation). Offline parts always run; the live parts compile every
translation on a CockroachDB cluster and call it, comparing with the value Oracle returns for the same call:

    PLSQL_TEST_CRDB_URL='postgresql://root@localhost:26257/defaultdb?sslmode=disable' python3 tools/test_plsql_rules.py

(needs the cockroach binary on PATH; creates and drops the database mm_plsql_rules_test).
"""
import decimal
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "app"))
import plsql_rules as R  # noqa: E402

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f": {detail}"))
    if not cond:
        failures.append(name)


SCHEMA = "app"
DDL = """
CREATE TABLE app.customers (customer_id INT8 NOT NULL, name VARCHAR(100), credit_limit DECIMAL(12,2), status VARCHAR(10),
  updated_at TIMESTAMP(0), CONSTRAINT customers_pk PRIMARY KEY (customer_id));
CREATE TABLE app.orders (order_id INT8 NOT NULL, customer_id INT8, amount DECIMAL(12,2), region VARCHAR(20), placed_at TIMESTAMP(0),
  CONSTRAINT orders_pk PRIMARY KEY (order_id));
CREATE TABLE app.audit_log (id INT8 DEFAULT unique_rowid() PRIMARY KEY, actor STRING, action STRING, detail STRING);
CREATE TABLE app.employees (emp_id INT8 NOT NULL PRIMARY KEY, emp_name VARCHAR(100), manager_id INT8);
CREATE SEQUENCE app.order_seq;
"""
DATA = """
INSERT INTO app.customers VALUES (1, 'Ada', 1000.00, 'GOLD', '2024-01-31 10:00:00'), (2, 'Bob', NULL, 'NEW', '2024-02-29 00:00:00'),
  (3, NULL, 250.50, 'GOLD', NULL);
INSERT INTO app.orders VALUES (10, 1, 99.90, 'us-east', '2024-03-05 13:14:15'), (11, 1, 0.10, 'us-west', '2024-03-06 00:00:00'),
  (12, 2, 500.00, NULL, '2024-03-07 08:00:00');
INSERT INTO app.employees VALUES (1, 'KING', NULL), (2, 'JONES', 1), (3, 'SCOTT', 2), (4, 'ADAMS', 3), (5, 'BLAKE', 1), (6, 'ALLEN', 5),
  (7, 'FORD', 2);
"""

PKG_SPEC = """PACKAGE cust_pkg AS
  c_gold CONSTANT VARCHAR2(10) := 'GOLD';
  e_no_credit EXCEPTION;
  PRAGMA EXCEPTION_INIT(e_no_credit, -20010);
  FUNCTION label(p_id NUMBER) RETURN VARCHAR2;
  PROCEDURE bump(p_id NUMBER, p_by NUMBER);
END cust_pkg;"""

# (id, kind, package, source, expectations offline, live calls [(sql, expected first column)])
UNITS = [
    ("LABEL", "function", "CUST_PKG", """FUNCTION label(p_id NUMBER) RETURN VARCHAR2 IS
    v_name customers.name%TYPE;
    v_status VARCHAR2(10);
  BEGIN
    SELECT name, status INTO v_name, v_status FROM customers WHERE customer_id = p_id;
    RETURN v_name || ' (' || DECODE(v_status, c_gold, 'gold', NULL, 'none', 'other') || ')';
  EXCEPTION
    WHEN NO_DATA_FOUND THEN RETURN 'missing';
  END;""",
     ["INTO STRICT", "IS NOT DISTINCT FROM", "concat(", "WHEN no_data_found", "'GOLD'"],
     [("SELECT app.cust_pkg_label(1)", "Ada (gold)"), ("SELECT app.cust_pkg_label(3)", " (gold)"),
      ("SELECT app.cust_pkg_label(2)", "Bob (other)"), ("SELECT app.cust_pkg_label(99)", "missing")]),
    ("BUMP", "procedure", "CUST_PKG", """PROCEDURE bump(p_id NUMBER, p_by NUMBER) IS
  BEGIN
    UPDATE customers SET credit_limit = NVL(credit_limit, 0) + p_by, updated_at = SYSDATE WHERE customer_id = p_id;
    IF SQL%ROWCOUNT = 0 THEN
      RAISE e_no_credit;
    END IF;
  END;""",
     ["COALESCE(credit_limit, 0)", "localtimestamp", "WITH _mm_dml AS (UPDATE", "USING ERRCODE = '45010'"],
     [("CALL app.cust_pkg_bump(2, 5); SELECT credit_limit::STRING FROM app.customers WHERE customer_id = 2", "5.00"),
      ("CALL app.cust_pkg_bump(99, 5)", "ERROR:45010")]),
    ("ORDER_TOTAL", "function", None, """CREATE OR REPLACE FUNCTION order_total(p_cust NUMBER) RETURN NUMBER IS
  v_total NUMBER := 0;
BEGIN
  FOR r IN (SELECT amount, region FROM orders WHERE customer_id = p_cust ORDER BY order_id) LOOP
    IF r.region = 'us-east' THEN
      v_total := v_total + r.amount * 2;
    ELSE
      v_total := v_total + r.amount;
    END IF;
  END LOOP;
  RETURN ROUND(v_total, 2);
END order_total;""",
     ["FETCH _mm_cur", "r__amount", "EXIT WHEN _mm_more"],
     [("SELECT app.order_total(1)::STRING", "199.90"), ("SELECT app.order_total(42)::STRING", "0")]),
    ("REGION_COUNT", "function", None, """CREATE OR REPLACE FUNCTION region_count(p_region VARCHAR2) RETURN NUMBER IS
  CURSOR c(p VARCHAR2) IS SELECT order_id FROM orders WHERE NVL(region, 'none') = p;
  v_id NUMBER;
  n NUMBER := 0;
BEGIN
  OPEN c(p_region);
  LOOP
    FETCH c INTO v_id;
    EXIT WHEN c%NOTFOUND;
    n := n + 1;
  END LOOP;
  CLOSE c;
  RETURN n;
END;""",
     ["OPEN c FOR SELECT true", "(_mm_c_more IS NULL)"],
     [("SELECT app.region_count('none')::STRING", "1"), ("SELECT app.region_count('us-west')::STRING", "1")]),
    ("TIER", "function", None, """CREATE OR REPLACE FUNCTION tier(p_limit NUMBER) RETURN VARCHAR2 IS
  v VARCHAR2(20);
BEGIN
  CASE
    WHEN p_limit >= 1000 THEN v := 'high';
    WHEN p_limit >= 100 THEN v := 'mid';
    ELSE v := 'low';
  END CASE;
  RETURN v;
END;""",
     ["IF p_limit >= 1000 THEN", "ELSIF"],
     [("SELECT app.tier(1000)", "high"), ("SELECT app.tier(150)", "mid"), ("SELECT app.tier(1)", "low")]),
    ("DATES", "function", None, """CREATE OR REPLACE FUNCTION dates(d DATE) RETURN VARCHAR2 IS
BEGIN
  RETURN TO_CHAR(ADD_MONTHS(d, 1), 'YYYY-MM-DD') || ' ' || TO_CHAR(LAST_DAY(d), 'YYYY-MM-DD') || ' ' || TO_CHAR(TRUNC(d) + 1, 'YYYY-MM-DD HH24:MI');
END;""",
     ["date_trunc('day', d)", "INTERVAL '1 day'"],
     [("SELECT app.dates('2024-02-29 10:30:00')", "2024-03-31 2024-02-29 2024-03-01 00:00"),
      ("SELECT app.dates('2024-01-15 10:30:00')", "2024-02-15 2024-01-31 2024-01-16 00:00")]),
    ("STRS", "function", None, """CREATE OR REPLACE FUNCTION strs(s VARCHAR2) RETURN VARCHAR2 IS
BEGIN
  RETURN SUBSTR(s, -3) || '|' || NVL(SUBSTR(s, 10), 'null') || '|' || INSTR(s, 'l') || '|' || GREATEST(1, LENGTH(s));
END;""",
     ["NULLIF(", "strpos(s, 'l')"],
     [("SELECT app.strs('hello')", "llo|null|3|5"), ("SELECT app.strs(NULL)", "|null||")]),
    ("REV", "function", None, """CREATE OR REPLACE FUNCTION rev(n NUMBER) RETURN VARCHAR2 IS
  s VARCHAR2(100);
BEGIN
  FOR i IN REVERSE 1 .. n LOOP
    s := s || i;
  END LOOP;
  RETURN s;
END;""",
     ["IN REVERSE n..1"],
     [("SELECT app.rev(3)", "321")]),
    ("TOP_ORDERS", "function", None, """CREATE OR REPLACE FUNCTION top_orders(p_cust NUMBER) RETURN SYS_REFCURSOR IS
  c SYS_REFCURSOR;
BEGIN
  OPEN c FOR SELECT order_id, amount FROM orders WHERE customer_id = p_cust;
  RETURN c;
END;""",
     ["RETURNS TABLE(order_id INT8, amount DECIMAL(12,2))", "RETURN QUERY"],
     [("SELECT count(*)::STRING FROM app.top_orders(1)", "2")]),
    ("CHECK_LIMIT", "procedure", None, """CREATE OR REPLACE PROCEDURE check_limit(p_amt NUMBER) IS
BEGIN
  IF p_amt > 1000 THEN
    RAISE_APPLICATION_ERROR(-20001, 'limit exceeded: ' || p_amt);
  END IF;
  DBMS_OUTPUT.PUT_LINE('ok ' || p_amt);
END;""",
     ["USING ERRCODE = '45001'", "RAISE NOTICE"],
     [("CALL app.check_limit(5)", "CALL"), ("CALL app.check_limit(5000)", "ERROR:45001")]),
    ("TRIGGER CUSTOMERS_AU", "trigger", None, """CREATE OR REPLACE TRIGGER customers_au BEFORE UPDATE OF credit_limit ON customers FOR EACH ROW
WHEN (NEW.status = 'GOLD')
BEGIN
  :NEW.updated_at := SYSDATE;
  INSERT INTO audit_log (actor, action, detail) VALUES (USER, 'CREDIT', :OLD.credit_limit || '->' || :NEW.credit_limit);
END;""",
     ["CREATE OR REPLACE TRIGGER customers_au BEFORE UPDATE ON app.customers", "WHEN ((NEW).status = 'GOLD')", "(OLD).credit_limit IS DISTINCT FROM"],
     [("UPDATE app.customers SET credit_limit = 2000 WHERE customer_id = 1; SELECT detail FROM app.audit_log", "1000->2000")]),
]

UNITS += [
    # ---- (+) outer joins
    ("NO_ORDERS", "function", None, """CREATE OR REPLACE FUNCTION no_orders RETURN NUMBER IS
  n NUMBER;
BEGIN
  SELECT COUNT(*) INTO n FROM customers c, orders o WHERE c.customer_id = o.customer_id(+) AND o.order_id IS NULL;
  RETURN n;
END;""",
     ["LEFT JOIN app.orders o ON (c.customer_id = o.customer_id)", "WHERE o.order_id IS NULL"],
     [("SELECT app.no_orders()", "1")]),
    ("EAST_TOTAL", "function", None, """CREATE OR REPLACE FUNCTION east_total(p_cust NUMBER) RETURN NUMBER IS
  v NUMBER;
BEGIN
  SELECT NVL(SUM(o.amount), 0) INTO v FROM customers c, orders o
  WHERE o.customer_id(+) = c.customer_id AND o.region(+) = 'us-east' AND c.customer_id = p_cust;
  RETURN v;
END;""",
     ["ON (o.customer_id = c.customer_id AND o.region = 'us-east')"],
     [("SELECT app.east_total(1)", "99.90"), ("SELECT app.east_total(2)", "0"), ("SELECT app.east_total(3)", "0")]),
    # ---- CONNECT BY
    ("ORG", "function", None, """CREATE OR REPLACE FUNCTION org(p_root NUMBER) RETURN SYS_REFCURSOR IS
  c SYS_REFCURSOR;
BEGIN
  OPEN c FOR
    SELECT LEVEL AS depth, emp_id, emp_name, SYS_CONNECT_BY_PATH(emp_name, '/') AS path
    FROM employees START WITH emp_id = p_root CONNECT BY PRIOR emp_id = manager_id;
  RETURN c;
END;""",
     ["WITH RECURSIVE", "RETURNS TABLE(depth INT8, emp_id INT8, emp_name VARCHAR(100), path STRING)"],
     [("SELECT path FROM app.org(2) WHERE emp_id = 4", "/JONES/SCOTT/ADAMS"), ("SELECT count(*) FROM app.org(1)", "7"),
      ("SELECT max(depth) FROM app.org(1)", "4")]),
    ("TREE", "function", None, """CREATE OR REPLACE FUNCTION tree(p_root NUMBER) RETURN VARCHAR2 IS
  s VARCHAR2(400);
BEGIN
  FOR r IN (SELECT emp_name FROM employees START WITH emp_id = p_root CONNECT BY PRIOR emp_id = manager_id
            ORDER SIBLINGS BY emp_name) LOOP
    s := s || r.emp_name || ',';
  END LOOP;
  RETURN s;
END;""",
     ["row_number() OVER (PARTITION BY _mm_h.emp_id ORDER BY _mm_t.emp_name NULLS LAST)"],
     [("SELECT app.tree(1)", "KING,BLAKE,ALLEN,JONES,FORD,SCOTT,ADAMS,")]),
    ("LEAVES", "function", None, """CREATE OR REPLACE FUNCTION leaves RETURN NUMBER IS
  n NUMBER;
BEGIN
  SELECT COUNT(*) INTO n FROM employees WHERE CONNECT_BY_ISLEAF = 1 START WITH manager_id IS NULL CONNECT BY PRIOR emp_id = manager_id;
  RETURN n;
END;""",
     ["EXISTS (SELECT 1 FROM app.employees _mm_c"],
     [("SELECT app.leaves()", "3")]),
    ("TOP_BOSS", "function", None, """CREATE OR REPLACE FUNCTION top_boss(p_emp NUMBER) RETURN VARCHAR2 IS
  v VARCHAR2(100);
BEGIN
  SELECT CONNECT_BY_ROOT emp_name || '>' || emp_name INTO v FROM employees WHERE manager_id IS NULL
  START WITH emp_id = p_emp CONNECT BY emp_id = PRIOR manager_id;
  RETURN v;
END;""",
     ["_mm_root_emp_name"],
     [("SELECT app.top_boss(4)", "ADAMS>KING"), ("SELECT app.top_boss(1)", "KING>KING")]),
    ("GEN", "function", None, """CREATE OR REPLACE FUNCTION gen(p NUMBER) RETURN NUMBER IS
  n NUMBER;
BEGIN
  SELECT SUM(LEVEL) INTO n FROM dual CONNECT BY LEVEL <= p;
  RETURN n;
END;""",
     ["generate_series"],
     [("SELECT app.gen(3)", "6")]),
    # ---- ROWNUM
    ("FIRST_GOLD", "function", None, """CREATE OR REPLACE FUNCTION first_gold RETURN VARCHAR2 IS
  v VARCHAR2(100);
BEGIN
  SELECT name INTO v FROM customers WHERE status = 'GOLD' AND customer_id < 2 AND ROWNUM = 1;
  RETURN v;
END;""",
     ["LIMIT 1"],
     [("SELECT app.first_gold()", "Ada")]),
    ("TOP2", "function", None, """CREATE OR REPLACE FUNCTION top2(p_n NUMBER) RETURN SYS_REFCURSOR IS
  c SYS_REFCURSOR;
BEGIN
  OPEN c FOR SELECT * FROM (SELECT order_id, amount FROM orders ORDER BY amount DESC) WHERE ROWNUM <= p_n;
  RETURN c;
END;""",
     ["RETURNS TABLE(order_id INT8, amount DECIMAL(12,2))", "ORDER BY amount DESC NULLS FIRST LIMIT COALESCE("],
     [("SELECT sum(order_id) FROM app.top2(2)", "22"), ("SELECT count(*) FROM app.top2(0)", "0")]),
    ("PURGE_X", "procedure", None, """CREATE OR REPLACE PROCEDURE purge_x(p_n NUMBER) IS
BEGIN
  DELETE FROM audit_log WHERE action = 'x' AND ROWNUM <= p_n;
END;""",
     ["LIMIT COALESCE("],
     [("INSERT INTO app.audit_log (action) VALUES ('x'), ('x'), ('x'); CALL app.purge_x(2); SELECT count(*) FROM app.audit_log WHERE action = 'x'", "1")]),
    # ---- ORDER BY NULL placement
    ("NAMES_DESC", "function", None, """CREATE OR REPLACE FUNCTION names_desc RETURN VARCHAR2 IS
  s VARCHAR2(100);
BEGIN
  FOR r IN (SELECT customer_id FROM customers ORDER BY name DESC) LOOP
    s := s || r.customer_id || ',';
  END LOOP;
  RETURN s;
END;""",
     ["ORDER BY name DESC NULLS FIRST"],
     [("SELECT app.names_desc()", "3,2,1,")]),
]

RESIDUAL_CASES = [
    ("dynamic SQL", "CREATE OR REPLACE PROCEDURE p(t VARCHAR2) IS BEGIN EXECUTE IMMEDIATE 'DELETE FROM ' || t; END;", "dynamic SQL"),
    ("re-raise", "CREATE OR REPLACE PROCEDURE p IS BEGIN NULL; EXCEPTION WHEN OTHERS THEN RAISE; END;", "re-raise"),
    ("SQLERRM", "CREATE OR REPLACE FUNCTION f RETURN VARCHAR2 IS BEGIN RETURN 'x'; EXCEPTION WHEN OTHERS THEN RETURN SQLERRM; END;", "SQLCODE"),
    ("autonomous", "CREATE OR REPLACE PROCEDURE p IS PRAGMA AUTONOMOUS_TRANSACTION; BEGIN COMMIT; END;", "autonomous"),
    ("connect by", "CREATE OR REPLACE FUNCTION f RETURN NUMBER IS n NUMBER; BEGIN SELECT count(*) INTO n FROM t CONNECT BY PRIOR a = b; RETURN n; END;", "CONNECT BY"),
    ("collections", "CREATE OR REPLACE PROCEDURE p IS TYPE t IS TABLE OF NUMBER; BEGIN NULL; END;", "type declaration"),
    ("ROWNUM with ORDER BY", "CREATE OR REPLACE FUNCTION f RETURN NUMBER IS n NUMBER; BEGIN SELECT order_id INTO n FROM orders WHERE ROWNUM = 1 ORDER BY amount; RETURN n; END;", "ROWNUM and ORDER BY"),
    ("(+) with OR", "CREATE OR REPLACE FUNCTION f RETURN NUMBER IS n NUMBER; BEGIN SELECT COUNT(*) INTO n FROM customers c, orders o WHERE c.customer_id = o.customer_id(+) OR c.status = 'X'; RETURN n; END;", "OR"),
    ("CONNECT BY over a join", "CREATE OR REPLACE FUNCTION f RETURN NUMBER IS n NUMBER; BEGIN SELECT COUNT(*) INTO n FROM employees e, orders o START WITH e.emp_id = 1 CONNECT BY PRIOR e.emp_id = e.manager_id; RETURN n; END;", "join"),
    ("untyped TRUNC", "CREATE OR REPLACE FUNCTION f(x VARCHAR2) RETURN NUMBER IS BEGIN RETURN TRUNC(g(x)); END;", "TRUNC"),
]


def offline():
    cols = R.ddl_columns(DDL)
    check("ddl columns parsed", cols.get("orders", {}).get("amount") == "DECIMAL(12,2)", cols)
    check("user exception code is 5 chars", re.fullmatch(r"U[0-9A-Z]{4}", R.user_exc_code("PKG", "E")) is not None, R.user_exc_code("PKG", "E"))
    out = {}
    for uid, kind, pkg, src, expect, _ in UNITS:
        u = unit(uid, kind, pkg, src)
        r = R.translate(u, ctx())
        out[uid] = (u, r)
        check(f"translates {uid}", r["sql"] is not None, r["residual"])
        for e in expect:
            check(f"  {uid} contains {e!r}", r["sql"] is not None and e in r["sql"], (r["sql"] or "")[:2000])
    for name, src, why in RESIDUAL_CASES:
        r = R.translate(unit("X", "function" if "FUNCTION" in src else "procedure", None, src), ctx())
        check(f"leaves {name} untranslated", r["sql"] is None and any(why.lower() in x.lower() for x in r["residual"]), r)
    m = R.Masked("SELECT 'it''s' || q'[a'b]' || '' FROM dual -- c")
    check("masking keeps literals", m.unmask(m.text) == "SELECT 'it''s' || 'a''b' || NULL FROM dual -- c", m.unmask(m.text))
    e = R.estimate("BEGIN EXECUTE IMMEDIATE 'x'; EXCEPTION WHEN OTHERS THEN NULL; END;")
    check("estimate counts dynamic SQL", e["detail"].get("dynamic SQL") == 6 and e["units"] >= 11, e)
    lv = R.level([{"kind": "function", "cost": e}])
    check("level B for coded units", lv["level"].startswith("B-"), lv)
    return out


def unit(uid, kind, pkg, src):
    name = uid.split()[-1]
    tgt = f"{SCHEMA}.{pkg.lower()}_{name.lower()}" if pkg else f"{SCHEMA}.{name.lower()}" + ("_fn" if kind == "trigger" else "")
    return {"id": f"{pkg}.{name}" if pkg else uid, "name": name, "kind": kind, "package": pkg, "source": src, "target_name": tgt,
            "params": [], "external": False}


def ctx():
    routines = {}
    for uid, kind, pkg, _, _, _ in UNITS:
        if kind == "trigger":
            continue
        routines[f"{pkg}.{uid}" if pkg else uid] = {"target": f"{SCHEMA}.{pkg.lower()}_{uid.lower()}" if pkg else f"{SCHEMA}.{uid.lower()}",
                                                    "kind": kind, "package": pkg}
    return R.Ctx(SCHEMA, R.ddl_columns(DDL), routines, {"CUST_PKG": {"spec": "CREATE OR REPLACE " + PKG_SPEC, "declarations": "", "state": []}})


def sql(url, stmt):
    r = subprocess.run(["cockroach", "sql", "--url", url, "--format=tsv", "-e", stmt], capture_output=True, text=True)
    err = re.search(r"ERROR: .*", r.stderr)
    code = re.search(r"SQLSTATE: (\w+)", r.stderr)
    return (None, f"ERROR:{code.group(1) if code else '?'} {err.group(0) if err else r.stderr.strip()[:300]}") if r.returncode else \
        ([ln for ln in r.stdout.splitlines() if ln.strip()], None)


def same(got, want):
    """Equal as text, or as numbers (Oracle NUMBER 0 and CockroachDB DECIMAL 0.00 are the same value)."""
    if got == want:
        return True
    try:
        return decimal.Decimal(got) == decimal.Decimal(want)
    except (decimal.InvalidOperation, ValueError):
        return False


def live(url, out):
    base = re.sub(r"/[^/?]*(\?|$)", r"/defaultdb\1", url, count=1)
    db = re.sub(r"/[^/?]*(\?|$)", r"/mm_plsql_rules_test\1", url, count=1)
    sql(base, "DROP DATABASE IF EXISTS mm_plsql_rules_test CASCADE; CREATE DATABASE mm_plsql_rules_test")
    _, err = sql(db, "CREATE SCHEMA app; " + DDL + DATA)
    check("live: schema created", err is None, err)
    for uid, *_rest, calls in UNITS:
        u, r = out[uid]
        if not r["sql"]:
            continue
        _, err = sql(db, r["sql"])
        check(f"live: {uid} compiles", err is None, f"{err}\n{r['sql']}")
        if err:
            continue
        for stmt, want in calls:
            rows, err = sql(db, stmt)
            got = err.split()[0] if err else (rows[-1] if len(rows) > 1 else "")
            if want == "CALL":
                check(f"live: {stmt} runs", err is None, err)
                continue
            got = "" if got == "NULL" else got
            if len(got) > 1 and got[0] == got[-1] == '"':
                got = got[1:-1]
            check(f"live: {stmt} = {want!r}", same(got, want), f"got {err or got!r}")
    sql(base, "DROP DATABASE IF EXISTS mm_plsql_rules_test CASCADE")


if __name__ == "__main__":
    out = offline()
    url = os.environ.get("PLSQL_TEST_CRDB_URL")
    if url:
        live(url, out)
    else:
        print("skip live checks (set PLSQL_TEST_CRDB_URL)")
    print(f"\n{len(failures)} failure(s)" if failures else "\nall ok")
    sys.exit(1 if failures else 0)

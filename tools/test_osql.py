#!/usr/bin/env python3
"""Checks for bin/osql. Offline parts always run; the live parts need an Oracle schema that may create objects:

    OSQL_TEST_CONNECT='app/<password>@//localhost:1521/FREEPDB1' python3 tools/test_osql.py

(use the python that has python-oracledb, e.g. ~/.mm-lab/venv/bin/python). Never prints the connect string.
"""
import datetime
import decimal
import importlib.machinery
import importlib.util
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OSQL = os.path.join(os.path.dirname(HERE), "bin", "osql")
loader = importlib.machinery.SourceFileLoader("osql", OSQL)
spec = importlib.util.spec_from_loader("osql", loader)
osql = importlib.util.module_from_spec(spec)
loader.exec_module(osql)

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f": {detail}"))
    if not cond:
        failures.append(name)


# ---------------------------------------------------------------- offline
E = osql.ends_statement
check("terminator at line end", E(["SELECT 1 FROM dual;"]))
check("no terminator", not E(["SELECT 1", "FROM dual"]))
check("; inside a string", not E(["SELECT 'a;"]) and not E(["SELECT ';'"]) and E(["SELECT ';' FROM dual;"]))
check("; inside q-quote", not E(["SELECT q'[x;]"]) and E(["SELECT q'[x;]' FROM dual;"]))
check("; inside a comment", not E(["SELECT 1 FROM dual -- done;"]) and E(["SELECT 1 FROM dual; -- done"]))
check("multi-line string", not E(["SELECT 'a", "b;"]) and E(["SELECT 'a", "b' FROM dual;"]))
P = osql.parse_connect
check("ezconnect", P("u/p@//h:1521/S") == {"user": "u", "password": "p", "dsn": "h:1521/S", "mode": None})
check("as sysdba", P("sys/p@//h/S as sysdba")["mode"] == "SYSDBA")
check("oracle:// url, encoded user", P("oracle://c%23%23mig:p%40w@h:1522/S") ==
      {"user": "c##mig", "password": "p@w", "dsn": "h:1522/S", "mode": None})
check("quoted password", P('u/"a/b@c"@h/S')["password"] == "a/b@c")
check("/nolog", P("/nolog") is None)
check("tns alias", P("u/p@PROD")["dsn"] == "PROD")
d = datetime.datetime(2024, 3, 5, 14, 7, 9, 123456)
check("DD-MON-RR", osql.ora_datetime(d, "DD-MON-RR") == "05-MAR-24")
check("ISO mask", osql.ora_datetime(d, "YYYY-MM-DD HH24:MI:SS") == "2024-03-05 14:07:09")
check("timestamp mask", osql.ora_datetime(d, "DD-MON-RR HH.MI.SSXFF AM") == "05-MAR-24 02.07.09.123456 PM")
check("FF3 and quoted text", osql.ora_datetime(d, 'YYYY"T"HH24:MI:SS.FF3') == "2024T14:07:09.123")
o = osql.OSql(sys.stdout)
check("number .5", o.fmt_number(decimal.Decimal("0.50")) == ".5")
check("number -0.25", o.fmt_number(decimal.Decimal("-0.25")) == "-.25")
check("NUMWIDTH overflow -> E notation", o.fit_number(12345678901, "12345678901", 10) == "1.2346E+10")
check("NUMWIDTH overflow -> rounded", o.fit_number(decimal.Decimal(1) / 3, o.fmt_number(decimal.Decimal(1) / 3), 10) == ".333333333")
check("FORMAT 999,999", o.num_mask(1234567, "999,999,999") == "1,234,567" and o.num_mask(1234567, "99,999") == "#" * 7)
o.defines["X"] = "val"
check("&x substitution", o.substitute("SELECT '&x' FROM dual")[0] == "SELECT 'val' FROM dual")
check("&x. concat", o.substitute("&x.ue")[0] == "value")
o.s["define"] = ""
check("SET DEFINE OFF", o.substitute("a & b &x")[0] == "a & b &x")


# ---------------------------------------------------------------- live
def run(script, *args):
    r = subprocess.run([sys.executable, OSQL, "-S", "-L", *args], input=script, capture_output=True, text=True)
    return r.returncode, r.stdout


conn = os.environ.get("OSQL_TEST_CONNECT")
if conn:
    head = f"WHENEVER SQLERROR EXIT SQL.SQLCODE\nCONNECT {conn}\nSET HEADING OFF FEEDBACK OFF PAGESIZE 0 LINESIZE 400\n"
    rc, out = run(head + "SET SERVEROUTPUT ON\nDECLARE n NUMBER := 2;\nBEGIN\n  DBMS_OUTPUT.PUT_LINE('sum=' || (n + 3));\n"
                  "  DBMS_OUTPUT.PUT_LINE('second line');\nEND;\n/\nEXIT\n", "/nolog")
    check("PL/SQL block + DBMS_OUTPUT", rc == 0 and out.split() == ["sum=5", "second", "line"], f"rc={rc} out={out!r}")
    rc, out = run(head + "DEFINE tag = OSQL\nDEFINE n = 41\nSELECT '&tag|'||(&n + 1) FROM dual;\nSET VERIFY OFF\n"
                  "SELECT '&&tag.X' FROM dual;\nEXIT\n", "/nolog")
    check("DEFINE substitution (+ VERIFY old/new lines)", rc == 0 and out.splitlines() ==
          ["old   1: SELECT '&tag|'||(&n + 1) FROM dual", "new   1: SELECT 'OSQL|'||(41 + 1) FROM dual", "OSQL|42", "OSQLX"], f"rc={rc} out={out!r}")
    rc, out = run(head + "SELECT * FROM osql_no_such_table;\nSELECT 'not reached' FROM dual;\nEXIT\n", "/nolog")
    check("WHENEVER SQLERROR EXIT SQL.SQLCODE -> 942 % 256", rc == 942 % 256, f"rc={rc}")
    check("ORA- error text and position", "ERROR at line 1:" in out and any(l.startswith("ORA-00942:") for l in out.splitlines())
          and "not reached" not in out, out)
    rc, out = run(head.replace("EXIT SQL.SQLCODE", "CONTINUE") + "SELECT * FROM osql_no_such_table;\nSELECT 'reached' FROM dual;\nEXIT 3\n", "/nolog")
    check("WHENEVER SQLERROR CONTINUE + EXIT n", rc == 3 and "reached" in out, f"rc={rc}")
    rc, out = run(head + "SET LONG 100000\nSELECT TO_CLOB(RPAD('x', 4000, 'x')) || TO_CLOB(RPAD('y', 4000, 'y')) FROM dual;\n"
                  "SET LONG 10\nSELECT TO_CLOB('0123456789abcdef') FROM dual;\nEXIT\n", "/nolog")
    lines = out.split()
    check("CLOB output (8000 chars, SET LONG truncation)", rc == 0 and len(lines[0]) == 8000 and lines[1] == "0123456789", f"rc={rc}")
    rc, out = run(head + "SET MARKUP CSV ON QUOTE ON\nSET HEADING ON\nSELECT 1 AS n, 'a\"b' AS s, NULL AS z FROM dual;\nEXIT\n", "/nolog")
    check("MARKUP CSV", out.split() == ['"N","S","Z"', '1,"a""b",'], repr(out))
    rc, out = run(f"CONNECT {conn}\nCREATE OR REPLACE PROCEDURE osql_test_bad AS BEGIN no_such_thing; END;\n/\n"
                  "DROP PROCEDURE osql_test_bad;\nEXIT\n", "/nolog")
    check("compilation warning + feedback", "Warning: Procedure created with compilation errors." in out and "Procedure dropped." in out, out)
    rc, out = run("WHENEVER SQLERROR EXIT SQL.SQLCODE\nCONNECT nobody/wrong@" + conn.split("@", 1)[1] + "\nSELECT 1 FROM dual;\n", "/nolog")
    check("bad login -> ORA-01017, exit 1017 % 256", rc == 1017 % 256 and "ORA-01017" in out, f"rc={rc}")
else:
    print("(live checks skipped: set OSQL_TEST_CONNECT)")

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)

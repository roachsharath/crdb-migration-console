"""People (schema ACME_HR). Payroll lives in another database, reached through a database link."""
from acme.db import one, rows


def org_chart(conn):
    return rows(conn, "SELECT LEVEL AS depth, emp_id, full_name FROM employees WHERE LEVEL <= 3 START WITH manager_id IS NULL "
                      "CONNECT BY PRIOR emp_id = manager_id ORDER BY depth, emp_id")


def reporting_line(conn, emp_id):
    return one(conn, "SELECT emp_id, SYS_CONNECT_BY_PATH(emp_id, '/') AS path FROM employees WHERE emp_id = :emp_id "
                     "START WITH manager_id IS NULL CONNECT BY PRIOR emp_id = manager_id", emp_id=emp_id)


def headcount(conn):
    return rows(conn, "SELECT d.dept_id, d.name, COUNT(e.emp_id) AS people FROM departments d, employees e "
                      "WHERE d.dept_id = e.dept_id (+) AND e.terminated_on (+) IS NULL GROUP BY d.dept_id, d.name ORDER BY d.dept_id")


def current_salary(conn, emp_id):
    return one(conn, "SELECT emp_id, MAX(salary) KEEP (DENSE_RANK LAST ORDER BY effective_on) AS salary FROM salary_history "
                     "WHERE emp_id = :emp_id GROUP BY emp_id", emp_id=emp_id)


def tenure(conn, emp_id):
    return one(conn, "SELECT emp_id, TRUNC(MONTHS_BETWEEN(NVL(terminated_on, DATE '2026-11-01'), hired_on) / 12) AS years FROM employees "
                     "WHERE emp_id = :emp_id", emp_id=emp_id)


def payroll_headcount(conn):
    return one(conn, "SELECT COUNT(*) FROM employees@payroll_link")

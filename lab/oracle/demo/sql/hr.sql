-- HR: departments, employees with a manager hierarchy, salary history.
CREATE TABLE departments (dept_id NUMBER(4) PRIMARY KEY, name VARCHAR2(40) NOT NULL, cost_center VARCHAR2(10));
CREATE TABLE employees (
  emp_id       NUMBER(8) PRIMARY KEY,
  manager_id   NUMBER(8) REFERENCES employees,
  dept_id      NUMBER(4) NOT NULL REFERENCES departments,
  full_name    VARCHAR2(80) NOT NULL,
  email        VARCHAR2(120),
  hired_on     DATE NOT NULL,
  terminated_on DATE);
CREATE TABLE salary_history (
  emp_id       NUMBER(8) NOT NULL REFERENCES employees,
  effective_on DATE NOT NULL,
  salary       NUMBER(10,2) NOT NULL,
  bonus_pct    NUMBER(5,2),
  CONSTRAINT salary_history_pk PRIMARY KEY (emp_id, effective_on));
INSERT INTO departments SELECT n, 'Department ' || n, 'CC' || (100 + n) FROM gen1k WHERE n <= 30;
COMMIT;
INSERT /*+ APPEND */ INTO employees
SELECT id, CASE WHEN id > 1 THEN TRUNC((id - 2) / 8) + 1 END, 1 + MOD(id, 30), 'Employee ' || id, 'emp' || id || '@acme.example',
       DATE '2010-01-01' + MOD(id * 13, 5000) + MOD(id * 104729, 86400) / 86400, CASE WHEN MOD(id, 15) = 0 THEN DATE '2025-01-01' + MOD(id, 200) END
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 20 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO salary_history
SELECT 1 + MOD(id - 1, 20 * &scale_k), DATE '2015-01-01' + 365 * TRUNC((id - 1) / (20 * &scale_k)) + MOD(id, 28),
       40000 + MOD(id * 7919, 160000), MOD(id, 20)
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 200 * &scale_k;
COMMIT;

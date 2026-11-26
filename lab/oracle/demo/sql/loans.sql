-- LOANS: loans, amortisation schedule, and a PL/SQL package (leftover: rewrite in the application).
CREATE TABLE loans (
  loan_id      NUMBER(12) PRIMARY KEY,
  customer_id  NUMBER(12) NOT NULL,
  principal    NUMBER(14,2) NOT NULL,
  rate_pct     NUMBER(5,3) NOT NULL,
  term_months  NUMBER(3) NOT NULL,
  product      VARCHAR2(10) NOT NULL,
  originated   DATE NOT NULL,
  status       VARCHAR2(10) DEFAULT 'ACTIVE' NOT NULL);
CREATE TABLE loan_schedules (
  loan_id      NUMBER(12) NOT NULL REFERENCES loans,
  installment  NUMBER(3) NOT NULL,
  due_date     DATE NOT NULL,
  amount       NUMBER(12,2) NOT NULL,
  paid_on      DATE,
  CONSTRAINT loan_schedules_pk PRIMARY KEY (loan_id, installment));
INSERT /*+ APPEND */ INTO loans
SELECT id, 1 + MOD(id * 11, 500 * &scale_k), 5000 + MOD(id * 7919, 495000), 3 + MOD(id, 900) / 100,
       DECODE(MOD(id, 3), 0, 12, 1, 36, 60), DECODE(MOD(id, 3), 0, 'PERSONAL', 1, 'AUTO', 'MORTGAGE'),
       DATE '2021-01-01' + MOD(id * 31, 1400) + MOD(id * 104729, 86400) / 86400, DECODE(MOD(id, 30), 0, 'CLOSED', 'ACTIVE')
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 300 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO loan_schedules
SELECT 1 + MOD(id - 1, 300 * &scale_k), 1 + TRUNC((id - 1) / (300 * &scale_k)), DATE '2021-02-01' + MOD(id * 31, 1400),
       ROUND(100 + MOD(id * 7919, 400000) / 100, 2),
       CASE WHEN MOD(id, 4) > 0 THEN DATE '2021-02-01' + MOD(id * 31, 1400) + MOD(id * 7907, 86400) / 86400 END
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 1000 * &scale_k;
COMMIT;
CREATE INDEX loans_customer_ix ON loans (customer_id);
CREATE OR REPLACE PACKAGE loan_pkg AS
  FUNCTION monthly_payment(p_principal NUMBER, p_rate_pct NUMBER, p_months NUMBER) RETURN NUMBER;
  PROCEDURE close_loan(p_loan_id NUMBER);
END loan_pkg;
/
CREATE OR REPLACE PACKAGE BODY loan_pkg AS
  FUNCTION monthly_payment(p_principal NUMBER, p_rate_pct NUMBER, p_months NUMBER) RETURN NUMBER IS
    r NUMBER := p_rate_pct / 1200;
  BEGIN
    IF r = 0 THEN RETURN ROUND(p_principal / p_months, 2); END IF;
    RETURN ROUND(p_principal * r / (1 - POWER(1 + r, -p_months)), 2);
  END;
  PROCEDURE close_loan(p_loan_id NUMBER) IS
  BEGIN
    UPDATE loans SET status = 'CLOSED' WHERE loan_id = p_loan_id;
    UPDATE loan_schedules SET paid_on = NVL(paid_on, SYSDATE) WHERE loan_id = p_loan_id;
  END;
END loan_pkg;
/

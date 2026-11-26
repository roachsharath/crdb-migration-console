-- PAYMENTS (online path): payees and payments. Sequence + trigger keys, DATE with time, MERGE-friendly payees.
CREATE SEQUENCE payment_seq START WITH 2000001 INCREMENT BY 1 CACHE 100;
CREATE TABLE payment_methods (method_code VARCHAR2(10) PRIMARY KEY, name VARCHAR2(40) NOT NULL, fee_pct NUMBER(5,3));
CREATE TABLE payees (
  payee_id     NUMBER(12) PRIMARY KEY,
  name         VARCHAR2(80) NOT NULL,
  country      CHAR(2) NOT NULL,
  routing_no   VARCHAR2(20),
  created_at   DATE DEFAULT SYSDATE NOT NULL);
CREATE TABLE payments (
  payment_id   NUMBER(14) PRIMARY KEY,
  account_id   NUMBER(12) NOT NULL,
  payee_id     NUMBER(12) NOT NULL REFERENCES payees,
  method_code  VARCHAR2(10) NOT NULL REFERENCES payment_methods,
  amount       NUMBER(12,2) NOT NULL,
  currency     CHAR(3) DEFAULT 'USD' NOT NULL,
  status       VARCHAR2(10) DEFAULT 'PENDING' NOT NULL,
  reference    VARCHAR2(40),
  created_at   DATE DEFAULT SYSDATE NOT NULL,
  settled_at   DATE);
CREATE OR REPLACE TRIGGER payments_bi BEFORE INSERT ON payments FOR EACH ROW
WHEN (NEW.payment_id IS NULL)
BEGIN
  :NEW.payment_id := payment_seq.NEXTVAL;
END;
/
INSERT INTO payment_methods VALUES ('ACH', 'ACH transfer', 0.000);
INSERT INTO payment_methods VALUES ('WIRE', 'Wire transfer', 0.150);
INSERT INTO payment_methods VALUES ('CARD', 'Card payment', 1.900);
INSERT INTO payment_methods VALUES ('RTP', 'Real-time payment', 0.050);
COMMIT;
INSERT /*+ APPEND */ INTO payees
SELECT id, 'Payee ' || id, DECODE(MOD(id, 5), 0, 'GB', 1, 'DE', 2, 'IN', 'US'), LPAD(MOD(id * 7919, 999999999), 9, '0'),
       DATE '2020-01-01' + MOD(id * 13, 1500) + MOD(id * 104729, 86400) / 86400
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 100 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO payments
SELECT id, 1 + MOD(id * 3, 800 * &scale_k), 1 + MOD(id * 7, 100 * &scale_k), DECODE(MOD(id, 4), 0, 'ACH', 1, 'WIRE', 2, 'CARD', 'RTP'),
       ROUND(5 + MOD(id * 7919, 500000) / 100, 2), DECODE(MOD(id, 10), 0, 'EUR', 1, 'GBP', 'USD'),
       DECODE(MOD(id, 50), 0, 'FAILED', 1, 'PENDING', 'SETTLED'), 'INV-' || id,
       DATE '2024-01-01' + MOD(id * 31, 650) + MOD(id * 104729, 86400) / 86400,
       CASE WHEN MOD(id, 50) > 1 THEN DATE '2024-01-01' + MOD(id * 31, 650) + 1 + MOD(id * 7907, 86400) / 86400 END
FROM (SELECT (c.n - 1) * 1000000 + (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b, (SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 2) c)
WHERE id <= 1500 * &scale_k;
COMMIT;
CREATE INDEX payments_account_ix ON payments (account_id);
CREATE INDEX payments_created_ix ON payments (created_at);
CREATE TABLE replicator_sentinel (keycol NUMBER PRIMARY KEY, lastscn NUMBER);
-- what the DBA script from mm prepare grants: Replicator writes its progress here
GRANT SELECT, INSERT, UPDATE ON replicator_sentinel TO &mig_user;

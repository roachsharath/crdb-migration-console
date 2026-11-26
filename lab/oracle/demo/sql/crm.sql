-- CRM: customers and contact history. Oracle idioms: sequence keys, function-based index, (+) view.
CREATE SEQUENCE customer_seq START WITH 600001 INCREMENT BY 1 CACHE 100;
CREATE TABLE segments (segment_code VARCHAR2(10) PRIMARY KEY, name VARCHAR2(40) NOT NULL, min_score NUMBER(3));
CREATE TABLE customers (
  customer_id  NUMBER(12) PRIMARY KEY,
  first_name   VARCHAR2(40) NOT NULL,
  last_name    VARCHAR2(40) NOT NULL,
  email        VARCHAR2(120),
  phone        VARCHAR2(20),
  segment_code VARCHAR2(10) REFERENCES segments,
  status       CHAR(1) DEFAULT 'A' CHECK (status IN ('A','I','S')),
  credit_score NUMBER(3),
  created_at   DATE DEFAULT SYSDATE NOT NULL,
  updated_at   TIMESTAMP DEFAULT SYSTIMESTAMP);
CREATE TABLE contacts (
  contact_id   NUMBER(12) PRIMARY KEY,
  customer_id  NUMBER(12) NOT NULL REFERENCES customers,
  channel      VARCHAR2(10) NOT NULL,
  note         VARCHAR2(400),
  contacted_at DATE NOT NULL);
INSERT INTO segments VALUES ('MASS', 'Mass market', 300);
INSERT INTO segments VALUES ('AFFL', 'Affluent', 650);
INSERT INTO segments VALUES ('PRIV', 'Private', 750);
INSERT INTO segments VALUES ('SMB', 'Small business', 500);
COMMIT;
INSERT /*+ APPEND */ INTO customers
SELECT id, 'First' || MOD(id, 997), 'Last' || MOD(id * 7, 1999),
       CASE WHEN MOD(id, 17) = 0 THEN NULL ELSE 'user' || id || '@example.com' END,
       '+1-555-' || LPAD(MOD(id, 10000), 4, '0'),
       DECODE(MOD(id, 4), 0, 'MASS', 1, 'AFFL', 2, 'PRIV', 'SMB'),
       DECODE(MOD(id, 20), 0, 'I', 1, 'S', 'A'), 300 + MOD(id * 31, 550),
       DATE '2022-01-01' + MOD(id * 7919, 1000) + MOD(id * 104729, 86400) / 86400,
       TIMESTAMP '2024-01-01 00:00:00' + NUMTODSINTERVAL(MOD(id * 13, 30000000), 'SECOND')
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 500 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO contacts
SELECT id, 1 + MOD(id * 7, 500 * &scale_k), DECODE(MOD(id, 3), 0, 'EMAIL', 1, 'PHONE', 'BRANCH'),
       'Contact note ' || id, DATE '2023-01-01' + MOD(id * 13, 600) + MOD(id * 7907, 86400) / 86400
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 500 * &scale_k;
COMMIT;
CREATE INDEX contacts_customer_ix ON contacts (customer_id);
CREATE INDEX customers_email_ix ON customers (UPPER(email));
CREATE OR REPLACE VIEW v_customer_summary AS
  SELECT c.customer_id, c.first_name || ' ' || c.last_name AS full_name, NVL(c.email, 'n/a') AS email,
         DECODE(c.status, 'A', 'Active', 'I', 'Inactive', 'Suspended') AS status_label, COUNT(k.contact_id) AS contacts
  FROM customers c, contacts k
  WHERE c.customer_id = k.customer_id (+)
  GROUP BY c.customer_id, c.first_name, c.last_name, c.email, c.status;

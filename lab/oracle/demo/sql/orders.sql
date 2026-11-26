-- ORDERS (online path): commerce orders and lines.
CREATE SEQUENCE order_seq START WITH 1000001 INCREMENT BY 1 CACHE 100;
CREATE TABLE orders (
  order_id     NUMBER(12) PRIMARY KEY,
  customer_id  NUMBER(12) NOT NULL,
  order_date   DATE DEFAULT SYSDATE NOT NULL,
  status       VARCHAR2(10) DEFAULT 'NEW' NOT NULL,
  region       VARCHAR2(10),
  total        NUMBER(12,2) DEFAULT 0 NOT NULL,
  shipped_at   DATE);
CREATE TABLE order_items (
  order_id     NUMBER(12) NOT NULL REFERENCES orders,
  line_no      NUMBER(4) NOT NULL,
  product_id   NUMBER(10) NOT NULL,
  qty          NUMBER(6) NOT NULL,
  unit_price   NUMBER(10,2) NOT NULL,
  CONSTRAINT order_items_pk PRIMARY KEY (order_id, line_no));
INSERT /*+ APPEND */ INTO orders
SELECT id, 1 + MOD(id * 7, 500 * &scale_k), DATE '2024-01-01' + MOD(id * 31, 650) + MOD(id * 104729, 86400) / 86400,
       DECODE(MOD(id, 10), 0, 'NEW', 1, 'CANCELLED', 'SHIPPED'), DECODE(MOD(id, 4), 0, 'us-east', 1, 'us-west', 2, 'eu-west', 'ap-south'),
       0, CASE WHEN MOD(id, 10) > 1 THEN DATE '2024-01-03' + MOD(id * 31, 650) + MOD(id * 7907, 86400) / 86400 END
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 1000 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO order_items
SELECT 1 + MOD(id - 1, 1000 * &scale_k), 1 + TRUNC((id - 1) / (1000 * &scale_k)), 1 + MOD(id * 13, 50 * &scale_k),
       1 + MOD(id, 5), ROUND(2 + MOD(id * 7919, 30000) / 100, 2)
FROM (SELECT (c.n - 1) * 1000000 + (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b, (SELECT LEVEL AS n FROM dual CONNECT BY LEVEL <= 2) c)
WHERE id <= 1500 * &scale_k;
COMMIT;
UPDATE orders o SET total = (SELECT NVL(SUM(qty * unit_price), 0) FROM order_items i WHERE i.order_id = o.order_id);
COMMIT;
CREATE INDEX orders_customer_ix ON orders (customer_id);
CREATE INDEX orders_date_ix ON orders (order_date);
CREATE TABLE replicator_sentinel (keycol NUMBER PRIMARY KEY, lastscn NUMBER);
-- what the DBA script from mm prepare grants: Replicator writes its progress here
GRANT SELECT, INSERT, UPDATE ON replicator_sentinel TO &mig_user;

-- INVENTORY: category tree (CONNECT BY in the app), products, warehouses, stock levels.
CREATE TABLE categories (category_id NUMBER(6) PRIMARY KEY, parent_id NUMBER(6) REFERENCES categories, name VARCHAR2(60) NOT NULL);
CREATE TABLE warehouses (warehouse_id NUMBER(4) PRIMARY KEY, code VARCHAR2(10) NOT NULL UNIQUE, city VARCHAR2(40) NOT NULL);
CREATE TABLE products (
  product_id   NUMBER(10) PRIMARY KEY,
  sku          VARCHAR2(20) NOT NULL UNIQUE,
  name         VARCHAR2(80) NOT NULL,
  category_id  NUMBER(6) NOT NULL REFERENCES categories,
  list_price   NUMBER(10,2) NOT NULL,
  discontinued NUMBER(1) DEFAULT 0,
  created_at   DATE DEFAULT SYSDATE NOT NULL);
CREATE TABLE stock (
  product_id   NUMBER(10) NOT NULL REFERENCES products,
  warehouse_id NUMBER(4) NOT NULL REFERENCES warehouses,
  on_hand      NUMBER(8) NOT NULL,
  reorder_at   NUMBER(8) DEFAULT 10 NOT NULL,
  counted_at   DATE NOT NULL,
  CONSTRAINT stock_pk PRIMARY KEY (product_id, warehouse_id));
INSERT INTO categories SELECT n, CASE WHEN n > 10 THEN 1 + MOD(n, 10) END, 'Category ' || n FROM gen1k WHERE n <= 200;
INSERT INTO warehouses SELECT n, 'WH' || LPAD(n, 2, '0'), DECODE(MOD(n, 4), 0, 'Newark', 1, 'Reno', 2, 'Dublin', 'Pune') FROM gen1k WHERE n <= 10;
COMMIT;
INSERT /*+ APPEND */ INTO products
SELECT id, 'SKU-' || LPAD(id, 8, '0'), 'Product ' || id, 1 + MOD(id * 7, 200), ROUND(1 + MOD(id * 7919, 99900) / 100, 2),
       DECODE(MOD(id, 33), 0, 1, 0), DATE '2019-01-01' + MOD(id * 13, 2000) + MOD(id * 104729, 86400) / 86400
FROM (SELECT (a.n - 1) * 1000 + b.n AS id FROM gen1k a, gen1k b) WHERE id <= 50 * &scale_k;
COMMIT;
INSERT /*+ APPEND */ INTO stock
SELECT p.product_id, w.warehouse_id, MOD(p.product_id * w.warehouse_id * 7, 900), 10 + MOD(p.product_id, 40),
       DATE '2025-09-01' + MOD(p.product_id + w.warehouse_id, 60) + MOD(p.product_id * 104729, 86400) / 86400
FROM products p, warehouses w;
COMMIT;

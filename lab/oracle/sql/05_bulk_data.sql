-- Run as APP in FREEPDB1:  lab.sh bulk [--customers N]
-- Adds a large amount of data to every table, set-based and committed per chunk,
-- so the lab exercises a realistic full load and the same object types as before:
--   CUSTOMERS            sequence-filled key (trigger skipped: key supplied), CLOB notes, NUMBER(1) flag
--   ORDERS               identity key, interval partitions (dates 2024-2026), RAW(16) SYS_GUID default
--   ORDER_ITEMS          composite key, deferrable FK
--   CUSTOMER_ADDRESSES   object type column (every 10th new customer)
--   PRODUCT_DOCUMENTS_…  XMLTYPE + BLOB
--   AUDIT_LOG            no primary key
--   EMPLOYEES            self-referencing hierarchy (up to 1,000)
--   MV_DAILY_SALES       complete refresh; statistics gathered at the end
-- &customers = customers to add (default 200,000): ~6 orders and ~15 items each.
WHENEVER SQLERROR EXIT SQL.SQLCODE ROLLBACK
SET SERVEROUTPUT ON SIZE UNLIMITED VERIFY OFF FEEDBACK OFF
DECLARE
  add_cust CONSTANT PLS_INTEGER := &customers;
  chunk    CONSTANT PLS_INTEGER := 25000;
  done PLS_INTEGER := 0;
  n    PLS_INTEGER;
  c_lo NUMBER; c_hi NUMBER; o_before NUMBER; c_start NUMBER; e0 NUMBER; d0 NUMBER;
  t0 NUMBER := DBMS_UTILITY.GET_TIME;
  PROCEDURE say(m VARCHAR2) IS BEGIN DBMS_OUTPUT.PUT_LINE(TO_CHAR(SYSDATE, 'HH24:MI:SS') || ' ' || m); END;
BEGIN
  SELECT NVL(MAX(customer_id), 0) INTO c_start FROM customers;

  -- employees: fill the hierarchy up to 1,000 (manager always has a smaller id)
  SELECT NVL(MAX(emp_id), 0) INTO e0 FROM employees;
  INSERT INTO employees (emp_id, emp_name, manager_id, hired)
  SELECT e0 + LEVEL, 'Employee ' || (e0 + LEVEL), TRUNC((e0 + LEVEL - 2) / 6) + 1, DATE '2016-01-01' + MOD(e0 + LEVEL, 3000)
  FROM dual WHERE e0 < 1000 CONNECT BY LEVEL <= 1000 - e0;   -- CONNECT BY LEVEL <= 0 would still return one row
  say('employees: ' || SQL%ROWCOUNT || ' added');
  COMMIT;

  WHILE done < add_cust LOOP
    n := LEAST(chunk, add_cust - done);
    SELECT NVL(MAX(customer_id), 0) INTO c_lo FROM customers;
    SELECT NVL(MAX(order_id), 0) INTO o_before FROM orders;

    INSERT INTO customers (customer_id, full_name, email, status, is_vip, credit_limit, created_at, notes)
    SELECT customer_seq.NEXTVAL, 'Customer B' || r,
           CASE WHEN MOD(r, 17) = 0 THEN NULL ELSE 'bulk' || r || '@example.com' END,
           DECODE(MOD(r, 10), 0, 'I', 9, 'S', 'A'), CASE WHEN MOD(r, 25) = 0 THEN 1 ELSE 0 END,
           ROUND(DBMS_RANDOM.VALUE(500, 50000), 2), DATE '2024-01-01' + MOD(r, 1000) + DBMS_RANDOM.VALUE(0, 1),
           CASE WHEN MOD(r, 200) = 0 THEN TO_CLOB(RPAD('bulk note ', 4000, 'x')) || RPAD('y', 2000, 'y') END
    FROM (SELECT done + LEVEL AS r FROM dual CONNECT BY LEVEL <= n);
    SELECT MAX(customer_id) INTO c_hi FROM customers;

    INSERT INTO orders (customer_id, order_date, amount, currency, region)
    SELECT c.customer_id, DATE '2024-01-01' + MOD(c.customer_id * 13 + g.k * 29, 1000) + DBMS_RANDOM.VALUE(0, 1),
           ROUND(DBMS_RANDOM.VALUE(5, 900), 2), 'USD',
           DECODE(MOD(c.customer_id + g.k, 3), 0, 'us-east', 1, 'us-west', 'eu-west')
    FROM customers c CROSS JOIN (SELECT LEVEL AS k FROM dual CONNECT BY LEVEL <= 6) g
    WHERE c.customer_id > c_lo AND c.customer_id <= c_hi;

    INSERT INTO order_items (order_id, line_no, product_code, qty, unit_price)
    SELECT o.order_id, g.k, 'SKU-' || LPAD(MOD(o.order_id + g.k, 500), 4, '0'), MOD(g.k, 5) + 1, ROUND(DBMS_RANDOM.VALUE(1, 200), 2)
    FROM orders o JOIN (SELECT LEVEL AS k FROM dual CONNECT BY LEVEL <= 4) g ON g.k <= MOD(o.order_id, 4) + 1
    -- only this chunk's new customers: live writes may add orders (with items) at the same time
    WHERE o.order_id > o_before AND o.customer_id > c_lo AND o.customer_id <= c_hi;

    COMMIT;
    done := done + n;
    say('customers +' || done || ' of ' || add_cust || ' (with orders and items), ' || ROUND((DBMS_UTILITY.GET_TIME - t0) / 100) || 's');
  END LOOP;

  INSERT INTO customer_addresses (customer_id, home)
  SELECT customer_id, address_t(customer_id || ' Market St', DECODE(MOD(customer_id, 4), 0, 'Austin', 1, 'Denver', 2, 'Boston', 'Seattle'), LPAD(MOD(customer_id, 99999), 5, '0'))
  FROM customers WHERE customer_id > c_start AND MOD(customer_id, 10) = 0;
  say('customer_addresses (object type): ' || SQL%ROWCOUNT || ' added');
  COMMIT;

  SELECT NVL(MAX(doc_id), 0) INTO d0 FROM product_documents_with_a_very_long_table_name;
  INSERT INTO product_documents_with_a_very_long_table_name (doc_id, product_code, spec_xml, manual_pdf)
  SELECT d0 + LEVEL, 'SKU-' || LPAD(MOD(d0 + LEVEL, 500), 4, '0'),
         XMLTYPE('<spec><sku>SKU-' || (d0 + LEVEL) || '</sku><weight>' || MOD(LEVEL, 30) || '</weight><colour>' ||
                 DECODE(MOD(LEVEL, 3), 0, 'red', 1, 'blue', 'green') || '</colour></spec>'),
         TO_BLOB(UTL_RAW.CAST_TO_RAW(RPAD('PDF-' || (d0 + LEVEL), 2000, 'z')))
  FROM dual CONNECT BY LEVEL <= 5000;
  COMMIT;
  say('product documents (XMLTYPE + BLOB): 5000 added');

  INSERT INTO audit_log (logged_at, actor, action, detail)
  SELECT SYSTIMESTAMP - NUMTODSINTERVAL(LEVEL, 'MINUTE'), 'BULK', DECODE(MOD(LEVEL, 3), 0, 'LOGIN', 1, 'EXPORT', 'UPDATE'), 'bulk audit row ' || LEVEL
  FROM dual CONNECT BY LEVEL <= 100000;
  COMMIT;
  say('audit_log (no primary key): 100000 added');

  DBMS_MVIEW.REFRESH('MV_DAILY_SALES');
  say('mv_daily_sales refreshed');
  DBMS_STATS.GATHER_SCHEMA_STATS(USER, estimate_percent => 10);
  say('statistics gathered; total ' || ROUND((DBMS_UTILITY.GET_TIME - t0) / 100) || 's');
END;
/
SET HEADING OFF
SELECT 'TOTALS customers=' || (SELECT COUNT(*) FROM customers) || ' orders=' || (SELECT COUNT(*) FROM orders) ||
       ' items=' || (SELECT COUNT(*) FROM order_items) || ' addresses=' || (SELECT COUNT(*) FROM customer_addresses) ||
       ' docs=' || (SELECT COUNT(*) FROM product_documents_with_a_very_long_table_name) ||
       ' audit=' || (SELECT COUNT(*) FROM audit_log) || ' employees=' || (SELECT COUNT(*) FROM employees) FROM dual;
EXIT

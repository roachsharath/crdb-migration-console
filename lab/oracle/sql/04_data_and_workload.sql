-- Run as APP in FREEPDB1. Seeds data (&customers customers, ~3 orders each) and
-- creates the scheduler job that generates live writes for the online path.
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET VERIFY OFF

DECLARE
  n_cust CONSTANT PLS_INTEGER := &customers;
BEGIN
  INSERT INTO employees VALUES (1, 'Ada CEO', NULL, DATE '2015-01-05');
  FOR i IN 2 .. 60 LOOP
    INSERT INTO employees VALUES (i, 'Employee ' || i, TRUNC((i - 2) / 6) + 1, DATE '2016-01-01' + i * 11);
  END LOOP;

  FOR i IN 1 .. n_cust LOOP
    INSERT INTO customers (full_name, email, status, is_vip, credit_limit, created_at, notes)
    VALUES ('Customer ' || i,
            CASE WHEN MOD(i, 17) = 0 THEN '' ELSE 'cust' || i || '@example.com' END,  -- '' is NULL in Oracle
            DECODE(MOD(i, 10), 0, 'I', 9, 'S', 'A'),
            CASE WHEN MOD(i, 25) = 0 THEN 1 ELSE 0 END,
            ROUND(DBMS_RANDOM.VALUE(500, 50000), 2),
            DATE '2024-01-01' + MOD(i, 600) + DBMS_RANDOM.VALUE(0, 1),
            CASE WHEN MOD(i, 50) = 0 THEN RPAD('long note ', 6000, 'x') END);
    IF MOD(i, 4) = 0 THEN
      INSERT INTO customer_addresses VALUES (i, address_t(i || ' Main St', 'Springfield', LPAD(MOD(i, 99999), 5, '0')));
    END IF;
  END LOOP;
  COMMIT;

  FOR i IN 1 .. n_cust * 3 LOOP
    order_pkg.place_order(MOD(i * 7, n_cust) + 1, MOD(i, 4) + 1);
    IF MOD(i, 1000) = 0 THEN COMMIT; END IF;
  END LOOP;
  -- spread order dates over 2024-2026 so interval partitions get created
  UPDATE orders SET order_date = DATE '2024-01-01' + MOD(order_id * 13, 1000) + DBMS_RANDOM.VALUE(0, 1);
  COMMIT;

  FOR i IN 1 .. 200 LOOP
    INSERT INTO product_documents_with_a_very_long_table_name (doc_id, product_code, spec_xml, manual_pdf)
    VALUES (i, 'SKU-' || LPAD(i, 4, '0'),
            XMLTYPE('<spec><sku>SKU-' || i || '</sku><weight>' || MOD(i, 30) || '</weight></spec>'),
            UTL_RAW.CAST_TO_RAW(RPAD('PDF', 2000, 'z')));
  END LOOP;
  COMMIT;
END;
/

BEGIN DBMS_MVIEW.REFRESH('MV_DAILY_SALES'); END;
/
BEGIN DBMS_STATS.GATHER_SCHEMA_STATS(USER); END;
/

-- Live workload: one order every second + an occasional credit-limit update.
-- Created disabled; `lab.sh workload start|stop` toggles it.
BEGIN
  DBMS_SCHEDULER.CREATE_JOB(
    job_name        => 'MM_LAB_WORKLOAD',
    job_type        => 'PLSQL_BLOCK',
    job_action      => q'[
      DECLARE n NUMBER; BEGIN
        SELECT MAX(customer_id) INTO n FROM customers;
        FOR i IN 1 .. 55 LOOP
          order_pkg.place_order(TRUNC(DBMS_RANDOM.VALUE(1, n)), TRUNC(DBMS_RANDOM.VALUE(1, 5)));
          IF MOD(i, 5) = 0 THEN
            UPDATE customers SET credit_limit = credit_limit + 100 WHERE customer_id = TRUNC(DBMS_RANDOM.VALUE(1, n));
          END IF;
          COMMIT;
          DBMS_SESSION.SLEEP(1);
        END LOOP;
      END;]',
    repeat_interval => 'FREQ=MINUTELY;INTERVAL=1',
    enabled         => FALSE,
    comments        => 'Migration Method lab workload');
END;
/
SELECT 'customers='||(SELECT COUNT(*) FROM customers)||' orders='||(SELECT COUNT(*) FROM orders)||
       ' items='||(SELECT COUNT(*) FROM order_items) AS seeded FROM dual;
EXIT

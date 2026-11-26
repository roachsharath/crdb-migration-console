-- Run as APP in FREEPDB1 (lab.sh creates it on first `workload start heavy`).
-- Heavy live writes for the online path: every second about 10 new orders (with items),
-- 3 customer credit updates (fires the audit trigger), 1 order amount update and
-- 1 delete of a recent order with its items. Inserts, updates and deletes all reach CDC.
WHENEVER SQLERROR EXIT SQL.SQLCODE
BEGIN
  DBMS_SCHEDULER.CREATE_JOB(
    job_name        => 'MM_LAB_WORKLOAD_HEAVY',
    job_type        => 'PLSQL_BLOCK',
    job_action      => q'[
      DECLARE n NUMBER; o NUMBER; BEGIN
        SELECT MAX(customer_id) INTO n FROM customers;
        FOR i IN 1 .. 55 LOOP
          FOR j IN 1 .. 10 LOOP
            BEGIN order_pkg.place_order(TRUNC(DBMS_RANDOM.VALUE(1, n)), TRUNC(DBMS_RANDOM.VALUE(1, 5)));
            EXCEPTION WHEN OTHERS THEN NULL; END;   -- a gap in customer ids just skips that order
          END LOOP;
          UPDATE customers SET credit_limit = credit_limit + 10
           WHERE customer_id IN (TRUNC(DBMS_RANDOM.VALUE(1, n)), TRUNC(DBMS_RANDOM.VALUE(1, n)), TRUNC(DBMS_RANDOM.VALUE(1, n)));
          SELECT MAX(order_id) INTO o FROM orders;
          UPDATE orders SET amount = amount + 1 WHERE order_id = o - TRUNC(DBMS_RANDOM.VALUE(1, 50000));
          o := o - TRUNC(DBMS_RANDOM.VALUE(100, 5000));
          DELETE FROM order_items WHERE order_id = o;
          DELETE FROM orders WHERE order_id = o;
          COMMIT;
          DBMS_SESSION.SLEEP(1);
        END LOOP;
      END;]',
    repeat_interval => 'FREQ=MINUTELY;INTERVAL=1',
    enabled         => FALSE,
    comments        => 'Migration Method lab workload (heavy)');
END;
/
EXIT

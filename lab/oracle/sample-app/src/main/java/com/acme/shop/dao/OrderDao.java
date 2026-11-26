package com.acme.shop.dao;

import org.springframework.jdbc.core.JdbcTemplate;
import java.util.List;
import java.util.Map;

public class OrderDao {
    private final JdbcTemplate jdbc;
    public OrderDao(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    public List<Map<String, Object>> customerOrderTotals() {
        return jdbc.queryForList("SELECT c.customer_id, c.full_name, COUNT(o.order_id) AS orders, NVL(SUM(o.amount), 0) AS total "
            + "FROM customers c, orders o WHERE c.customer_id = o.customer_id (+) AND c.customer_id <= 200 "
            + "GROUP BY c.customer_id, c.full_name ORDER BY c.customer_id");
    }

    public List<Map<String, Object>> topOrders() {
        return jdbc.queryForList("SELECT * FROM (SELECT order_id, customer_id, amount FROM orders ORDER BY amount DESC, order_id) WHERE ROWNUM <= 10");
    }

    public List<Map<String, Object>> ordersForCustomer(long customerId) {
        return jdbc.queryForList("SELECT order_id, TO_CHAR(order_date, 'YYYY-MM-DD') AS day, amount FROM orders "
            + "WHERE customer_id = ? ORDER BY order_date, order_id", customerId);
    }

    public List<Map<String, Object>> monthlyRevenue() {
        return jdbc.queryForList("SELECT TO_CHAR(TRUNC(order_date, 'MM'), 'YYYY-MM') AS month, region, SUM(amount) AS revenue "
            + "FROM orders WHERE order_date >= DATE '2025-01-01' GROUP BY TRUNC(order_date, 'MM'), region ORDER BY 1, 2");
    }

    public List<Map<String, Object>> orderLines(long orderId) {
        return jdbc.queryForList("SELECT o.order_id, LISTAGG(i.product_code, ',') WITHIN GROUP (ORDER BY i.line_no) AS products, "
            + "SUM(i.qty * i.unit_price) AS total FROM orders o, order_items i WHERE i.order_id = o.order_id AND o.order_id = ? "
            + "GROUP BY o.order_id", orderId);
    }

    public List<Map<String, Object>> recentOrders() {
        return jdbc.queryForList("SELECT order_id, amount FROM orders WHERE order_date > SYSDATE - 30 ORDER BY order_id");
    }

    public List<Map<String, Object>> productsNotOrderedInEu() {
        return jdbc.queryForList("SELECT product_code FROM order_items MINUS SELECT i.product_code FROM order_items i, orders o "
            + "WHERE i.order_id = o.order_id AND o.region = 'eu-west'");
    }

    public void placeOrder(long customerId, int lines) {
        jdbc.update("{call order_pkg.place_order(?, ?)}", customerId, lines);
    }

    public int markShipped(String rowId) {
        return jdbc.update("UPDATE orders SET currency = 'USD' WHERE ROWID = ?", rowId);
    }

    public List<Map<String, Object>> regionLabel() {
        return jdbc.queryForList("SELECT region, DECODE(region, 'us-east', 'US East', 'us-west', 'US West', 'Europe') AS label, COUNT(*) AS n "
            + "FROM orders GROUP BY region ORDER BY region");
    }

    public int documentSize(long docId) {
        return jdbc.queryForObject("SELECT DBMS_LOB.GETLENGTH(manual_pdf) FROM product_documents_with_a_very_long_table_name WHERE doc_id = ?", Integer.class, docId);
    }

    public String productWeight(long docId) {
        return jdbc.queryForObject("SELECT EXTRACTVALUE(spec_xml, '/spec/weight') FROM product_documents_with_a_very_long_table_name WHERE doc_id = ?", String.class, docId);
    }
}

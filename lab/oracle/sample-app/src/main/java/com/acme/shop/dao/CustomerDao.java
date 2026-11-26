package com.acme.shop.dao;

import org.springframework.jdbc.core.JdbcTemplate;
import java.util.List;
import java.util.Map;

public class CustomerDao {
    private final JdbcTemplate jdbc;
    public CustomerDao(JdbcTemplate jdbc) { this.jdbc = jdbc; }

    public long nextCustomerId() {
        return jdbc.queryForObject("SELECT customer_seq.NEXTVAL FROM DUAL", Long.class);
    }

    public Map<String, Object> profile(long id) {
        return jdbc.queryForMap("SELECT customer_id, full_name, NVL(email, 'no-email') AS email, "
            + "DECODE(status, 'A', 'Active', 'I', 'Inactive', 'S', 'Suspended', 'Unknown') AS status_label, "
            + "credit_limit FROM customers WHERE customer_id = ?", id);
    }

    public List<Map<String, Object>> vipCustomers() {
        return jdbc.queryForList("SELECT customer_id, full_name FROM customers WHERE is_vip = 1 AND ROWNUM <= 20");
    }

    public List<Map<String, Object>> customersWithoutEmail() {
        // Oracle stores '' as NULL, so this has always meant "email is missing"
        return jdbc.queryForList("SELECT customer_id, full_name FROM customers WHERE email IS NULL OR email = '' ORDER BY customer_id");
    }

    public List<Map<String, Object>> newCustomersThisYear() {
        return jdbc.queryForList("SELECT COUNT(*) AS n FROM customers WHERE created_at >= TRUNC(SYSDATE, 'YYYY') - 3650");
    }

    public int raiseCreditLimit(long id, double amount) {
        return jdbc.update("UPDATE customers SET credit_limit = NVL(credit_limit, 0) + ? WHERE customer_id = ?", amount, id);
    }

    public void upsertCustomer(long id, String name, String email) {
        jdbc.update("MERGE INTO customers c USING (SELECT ? AS customer_id, ? AS full_name, ? AS email FROM DUAL) s "
            + "ON (c.customer_id = s.customer_id) "
            + "WHEN MATCHED THEN UPDATE SET c.full_name = s.full_name, c.email = s.email "
            + "WHEN NOT MATCHED THEN INSERT (customer_id, full_name, email) VALUES (s.customer_id, s.full_name, s.email)", id, name, email);
    }

    public Map<String, Object> statusBreakdown() {
        return jdbc.queryForMap("SELECT SUM(DECODE(status, 'A', 1, 0)) AS active, SUM(DECODE(status, 'I', 1, 0)) AS inactive, "
            + "SUM(DECODE(status, 'S', 1, 0)) AS suspended FROM customers");
    }
}

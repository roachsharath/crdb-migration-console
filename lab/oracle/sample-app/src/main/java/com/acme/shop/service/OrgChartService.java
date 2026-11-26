package com.acme.shop.service;

import java.sql.CallableStatement;
import java.sql.Connection;
import oracle.jdbc.OracleTypes;

public class OrgChartService {
    static final String ORG_CHART =
        "SELECT LEVEL AS depth, emp_id, emp_name FROM employees START WITH emp_id = 1 CONNECT BY PRIOR emp_id = manager_id ORDER BY depth, emp_id";

    static final String REPORTS_TO =
        "SELECT emp_id, emp_name, manager_id FROM employees WHERE manager_id = ? ORDER BY emp_id";

    public void topCustomers(Connection c) throws Exception {
        try (CallableStatement cs = c.prepareCall("BEGIN ? := order_pkg.top_customers(?); END;")) {
            cs.registerOutParameter(1, OracleTypes.CURSOR);
            cs.setInt(2, 5);
            cs.execute();
        }
    }
}

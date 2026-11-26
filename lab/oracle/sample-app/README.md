# Lab fixture: "Acme Shop" Oracle application

A small application written for the Migration Method lab, modelled on a typical Oracle OLTP code base
(Spring/JDBC DAOs, a MyBatis mapper, a Python batch job, Oracle JDBC configuration). It queries the lab's
APP schema, so `mm appverify` can run every statement on Oracle and on CockroachDB against the same
migrated data. It isn't customer code. The Oracle idioms in it are the common ones: NVL, DECODE, SYSDATE,
DUAL, sequences, ROWNUM, (+) joins, CONNECT BY, MERGE, LISTAGG, TO_CHAR/TRUNC dates, '' vs NULL, a
stored-procedure call, XMLTYPE and DBMS_LOB.

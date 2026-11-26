# Acme Financial (demo application)

A Python service written for the Migration Method demo. It isn't customer code: it's modelled on a typical
Oracle estate, one package per schema (CRM, ACCOUNTS, PAYMENTS, LOANS, CARDS, ORDERS, INVENTORY, HR, AUDIT,
REPORTING), raw SQL through python-oracledb, and the Oracle idioms real code bases use (NVL, DECODE, SYSDATE,
sequences, ROWNUM paging, (+) joins, CONNECT BY, MERGE, LISTAGG, PIVOT, KEEP, packages, a database link, DBMS_*).

    pip install -r requirements.txt
    export ACME_DB=host:1521/ORCL ACME_PASSWORD=...      # each package connects as its schema owner ACME_<NAME>
    python -m acme report                                 # read paths of every package
    python -m acme workload --rate 5                      # live traffic: new payments and orders, settlements, shipping

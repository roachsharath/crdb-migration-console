-- Run as SYSDBA in CDB$ROOT. Creates the lab users with the least privileges
-- each migration role needs. Passwords come from SQL*Plus substitution
-- variables so nothing is hard-coded: &app_pw &collect_pw &molt_pw &pdb
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET VERIFY OFF

-- CDB-level LogMiner user for MOLT Replicator (recipes/oracle.md Phase 5)
CREATE USER c##migration_user IDENTIFIED BY "&molt_pw" CONTAINER=ALL;
GRANT CREATE SESSION, SET CONTAINER, LOGMINING, SELECT ANY TRANSACTION,
      EXECUTE_CATALOG_ROLE, SELECT_CATALOG_ROLE, SELECT ANY DICTIONARY TO c##migration_user CONTAINER=ALL;
-- SELECT_CATALOG_ROLE: DBMS_METADATA.GET_DDL on the application schema (mm convert)
GRANT SELECT ON V_$LOGMNR_CONTENTS TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$LOG TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$LOGFILE TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$ARCHIVED_LOG TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$DATABASE TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$TRANSACTION TO c##migration_user CONTAINER=ALL;
GRANT SELECT ON V_$SESSION TO c##migration_user CONTAINER=ALL;
GRANT SELECT ANY TABLE, FLASHBACK ANY TABLE TO c##migration_user CONTAINER=ALL;
GRANT EXECUTE ON DBMS_LOGMNR TO c##migration_user CONTAINER=ALL;
GRANT EXECUTE ON DBMS_LOGMNR_D TO c##migration_user CONTAINER=ALL;

ALTER SESSION SET CONTAINER = &pdb;

-- Application owner (the "customer" schema)
CREATE USER app IDENTIFIED BY "&app_pw" DEFAULT TABLESPACE users QUOTA UNLIMITED ON users;
GRANT CREATE SESSION, CREATE TABLE, CREATE VIEW, CREATE SEQUENCE, CREATE PROCEDURE,
      CREATE TRIGGER, CREATE TYPE, CREATE SYNONYM, CREATE MATERIALIZED VIEW,
      CREATE DATABASE LINK, CREATE JOB TO app;
GRANT EXECUTE ON DBMS_LOCK TO app;

-- Read-only diagnostic user (collectors/oracle/README.md)
CREATE USER mm_collect IDENTIFIED BY "&collect_pw";
GRANT CREATE SESSION, SELECT_CATALOG_ROLE, SELECT ANY DICTIONARY TO mm_collect;

-- Application users whose open transactions MOLT Fetch waits on
CREATE USER app_rw IDENTIFIED BY "&app_pw";
GRANT CREATE SESSION TO app_rw;
EXIT

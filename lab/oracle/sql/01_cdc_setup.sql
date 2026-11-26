-- Run as SYSDBA in CDB$ROOT. Turns on what MOLT Replicator (LogMiner) needs.
-- Lab only: on a real source this is a DBA change with a maintenance window.
WHENEVER SQLERROR EXIT SQL.SQLCODE
SET ECHO ON
SHUTDOWN IMMEDIATE
STARTUP MOUNT
ALTER DATABASE ARCHIVELOG;
ALTER DATABASE OPEN;
ALTER PLUGGABLE DATABASE ALL OPEN;
ALTER DATABASE ADD SUPPLEMENTAL LOG DATA;
ALTER DATABASE ADD SUPPLEMENTAL LOG DATA (ALL) COLUMNS;
-- Replicator's preflight also requires PK-level supplemental logging
ALTER DATABASE ADD SUPPLEMENTAL LOG DATA (PRIMARY KEY) COLUMNS;
ALTER DATABASE FORCE LOGGING;
ALTER SYSTEM SWITCH LOGFILE;
SELECT log_mode, supplemental_log_data_min, supplemental_log_data_pk, supplemental_log_data_all, force_logging FROM v$database;
EXIT

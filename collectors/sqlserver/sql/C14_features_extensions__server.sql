-- C14 part "server": server-scoped configuration and objects. Needs VIEW SERVER STATE / sysadmin-ish visibility; absent on Azure SQL DB.
SET NOCOUNT ON;
SELECT
  (SELECT (SELECT name, value_in_use = CAST(value_in_use AS int) FROM sys.configurations
           WHERE name IN ('clr enabled','xp_cmdshell','Database Mail XPs','Ad Hoc Distributed Queries','filestream access level','PolyBase enabled',
                          'max degree of parallelism','cost threshold for parallelism','max server memory (MB)','remote admin connections','contained database authentication')
           FOR JSON PATH)) AS configurations,
  (SELECT COUNT(*) FROM sys.servers WHERE is_linked = 1) AS linked_servers,
  (SELECT COUNT(*) FROM sys.dm_xe_sessions) AS extended_event_sessions_running,
  (SELECT COUNT(*) FROM sys.resource_governor_workload_groups WHERE name NOT IN ('internal','default')) AS resource_governor_groups,
  (SELECT FULLTEXTSERVICEPROPERTY('IsFullTextInstalled')) AS fulltext_installed,
  (SELECT CAST(SERVERPROPERTY('IsPolyBaseInstalled') AS int)) AS polybase_installed,
  (SELECT CAST(SERVERPROPERTY('IsXTPSupported') AS int)) AS inmemory_supported,
  (SELECT COUNT(*) FROM sys.dm_tran_active_transactions WHERE dtc_state <> 0) AS dtc_transactions_now
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

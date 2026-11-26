-- C13 part "msdb": SQL Agent jobs whose steps run in or reference this database. Needs msdb read; absent on Azure SQL DB.
SET NOCOUNT ON;
SELECT
  (SELECT COUNT(DISTINCT j.job_id) FROM msdb.dbo.sysjobs j JOIN msdb.dbo.sysjobsteps s ON s.job_id = j.job_id
   WHERE s.database_name = DB_NAME() OR s.command LIKE '%' + DB_NAME() + '%') AS jobs_touching_db,
  (SELECT (SELECT DISTINCT job = j.name, j.enabled, step = s.step_name, s.subsystem, s.database_name,
                  schedules = (SELECT COUNT(*) FROM msdb.dbo.sysjobschedules js WHERE js.job_id = j.job_id)
           FROM msdb.dbo.sysjobs j JOIN msdb.dbo.sysjobsteps s ON s.job_id = j.job_id
           WHERE s.database_name = DB_NAME() OR s.command LIKE '%' + DB_NAME() + '%' FOR JSON PATH)) AS job_list,
  (SELECT COUNT(*) FROM msdb.dbo.sysjobs) AS total_agent_jobs
FOR JSON PATH, WITHOUT_ARRAY_WRAPPER;

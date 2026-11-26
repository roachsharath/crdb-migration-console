# Migration Console

A local web UI over `mm`: sign in, define the Oracle source and CockroachDB target
endpoints (with **Test connection**), create a migration task, and press one button per
step while watching the live log. Every step is the same `mm` command, so the CLI and
the console can be mixed on one task.

```bash
mm-console                    # http://127.0.0.1:8790 ; first visit creates the admin user
mm-console --port 9000
```

| Page | What it does |
|---|---|
| Sign in | Local users (PBKDF2), 8-hour session, first run creates the admin |
| Endpoints | Oracle source (PDB service, optional CDB for LogMiner) and CockroachDB target. **Test connection** runs from the toolbox and checks version, privileges (incl. SELECT_CATALOG_ROLE), ARCHIVELOG, supplemental logging, FORCE LOGGING, CDB access, target database and TLS |
| Migration tasks | Create a task from two endpoints + schema + downtime window. Task page: 12-step pipeline, "Next" card with one button, tabs for Diagnostic, Migration plan, Replication, Validation, Logs |
| Diagnostic | Run it on the source endpoint, or download the kit, have the customer run it, and upload their `collector-output.json` |
| Migration plan | Recommended vs chosen path, cut-over estimate, the leftover list, schema conversion edits, DBA scripts |
| Diagnostic kit | The read-only collector as a zip with a user-creation script and instructions; runs without the console |

Confirmations: cut-over requires ticking "Writes to Oracle are frozen"; offline load,
reload and retire also ask first. Gates are enforced by `mm` itself, so a step can't be
pressed out of order even through the API.

Security: binds to 127.0.0.1 (use `--host` only behind TLS); endpoint passwords live in
`~/.mm-console/endpoints.json` and each task's `.mm.env` (mode 600) and are never sent to
the browser; session cookie HttpOnly + SameSite=Strict; cross-origin POSTs refused; report
files served with `Content-Security-Policy: default-src 'none'`; file downloads limited to
an allow-list. State: `~/.mm-console/` (override with `MM_CONSOLE_HOME`); tasks are the
`mm` workspaces in `~/migrations/`.

## Optional AI assistant

Off by default; nothing else in the console needs it. An admin turns it on in **Settings › AI assistant**
(Claude Code on the server, an Anthropic API key, or a custom command such as a Bedrock/Vertex wrapper; **Test**
checks it). When on, the Application tab offers **Ask AI to convert** per statement (convert, compile, prove on both
databases; it only counts if the results are identical) and an **Assistant** panel for questions about the task.
Sent to the model: the SQL in question with data-like string values masked, the target DDL and the question; never
table data or source files. Questions and answers are logged per task in `logs/assistant.jsonl`.

Deploying for a customer: see `DEPLOY.md` (bundle with `tools/package.sh`, install with `install.sh`).

Tested 2026-10-24 against the Oracle lab: full online migration through the console
(7/7 tables match after the freeze, write freeze 0.6 min), connection-test failure paths,
customer-uploaded diagnostic, cut-over guard, gate enforcement via the API.

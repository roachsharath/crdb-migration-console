# API routes of the Migration Console

- Purpose: list every HTTP route the console serves, who may call it, what it changes, and whether its response can
  carry credentials or endpoint details. It is written for the maintainer taking over the code.
- Sources read: `tools/console/server.py` (all 2158 lines), `tools/console/ext/brand.py`, `failback.py`, `live.py`,
  `plsql.py`, `program.py` (lines 1-330, 650-710 and 890-959 in full; the rest only grep-scanned for handlers, file
  I/O and credential use), `resilience.py`, `tools/console/README.md`, `tools/console/ext/README.md`, `bin/mm`
  lines 205-245 and 414-439 (`redact`, `run`, `collector_cmd`, `sqlplus`), the API paths called from
  `tools/console/index.html` and `ext/*.js` (grep only), `docs/maintainer/HISTORY.md` lines 1-20 and its v0.3.1 rows.
- What was not read: `program.py` lines 331-649 and 711-889 (cost model, plan, SVG and HTML rendering; grep showed no
  file writes, routes or credential use there); the bodies of `index.html`, `ext/*.js`, `app/*.py` and most of
  `bin/mm`, so what `mm` prints into job logs is not fully verified. No state files were opened (`users.json`,
  `endpoints.json`, `sandbox.json`, `ai.json`, `.mm.env` and the rest). Commit 02a99c0 was checked in repo A afterwards (section 4).
- Date: 2026-12-02
- Conventions: see QUESTIONS-FOR-KT.md. Paths without a prefix are identical in A and B. `S:N` means `tools/console/server.py` line N, and `ext/x.py:N` means `tools/console/ext/x.py` line N.
  Each table cell is [read] at the cited line unless it is marked [inferred] or [unknown].

## 1. Auth and session model

- Server: `ThreadingHTTPServer` with handler `H`. It has only `do_GET`, `do_POST` and `do_DELETE` (S:1390-1397) [read].
  There is no `do_PUT` and no `handle` override, so any other method gets the stdlib's 501 [inferred].
- Order of checks in `route()` [read S:1399-1489]:
  1. `GET /api/health` is answered before anything else (S:1403).
  2. `origin_ok()` runs next (S:1405, S:1383-1387).
  3. The unauthenticated routes follow: `/`, `/api/setup`, `/api/signup`, `/api/login`, `/api/logout` (S:1407-1476).
  4. `self.user()` must return a user, or the response is 401 (S:1478-1480).
  5. For any method other than GET, `same_origin()` must pass, or the response is 403 (S:1481-1482).
  6. `api()` then handles the request (S:1483).
  - Errors: `ValueError`, `KeyError` and `RuntimeError` give 400, `FileNotFoundError` gives 404, and anything else
    gives 500 with the exception text (S:1484-1489).
- Session cookie [read]:
  - It is `mmsid=<secrets.token_urlsafe(32)>; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800`, plus `; Secure` only
    when `MM_CONSOLE_SECURE_COOKIE=1` (S:58, S:1491-1495).
  - Logout clears it with the same flags (S:1476).
- Session storage [read]:
  - Sessions live in memory in `SESSIONS = {}` (S:88) as `{"user", "exp"}`.
  - Each request moves the expiry to 8 h ahead (S:1362-1363), but the cookie's Max-Age is set only at login (S:1495).
    So the browser drops the cookie 8 h after sign-in, while the server would accept it for longer [inferred].
  - A restart loses every session [inferred from S:88; also stated at S:2104].
  - Expired entries are never removed. Only logout (S:1475) and a password change (S:1677-1679) delete sessions
    [read; "never" is inferred from the absence of other deletions].
- Passwords [read]:
  - Hashing is PBKDF2-HMAC-SHA256 with 200,000 iterations and a 16-byte random salt per hash. The stored format is
    `b64(salt)$b64(hash)` (S:120-122).
  - Verification uses `hmac.compare_digest` (S:125-127).
  - The minimum length is 10 characters at setup, sign-up and password change (S:1415, S:1441, S:1674).
- CSRF protection [read]:
  - The cookie has `SameSite=Strict` (S:1495).
  - Signed-in requests other than GET must pass `same_origin()` (S:1481).
  - `same_origin()` passes when there is no `Origin` header, or when the Origin host equals the `Host` header or
    `MM_CONSOLE_PUBLIC_ORIGIN` (S:1373-1375).
  - Before sign-in, only `/api/signup` checks the origin (S:1430). `/api/setup`, `/api/login` and `/api/logout` do
    not (S:1413-1476).
  - There is no CSRF token [read: none in `S`].
- Origin secret [read]:
  - With `MM_CONSOLE_ORIGIN_SECRET` set, a request must carry a matching `X-MM-Origin` header (compared with
    `compare_digest`), unless the TCP peer is 127.0.0.1 or ::1 (S:1383-1387).
  - `/api/health` is exempt (S:1403).
  - `X-Forwarded-For` is trusted for the client address only when the secret matches (S:1377-1381).
- Rate limiting [read]:
  - Failed sign-ins and invalid invite codes are counted per client. 8 failures in 600 s give 429 (S:130-137,
    S:1432, S:1461), and each failure also sleeps 1 s (S:1437, S:1469).
  - A successful sign-in does not reset the counter [read S:1460-1471].
  - The AI assistant is limited to 40 questions an hour per user (S:1963-1966).
  - Nothing else is rate-limited [inferred].
  - Without the origin secret, every client behind one proxy shares a single counter [inferred from S:1381].
- Trusted-header SSO [read]:
  - `H.user()` checks the cookie first. Failing that, if `MM_CONSOLE_TRUSTED_EMAIL_HEADER` is set, the peer is
    loopback, the header is present and a global `SSO_USER` exists, the request is signed in as
    `SSO_USER(self, header)` (S:1365-1370).
  - `ext/brand.py:57-60` injects `SSO_USER` into the server module. `sso_user` checks the variable and the loopback
    peer again (ext/brand.py:175). It then normalises the email and checks its format, or the allowed domain in
    sandbox mode only (ext/brand.py:177-183).
  - On the first visit it creates a user record with role `user` and a random password, except when no users exist
    yet (ext/brand.py:184-200). In sandbox mode it then provisions the user's sandbox database and lab schema in the
    background (ext/brand.py:201-208).
  - In local mode every user is admin (S:146). Any email the proxy sends therefore becomes an admin in local mode
    [inferred from S:146 with ext/brand.py:182].
  - Behind a proxy on the same host, every request arrives from loopback, so `origin_ok()` passes for all of them
    [inferred from S:1385].
- Roles [read]:
  - `role` in `users.json` is either `admin` or `user`. Setup and `bootstrap_admin` create `admin` (S:1417, S:2084);
    sign-up and SSO create `user` (S:1453, ext/brand.py:198).
  - `is_admin(user)` is `not SANDBOX or role == "admin"` (S:145-146): in local mode every signed-in user is admin.
  - No route lists users, changes roles or deletes users. Passwords are reset only from the CLI with
    `--reset-password` (S:2098-2106) [read; absence inferred from the full read].
- How sandbox mode (`MM_CONSOLE_MODE=sandbox`, S:54-55) changes permissions [read]:
  - `can_see` limits tasks to `created_by == user` for non-admins (S:262-265).
  - Endpoints become the lab source, the user's own database, the shared sources and the user's own entries
    (S:183-224, S:199-201). Locked ids cannot be saved or deleted (S:1730, S:1772).
  - Hosts a user saves must resolve to public addresses (S:231-245, S:1732). They are checked again on test
    (S:1766), but not on explore, kit run or task creation (S:1598-1622, S:1789-1850).
  - Task names are prefixed with the user's slug (S:1792-1793), lab tasks use the user's own schema (S:1805-1808),
    and the lab explorer is limited to that schema (S:724-731).
  - Sign-up and the invite code are enabled (S:1427-1459, S:1681-1689).
  - `/api/lab/schema` and `/api/sandbox/reset` exist only in sandbox mode (S:1503, S:1522).
- Extension dispatch [read]:
  - `load_extensions()` runs at start-up (S:2147). It runs every `ext/*.py` not starting with `_` in sorted order,
    calls `init(<server module>)` and adds each `ROUTES` entry `(method, regex, fn)` (S:907-924).
  - A broken extension is recorded in `EXT_ERRORS` and skipped (S:922-924).
  - Extension routes are tried only after every core route in `api()` (S:2043-2047). Each handler gets
    `(h, user, match, query)`, where `user` is the signed-in user name string, and its result goes to
    `self.send(*res)`.
  - Sign-in, the origin secret and (for methods other than GET) `same_origin()` are therefore always checked before
    an extension handler runs [read S:1405, S:1478-1482]. An extension cannot override a core path [inferred from
    the order].
  - `init()` receives the whole module, so an extension can replace any server function or global, as brand.py does
    with `SSO_USER` [read ext/brand.py:60; generalisation inferred].
- Token auth [read]:
  - No bearer, API-key or other token auth exists. A grep for `bearer`, `authorization` and `x-api-key` in `S`,
    `ext/` and `index.html` found nothing.
  - A service could still sign in with `/api/login` and replay the cookie, sending no `Origin` header [inferred from
    S:1374-1375].
  - A token-authenticated service API would need a change in `H.user()` or `route()` before S:1478. An extension
    alone cannot add one [inferred].

## 2. Core routes (tools/console/server.py)

Auth key: **none** means no sign-in; **user** means any signed-in user; **admin** means `is_admin`, which is every
user in local mode (S:146); **owner** means `can_see(user, task)` (S:262), applied at S:1855 for every
`/api/tasks/<name>/...` route. "No method check" means any of GET, POST or DELETE reaches the branch.

| Method | Path | Line | Auth (check) | What it does | State changed | Secrets in response |
|---|---|---|---|---|---|---|
| GET | `/api/health` | S:1403 | none, and no origin secret either | Returns `{ok, version}` | none | no |
| GET | `/`, `/index.html` | S:1407 | none (origin secret applies) | Serves the single-page UI | none | no |
| GET | `/api/setup` | S:1410 | none | `{needs_setup, mode, signup}` | none | no (the invite code is reduced to a bool) |
| POST | `/api/setup` | S:1413 | none, and no origin check; works only while `users.json` is empty (S:1419-1425) | Creates the first admin and signs in | users.json; a session | the session cookie only |
| POST | `/api/signup` | S:1427 | none; sandbox with an invite only (S:1428); same-origin (S:1430); throttled (S:1432) | Checks the invite and email domain, creates the user, creates the sandbox DB and starts the lab schema in a thread | users.json; CREATE DATABASE (S:254-259); `lab.sh schema-create` subprocess (S:175) | the session cookie only |
| POST | `/api/login` | S:1460 | none; throttled (S:1461) | Checks the password and creates a session | a session | the session cookie only |
| POST | `/api/logout` | S:1472 | none, and no origin check | Removes the session and clears the cookie | a session | no |
| any | `/api/me` | S:1498 | user | User, mode, admin flag, sandbox DB, lab schema status, `mm_home` path | none | no (the server path is disclosed) |
| POST | `/api/lab/schema` | S:1503 | user; sandbox only | Starts creating the user's lab schema | users.json; lab.sh subprocess | no |
| GET | `/api/lab` | S:1511 | user | Lab status for the user's schema | none (runs `lab.sh status`) | no |
| POST | `/api/lab/workload` | S:1515 | user (own lab schema; the admin uses APP, S:159) | Starts or stops the lab workload | lab.sh subprocess; load on the lab DB | lab.sh output, which is not redacted [unknown content] |
| POST | `/api/sandbox/reset` | S:1522 | user; sandbox only; refused while replicating (S:1523-1525) | DROP and CREATE of the user's `sbx_` database | target DB | no (cockroach stderr tail on error) |
| GET | `/api/apps` | S:1534 | user (`apps_for`: owner or admin in sandbox, S:652) | Lists apps, their files and traffic status | none | no [inferred] |
| POST | `/api/apps/import` | S:1538 | user; another user's app id needs admin (S:1547) | Unpacks an uploaded zip | HOME/apps/<id>/, apps.json | no |
| any | `/api/apps/<id>/file` | S:1561 | user (visible app) | Text of one source file, limited by path and extension (S:669-674) | none | only if the app code holds secrets [inferred] |
| POST | `/api/apps/<id>/delete` | S:1563 | user (visible app, not built-in) | Deletes an imported app | HOME/apps/<id>, apps.json | no |
| POST | `/api/apps/<id>/run` | S:1571 | user; no admin check; runnable built-in app only | Runs `python -m acme report` with `ACME_PASSWORD` set to the shared source's `app_password` (S:685-689) | subprocess against the shared source | the last 8000 chars of the app's output are returned unredacted (S:1575) [unknown whether it prints the password] |
| GET | `/api/apps/<id>/traffic` | S:1577 | user | Traffic status, including a 400-char log tail on error (S:704) | none | log tail [unknown content] |
| POST | `/api/apps/<id>/traffic` | S:1579 | user; no admin check | Starts or stops the acme workload with the shared `app_password` | subprocess; HOME/traffic-<id>.log; writes on the shared source | status only |
| POST | `/api/endpoints/<id>/explore` | S:1598 | user (the endpoint must be in `endpoints_for(user)`) | Schema, table list or first 10 rows of a table via sqlplus or cockroach | none | table rows; error text not passed through `mm.redact` (S:1606-1607, S:782) [unknown whether it can hold a URL] |
| GET | `/api/kit/runs` | S:1609 | user (own runs; admin sees all, S:1611) | Lists kit runs, including `error` | none | `error` can hold raw collector stdout (S:879) [unknown] |
| POST | `/api/kit/upload` | S:1612 | user | Renders an uploaded collector or app inventory | HOME/kits/<slug>/<id>/ | no |
| POST | `/api/kit/oracle/run` | S:1618 | user (endpoint in `endpoints_for`) | Runs the collector, with the shared source's `collect_url` if set (S:871-873) | HOME/kits/...; subprocess | no URL is returned; the error tail is not redacted (S:879) |
| POST | `/api/kit/code/run` | S:1623 | user (visible app) | appscan, plus aiconvert if `ai` is set and AI is on | HOME/kits/...; subprocess; data sent to the AI provider | no |
| any | `/api/kit/runs/<id>` | S:1631, S:1664 | user (own run or admin, S:1634) | Run record without `dir` | none | same as `/api/kit/runs` |
| any | `/api/kit/runs/<id>/file` | S:1636 | same | `collector-report.md`, `collector-output.json`, `app-report.md` or `app-inventory.json` | none | no [inferred: collector content not read] |
| POST | `/api/kit/runs/<id>/use` | S:1643 | same; target tasks are the user's own (S:1646-1647) | Attaches a code report, or copies the collector output and starts `diagnose` jobs | workspace app/, collector/; tasks.json; jobs.json; jobs | no |
| GET | `/api/ai` | S:1665 | user | Whether AI is enabled, with a label | none | no |
| POST | `/api/account/password` | S:1668 | user plus the current password | Changes the password and signs out the user's other sessions | users.json; sessions | no |
| GET (any non-POST) | `/api/settings/invite` | S:1681 | admin and sandbox (S:1682) | Returns the invite code and public origin | none | **yes: the invite code** |
| POST | `/api/settings/invite` | S:1684 | same | Rotates the invite code | sandbox.json | **yes: the new invite code** |
| GET | `/api/settings/ai` | S:1693 | admin (S:1691) | Provider, model, command, `has_key`, `cli_found` | none | no (the key is reduced to a bool, S:1697); the custom command is shown |
| POST | `/api/settings/ai` | S:1698 | admin | Saves the provider, model, command and API key | ai.json (chmod 600) | no |
| POST | `/api/settings/ai/test` | S:1714 | admin | Sends a test prompt | outbound call to the AI provider | `detail` is the exception text (S:1720) [unknown] |
| GET | `/api/endpoints` | S:1722 | user | `public_ep` of every endpoint visible to the user, plus `locked` | none | **ENDPOINT DETAILS** (see section 4) |
| POST | `/api/endpoints` | S:1725 | user; sandbox: own key and no locked ids (S:1730), public host (S:1732) | Creates or updates an endpoint from an allow-list of fields (S:1739-1740) | endpoints.json; CA file under HOME/scratch/certs (S:1752-1755) | **ENDPOINT DETAILS** via `public_ep` (S:1757) |
| POST | `/api/endpoints/<id>/test` | S:1762 | user (visible endpoint); sandbox own endpoints re-check the host (S:1765-1766) | Connection test | endpoints.json `last_test`; sandbox DB created (S:1764); subprocess | `checks[].detail` includes user names, versions and errors through `mm.redact` (S:547) |
| DELETE | `/api/endpoints/<id>` | S:1771 | user; sandbox: not locked, own key only (S:1774) | Deletes the endpoint | endpoints.json | no |
| GET | `/api/tasks` | S:1778 | user; filtered by `can_see` (S:1782) | Task list: name, customer, next, state, job, meta | none | no [inferred: `meta` comes from tasks.json] |
| POST | `/api/tasks` | S:1789 | user; sandbox name prefix and schema rules (S:1792-1811) | `mm start`, then writes `.mm.env` with full URLs and the app login | workspace (blueprint, `.mm.env` chmod 600, certs/target-ca.crt); tasks.json; sandbox DB; lab.sh `app-url` | **ENDPOINT DETAILS** via `read_task` `connections` (S:1850, S:585) |
| GET | `/api/tasks/<name>` | S:1857 | owner (S:1855) | Full task, `connections`, app login info, next action | none | **ENDPOINT DETAILS**: `env_display` (S:365-375); `app_login_user` (S:399) |
| POST | `/api/tasks/<name>/run` | S:1861 | owner | Starts an allowed `mm` step (S:1864-1866) or `appconvert-item` | jobs.json; workspace; jobs | job id |
| POST, DELETE | `/api/tasks/<name>/app-login` | S:1900 | owner; not for lab or shared sources (S:1903) | Tests, then saves or removes `MM_APP_SOURCE_URL` | `.mm.env` (S:423-432) | no; the user name is echoed and errors are redacted (S:446) |
| POST | `/api/tasks/<name>/lab-dba` | S:1916 | owner; lab tasks only (S:1919) | Runs `source-dba.sql` as the lab DBA | lab Oracle; lab.sh | output tail [unknown] |
| POST | `/api/tasks/<name>/scn-check` | S:1925 | owner | `mm scn check --json` | none (reads the source) | `mm` output tail on error [unknown] |
| POST | `/api/tasks/<name>/sizing` | S:1935 | owner | `mm size --json` | workspace sizing/ [inferred] | same |
| GET | `/api/tasks/<name>/status` | S:1946 | owner | `mm replicate status` text | none | raw `mm` output [unknown] |
| POST | `/api/tasks/<name>/diagnostic-upload` | S:1949 | owner | Saves the collector output and starts `diagnose` | collector/; jobs | job id |
| POST | `/api/tasks/<name>/assistant` | S:1959 | owner; AI on; 40 per hour | Builds a prompt from the task and asks the model | logs/assistant.jsonl; call to the AI provider | model answer |
| POST | `/api/tasks/<name>/app-report-upload` | S:1982 | owner; `apply_all` only targets the user's own tasks (S:1990-1993) | Attaches an app inventory | app/*, app-src removed; tasks.json | no |
| POST | `/api/tasks/<name>/app-upload` | S:2000 | owner | Unzips code into app-src/ | app-src/; tasks.json | no |
| GET | `/api/tasks/<name>/file/<rel>` | S:2011 | owner; 17-file allow-list (S:2013-2022) | Serves workspace reports; HTML gets a CSP (S:2025) | none | no [inferred: none of the allow-listed files is a credential file; `mm` writes no `IDENTIFIED BY`] |
| any | `/api/jobs/<id>` | S:2026 | **user only: no ownership check** | Job log from `offset` | none | job log text [unknown completeness of `mm` redaction] |
| any | `/api/code-kit` | S:2030 | user | Zip of the app scanner | none | no |
| any | `/api/diagnostic-kit` | S:2033 | user | Zip of the collector, osql and grants script with a placeholder password (S:1282) | none | no |
| GET | `/api/ext` | S:2036 | user; `errors` is admin only | Extension script names and load errors | none | exception text (admin only) |
| GET | `/ext/<name>.js` | S:2039 | user (after S:1478) | Static extension JS | none | no |
| (other) | anything else | S:2043-2048 | user | Extension routes, then 404 | | |

Count: 57 core rows. `/api/settings/invite` is two rows (read and rotate); the fallthrough row is not counted [read].

## 3. Extension routes (tools/console/ext/*.py)

`proof.js` and `tour.js` have no `.py` file, so they add no routes. `tour.js` calls only `/api/tasks` [read grep].
Every route below is reached only after sign-in and the origin checks (section 1).

brand (state: HOME/x-brand.json, ext/brand.py:48)

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/brand$` | ext/brand.py:214 | user (no check, ext/brand.py:136) | Customer name, logo, accent, `sso` flag | none | no |
| POST | `^/api/x/brand$` | ext/brand.py:215 | admin (ext/brand.py:141) | Saves branding; the SVG logo is sanitised (ext/brand.py:74-133) | x-brand.json | no |
| DELETE | `^/api/x/brand$` | ext/brand.py:216 | admin (ext/brand.py:164) | Deletes x-brand.json | x-brand.json | no |

failback

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/failback/([a-z0-9-]+)$` | ext/failback.py:102 | owner (`_check`, ext/failback.py:46-52; 403 rather than 404) | Cut-over and failback state, current failback job, last 60 log lines | none | log tail [unknown] |
| GET | `^/api/x/failback/([a-z0-9-]+)/status$` | ext/failback.py:103 | owner | `mm failback status` text | subprocess | raw `mm` output [unknown] |
| POST | `^/api/x/failback/([a-z0-9-]+)/(plan\|start\|repair\|stop\|stop-now)$` | ext/failback.py:104 | owner; state gates (ext/failback.py:93-98) | `SRV.start_job` of `mm failback ...` | jobs.json; changefeed and replicator to Oracle | job id |

live (the sampler thread writes `<ws>/x-live/metrics.jsonl` every 10 s, ext/live.py:21-24, 115-157)

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/live/cutover/([a-z0-9-]+)$` | ext/live.py:512 | owner (`_task_ws`, ext/live.py:35-39) | Cut-over step strip parsed from logs | none | parsed step details only |
| GET | `^/api/x/live/load/([a-z0-9-]+)$` | ext/live.py:513 | owner | Per-table load throughput | none | no |
| GET | `^/api/x/live/repl/([a-z0-9-]+)$` | ext/live.py:514 | owner | Replicator metrics from `localhost:<metrics_port>` (ext/live.py:68-78) | none | no |

plsql (state: `<ws>/x-plsql/`)

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/plsql/([a-z0-9][a-z0-9-]{1,40})$` | ext/plsql.py:171 | owner (`_task`, ext/plsql.py:28-34; 403) | plsql.json, run status, run.log tail | none | run.log tail [unknown] |
| POST | `^/api/x/plsql/(...)/run$` | ext/plsql.py:172 | owner; convert needs AI on (ext/plsql.py:132-137) | Runs `app/plsql.py` steps in a thread | x-plsql/*; scratch DB; AI calls | no |
| GET | `^/api/x/plsql/(...)/file/(plsql-report\.md\|converted\.sql\|plsql\.json)$` | ext/plsql.py:173 | owner | Serves the output file | none | no [inferred] |

program (state: HOME/x-program/<slug>.json, ext/program.py:652-659)

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/program/summary$` | ext/program.py:956 | user; tasks filtered by `can_see` (ext/program.py:117-124) | Roll-up of every visible task; `source` is an endpoint id only (ext/program.py:240) | none | no |
| POST | `^/api/x/program/settings$` | ext/program.py:957 | user (per-user file) | Saves the cost and plan inputs | x-program/<slug>.json | no |
| GET | `^/api/x/program/report$` | ext/program.py:958 | user | HTML report with a CSP that allows inline script (ext/program.py:952) | none | no |

resilience (no state file; drives `lab/crdb3/cluster.sh`)

| Method | Path | Line | Auth | What it does | State | Secrets |
|---|---|---|---|---|---|---|
| GET | `^/api/x/resilience/status$` | ext/resilience.py:520 | admin (ext/resilience.py:464) | Cluster, probe and action output; optional task progress | none | `store` path; the action output tail [unknown] |
| POST | `^/api/x/resilience/cluster/(start\|stop\|reset)$` | ext/resilience.py:521 | admin | Runs cluster.sh (reset deletes the cluster) | demo cluster | no |
| POST | `^/api/x/resilience/node/([123])/(kill\|stop\|start)$` | ext/resilience.py:522 | admin | Kills, stops or starts a node | demo cluster | no |
| POST | `^/api/x/resilience/probe/(start\|stop\|clear)$` | ext/resilience.py:523 | admin | Probe threads | the resilience.probe table | no |
| GET | `^/api/x/resilience/tasks$` | ext/resilience.py:524 | admin | Tasks whose target is the demo cluster, via `env_display` | none | no |

Count: 20 extension routes [read].

## 4. Routes that return endpoint details, and the v0.3.1 check

- `public_ep` (S:482-487) [read]:
  - It is a denylist. It drops `password`, `ca_pem`, `ca_file`, `owner`, `collect_url` and `app_password`, and adds
    `has_password` and `has_ca`.
  - It returns every other key, so a new credential-bearing field would leak by default [inferred].
- Fields that reach `public_ep` today [read]:
  - User endpoints are built from an allow-list (S:1739-1744): id, engine, role, host, port, service, cdb_service,
    database, sslmode, username, description, deployment, flavor, last_test.
  - The sandbox lab source and target carry engine, host, port, service or sslmode, username (S:2128-2132).
  - Shared sources add `schemas`, `description` and `flavor` (S:2110-2116).
  - `sandbox_endpoints` already strips `app_password` (S:191) but keeps `collect_url`, so `public_ep` is what keeps it
    out [read].
  - Built-in endpoints inside the image carry `password` from `MM_LAB_MOLT_PW` (S:214), which `public_ep` strips.
  - With today's keys no credential reaches the browser through `public_ep` [inferred]. Any extra key hand-added to
    `sandbox.json` would [inferred].
- The v0.3.1 fix [read S:483-484]:
  - The working tree drops `collect_url` and `app_password`, and the comment at S:483 says why. So the effect of the
    fix is in place.
  - Commit 02a99c0 ("console: don't send shared sources' collector URL to the browser") is in repo A and is contained
    in tags v0.3.1, v0.3.2 and v0.4 [history 02a99c0; `git tag --contains` in A]. Repo B is a squashed copy of A with
    identical code, so the same lines are present there [read S:482-487 in both].
  - The redaction is still a denylist [read].
- **ENDPOINT DETAILS** routes:
  - `GET /api/endpoints` (S:1722) and `POST /api/endpoints` (S:1757) use `public_ep`. They show host, port, service
    or database, username and flags [read].
  - `GET /api/tasks/<name>`, `POST /api/tasks` (S:1850) and `GET /api/tasks` do not use `public_ep`:
    - `connections` comes from `env_display` (S:365-375). It rebuilds `scheme://user@host:port/path` from
      `MM_SOURCE_URL` and `MM_TARGET_URL`, dropping the password and the query (sslrootcert) [read].
    - `MM_SOURCE_CDB_URL` and `MM_APP_SOURCE_URL` are not shown; only the app login user name is shown (S:397-400)
      [read].
    - `GET /api/tasks` returns `state` and `meta` but not `connections` (S:1785) [read].
  - `GET /api/x/resilience/tasks` and `/status` use `env_display` and return only port and db (ext/resilience.py:388-396)
    [read].
- Paths that handle a URL or credential without a structured redaction step:
  - `POST /api/endpoints/<id>/explore`: on error, `str(SystemExit)[-300:]` is returned (S:1606-1607). `mm.sqlplus`
    builds that message from raw stdout and stderr (bin/mm:438), without `mm.redact`. `explore_crdb` returns raw
    cockroach stderr (S:782) [read]. Whether those tools echo the connect string is [unknown].
  - `POST /api/endpoints/<id>/test` does pass errors through `mm.redact` (S:547) [read]. `mm.redact` is a regex for
    `://user:pw@` and `user/pw@` (bin/mm:205-206) [read]. It does not catch `password=` query parameters [inferred].
  - Kit runs: when the collector produces nothing, `RuntimeError` holds `r.stdout[-300:]` (S:879). `mm.run` redacts
    only what it logs and prints, not the returned stdout (bin/mm:235-243). The error reaches `/api/kit/runs`
    [read]. This matters most for the shared source's `collect_url` (S:871-873) [inferred].
  - Job logs, `/api/tasks/<n>/status`, `scn-check`, `sizing`, failback status and plsql run.log return raw `mm` or
    tool output. `mm.run` redacts the commands it echoes and logs (bin/mm:235, 240). Whether all of `mm`'s own prints
    are redacted is [unknown].
  - The workspace file allow-list (S:2013-2021) excludes `.mm.env`, `certs/` and `logs/` [read]. No allow-listed
    file is known to contain URLs [inferred, not verified].
  - No extension returns endpoint objects. None of them calls `endpoints_for`, `endpoint_url`, `sandbox_cfg` or
    `env_value` (grep) [read].
  - `ext/README.md:8-9` advertises those helpers to extension authors [read], so a future extension could return
    raw endpoints [inferred].

## 5. Routes whose responses can contain secrets, or that change credential stores

- Routes that return secret material [read]:
  - `GET` and `POST /api/settings/invite` return the invite code (S:1688), to the admin in sandbox mode.
  - `POST /api/setup`, `/api/signup` and `/api/login` set the session cookie (S:1495).
- Routes that may return secrets [unknown]:
  - `POST /api/apps/<id>/run`: unredacted output of a process holding `ACME_PASSWORD` (S:1573-1575).
  - Explore errors (S:1606, S:782).
  - Kit run `error` (S:879).
  - `POST /api/settings/ai/test` `detail` (S:1720).
  - Job and status logs (S:2026-2029, S:1946-1948; ext/failback.py:76-82; ext/plsql.py:70).
- Routes that write credential stores [read]:
  - users.json: setup (S:1424), signup (S:1455), password change (S:1676), SSO first visit (ext/brand.py:201).
  - endpoints.json, holding the password and CA PEM: `POST /api/endpoints` (S:1756), test (S:1769, only
    `last_test`), DELETE (S:1774).
  - A task's `.mm.env`, holding full URLs and the app login: `POST /api/tasks` (S:1828-1845) and
    `POST/DELETE /api/tasks/<n>/app-login` (S:1914, S:1908).
  - ai.json, holding the API key and a custom command: `POST /api/settings/ai` (S:1710).
  - sandbox.json: `POST /api/settings/invite` (S:1686). The lab and shared-source passwords, `app_password` and
    `collect_url` are written only by the CLI (S:2107-2134).
  - Password resets happen only in the CLI and print the temporary password to stdout (S:2104).
- Routes that use stored credentials server-side without returning them [read]:
  - Explore, test, kit run, tasks, sandbox reset, and app run and traffic (`app_password` in the subprocess env,
    S:688).
- Credential literals in console code [read grep]:
  - None found.
  - `GRANTS_SQL` holds a placeholder (S:1282).
  - The scratch endpoint has an empty root password and is insecure by design (S:347).

## 6. Discrepancies between the docs and the code

1. Endpoint editing in sandbox mode:
   - The docstring says endpoints "can't be added or edited except by the admin" (S:17).
   - In the code, any sandbox user can add, edit, test and delete their own endpoints (S:199-201, S:1725-1775). Only
     the locked lab and shared ids are protected [read].
2. Replication limit:
   - The docstring says "one online replication runs at a time" (S:18).
   - The code allows one replication per source schema and source, and different schemas run side by side
     (S:268-282, S:1886-1892) [read].
3. Who sees what:
   - The docstring says "users see only their own tasks" (S:18).
   - `/api/jobs/<id>` has no task or owner check (S:2026-2029), so any signed-in user who has a job id can read that
     job's log [read]. Ids are 48 bits (S:1197) [read]; guessing one is impractical [inferred].
4. The origin secret:
   - The docstring says "requests must carry the X-MM-Origin secret header" (S:20-21).
   - The code exempts loopback peers and `/api/health` (S:1385, S:1403) [read].
5. Rate limiting:
   - The docstring says "sign-in/sign-up are rate-limited" (S:22).
   - Only failed attempts are counted (8 per 10 min per client), in every mode, not only sandbox (S:130-137) [read].
6. Where passwords are stored:
   - The docstring (S:11-12) and the README (`tools/console/README.md`, Security paragraph) say endpoint passwords
     are only in endpoints.json and `.mm.env`.
   - They are also in sandbox.json (S:2112, S:2115-2116, S:2130) and in process env `MM_LAB_MOLT_PW` (S:210-214).
     ai.json holds an API key (S:1707) [read].
7. Cross-origin requests:
   - The README says "cross-origin POSTs refused".
   - Requests without an `Origin` header pass (S:1374), and `/api/setup`, `/api/login` and `/api/logout` are not
     checked (S:1413-1476) [read].
8. Session length:
   - The README says "8-hour session".
   - The server slides the expiry on every request (S:1363), but the cookie's Max-Age is fixed at login (S:1495)
     [read].
9. The Secure flag:
   - The docstring and README name only HttpOnly and SameSite=Strict.
   - The code also sets `Secure` when `MM_CONSOLE_SECURE_COOKIE=1` (S:58, S:1495). This is undocumented in these
     files [read].
10. Extension rules versus brand.py:
    - `ext/README.md:20-22` says "nothing outside the feature's own files is edited" and that state lives in
      `SRV.HOME/x-<feature>/`.
    - Brand depends on hook lines in `S:1365-1370`, replaces `SRV.SSO_USER` (ext/brand.py:60), and keeps state in a
      single file, `HOME/x-brand.json` (ext/brand.py:48) [read].
11. Access checks in extensions:
    - `ext/README.md:20` says "every handler checks access".
    - brand GET and program routes rely on sign-in alone, or on `visible_tasks` [read]. That is acceptable for their
      data [inferred].
    - failback and plsql return 403 for another user's task, while the core returns 404 (ext/failback.py:49,
      ext/plsql.py:31 vs S:1856). This reveals that the task exists [inferred].
12. Admin in local mode:
    - The docstring calls admin a sandbox concept (S:17, S:19).
    - In local mode `is_admin` is true for every user (S:146), including SSO-created users [read].

## 7. Needs confirmation from KT

1. Is local mode with `MM_CONSOLE_TRUSTED_EMAIL_HEADER` used anywhere? Every SSO email becomes an admin there,
   including AI-command configuration, which runs arbitrary commands through `MM_AI_CMD` (S:949-950, S:967)
   [inferred risk].
2. Which version of the code runs on the CloudFront demo host (it must be v0.3.1 or later to include 02a99c0)? [unknown]
3. Should `/api/apps/<id>/run` and `/traffic` (writes to the shared RDS source as the schema owners) be admin-only in
   sandbox mode? They are open to every user today (S:1571-1597) [read].
4. Is the missing owner check on `/api/jobs/<id>` (S:2026) intended? [unknown]
5. Is it intended that explore, kit run and task creation skip the DNS re-check that test does (S:1766)? A user's
   host could re-resolve to an internal address after saving [inferred DNS-rebinding gap].
6. Does any `mm` or collector code path print a connection string unredacted into job logs, kit errors or sqlplus
   error text? [unknown]
7. Is a token-authenticated service API planned for extensions? None exists today (section 1).
8. A fresh install bound to localhost has unauthenticated `POST /api/setup` and no `Host` allow-list. Was DNS
   rebinding against the first-run page considered? [inferred]
9. Should `public_ep` become an allow-list? [inferred recommendation]

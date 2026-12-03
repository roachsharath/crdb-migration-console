# Security review

Purpose: credential handling, exposure paths and weaknesses in mm and the console, plus the results of a
credential scan of both repos (working trees and full history) with the Appendix B patterns. It is a reading of
the code, not a penetration test. Severity ratings are this author's judgement [inferred] and should be re-rated
by the security owner.

- Date: 2026-12-02
- Sources read: `bin/mm:199-247,442-466,495-523,1760-1815`; `tools/console/server.py` (sections listed in
  API-ROUTES, plus `94-135`, `936-968`, `1328-1390`, `2051-2158`); `tools/console/ext/brand.py:20-60,170-210`;
  `compose.yaml`; `Containerfile.app`; `DEPLOY.md`; API-ROUTES (route-level analysis).
- Scan method: a local script matched the Appendix B patterns (URL userinfo; `password`, `secret`, `token`,
  `api_key`, `access_key`, `private_key`, `authorization` assignments; Bearer and Basic headers; JWT; AWS key ids;
  GCP service-account JSON; PEM blocks; high-entropy strings). It ran over the working trees of A and B and over
  every blob in every commit of all refs of both repos. It printed only file, line, pattern type and a
  placeholder/real guess. Matched values were never printed. References of the form `env:`, `gsm:`, `vault:`,
  `customer:` and `$VAR` count as allowed.
- Not read: secret files (brief rule 3), the demo host, GitHub settings, `~/.mm-lab`. No dynamic testing.
- Conventions: see QUESTIONS-FOR-KT.md.

## 1. Credential scan results

| Location | Type | Real or placeholder | Evidence |
|---|---|---|---|
| Working trees of A and B (13 hits): `DEPLOY.md:45`, `README.md:260` (backup mount line), `collectors/sqlserver/README.md:17,31`, `recipes/crdb-to-cloud-advanced.md:88,90` (`Bearer $CC_API_KEY`), `tools/console/server.py:948` (environment reference), `tools/test_mm_env.py:36`, `tools/test_osql.py:43` and others listed in ASSET-INVENTORY section 10 | password/token assignment, Bearer header, URL userinfo | Placeholders, `$VAR` references or unit-test fixtures | [read, masked] |
| `bin/mm:510-513` (`.mm.env` template written by `mm start`) | URL userinfo | Placeholder (`MIGRATION_USER:password@db-host`) | [read] |
| `tools/console/server.py:1282` (`GRANTS_SQL` in the diagnostic kit) | password assignment | Placeholder | API-ROUTES section 5 [read] |
| Full history of B | same 13 | Same; nothing else | [history B] |
| Full history of A, all refs, beyond the above: test and grants files on `origin/sqlserver-source` | password assignment, URL userinfo | Placeholders and test fixtures; `tools/test_sqlserver_cdc.py:203` likely a fixture (dummy host), confirm with its author | [history a9e072c, 8a7ff64, 7cc2e73, masked] |
| Secret-named files in any commit (`.env`, `.mm.env`, `endpoints.json`, `users.json`, `*.pem`, `*.key`, `*secret*`, `*token*`, `*password*`) | file | None ever committed | [history] |
| JWT, AWS key id, GCP service-account JSON, PEM private key blocks | | No hits | [history] |
| Historical runtime exposure: the shared source's `collect_url` (containing the `MM_COLLECT` password) returned by `GET /api/endpoints` to signed-in demo users | API response | **Real credential**; fixed in v0.3.1 (02a99c0); rotation [unknown] | [history 02a99c0]; Q8 |

No real credential was found in either repo's files or history.

## 2. Where credentials live at runtime

| Store | Contents (names only) | Protection | Evidence |
|---|---|---|---|
| `<ws>/.mm.env` | Full source, CDB, collect, target and app-login URLs including passwords | chmod 600 **after** the file is written (short window at the default umask); not atomic | `bin/mm:507-516`; `server.py:1828-1845` [read] |
| `~/.mm-console/endpoints.json` | Endpoint passwords, CA PEM | `jsave`: temp file chmod 600, then rename | `server.py:112-117,1738-1756` [read] |
| `~/.mm-console/sandbox.json` | Lab and shared-source passwords, `app_password`, `collect_url`, invite code | as above; chmod 600 | `server.py:2101-2130` [read] |
| `~/.mm-console/ai.json` | Anthropic API key or custom command | as above | `server.py:1702-1711` [read] |
| `~/.mm-console/users.json` | PBKDF2-SHA256 hashes (200,000 iterations, 16-byte salt) | as above | `server.py:120-127` [read] |
| `<ws>/failback/ec.key`, `token.jwt` | Failback signing key and the JWT the changefeed uses | chmod 600 after creation | `bin/mm:1772-1778` [read] |
| Console process environment | `ANTHROPIC_API_KEY`, `MM_LAB_*_PW`, `MM_ADMIN_PASSWORD`, `MM_CONSOLE_ORIGIN_SECRET` | process memory; `MM_LAB_MOLT_PW` feeds a built-in endpoint | `compose.yaml:22-31`; `server.py:62-65,204-216` [read] |
| Backups | `tar` of `/data` holds all of the above | operator's responsibility | `DEPLOY.md:45` [read] |

## 3. Findings

| id | Severity [inferred] | Finding | Where | Evidence |
|---|---|---|---|---|
| S1 | High | **Credentials on command lines.** mm passes full connection URLs (passwords included) as arguments to `molt` (`--source`, `--target`, `--source-cdb`), `replicator` (`--sourceConn`, `--targetConn`, `--stagingConn`) and `cockroach sql --url`. The failback JWT is inside `CREATE CHANGEFEED ... webhook_auth_header = 'Bearer ...'` passed with `-e`. They are visible in the process list to other local users. In container mode they are also in the `podman/docker run` arguments, and for the detached Replicator container they stay in `inspect` output for the life of the container | `bin/mm:209-237,443-444,458-461,1246-1264,1801-1809` | [read]; visibility via `ps`/`inspect` [inferred] |
| S2 | High (deployment-dependent) | **Every user is admin in local mode**, and admins can set an AI "custom command" that jobs then execute (`MM_AI_CMD`). With `MM_CONSOLE_TRUSTED_EMAIL_HEADER` set in local mode, every email the proxy sends becomes an admin | `server.py:145-146,949-967`; `ext/brand.py:175-200` | [read]; API-ROUTES section 1 |
| S3 | Medium | **Redaction is narrow.** `redact()` masks only `://user:pass@` and `user/pass@`. It misses `password=` query parameters, Bearer tokens and passwords containing `@` before URL-encoding. Several console paths return raw tool output without even that: explore errors, kit-run errors, `/api/apps/<id>/run` output (process holds `app_password`), AI test errors, job logs | `bin/mm:205-206`; `server.py:782,879,1573-1575,1606-1607,1720` | [read]; API-ROUTES section 4 |
| S4 | Medium | **No CSRF token.** POSTs without an `Origin` header pass `same_origin()`. `/api/setup`, `/api/login`, `/api/logout` skip the origin check. No `Host` allow-list, so a fresh localhost install's first-run `POST /api/setup` may be reachable by DNS rebinding [inferred] | `server.py:1373-1375,1407-1476` | [read]; API-ROUTES section 1 |
| S5 | Medium | **`/api/jobs/<id>` has no owner check.** Any signed-in user with a job id can read that job's log (ids are 48-bit random) | `server.py:2026-2029,1197` | [read] |
| S6 | Medium (sandbox) | Any sandbox user can run the demo app and its traffic generator against the shared RDS source as the schema owners | `server.py:1571-1597` | [read] |
| S7 | Medium (sandbox) | The public-address DNS check runs on endpoint save and test but not on explore, Oracle kit run or task creation, so a hostname can be re-pointed to an internal address after saving (SSRF) [inferred] | `server.py:231-245,1732,1766` | [read] |
| S8 | Medium | `public_ep` is a denylist. Any new credential field added to an endpoint or `sandbox.json` reaches the browser by default (this is how the v0.3.1 leak happened) | `server.py:482-487` | [read]; [history 02a99c0] |
| S9 | Low | Failback changefeed uses `insecure_tls_skip_verify=true` to a self-signed Replicator webhook; authenticity rests on the JWT only | `bin/mm:1805-1806,1777-1781` | [read] |
| S10 | Low | `.mm.env` and `failback/ec.key` are created at the default umask and chmod-ed afterwards | `bin/mm:509-516,1773-1776` | [read] |
| S11 | Low | Sessions slide 8 hours on every request with no absolute limit; expired entries are never purged; the cookie lacks `Secure` unless `MM_CONSOLE_SECURE_COOKIE=1` | `server.py:58,1358-1364,1491-1495` | [read] |
| S12 | Low | `X-Forwarded-For` is trusted once the origin secret matches; that check in `client()` uses `==`, while `origin_ok()` uses `hmac.compare_digest` | `server.py:1377-1387` | [read] |
| S13 | Low | `/api/health` is unauthenticated and returns the version; `/api/me` returns the server's `mm_home` path | `server.py:1403-1404,1499` | [read] |
| S14 | Low | `server.py --reset-password` prints the temporary password to stdout; `--init-sandbox` prints the invite code | `server.py:2097-2105,2134` | [read] |
| S15 | Info | The scratch CockroachDB inside the app image is an insecure single node on `127.0.0.1:26300`; any process in the container can use it as root | `server.py:310-348` | [read] |
| S16 | Info | AI, when enabled, sends SQL statements, converted DDL and questions to the provider, with data-like strings masked; it is logged in `logs/assistant.jsonl` | `DEPLOY.md:161-177` | [read]; masking code not reviewed [unknown] |
| S17 | Info | No dependency pinning: `pip install oracledb "psycopg[binary]" pyyaml` and the base images are unpinned (except the MOLT and cockroach tags) | `Containerfile.app:27-28`; `Containerfile:21-31` | [read] |
| S18 | Medium | `tools/deploy.sh` puts `GHCR_TOKEN` and `MM_ADMIN_PASSWORD` into the VM's cloud-init user data, which anyone who can describe the instance can read; the script says so itself. `--ship-image` avoids the token but not the admin password | `tools/deploy.sh:23`; `tools/cloud-init.yaml:17-19,31,39` (placeholders `__GHCR_TOKEN__`, `__MM_ADMIN_PASSWORD__` substituted at deploy) | [read]; [history b6d9ec1] |

## 4. What is done well

- Console state files are written atomically at mode 600, and the console home is chmod 700 in the image (`server.py:112-117`; `entrypoint.sh:8`) [read].
- Jobs inherit no connection variables from the console's environment, and AI keys are stripped unless the admin enabled AI (`server.py:958-968,1224-1226`) [read].
- Password hashing with PBKDF2-SHA256 and constant-time comparison; sign-in throttling of 8 failures per 10 minutes (`server.py:120-137`) [read].
- Workspace file downloads are allow-listed and HTML gets a restrictive CSP (`server.py:2011-2025`) [read].
- The container runs as a non-root user and binds to 127.0.0.1 by default in the docs and compose (`Containerfile.app:54`; `compose.yaml:18`) [read].
- The changefeed creation log line redacts the token (`bin/mm:1810-1811`) [read].

## 5. Suggested order of fixes (proposal)

1. S1: pass credentials through environment variables or files with mode 600 where MOLT, Replicator and `cockroach` support it [unknown which flags exist upstream]; at least avoid detached containers holding them in their arguments.
2. S2, S4: require explicit roles in local mode, a CSRF token or mandatory `Origin`, and a `Host` allow-list.
3. S3, S8: redact everything returned to the browser through one function; turn `public_ep` into an allow-list.
4. S5, S6, S7: owner check on jobs; admin-only demo app routes; resolve and check the host at every use.

## Needs confirmation from KT

- Whether S1 was accepted knowingly (single-user hosts) or not considered (Q-list items on deployment model).
- Whether local mode with SSO is used anywhere (S2).
- Whether the `MM_COLLECT` password exposed before v0.3.1 was rotated (Q8).
- Who owns security review for this tool after the handover.
- Whether `tools/test_sqlserver_cdc.py:203` on `origin/sqlserver-source` is a fixture.

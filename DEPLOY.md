# Deploying the Migration Method for a customer

The Migration Method is the `mm` command line and the Migration Console (web), on top of MOLT Fetch, MOLT Verify
and MOLT Replicator. For a customer migration it runs **inside the customer's network**, next to their databases:
data moves straight from Oracle to CockroachDB and nothing goes to Cockroach Labs.

## Run it in one command

The app image has everything inside: the console, `mm`, MOLT, Replicator, `cockroach` and the Python drivers.
It needs Docker and nothing else on the machine: no Python, no host tools, no Docker socket, and no Oracle client
(see [Oracle connections](#oracle-connections-no-oracle-client)). All state lives in the `/data` volume.

```
docker run -d --name mm -p 127.0.0.1:8790:8790 -v mm-data:/data ghcr.io/roachsharath/crdb-migration-console:latest
```

Open http://localhost:8790. The first visit asks you to **create the administrator** (or pass
`-e MM_ADMIN_EMAIL=... -e MM_ADMIN_PASSWORD=...` for an unattended install). There's a ready-made target, the
**built-in scratch CockroachDB** (endpoint `scratch-cockroachdb`: one node inside the container, started on demand,
for trials and validation only); add your own Oracle source and real CockroachDB target in **Endpoints**.

| Machine | Do this first |
|---|---|
| **Mac** (Apple Silicon or Intel) | Docker Desktop. On Apple Silicon: Settings › General › *Use Rosetta for x86_64/amd64 emulation on Apple Silicon* (the image is linux/amd64 because MOLT is). Then the command above in Terminal. |
| **Windows** | Docker Desktop with the WSL 2 backend. Run the command in PowerShell or a WSL shell (same line; in PowerShell keep it on one line). Open http://localhost:8790 in Windows. |
| **Linux** | Docker Engine (`curl -fsSL https://get.docker.com \| sh`) or podman (`podman run ...` with the same arguments). |
| **AWS, GCP, Azure** | `tools/deploy.sh aws` (or `gcp`, `azure`) from a checkout, with that cloud's CLI signed in. See below. |

**The image is private** until it's published: sign in to GHCR once with a GitHub token that has `read:packages`
(GitHub › Settings › Developer settings › Personal access tokens; SSO-authorise it for `cockroachlabs`):

```
echo <token> | docker login ghcr.io -u <github-user> --password-stdin
```

Or build it yourself from a checkout (~10 minutes the first time):
`docker build --platform linux/amd64 -t migration-console -f tools/container/Containerfile.app .`

Every day use:

```
docker exec -it mm mm doctor                    # the command line, same /data (cd /data/migrations/<task> first for one task)
docker logs -f mm                               # console log
docker pull ghcr.io/roachsharath/crdb-migration-console:latest && docker rm -f mm && docker run ...   # upgrade; data stays in mm-data
docker run --rm -v mm-data:/data -v "$PWD":/backup ubuntu tar czf /backup/mm-data.tgz -C / data   # backup
```

Settings (all optional, `-e NAME=value`): `MM_ADMIN_EMAIL`/`MM_ADMIN_PASSWORD` (first admin),
`ANTHROPIC_API_KEY` (AI until an admin saves a key in Settings), `MM_CONSOLE_SECURE_COOKIE=1` (behind HTTPS),
`MM_LAB_ORACLE_URL` + `MM_LAB_*_PW` (a practice lab Oracle running elsewhere). Publish the port on 127.0.0.1 as
above unless TLS is in front: anyone who can reach it sees the sign-in page.

A restart (`docker restart mm`, host reboot) signs everyone out, marks steps that were running as *interrupted*,
and resumes replication that was running from its checkpoint (Replicator runs as a process inside the
container, with a pidfile in the task's `run/` directory).

### With compose: practice lab and HTTPS

`compose.yaml` runs the same image. `cp .env.example .env`, then:

```
docker compose up -d                       # the console on 127.0.0.1:8790
docker compose --profile lab up -d         # + Oracle 23ai Free set up like lab/oracle/lab.sh up (set MM_LAB_* in .env)
docker compose --profile tls up -d         # + Caddy with a Let's Encrypt certificate for MM_DOMAIN
```

The lab Oracle takes a few minutes on first start (`docker compose logs -f oracle` until `lab ready`); the console
then offers it as the `lab-oracle` endpoint with live-writes controls on the dashboard.

### In your cloud account: `tools/deploy.sh`

```
tools/deploy.sh aws [--dry-run]            # or gcp | azure; prints https://<ip>.sslip.io
tools/deploy.sh aws --destroy              # deletes everything it created
```

One Ubuntu 24.04 VM (4 vCPU / 16 GB / 100 GB: m6i.xlarge, e2-standard-4, Standard_D4s_v5). The firewall admits only
your current public IP on 443 and 22. cloud-init (`tools/cloud-init.yaml`) installs Docker, runs the image and
Caddy; the console is up 3-5 minutes after the script returns. Port 80 is open to everyone only so Let's Encrypt
can issue the `<ip>.sslip.io` certificate (Caddy answers the challenge and redirects to 443); `--private-tls` keeps
80 closed and uses Caddy's own CA instead (browser warning). Environment: `MM_IMAGE`, `GHCR_USER` + `GHCR_TOKEN`
(private image), `MM_DOMAIN` (your DNS name), `MM_ADMIN_EMAIL` (admin created at boot, password printed),
`MM_DEPLOY_NAME` (default `mm-<you>`), `MM_SSH_KEY`, `AWS_REGION` / `MM_GCP_ZONE` / `MM_AZURE_LOCATION`. GHCR
token and admin password travel in the VM's user data: anyone who can describe the VM can read them.
To use it from another network, rerun with the new IP or add it to the security group/firewall rule.

The sections below are the original installs (bundle + `install.sh` with the toolbox image, CLI only, and the
diagnostic kit); they still work and are what to use where Docker isn't allowed.

## Oracle connections (no Oracle client)

Nothing Oracle needs installing, in the image or on a customer machine. `mm`, the console and the diagnostic
collector run their Oracle SQL through `osql` (`bin/osql`): a SQL*Plus-compatible script runner on
python-oracledb in **thin mode**, which is pure Python. MOLT and Replicator use the Oracle client libraries that
ship inside the `cockroachdb/molt` image (Instant Client 21 Basic Light), copied into the app image as they are.

Two limits of thin mode, plainly:

- **Oracle Database 12.1 or later.** 11g and older are not supported.
- **No Oracle Native Network Encryption (NNE) or checksumming.** If the listener *requires* NNE
  (`SQLNET.ENCRYPTION_SERVER = REQUIRED` in its sqlnet.ora), osql can't connect (`ORA-12660`). Use TLS instead:
  a TCPS listener, e.g. `oracle://user:pass@host:2484/SERVICE?protocol=tcps` or a TNS alias with `PROTOCOL=TCPS`.

Where TLS isn't an option, `MM_SQLPLUS=sqlplus` switches mm and the collector back to SQL*Plus; that needs a full
Oracle client (the CLI toolbox image, `tools/container/Containerfile`, still has Instant Client + SQL*Plus).
OS authentication (`/ as sysdba`) and STARTUP/SHUTDOWN also need SQL*Plus; the method never uses them against a
customer database.

## What you hand over

```
tools/package.sh                      # dist/migration-console-<date>.tar.gz  (~0.5 MB, code only)
tools/package.sh --with-image         # + the toolbox image, for sites without internet (~1 GB)
tools/package.sh --with-wheels        # + Python wheels for offline pip (Linux x86_64)
```

The bundle carries `install.sh`, this file, the diagnostic kit, the lab (optional, for a rehearsal) and
`SHA256SUMS`. Before shipping `--with-image`, check Oracle's redistribution terms for Instant Client (it's inside
the toolbox image); without it, `install.sh` builds the image on site and downloads Instant Client from Oracle.
The app image downloads no Oracle software.

## Option A: one VM inside the customer network (recommended)

| | |
|---|---|
| Host | Linux VM, 4 vCPU, 16 GB RAM, 50 GB disk (more vCPU for several online migrations at once) |
| Software | podman or docker; python3 3.10 or newer |
| Network | to Oracle (1521) and CockroachDB (26257). Internet only to build the toolbox and install Python packages, unless the bundle includes them |
| Accounts | the Oracle user and grants from the DBA script `mm prepare` writes (read-only except LogMiner); a CockroachDB SQL user that can create the target schema |

```
tar xzf migration-console-<date>.tar.gz && cd migration-console-<date>
./install.sh --service          # drivers, toolbox, mm + mm-console in ~/.local/bin, console as a user service
mm doctor                       # checks the runtime, image, drivers; AI shows as optional/off
```

People reach the console through an SSH tunnel (`ssh -L 8790:localhost:8790 vm`), or the customer puts it behind
their TLS reverse proxy and SSO. It listens on 127.0.0.1 only; don't expose it directly. Example (Caddy):

```
migrate.customer.internal {
    reverse_proxy 127.0.0.1:8790
}
```

The first visit creates the admin. The admin adds users, endpoints (Test connection checks privileges,
ARCHIVELOG, supplemental logging, TLS) and tasks.

## Option B: command line only

Same install; skip the console. `mm start <task> --schema <SCHEMA>`, put the connection strings in the task's
`.mm.env`, then `mm auto` (or one step at a time: `mm next`). Every console button is the same `mm` command,
so a team can mix both on one task.

## Option C: no network access to the databases from outside

The customer runs the **diagnostic kit** (Diagnostic kit page, or `collectors/oracle/`) themselves: a read-only
script on the data dictionary, no row data. They send back `collector-output.json`; it's uploaded to a task for
the readiness report, leftover list and plan. The migration itself then runs with Option A inside their network.

## Optional AI

Off by default. Diagnostics, schema conversion, MOLT load and replication, validation, the application scan, the
proof on both databases and tuning never need it. An admin can turn it on in **Settings › AI assistant**:

| Provider | Use when |
|---|---|
| Claude Code on this server | the customer has Claude Code set up (their Anthropic, Bedrock or Vertex account) |
| Anthropic API key | the customer gives a key; stored on the server (mode 600), never shown again |
| Custom command | any wrapper that takes a prompt and prints an answer (e.g. their Bedrock gateway) |

When on: AI suggests conversions for Medium/Hard SQL, and each one counts only after the original and the
conversion return identical results on both databases. It also answers questions in the Application tab. What
is sent: the SQL statements in question (string values that look like data, such as emails, long numbers and long
text, are masked first), the converted target DDL and the question. No table data, no source files. Every
question and answer is logged in the task (`logs/assistant.jsonl`). On the command line: `MM_AI_OFF=1` keeps it off,
`--no-ai` skips it for one run.

## Where things are, and what to protect

| Path | Contents |
|---|---|
| `/data` (app image; volume `mm-data`) | `console/` (the `~/.mm-console` below, plus `jobs.json`), `migrations/` (the workspaces), `crdb/` (scratch CockroachDB) |
| `~/migrations/<task>/` | one workspace per task: plan, reports, logs, schema files; `.mm.env` holds that task's connection strings (mode 600) |
| `~/.mm-console/` | console users (PBKDF2), endpoints (passwords, mode 600), AI settings |
| `~/.mm/venv` | Python drivers for the application check |

Back up `~/migrations` with the customer's project records; delete it, `~/.mm-console` and the toolbox image when
the project ends. Passwords are never sent to the browser.

## Upgrade and removal

Upgrade: unpack the new bundle and run its `install.sh`; workspaces and console state are kept. Removal: stop the
service (`systemctl --user disable --now mm-console`), delete the launchers in `~/.local/bin`, `~/.mm`, and, when the
project's records are no longer needed, `~/migrations` and `~/.mm-console`.

## Validated on

Oracle 23ai Free, 21c XE and Amazon RDS for Oracle 19c (SE2); CockroachDB v26.2 self-hosted. Online path with
live writes, offline path, cut-over with final verify. Known limits are in `lab/oracle/MOLT-FINDINGS.md`. In
particular: Oracle DATE times are restored by mm because MOLT drops them (#13-15), and on 19c, schemas with RAW
columns should take the offline path until Replicator is fixed (#17).

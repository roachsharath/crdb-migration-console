# Asset inventory

Purpose: every external reference found in code, scripts, workflows and docs. That covers hosts, domains, cloud
accounts and resources, registries and images, URLs, CI secrets, environment variables, credential names, licences,
vendor downloads, and email, Slack and people references. Each row says where it is referenced, what it is for,
who probably owns it and the risk if that owner leaves. No secret values appear here.

- Date: 2026-12-02
- Sources read: `git grep` over repo B's tracked files (code identical to A) for URLs, image names, registries,
  `~/` and `$HOME` paths, environment variable reads, emails, Slack, tickets and licence terms. Read in full:
  `.github/workflows/image.yml`, both Containerfiles, `entrypoint.sh`, `compose.yaml`, `.env.example`,
  `tools/deploy.sh`, `tools/cloud-init.yaml`, `tools/package.sh`, `install.sh`, the three `tools/aws-demo*.sh`
  scripts, `lab/oracle/rds.sh`. A-only: `lab/oracle/E2E-v0.3.md`, `One-Click-Migration-Method-Plan.md`, the A and B
  diff, and the commit messages on all branches of A.
  The credential scan (Appendix B patterns) ran over both working trees and every commit of both repos.
- Not read: secret files (none are tracked; local ones were not opened); GitHub settings, package visibility and
  cloud consoles (no network); the code of `assess/`, `app/` and the extensions beyond the grep hits.
- Conventions: see the conventions section in QUESTIONS-FOR-KT.md. Paths without a prefix are identical in A and B.
  `A:` = only in A. Values that B deliberately removed are given as "see A:file:line" and not copied.

## 1. Repositories, registries and CI

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| GitHub repo cockroachlabs/migration-console (repo A) | `git remote` of A; rename [history ab5d580] | Company repo; tags v0.2 to v0.4.3 [history] | Cockroach Labs org; admins [unknown] (Q2) | Low for the code; medium if no one else is admin or can merge |
| GitHub repo roachsharath/crdb-migration-console (repo B) | `git remote` of B; "Initial public release" [history B:91cf034] | Public copy, 4 commits, no tags [history B] | Sharath's `roachsharath` account [inferred from repo path] | High: a public repo and the default image live in a personal namespace (Q1, Q3) |
| GHCR package ghcr.io/roachsharath/crdb-migration-console | `.github/workflows/image.yml:2,21`, `compose.yaml:14`, `.env.example:4`, `tools/deploy.sh:15,34`, `tools/aws-demo-container.sh:72`, `tools/container/Containerfile.app:7`, `DEPLOY.md:14,44`, `README.md:35,93,233,258,264` | Default image for docker run, compose, deploy.sh and the demo host in B; described as public [history B:f42e3e8] | `roachsharath` [inferred] | High: every B default breaks if the package is deleted or made private |
| GHCR package ghcr.io/cockroachlabs/migration-console | A's versions of the files in the row above, e.g. `A:compose.yaml:14`, `A:.github/workflows/image.yml:21` [read] | A's default image; described as private, pull with a `read:packages` token (`A:DEPLOY.md:29-30`) | Cockroach Labs org [inferred] | Medium: package admins [unknown] |
| GHCR package ghcr.io/cockroachlabs/migration-method | [history 60c9ef0, ab5d580] | Images built before the rename, kept "for rollback" | Cockroach Labs org [inferred] | Low; retention [unknown] |
| GitHub Actions workflow `image` | `.github/workflows/image.yml:4-66` | Build linux/amd64 app image on pushes to main/master and `v*` tags, push, smoke test | Repo admins | Low |
| GitHub Actions: actions/checkout@v4, docker/setup-buildx-action@v3, docker/login-action@v3, docker/metadata-action@v5, docker/build-push-action@v6 | `.github/workflows/image.yml:28,30,32,39,47` | CI steps, pinned by major tag, not by SHA | GitHub, Docker (third party) | Low; supply-chain note in SECURITY-REVIEW |
| GitHub Actions cache (type=gha) | `.github/workflows/image.yml:57-58` | Build cache | GitHub | None |

## 2. Container images and pinned tool versions

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| docker.io/cockroachdb/molt:oracle-1.4.3 | `tools/container/Containerfile:14`, `Containerfile.app:20` | Source of `molt` and `replicator` binaries (and Oracle client libraries in the app image, `Containerfile.app:37`) | Cockroach Labs MOLT team | Medium: the pin reason is in comments only; bump procedure [unknown] (Q26) |
| Replicator 1.5.0 | `lab/oracle/MOLT-FINDINGS.md:36`, `ORACLE-QUICKSTART.md:20` [read] | Version found in the MOLT image; no separate pin in the Containerfiles | MOLT team | Medium: the version is implicit in the MOLT image tag [inferred] |
| docker.io/cockroachdb/cockroach:v26.2.5 | `tools/container/Containerfile:15`, `Containerfile.app:21` | `cockroach` CLI and the built-in scratch node | Cockroach Labs | Low |
| docker.io/library/ubuntu:24.04 | `tools/container/Containerfile:19`, `Containerfile.app:25` | Base image (tag, not digest) | Canonical | Low |
| docker.io/gvenzl/oracle-free:23-slim-faststart | `compose.yaml:37`, `lab/oracle/lab.sh:38` | Practice-lab Oracle 23ai Free | Third party (community image) | Medium: community-maintained image; availability not guaranteed [inferred] |
| docker.io/gvenzl/oracle-xe:21-slim-faststart | `lab/oracle/lab.sh:37` | Lab Oracle 21c XE | Third party | Same as above |
| docker.io/library/caddy:2 | `compose.yaml:63`, `tools/cloud-init.yaml:44`, `README.md:237` | HTTPS reverse proxy | Third party | Low |
| ghcr.io/oracle/oraclelinux9-instantclient:23 | `collectors/oracle/README.md:13`, `collectors/oracle/collect.sh:14` | Optional SQL*Plus for the collector (`MM_SQLPLUS`) | Oracle | Low |
| python:3.12-slim | `tools/console/server.py:1311` (kit hint text) | Shown to users for running the diagnostic kit | Docker | None |
| Local image tags mm-toolbox:latest, migration-console:latest, mm-app | `bin/mm:64`, `tools/container/Containerfile:13`, `Containerfile.app:19`, `PLAN-docker-sizing-scn.md:18,33` | Built locally | n/a | None |
| PyPI: oracledb, psycopg[binary], pyyaml (unpinned) | `tools/container/Containerfile:30`, `Containerfile.app:31`, `install.sh:30-32`, `tools/package.sh:26`, `tools/aws-demo.sh:56` | Oracle thin driver (osql), PostgreSQL driver, YAML | Third party | Medium: unpinned, so builds are not reproducible [inferred] |
| Ubuntu packages (curl, jq, tini, openssl, tzdata, python3-venv, libaio1t64, unzip) | `tools/container/Containerfile:21-22`, `Containerfile.app:26-27` | Image tooling | Canonical | Low |

## 3. Cloud accounts and resources

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| AWS account hosting the demo (12-digit account number) | see `A:tools/aws-demo.sh:13` (removed in B) [history B:91cf034 diff] | Demo EC2, security group, key pair, CloudFront, RDS [inferred] | [unknown]; tags name Sharath in A (`A:tools/aws-demo-publish.sh:36,47`) | High: demo, RDS source and CloudFront may sit in an account tied to one person (Q4) |
| Demo EC2 instance, security group, Elastic IP | `tools/aws-demo.sh:23-34,65-69` (`$IID`, `$SG`, `$PIP`); `tools/aws-demo-publish.sh:17,38` (`$EIP`, `$EC2DNS`); values in laptop file `~/.mm-lab/aws-demo.env` | Runs the shared demo console, lab Oracle containers and scratch CockroachDB | [unknown] | High: only the laptop file knows the ids (Q5) |
| EC2 key pair (A: personal name; B: `mm-demo`) and private key file | `tools/aws-demo.sh:16,69`; A name see `A:tools/aws-demo.sh:16` | SSH to the demo host | [unknown] | High: if the only private key is on a departing laptop, nobody can reach the host |
| CloudFront distribution and domain (`*.cloudfront.net`) | created by `tools/aws-demo-publish.sh:31-55`; ids saved as `CFID`/`CFDOM` in `~/.mm-lab/aws-demo.env` (`:53`); domain value see `A:lab/oracle/E2E-v0.3.md:3` | HTTPS front for the demo console, with an origin-secret header | [unknown] | High: shared with Cockroach Labs users via Slack |
| CloudFront managed policy ids (cache policy, origin request policy) | `tools/aws-demo-publish.sh:45-46` | AWS-managed policy ids (public) | AWS | None |
| Amazon RDS for Oracle 19c SE2 (`rds-19c`, db.m5.large) | `lab/oracle/rds.sh:1-18`; `A:lab/oracle/E2E-v0.3.md:5,19` | Shared Oracle source for the demo and E2E runs | [unknown] | High: cost and data; master credentials only in a laptop file (Q7) |
| AWS region us-east-1 (default) | `tools/aws-demo.sh:20`, `tools/aws-demo-publish.sh:16` | Demo region | n/a | None |
| AWS resources created by `deploy.sh aws` (security group, key pair, m6i.xlarge instance, tag `mm-deploy=<name>`) | `tools/deploy.sh:101-131` | One-VM console deployment in the caller's account | Whoever ran it [unknown] | Medium: leftovers are findable by tag (Q44) |
| GCP resources created by `deploy.sh gcp` (firewall rules `<name>-allow` and `<name>-acme`, e2-standard-4 VM, label `mm-deploy`) | `tools/deploy.sh:152-168` | Same, in GCP | Whoever ran it [unknown] | Medium |
| Azure resources created by `deploy.sh azure` (resource group `<name>-rg`, Standard_D4s_v5 VM, NSG) | `tools/deploy.sh:181-198` | Same, in Azure | Whoever ran it [unknown] | Medium |
| AWS SSM public parameter for the Ubuntu 24.04 AMI | `tools/deploy.sh:105` | AMI lookup | AWS/Canonical | None |
| SQL Server lab EC2 instance, AWS account, SSO profile | `A:origin/sqlserver-source:docs/superpowers/specs/2026-11-20-sqlserver-source-context.md:60` (values not copied) [history 7cc2e73] | SQL Server lab and tests (unmerged branch) | Sai [inferred from authorship] | Medium (Q11) |
| CockroachDB Cloud organisation used to test generated `ccloud` commands | [history 63ba602]: "Both generated commands were tested against CockroachDB Cloud" (an Advanced 3-node cluster and a Standard cluster) | Validating sizing hand-off commands | [unknown] | Medium: test clusters may still be running and billing [inferred] |
| Aurora PostgreSQL reference cluster "kampilis-apg" | [history d67f4ee] | PostgreSQL to CockroachDB Cloud reference run | Sharath [inferred from name] | Low to medium: unknown whether it still exists |

## 4. Hosts, domains and external URLs

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| api.anthropic.com | `app/aiconvert.py:86` | Optional AI conversion (off by default) | Anthropic; key owner [unknown] | Medium: key and billing owner (Q12) |
| checkip.amazonaws.com, api.ipify.org | `tools/deploy.sh:47`, `tools/cloud-init.yaml:28`, `tools/aws-demo.sh:29`, `README.md:129,171,210,234` | Find the caller's public IP for firewall rules and the sslip.io name | Third party | None |
| sslip.io | `tools/cloud-init.yaml:29`, `DEPLOY.md:73,80`, `.env.example:17` | Wildcard DNS for `<ip>.sslip.io` certificates | Third party | Low |
| Let's Encrypt (via Caddy) | `.env.example:16`, `DEPLOY.md:64,79` | Automatic TLS certificates | Third party | None |
| download.oracle.com/otn_software/linux/instantclient | `tools/container/Containerfile:20,25-26` | Toolbox build downloads Instant Client Basic and SQL*Plus (latest, unpinned) | Oracle | Medium: licence and an unpinned download (section 8) |
| get.docker.com | `DEPLOY.md:26`, `README.md:45` | Docker install hint | Docker | None |
| cockroachlabs.cloud API (`/api/v1/physical-replication-streams`) | `recipes/crdb-to-cloud-advanced.md:87-90` | PCR recipe, uses `$CC_API_KEY` | Customer's Cloud org | None |
| docs.cockroachlabs.com (222 links) | `assess/rules.json:1000` onward and other docs | Rule references | Cockroach Labs docs | Low: links can rot |
| www.cockroachlabs.com | `assess/sizing.py:302` | Sizing reference link | Cockroach Labs | None |
| github.com | `README.md:50,68` | Clone instructions | n/a | Low |
| localhost / 127.0.0.1 ports 8790, 8791, 26300, 26257, 1521, 1522, 30004 | `tools/console/README.md:9`, `tools/aws-demo.sh:5,21`, `server.py:63`, `lab/oracle/lab.sh:37-38`, `recipes/oracle.md:200` | Console, tunnel, scratch node, lab Oracle, Replicator webhook | n/a | None |
| host.containers.internal:1521 | `tools/aws-demo-container.sh:13,41` | Demo container reaching the host's lab Oracle | n/a | None |
| Remote checkout path `~/Migration-Method` on the demo host | `tools/aws-demo.sh:54,61,64`, `tools/aws-demo-publish.sh:65` | Old systemd console deployment (pre-container) | [unknown] | Low: rollback path for the demo |

## 5. GitHub Actions secrets and variables (by name)

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| `secrets.GITHUB_TOKEN` | `.github/workflows/image.yml:36` | Log in to ghcr.io and push the image (`packages: write`, line 14) | Built in | None. No other repository secrets or variables are referenced [read] |
| `github.actor`, `github.ref`, `github.sha`, `github.ref_type`, `github.ref_name`, `github.event.repository.default_branch` | `.github/workflows/image.yml:17,35,43,56,62` | Tagging and concurrency | Built in | None |

## 6. Environment variables (names only)

Connection and run-time settings for mm and the console (variable names only; values are never written to files
by mm, according to `bin/mm:32-34` [read]):

| Variable names | Where first referenced | Used for |
|---|---|---|
| `MM_SOURCE_URL`, `MM_SOURCE_CDB_URL`, `MM_COLLECT_URL`, `MM_TARGET_URL` | `bin/mm:69` (`ENV_KEYS`), `bin/mm:35-38` | Oracle migration user, CDB root, read-only collector, CockroachDB target |
| `MM_APP_SOURCE_URL`, `MM_FAILBACK_URL`, `MM_FAILBACK_WEBHOOK_HOST`, `MM_SOURCE_FLAVOR`, `MM_SOURCE_SCHEMA` | `bin/mm:1931`, `bin/mm:1569`, `bin/mm:1574`, `bin/mm:764`, `app/plsql.py:148` | Application login, failback writer, webhook host, RDS/on-prem flavour |
| `MM_HOME`, `MM_TOOLBOX_IMAGE`, `MM_IN_TOOLBOX`, `MM_NATIVE`, `MM_PYTHON`, `MM_SQLPLUS`, `MM_WORKSPACE`, `MM_WORKSPACES`, `MM_YES`, `MM_CONSOLE_USER` | `bin/mm:63-66,82,93-95,217,418,1227` | Tool location and mode, workspace, auto-confirm |
| `MM_CONSOLE_HOME`, `MM_CONSOLE_MODE`, `MM_CONSOLE_PUBLIC_ORIGIN`, `MM_CONSOLE_ORIGIN_SECRET`, `MM_CONSOLE_SECURE_COOKIE`, `MM_CONSOLE_EMAIL_RE`, `MM_CONSOLE_MAX_JOBS`, `MM_CONSOLE_RESUME_REPLICATION`, `MM_CONSOLE_TRUSTED_EMAIL_HEADER`, `MM_IN_CONTAINER`, `MM_SCRATCH_CRDB_PORT`, `MM_SCRATCH_CRDB_STORE`, `MM_LAB_ORACLE_URL`, `MM_LAB_CDB` | `tools/console/server.py:51-66,213,1166,1188,1367` | Console settings, sandbox mode, CloudFront origin secret, SSO hook |
| `MM_ADMIN_EMAIL`, `MM_ADMIN_PASSWORD` | `tools/console/server.py:2078`, `compose.yaml:22-23`, `tools/cloud-init.yaml:39` | Bootstrap the first admin |
| `MM_SHARED_SOURCE_URL`, `MM_SHARED_APP_PASSWORD`, `MM_SHARED_COLLECT_URL`, `MM_SHARED_FLAVOR`, `MM_SHARED_SCHEMAS`, `MM_SHARED_DESCRIPTION` | `tools/console/server.py:2108-2116` | `--add-shared-source` for sandbox mode |
| `ANTHROPIC_API_KEY`, `MM_AI_OFF`, `MM_AI_CMD`, `MM_AI_MODEL`, `MM_PLSQL_AI_LABEL` | `tools/console/server.py:65`, `app/aiconvert.py:55-60`, `app/plsql.py:581` | Optional AI provider |
| `MM_PLSQL_COPY_MAX_ROWS`, `MM_ORACLE_AWR` | `app/plsql.py:53`, `collectors/oracle/collect.sh:63` | PL/SQL proof copy cap; AWR collection (Diagnostics Pack) |
| `MM_IMAGE`, `MM_BIND`, `MM_PORT`, `MM_HOST`, `MM_DOMAIN`, `MM_TLS`, `MM_VERSION`, `MM_VENV` | `compose.yaml:14,18`, `tools/container/entrypoint.sh:16`, `tools/cloud-init.yaml:27,41`, `Containerfile.app:58`, `install.sh:17` | Packaging and deployment |
| `GHCR_USER`, `GHCR_TOKEN` | `tools/deploy.sh:16,59`, `tools/cloud-init.yaml:31` | Optional private-image pull; put into VM user data (`tools/deploy.sh:23`) |
| `MM_DEPLOY_NAME`, `MM_SSH_KEY`, `AWS_REGION`, `MM_GCP_ZONE`, `MM_AZURE_LOCATION` | `tools/deploy.sh:33,35,104,150,183` | deploy.sh settings |
| `MM_DEMO_KEY`, `MM_DEMO_PORT` (B only; A hard-codes the key path) | `tools/aws-demo.sh:16,21` | Demo SSH key and tunnel port |
| `REGION`, `IID`, `SG`, `PIP`, `EIP`, `EC2DNS`, `CFID`, `CFDOM` | `tools/aws-demo.sh:20-25`, `tools/aws-demo-publish.sh:17,22,38,53` | Read from `~/.mm-lab/aws-demo.env` |
| `ORIGIN_SECRET`, `INVITE` | `tools/aws-demo-publish.sh:41,76` | Read from `~/.mm-lab/aws-demo.secrets` |
| `RDS_HOST`, `RDS_PORT`, `RDS_DB`, `RDS_MASTER`, `RDS_PW`, `APP_PW`, `MOLT_PW` | `lab/oracle/rds.sh:10,20,23-24,51` | RDS lab; read from `~/.mm-lab/rds.env` and `~/.mm-lab/secrets` |
| `MM_LAB_SYS_PW`, `MM_LAB_APP_PW`, `MM_LAB_COLLECT_PW`, `MM_LAB_MOLT_PW`, `MM_LAB_ORACLE_PORT`, `MM_LAB_ORACLE_IMAGE`, `MM_LAB_HOME`, `MM_LAB_INSTANCE`, `MM_LAB_CUSTOMERS`, `MM_LAB_CRDB_PORT`, `MM_LAB_CRDB_HTTP`, `MM_CRDB3_CACHE`, `MM_CRDB3_SQLMEM`, `LAB_SCHEMA` | `compose.yaml:27-31`, `lab/oracle/lab.sh:31-56,74`, `lab/oracle/compose-init.sh:12,28`, `lab/crdb3/cluster.sh:34-36` | Practice labs |
| `MSSQL_HOST`, `MSSQL_PORT`, `MSSQL_DB`, `MSSQL_USER`, `MSSQL_PASSWORD`, `SQLCMD`, `SQLCMD_EXTRA` | `collectors/sqlserver/collect.sh:21-47` | SQL Server collector |
| `OSQL`, `OSQL_REEXEC`, `TNS_ADMIN`, `TWO_TASK` | `collectors/oracle/collect.sh:16`, `bin/osql:40,300,308` | osql runner |
| `OSQL_TEST_CONNECT`, `PLSQL_TEST_CRDB_URL`, `CRDB_URL`, `ACME_DB`, `ACME_PASSWORD` | `tools/test_osql.py:72`, `tools/test_plsql_rules.py:376`, `assess/e2e/run.sh:35`, `lab/oracle/demo/acme-app/acme/db.py:7` | Live test and demo-app connections |
| `MOLT_IMAGE`, `CRDB_IMAGE`, `IC_BASE` (build args) | `tools/container/Containerfile:14-15,20` | Image build |

## 7. Local state and credential files (paths only, never opened)

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| `~/.mm-console/` (`users.json`, `endpoints.json`, `sandbox.json`, `ai.json`, `jobs.json`) or `/data/console` in the image | `tools/console/server.py:10-11,51,2117-2118`, `Containerfile.app:11` | Console users (PBKDF2), endpoint credentials (mode 600), sandbox config with shared-source credentials, AI settings | Each console host | High on the demo host (Q29 to Q31) |
| `<workspace>/.mm.env` | `bin/mm:32-34`; written by the console for app logins [history 7cbf485] | Per-task connection strings (mode 600 per `server.py:12`) | Each workspace | Medium |
| `~/.mm-lab/secrets`, `~/.mm-lab/rds.env`, `~/.mm-lab/aws-demo.env`, `~/.mm-lab/aws-demo.secrets`, `~/.mm-lab/console-app.env` | `lab/oracle/demo/setup.sh:9,17`, `lab/oracle/rds.sh:10,18-19`, `tools/aws-demo*.sh:15`, `tools/aws-demo-publish.sh:15`, `tools/aws-demo-container.sh:35` | Lab passwords, RDS master credentials, demo ids, origin secret and invite code, container env on the demo host | Sharath's laptop and the demo host [inferred] | High: no copy known (Q6, Q7) |
| `~/.ssh/mm-demo.pem` (A: a personal key file name) | `tools/aws-demo.sh:16` | Demo SSH key | [unknown] | High |
| `~/mm-backup-<time>.tgz` on the demo host | `tools/aws-demo-container.sh:12,45` | Backup of console data and workspaces (contains credential stores) | Demo host | Medium: stale copies of secrets (Q30) |
| `/opt/mm/deploy.env` on deployed VMs (mode 600) | `tools/cloud-init.yaml:10-19` | Holds `GHCR_TOKEN` and the admin password; also in instance user data | Deployer | Medium |
| `~/.mm-current`, `~/.mm/venv`, `~/.mm-lab/venv`, `~/.mm-lab/crdb3` | `bin/mm:98`, `install.sh:17`, `bin/mm:1923`, `lab/crdb3/cluster.sh:14` | Current workspace pointer, Python venvs, lab cluster | Local | None |

## 8. Licences and vendor downloads

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| No LICENSE file in either repo | Root of A and B [read] | B is described as a public release [history B:91cf034] | [unknown] | Medium: unclear terms for a public repo (Q15; new question in HISTORY) |
| Oracle Instant Client (Basic + SQL*Plus) downloaded at build | `tools/container/Containerfile:20,25-26`; warnings `tools/package.sh:8`, `DEPLOY.md:118`, `PLAN-docker-sizing-scn.md:52` | Toolbox image; shipped to customers by `package.sh --with-image` | Oracle licence; Legal review [unknown] | Medium (Q15) |
| Oracle Instant Client 21 Basic Light libraries copied from the MOLT image | `tools/container/Containerfile.app:4,37-42` | App image (public in B) | MOLT team / Oracle terms | Medium [inferred] |
| Oracle Diagnostics Pack (AWR) | `collectors/oracle/collect.sh:5,63-65` | Optional AWR sections run only when `MM_ORACLE_AWR=1` | Customer's licence | Low: opt-in |
| ora2pg (GPLv3), used as a model only | `docs/plsql-crdb-compatibility.md:35-36`; [history 274e3b2] | Behaviour re-implemented, "no ora2pg code" | Legal review [unknown] | Low (Q50) |
| CockroachDB Enterprise licence for changefeeds (failback) | `bin/mm:1816` | Failback needs changefeeds | Customer | Low |

## 9. Email, Slack, people and ticket references

| Item | Where referenced | Used for | Probable owner | Risk if owner leaves |
|---|---|---|---|---|
| `@cockroachlabs.com` sign-up restriction | `tools/console/server.py:59` (`MM_CONSOLE_EMAIL_RE`), `server.py:15` | Sandbox self sign-up | n/a | None |
| Slack channel for the invite code (unnamed) | `tools/aws-demo-publish.sh:76` | Distributing sandbox access | [unknown] | Low (Q14) |
| `#migration-assistant-feedback` | `lab/oracle/MOLT-FINDINGS.md:5-6` | Where MOLT findings were to be raised | MOLT / Migrations team | Low |
| MIG tickets (MIG-1356 to MIG-1364 from MA testing) | `A:One-Click-Migration-Method-Plan.md:43` | Earlier MOLT AI assistant testing; no ticket ids recorded for the 20 Oracle findings | Migrations team | Medium (Q21) |
| People: Leo (plan reviewer), Dipti Joshi (Data Onboarding), Accenture AI (pilot signal) | `A:One-Click-Migration-Method-Plan.md:3,44,158,172` | Context for the method | n/a | Low (Q52 to Q55) |
| Commit identities: `sharathkampili`, `Sharath Kampili`, `roachsharath` (all cockroachlabs.com); `Sai Kiran Kshatriya` (GitHub noreply), `saikirankshatriyacrdb`; co-author `roachdev-claude` bot | git log of A and B [history] | Authorship | n/a | Medium: `roachsharath` merged every PR in A [history] |
| `roachdev` CLI (internal) | `app/aiconvert.py:61` | AI fallback when on PATH | [unknown] | Low |

## 10. Credential scan result (Appendix B patterns)

| Location | Type | Real or placeholder |
|---|---|---|
| Working trees of A and B: 13 hits outside clear placeholders, e.g. `DEPLOY.md:45` and `README.md:260` (a `$PWD:/backup` mount), `collectors/sqlserver/README.md:17,31` (`<strong password>`), `recipes/crdb-to-cloud-advanced.md:88,90` (`Bearer $CC_API_KEY`), `tools/console/server.py:948` (env reference), `tools/test_mm_env.py:36` and `tools/test_osql.py:43` (unit-test URLs with dummy hosts) | password/token assignment, URL userinfo | All placeholders, references or test fixtures [read, masked] |
| Full history of B (all commits) | same 13 | Same; nothing else [history B] |
| Full history of A (all refs), beyond the above: `tools/test_console_sqlserver.py:125,152-153,169,184,480,488`, `sqlserver/grants.py:23`, `tools/console/server.py:75` (auth label), `recipes/sqlserver.md:53` on `origin/sqlserver-source` | password assignment, URL userinfo | Placeholders and test fixtures [history a9e072c, 8a7ff64, 7cc2e73, masked] |
| `tools/test_sqlserver_cdc.py:203` on `origin/sqlserver-source` | URL userinfo in a log-redaction test | Likely a test fixture (dummy host `h`); confirm with Sai [history 8a7ff64] |
| Secret-named files (.env, .mm.env, endpoints.json, users.json, *.pem, *.key, *secret*, *token*, *password*) in any commit of either repo | file | None ever committed [history] |
| Historical exposure: shared source's `collect_url` (with the `MM_COLLECT` password) returned by `/api/endpoints` | runtime API response, not a file | Real credential, exposed to signed-in demo users until v0.3.1 [history 02a99c0]; rotation status [unknown] (Q8) |

## Needs confirmation from KT

- Owner and transfer plan for each High-risk row: the roachsharath GHCR package and repo, the demo AWS account and
  host, the key pair, CloudFront, RDS, and the `~/.mm-lab` files (Q1 to Q7).
- Whether the `MM_COLLECT` password was rotated (Q8), and whether the demo-host backups holding credential stores were deleted (Q30).
- Whether test clusters in CockroachDB Cloud, the "kampilis-apg" Aurora cluster, deploy.sh VMs and the SQL Server lab
  instance still exist.
- Licence for the public repo and Legal's view on the Oracle client libraries (Q15).

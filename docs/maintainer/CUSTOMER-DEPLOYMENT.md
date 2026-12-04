# Customer deployment: prerequisites and how to simulate a customer network

Purpose: list what a customer must provide before the Migration Method can run inside their network, taken from
the code rather than from the deploy guide alone. Then propose a way to simulate a customer network locally, so
the list can be tested and completed before the first engagement. This is planning only: nothing here has been run.

- Date: 2026-12-04
- Sources read: `DEPLOY.md` (all), `install.sh:1-30`, `tools/package.sh`, `tools/container/Containerfile.app`,
  `.github/workflows/image.yml` (grep), `bin/mm` (lines cited below), `tools/console/server.py:249-251, 318-324,
  477, 1366`, `app/aiconvert.py:86`, `assess/rules.yaml` (R-ORA-141, R-ALL-170). Also ARCHITECTURE s2 and
  SECURITY-REVIEW.
- Not read: `tools/container/Containerfile` (toolbox) in full; `tools/deploy.sh` beyond its header (ARCHITECTURE s2);
  `lab/crdb3/cluster.sh`; MOLT and Replicator documentation; any secret file.
- Conventions: see QUESTIONS-FOR-KT.md. `[sim]` will mark a prerequisite confirmed by the simulation in section 4;
  no row carries it yet.

## 1. Two deployment artifacts, and which one a customer gets

The repository describes two ways to install, and they ship different things:

| | App image | Bundle + toolbox |
|---|---|---|
| What | One container with the console, mm, MOLT, Replicator, `cockroach` and Python drivers [read Containerfile.app:1-17] | `tools/package.sh` tarball with `install.sh`; mm and the console run on the host, and tools run in the `mm-toolbox` image [read package.sh:1-8; install.sh:1-9] |
| Host needs | Docker or podman only; no Docker socket [read DEPLOY.md:9-11] | python3 3.10 or newer, plus podman or docker [read install.sh:8, 21-24] |
| Without internet | Not described. `package.sh --with-image` saves `mm-toolbox`, not the app image [read package.sh:23-25] | `--with-image` and `--with-wheels` [read DEPLOY.md:112-114] |
| Oracle client | Instant Client 21 Basic Light libraries copied from the MOLT image [read Containerfile.app:32-41] | Toolbox downloads Instant Client from Oracle when built [read DEPLOY.md:118-119] |
| Documented as | "Run it in one command" (DEPLOY.md:7) | "Option A: one VM inside the customer network (recommended)" (DEPLOY.md:122) |

The guide recommends the bundle for customers, but the console in this repository and the compose lab you ran use
the app image. Which one is the supported customer path, and how the app image reaches a site without internet,
are open questions (Q66). The rest of this file assumes the app image [inferred: it is the simpler path and the one
that has been exercised].

## 2. Prerequisites

### 2.1 Host

| Prerequisite | Evidence |
|---|---|
| linux/amd64. No arm64 image, because MOLT ships amd64 builds | [read Containerfile.app:15] |
| 4 vCPU, 16 GB RAM, 50 GB disk; more vCPU for several online migrations at once | [read DEPLOY.md:126] |
| Docker or podman. Rootless podman with SELinux (RHEL) is untested | [read DEPLOY.md:26]; [unknown] |
| A persistent volume for `/data`: users, endpoints with passwords, workspaces, scratch store | [read Containerfile.app:11-13] |
| A restart resumes replication from its checkpoint and marks running steps interrupted | [read DEPLOY.md:53-54] |

### 2.2 Getting the image to the site

| Prerequisite | Evidence |
|---|---|
| Pull from `ghcr.io/roachsharath/crdb-migration-console`, which sits under a personal namespace; or a mirror in the customer's registry | [read DEPLOY.md:14]; ASSET-INVENTORY; README top 10 risks, row 3 |
| For sites without internet, an image tarball (`docker save` / `docker load`). No script produces one for the app image | [read package.sh:23-25]; [inferred] |
| Customers usually ask for image provenance: signature, SBOM, vulnerability scan. The image workflow has none of these | grep for cosign, SBOM, Trivy, attest in `image.yml`: no match [ran] |
| Legal clearance for the Instant Client libraries inside the image | [read Containerfile.app:32-41]; Q15 |
| Building on site instead needs `docker.io` (MOLT, CockroachDB and Ubuntu images), Ubuntu apt and PyPI | [read Containerfile.app:20-31] |

### 2.3 Network

| Direction | From → to | Port | When | Evidence |
|---|---|---|---|---|
| Outbound | Host → Oracle listener | 1521, or the TCPS port (for example 2484) | Always | [read DEPLOY.md:102-103, 128] |
| Outbound | Host → CockroachDB | 26257 | Always | [read DEPLOY.md:128] |
| Inbound | Users → console | 8790, through an SSH tunnel or the customer's TLS reverse proxy; the guide says not to expose it directly | Always | [read DEPLOY.md:137-138] |
| **Inbound** | **CockroachDB nodes → host** (changefeed webhook into Replicator) | from 31005 upwards per task, metrics from 31505 | **Failback only** | [read bin/mm:1572-1579, 1766-1767, 1805-1806] |
| Outbound | Host → `api.anthropic.com` (or the customer's own gateway) | 443 | Only if AI is turned on | [read app/aiconvert.py:86; DEPLOY.md:163-170] |
| Outbound | Scratch CockroachDB → Cockroach Labs diagnostics reporting | 443 | If CockroachDB's default reporting is on | The scratch node starts without disabling it [read server.py:320-322]. That reporting is on by default is [inferred] from CockroachDB's documented defaults, not tested |

Two points for the customer conversation:

- **Failback reverses the direction.** The CockroachDB cluster must reach the migration host. mm stops and asks
  for `MM_FAILBACK_WEBHOOK_HOST` when the target is not local [read bin/mm:1575-1579]. For a Cloud target this
  means a route from Cockroach Labs' network into the customer's. The changefeed also skips TLS verification
  (`insecure_tls_skip_verify=true`) [read bin/mm:1806].
- **"Nothing goes to Cockroach Labs"** (DEPLOY.md:5) holds for migration data. Whether the scratch node, MOLT or
  Replicator send any telemetry is [unknown]. The simulation in section 4 answers it by logging every egress
  attempt.

### 2.4 Oracle source

| Prerequisite | Evidence |
|---|---|
| Version: the driver needs 12.1 or later, but the diagnostic rule R-ORA-141 marks every 11.x and 12.x version as a blocker. Treat 18c or later as the floor until resolved | [read DEPLOY.md:99; assess/rules.yaml:1369-1373]; DISCREPANCIES D34 |
| Listener must not require Native Network Encryption; use TCPS instead | [read DEPLOY.md:100-103] |
| **ARCHIVELOG for the online path: the DBA script restarts the database in MOUNT state.** That is a maintenance window on the customer's production database | [read bin/mm:769-771] |
| Supplemental logging (minimal and primary key) and force logging | [read bin/mm:772-777] |
| A `REPLICATOR_SENTINEL` table created in the application's schema, writable by the migration user | [read bin/mm:780-783] |
| A migration user with LogMiner access (`GRANT LOGMINING`, SELECT on SYS objects), a common `c##` user on multitenant | [read bin/mm:755-759]; lab user `c##migration_user` [read server.py:213] |
| A read-only collector user for the diagnostic | [read collectors/oracle/README.md:15] |
| On RDS: the same steps run as the master user through `rdsadmin` procedures | [read bin/mm:744-759] |
| For failback: INSERT, UPDATE, DELETE and ALTER on every table, ALTER on sequences | [read bin/mm:1619-1620] |
| A DBA who runs the generated scripts. mm never runs them on a customer database | [read bin/mm:806-810] |

### 2.5 CockroachDB target

| Prerequisite | Evidence |
|---|---|
| A SQL user that can **create and drop databases**, not just the target schema: mm creates `_conv_<task>`, `_check_<task>` and `_repl_<task>` | [read bin/mm:677-681, 695-704, 1073, 1248-1249]; DISCREPANCIES D35 |
| TLS with `sslmode=verify-full` and the cluster CA. The console stores an uploaded CA file per endpoint | [read bin/mm:38, 454; server.py:249-251, 477] |
| For failback: `SET CLUSTER SETTING kv.rangefeed.enabled`, which needs admin or a cluster-setting privilege [inferred], and `CREATE CHANGEFEED`. It is never reverted | [read bin/mm:1763, 1805]; STATE-FILES s6 |
| Whether changefeeds to a webhook need a licence on the customer's CockroachDB version | [unknown] (Q67) |
| CockroachDB Cloud: the diagnostic marks a Cloud target without a bucket as a blocker, but mm always loads with `--direct-copy` | [read assess/rules.yaml:1598-1608; bin/mm:835]; DISCREPANCIES D36 |
| Validated targets: CockroachDB v26.2 self-hosted only | [read DEPLOY.md:199] |

### 2.6 People and approvals

All [inferred] from the rows above:
- A customer DBA for the scripts and the ARCHIVELOG window.
- A network team for the firewall rules, including the inbound rule for failback.
- A security review covering the image provenance, credentials on process command lines (SECURITY-REVIEW S1), the
  console's authorisation model (SECURITY-REVIEW S2, S4) and whether AI stays off.
- A host owner for backups of `/data`.

## 3. Mismatches found

Recorded in DISCREPANCIES.md:
- **D34:** the Oracle version floor.
- **D35:** the CockroachDB privileges understated in DEPLOY.md:129.
- **D36:** the bucket blocker versus `--direct-copy`.

## 4. Simulating a customer network

### 4.1 Approach

Deny by default, then add one permission at a time. Every failure in the simulated run becomes a row in section 2
with `[sim <date>]` evidence, or corrects one. The code reading above gives the expected list; the simulation
proves it complete [inferred].

### 4.2 Tier 1: "customer in a box" on the podman machine

Proposed, not built. It runs on the same podman machine as the compose lab; give it more memory than 10 GB if the
three-node cluster runs too.

| Piece | Simulates | How [inferred] |
|---|---|---|
| A compose network with `internal: true` | No internet in the customer network | Containers on it can reach each other but not the outside |
| The app image loaded with `docker load` from a tarball | Delivery to a site without internet | `docker save` on a connected machine; no `pull` inside the simulation |
| Lab Oracle with only the users the customer's DBA would create, and no SYS password in the console container | Least privilege; the DBA runs scripts by hand | Leave `MM_LAB_*_PW` unset in the console and run `source-dba.sql` manually as in the walkthrough fallback |
| A secure 3-node CockroachDB with certificates, and a SQL user with only the privileges in section 2.5 | A customer target and its DBA | `lab/crdb3/cluster.sh` may serve as a starting point (not read) |
| A logging DNS resolver or egress proxy as the network's only route out | Detecting telemetry and unexpected egress | Every lookup and connection attempt is logged; the expected list is empty with AI off |
| Caddy with an internal CA in front of the console, with the trusted email header for SSO | The customer's reverse proxy and SSO | `MM_CONSOLE_TRUSTED_EMAIL_HEADER` [read server.py:1366] |
| A firewall rule that blocks CockroachDB → host | Failback without the inbound rule | Expect the changefeed to fail; record the error text for the runbook |

### 4.3 Tier 2: a cloud network

A private subnet with no NAT gateway, RDS for Oracle 19c (`lab/oracle/rds.sh`), and a CockroachDB Cloud or
self-hosted cluster reached privately. This tests what tier 1 cannot: a managed Oracle, real cloud firewalls,
private endpoints and a Cloud target's TLS. It needs cloud credentials and an owner for the account (ASSET-INVENTORY;
Q4-Q7).

### 4.4 Scenarios and expected results

| # | Scenario | Expected result [inferred] |
|---|---|---|
| 1 | Install from a tarball with no internet | Console starts and `mm doctor` passes; nothing tries to reach the internet |
| 2 | Full online walkthrough with AI off | Completes; the egress log is empty, or names telemetry to turn off (section 2.3) |
| 3 | CockroachDB user with only "create the target schema" (DEPLOY.md:129) | Convert fails creating `_conv_<task>`; confirms D35 |
| 4 | Oracle in NOARCHIVELOG | Prepare is blocked and the DBA script contains the restart |
| 5 | Listener requiring NNE | `ORA-12660`; TCPS works |
| 6 | Target with `sslmode=verify-full` and an uploaded CA; then a wrong CA | Connects; then fails clearly at Test connection |
| 7 | Host restart during replication | Replication resumes from the checkpoint (DEPLOY.md:53-54) |
| 8 | Failback with and without the inbound rule | Works with it; without it, a clear failure rather than a silent stall |
| 9 | Rootless podman with SELinux enforcing | [unknown]: the volume may need a relabel option |
| 10 | Console behind a TLS proxy with SSO | Users signed in by header; direct access to 8790 refused |

### 4.5 What it produces

- **A pre-engagement checklist for the customer:** sections 2.1-2.6 reworded as requests, with each port, grant and
  window stated once.
- **Corrections to DEPLOY.md:** D34-D36 and the inbound failback rule, which DEPLOY.md does not mention.
- **A runbook entry for every failure text seen in scenarios 3-9.**

## Needs confirmation from KT

- Which artifact is the supported customer path, and how the app image reaches a site without internet (Q66).
- Whether webhook changefeeds need a licence on the target versions, and whether failback was ever run against a
  remote cluster (Q67).
- Whether the scratch node, MOLT or Replicator send telemetry, and whether that was ever turned off for a customer.
- The intended Oracle version floor (D34) and CockroachDB privilege set (D35); whether the bucket rule (D36) is
  meant for a load mode mm does not use.
- Whether any customer security review has already been done, and what it asked for.

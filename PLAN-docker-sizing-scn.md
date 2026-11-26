# Plan: One-Command Deploy, SCN for CDC, and Sizing from the Oracle Kit

Draft 2026-11-03 (rev 2). Applies to `~/migration-console`: the `mm` CLI, the web console and the toolbox image.

Three goals, simplest version of each:
1. **Deploy anywhere with one command:** Mac, Windows, Linux, AWS, GCP, Azure.
2. **SCN option:** appears only when the user chooses **Replication + CDC** (online migration).
3. **Sizing:** read the Oracle kit, compute a CockroachDB size, and hand it to CockroachDB as a ready-to-create cluster spec.

---

## 1. Deployment: one container, one command

### What the user does

**Laptop (Mac or Windows, with Docker Desktop installed):**
```
docker run -d --name mm -p 8790:8790 -v mm-data:/data ghcr.io/<org>/mm-app:latest
```
Open http://localhost:8790. On first visit the console asks you to **create the admin password**. There's nothing else to configure: no `.env`, no compose, no Python, no host tools.

**Cloud (AWS, GCP or Azure):**
```
./deploy.sh aws     # or: gcp | azure
```
The script uses the cloud's own CLI (`aws`, `gcloud` or `az`, already logged in) and:
1. creates one VM (4 vCPU / 16 GB / 100 GB SSD, Ubuntu 24.04) that only your IP can reach;
2. runs the **same** `docker run` through cloud-init, plus Caddy for HTTPS (automatic certificate on `<ip>.sslip.io` if you have no domain);
3. prints `https://<ip>.sslip.io` and how to delete everything (`./deploy.sh aws --destroy`).

That's it. The same image runs in every place.

### How it's built (one image: `mm-app`)
Everything is inside one container: the console, `mm`, MOLT, Replicator, sqlplus/Instant Client, `cockroach`, and Python with `oracledb`/`psycopg`.
- **Tools run natively inside the container** (`MM_IN_TOOLBOX=1`). There's no Docker socket and no host paths, so Mac, Windows and the clouds all behave the same.
- **A built-in scratch CockroachDB:** the `cockroach` binary already in the image starts a local single node inside the container *on demand* for sandbox/validation databases. It replaces the host `cockroach` on :26300, so the default setup needs no second container.
- **State in one volume:** `/data` holds console users, tasks, workspaces and logs. Upgrading means `docker pull` plus re-run; the data stays.
- **Optional Oracle practice lab:** a **Start lab** button in Settings (or `docker run gvenzl/oracle-free`) for people without a source database.
- **Platform:** linux/amd64 (MOLT is amd64-only). Apple Silicon runs it through Docker Desktop's Rosetta setting, which the first-run page checks and explains.

### Code changes behind "one command"
| Change | Where | Why |
|---|---|---|
| Put Python deps, `curl` and a non-root user in the image | `tools/container/Containerfile` | No host venv |
| **Native background mode** for Replicator and failback (pidfile + log + `/_/varz` poll) instead of `docker run -d/ps/logs/rm` | `bin/mm` (mm:853, 881, 906, 1166) | No Docker socket needed |
| Start the scratch CockroachDB in-container on demand | `server.py` (lines 232, 1222), `lab.sh` | No host `cockroach` |
| First-run "create admin" screen; `/api/health` | `server.py`, `index.html` | No `.env` needed |
| Save jobs to `/data`, and reattach Replicators after a restart | `server.py` (`JOBS`) | Survives restarts |
| `deploy.sh aws|gcp|azure [--destroy]` + `cloud-init.yaml` | `tools/` | One-command cloud deploy |
| CI builds the image and pushes it to GHCR (private) | GitHub Actions | `docker run` works anywhere with a token |

Note: the image contains Oracle Instant Client. Confirm redistribution with Legal before giving the image to customers.

---

## 2. SCN option: only for Replication + CDC

### Where it appears
When the user picks the migration type at the **Decide** step:
- **Offline (bulk load, no replication):** no SCN option; nothing changes.
- **Replication + CDC (online):** a **Starting point** section appears on the Load/Replicate step:

| Choice | Meaning | When to use |
|---|---|---|
| **Automatic** (default) | The tool captures the SCN at the moment the bulk load starts, and CDC continues from exactly there. This is today's behavior. | Almost always |
| **From an SCN** | Start CDC at SCN *n*. The data is already on CockroachDB as of *n* (an export `AS OF SCN`/`FLASHBACK_SCN`, or an earlier run), or you're restarting CDC from a known point | The customer gives a consistent point |
| **From a date and time** | Converted to an SCN with `TIMESTAMP_TO_SCN`, then same as above | "Start from 2 pm yesterday" |

**Built 2026-11-03.** MOLT Fetch 1.4.3 can't load *as of* a chosen SCN (MOLT finding #20), so a full load at a chosen SCN is done by export, then CDC from that SCN.

CLI equivalents:
- `mm scn check <n> | --time "<ts>"` (read-only checks)
- `mm replicate start --scn <n> | --scn-time "<ts>" [--reset]`

### The Check button (runs before anything starts)
It shows green or red lines in plain English:
1. "SCN *n* is in the past" (≤ `current_scn`).
2. "Oracle can still read data as of SCN *n*" (undo retention; a test flashback query).
3. "Redo/archive logs from SCN *n* to now are available" (`v$archived_log`; on RDS, archivelog retention hours).
4. "Supplemental logging is on" (already checked in the connection test).
5. If replication ran before for this task: "Replication will resume where it stopped and ignore this SCN. **Reset replication** to use it."

The chosen mode, SCN and time are saved to the task and printed in the final report as the audit trail.

### Code touch points
- `bin/mm`:
  - argparse for `load` and `replicate start` (mm:1816-1817);
  - Fetch and side-load `AS OF SCN` (mm:592, 653, 727-758);
  - make the checkpoint override explicit (mm:871-878).
- `index.html`: show the section only when `migration_type == online`. `server.py`: new `/api/scn/check`.
- `recipes/oracle.md`: "Data Pump at FLASHBACK_SCN, then CDC from that SCN".
- Tests on the 23ai lab and RDS 19c: a valid past SCN; an SCN too old for undo; an SCN older than the retained archive logs; data already loaded then CDC (verify matches); the resume warning.

---

## 3. Sizing: from the Oracle kit to a CockroachDB cluster

### Step 1: what the Oracle kit collects (already today)
The collector (`oracle-kit-out/collector-output.json`) reads Oracle's own statistics. It needs no AWR license and changes nothing:

| Kit field | Meaning |
|---|---|
| `C01.total_application_bytes`, `lob_total_bytes`, `total_est_rows` | How much application data there is |
| `C11.sysstat."user commits"` and `"execute count"` ÷ `instance_uptime_hours` | Average transactions/sec and statements/sec |
| `C11.osstat.BUSY_TIME / (BUSY+IDLE) × NUM_CPUS` | How many CPUs Oracle actually uses |
| `C11.redo_bytes_per_hour_7d_est` | Write volume, which drives the CDC rate |
| `C11.user_session_count`, `resource_limit` | Connections |
| `meta.log_mode`, supplemental logging, `C12.current_scn` | Whether CDC is possible (feeds the SCN step) |
| Optional `awr.*` (only if licensed) | Real peak hours instead of averages |

### Step 2: the calculation (simple and shown to the user)
All constants live in `assess/sizing.yaml` so the field can adjust them.
1. **Storage** = application data × 1.3 (indexes/MVCC) × 3 (replicas) ÷ 0.6 (keep disks under 60% full) × growth (default 1.5 for 2 years).
2. **Peak load:**
   - peak statements/sec = average × peak factor (default 3; replaced by the AWR peak when available);
   - CPUs needed = the larger of: peak statements/sec ÷ 1,000 per vCPU, or Oracle busy CPUs × 2.
3. **Nodes** = the largest of:
   - 3 (minimum for resilience);
   - storage ÷ 2.5 TB per node;
   - CPUs needed ÷ vCPUs per node (4, 8, 16 or 32, chosen to keep the node count low).

   Round up to a multiple of the number of regions or zones.
4. **Per node:**
   - RAM = 4 GiB per vCPU;
   - disk = storage ÷ nodes, with a minimum of 100 GiB;
   - IOPS = 500 per vCPU minimum.
5. **Connections:** if sessions exceed 4 × total vCPUs, recommend a connection pooler.
6. **Confidence:**
   - High: AWR peaks available.
   - Medium: averages over 7+ days of uptime.
   - Low: less than 7 days of uptime, or storage only.

### Worked example: today's demo source (RDS Oracle 19c, kit run 2026-11-03)
| Input (from the kit) | Value |
|---|---|
| Application data | 1.10 GB (11.4M estimated rows, 17 MB LOBs) |
| Uptime sampled | 4.3 h |
| Commits / statements | 16,820 / 1,344,265 → **1.1 TPS, 87 QPS average** |
| Oracle CPU busy | 8.4% of 2 CPUs → **0.17 vCPU** |
| Redo | 78 MB/hour |
| Sessions | 2 |

| Calculation | Result |
|---|---|
| Storage = 1.10 × 1.3 × 3 ÷ 0.6 × 1.5 | **10.7 GB total** |
| Peak QPS = 87 × 3 | 261 → 0.26 vCPU; Oracle 0.17 × 2 = 0.34 vCPU |
| Nodes | max(3, tiny, tiny) = **3** |
| Recommendation | **3 nodes × 4 vCPU, 16 GiB RAM, 100 GiB disk each**, or **CockroachDB Cloud Standard** at its entry capacity. No pooler needed. |
| Bulk load time | about 1 minute |
| Confidence | **Low**: only 4.3 hours of uptime (lab). Re-run the kit on a source that has been up 7+ days. |

### Step 3: hand it to CockroachDB
The Sizing panel and `mm size` produce three outputs:
1. **`sizing.json`**: inputs, assumptions, recommendation and confidence. It's machine-readable and stored in the task's blueprint (`sizing:` block, already in `blueprint.schema.yaml:123-128`).
2. **A ready-to-run create command** for the chosen target:
   - **CockroachDB Cloud:** a `ccloud cluster create …` command with the cloud, region, plan and capacity filled in. The flags are verified against the installed `ccloud` version at generation time. Or a **Create cluster** button when a Cloud API key is configured.
   - **Self-hosted:** Kubernetes Helm `values.yaml` (replicas, CPU/memory requests, storage size), or a VM spec list.
3. **A one-page "Sizing summary"** in the customer report and as a PDF, for the Cockroach Labs account team and the customer. It shows the inputs, the math, and what would change the answer.

The console flow is **Assess → Sizing → (create the target cluster) → Decide (offline or CDC) → Load → …** The target endpoint created in step 2 is filled in automatically as the migration target.

---

## 4. Order of work and effort

| # | Work | Result | Effort |
|---|---|---|---|
| 0 | Commit the code to a private git repo (48 untracked files today) | History, backup, CI | 0.5 day |
| 1 | **One image** (deps inside, native Replicator mode, in-container scratch CRDB, first-run admin, health, persistent jobs) | `docker run` works on Mac, Windows and Linux | 4 days |
| 2 | **SCN option for CDC** (UI section, Check button, CLI flags, recipe, tests) | Four starting-point choices | 3 days |
| 3 | **Sizing** (`sizing.py` + yaml, panel, `sizing.json`, create command / Helm values, report page) | Kit → size → cluster | 4 days |
| 4 | **`deploy.sh aws|gcp|azure`** + cloud-init + Caddy/sslip.io + CI image push | One-command cloud deploy | 2–3 days |
| 5 | Test matrix: Mac M-series, Mac Intel, Windows WSL2, AWS, GCP, Azure; full 10-schema RDS demo | Proof that it runs everywhere | 2 days |

About 3 weeks in total. Items 2 and 3 can start right away, in parallel with item 1.

## 5. Open items
- **Legal:** Oracle Instant Client inside a distributed image.
- **MOLT has no arm64 build:** Apple Silicon is emulated and slower. Ask the MOLT team (finding #19).
- **Long-term home and registry** (Migration Foundation vs PS): Mark's note says align with Alistair and MOLT R&D first.
- **Sizing constants** are estimates until calibrated on 2–3 real customer estates.

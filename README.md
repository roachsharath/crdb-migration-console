# CockroachDB Migration Console

Created by **Sharath Kampili** ([@roachsharath](https://github.com/roachsharath)). Maintained by **Lee Long** ([@roachlong](https://github.com/roachlong)) and
**SaiKiran Kshatriya** ([@saikirankshatriyacrdb](https://github.com/saikirankshatriyacrdb)). Current release: **v1.0.0**.

One-click, phase-gated migration to CockroachDB from **Oracle, PostgreSQL, MySQL, SQL Server**, or another
CockroachDB cluster, for any target deployment (self-hosted, Cloud Advanced/Dedicated, Standard, Basic).

It is the `mm` command line and a web console on top of MOLT Fetch, MOLT Verify and MOLT Replicator. Every
migration is one **Migration Blueprint**, and every phase is one button that stops at a gate:
intake → diagnose → size → convert → prepare → load → replicate → verify → cut over → retire.

```
  browser ──HTTPS──▶ Caddy :443 ──▶ Migration Console :8790 ──▶ mm ──▶ MOLT Fetch / Verify / Replicator
                                     (one container, state in /data)          │                    │
                                                                               ▼                    ▼
                                                                    source database      CockroachDB target
```

**It runs inside your network**, next to your databases. Data moves straight from the source to CockroachDB, and
nothing is sent to Cockroach Labs. The source is only read; artifacts never contain row data or credentials.

- [Screenshots](#screenshots)
- [Quick start: your machine](#quick-start-your-machine)
- [Deploy to the cloud: AWS, Azure, GCP](#deploy-to-the-cloud)
- [After deploying](#after-deploying)
- [Security checklist](#security-checklist)
- [Repository layout](#repository-layout)
- [Credits and releases](#credits-and-releases)

---

## Screenshots

All screenshots use the fictional "Acme Financial" demo estate: ten Oracle 19c schemas migrated to CockroachDB.

| | |
|---|---|
| ![How it works](docs/images/01-how-it-works.png) **How it works**: discover, explore, migrate, prove. | ![Diagnostic kits](docs/images/02-diagnostic-kits.png) **Diagnostic kits**: read-only Oracle and code kits, run here or by the customer. |
| ![Oracle report](docs/images/03-oracle-report.png) **Oracle report**: version, size, readiness for online migration, findings. | ![Migration tasks](docs/images/04-migration-tasks.png) **Migration tasks**: one task per schema, one click on every task. |
| ![Cut-over](docs/images/05-cutover.png) **Cut-over**: write freeze timer, drain, DATE repair, final verify, switch. | ![Live load](docs/images/06-live-load.png) **Live**: rows and throughput per table during the load. |
| ![Application proof](docs/images/07-application-proof.png) **Application proof**: the same statement on Oracle and CockroachDB, identical results. | ![Program summary](docs/images/08-program-summary.png) **Program summary**: rows validated, SQL proven, effort, write freeze. |

---

## Quick start: your machine

You need Docker (or podman). Nothing else: the image contains the console, `mm`, MOLT, Replicator, `cockroach`
and the database drivers, including the Oracle driver, so no Oracle client is required.

```bash
docker run -d --name mm -p 127.0.0.1:8790:8790 -v mm-data:/data \
  ghcr.io/roachsharath/crdb-migration-console:v1.0.0
```

Open **http://localhost:8790** and create the administrator on the first visit. A built-in scratch CockroachDB
(endpoint `scratch-cockroachdb`) is ready for trials. Add your real source and target under **Endpoints**.

| Machine | Before you run the command |
|---|---|
| **Mac** (Apple Silicon or Intel) | Install Docker Desktop. On Apple Silicon turn on *Settings › General › Use Rosetta for x86_64/amd64 emulation* (the image is linux/amd64 because MOLT is). |
| **Windows** | Install Docker Desktop with the WSL 2 backend. Run the command in PowerShell (on one line) or a WSL shell. |
| **Linux** | Install Docker Engine (`curl -fsSL https://get.docker.com \| sh`) or use `podman run` with the same arguments. |

### With compose: a practice Oracle and HTTPS

```bash
git clone https://github.com/roachsharath/crdb-migration-console && cd crdb-migration-console
cp .env.example .env                        # every setting is optional
docker compose up -d                        # the console on 127.0.0.1:8790
docker compose --profile lab up -d          # + Oracle 23ai Free with sample schema and live writes (set MM_LAB_* in .env)
docker compose --profile tls up -d          # + Caddy with a Let's Encrypt certificate for MM_DOMAIN
```

The lab Oracle takes a few minutes on first start (`docker compose logs -f oracle` until `lab ready`). It then
appears in the console as the `lab-oracle` endpoint.

---

## Deploy to the cloud

**AWS from the console, no command line:** use the CloudFormation template in
[`tools/cloudformation/`](tools/cloudformation/README.md). It creates the instance in your own VPC (public or
private), stores the admin password in Secrets Manager and gives shell access through SSM Session Manager.

`tools/deploy.sh` creates **one VM** in your account running the console behind HTTPS, and removes it again with
`--destroy`. It uses the cloud's own CLI, already signed in.

```bash
git clone https://github.com/roachsharath/crdb-migration-console && cd crdb-migration-console
tools/deploy.sh <aws|azure|gcp> --dry-run   # print every command, create nothing
tools/deploy.sh <aws|azure|gcp>             # create it; prints https://<ip>.sslip.io
tools/deploy.sh <aws|azure|gcp> --destroy   # delete everything it created
```

**On every cloud you get:**

- **VM:** Ubuntu 24.04, 4 vCPU / 16 GB RAM / 100 GB disk.
- **Firewall:**
  - Ports **443** (console) and **22** (SSH) are open **only to your current public IP**.
  - Port 80 is open so Let's Encrypt can issue the certificate. `--private-tls` keeps it closed and uses a self-signed certificate instead, so the browser shows a warning.
- **Software:** cloud-init ([`tools/cloud-init.yaml`](tools/cloud-init.yaml)) installs Docker and runs the console image plus Caddy.
- **Ready in 3–5 minutes** after the script returns.
  - Follow progress with `ssh ubuntu@<ip> sudo tail -f /var/log/cloud-init-output.log`.
- **Names and tags:** resources are named and tagged `mm-<your user>`. Set `MM_DEPLOY_NAME` so several people can share one account.

**Settings** (environment variables, all optional):

| Variable | Effect |
|---|---|
| `MM_ADMIN_EMAIL` | Create the console admin at boot. The generated password is printed once. Otherwise the first visit creates it, and only your IP can reach the page. |
| `MM_DOMAIN` | Use your own DNS name instead of `<ip>.sslip.io`. Point its A record at the VM's IP. |
| `MM_DEPLOY_NAME` | Resource name prefix (default `mm-<your user>`). Use the same value for `--destroy`. |
| `MM_SSH_KEY` | Public key for SSH (default `~/.ssh/id_ed25519.pub` or `id_rsa.pub`). |
| `MM_IMAGE` | Image to run (default `ghcr.io/roachsharath/crdb-migration-console:v1.0.0`). Pinned to the release; change it to the newest tag from the Releases page to upgrade. |
| `GHCR_USER` / `GHCR_TOKEN` | Only for a private image: pull credentials (`read:packages`). `--ship-image` copies your local image over SSH instead. |

> **Reaching your databases.** The script uses the default VPC/network. If the source or target is on a private
> network, use the manual steps below to place the VM in that VPC/VNet/subnet (or a peered one), and allow it to
> reach the source port (Oracle 1521, PostgreSQL 5432, MySQL 3306, SQL Server 1433) and CockroachDB (26257).

> **Why a VM and not a managed container service?** Online migrations run MOLT Replicator for hours or days,
> and each migration keeps its workspace in `/data`. Services that scale to zero or have no persistent disk
> (Cloud Run, App Runner, Container Apps) would stop replication and lose state.

### AWS

**You need:**
- The AWS CLI v2, signed in (`aws sts get-caller-identity` works).
- A region: `AWS_REGION` or `aws configure`.
- A default VPC in that region.

```bash
export AWS_REGION=us-east-1
tools/deploy.sh aws
```

**Creates:**
- Security group `mm-<you>`.
- Key pair `mm-<you>`, if you have an SSH key.
- An **m6i.xlarge** instance using the current Canonical Ubuntu 24.04 AMI, with a 100 GB gp3 disk and IMDSv2 required.

All are tagged `mm-deploy=mm-<you>`.

**Remove:** `tools/deploy.sh aws --destroy`

<details>
<summary>By hand (your own VPC/subnet, or where scripts aren't allowed)</summary>

```bash
NAME=mm-console; MYIP=$(curl -s https://checkip.amazonaws.com)
AMI=$(aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
  --query Parameter.Value --output text)
SG=$(aws ec2 create-security-group --group-name $NAME --description "Migration Console" --vpc-id <vpc-id> \
  --query GroupId --output text)
aws ec2 authorize-security-group-ingress --group-id $SG --ip-permissions \
  "IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=$MYIP/32}]" \
  "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$MYIP/32}]" \
  "IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0}]"
aws ec2 run-instances --image-id $AMI --instance-type m6i.xlarge --subnet-id <subnet-id> \
  --security-group-ids $SG --key-name <your-key> --associate-public-ip-address \
  --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=100,VolumeType=gp3}' \
  --metadata-options HttpTokens=required \
  --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME}]"
```

Then follow [On the VM](#on-the-vm-manual-installs).
</details>

### Azure

**You need:**
- The Azure CLI, signed in (`az login`).
- A subscription selected (`az account set -s <subscription-id>`).

```bash
export MM_AZURE_LOCATION=eastus             # default eastus
tools/deploy.sh azure
```

**Creates:**
- Resource group `mm-<you>-rg`.
- A **Standard_D4s_v5** VM running Ubuntu 24.04 LTS, with a 100 GB OS disk.
- A Standard public IP.
- NSG `mm-<you>-nsg`, allowing only your IP on 443/22, plus 80 for the certificate.

**Remove:** `tools/deploy.sh azure --destroy` deletes the whole resource group.

<details>
<summary>By hand (your own VNet/subnet, or where scripts aren't allowed)</summary>

```bash
RG=mm-console-rg; NAME=mm-console; MYIP=$(curl -s https://checkip.amazonaws.com)
az group create -n $RG -l eastus
az vm create -g $RG -n $NAME --image Canonical:ubuntu-24_04-lts:server:latest \
  --size Standard_D4s_v5 --os-disk-size-gb 100 --admin-username ubuntu --ssh-key-values ~/.ssh/id_ed25519.pub \
  --vnet-name <vnet> --subnet <subnet> --public-ip-sku Standard --nsg $NAME-nsg --nsg-rule NONE
az network nsg rule create -g $RG --nsg-name $NAME-nsg -n allow-console-ssh --priority 100 --access Allow \
  --protocol Tcp --direction Inbound --source-address-prefixes $MYIP/32 --destination-port-ranges 443 22
az network nsg rule create -g $RG --nsg-name $NAME-nsg -n allow-acme-http --priority 110 --access Allow \
  --protocol Tcp --direction Inbound --source-address-prefixes Internet --destination-port-ranges 80
```

If the VNet is in another resource group, pass `--subnet` as the full subnet resource ID. Then follow
[On the VM](#on-the-vm-manual-installs).
</details>

### GCP

**You need:**
- The gcloud CLI, signed in (`gcloud auth login`).
- A project set (`gcloud config set project <id>`).
- The Compute Engine API enabled.

```bash
export MM_GCP_ZONE=us-central1-a            # default: gcloud's compute/zone, else us-central1-a
tools/deploy.sh gcp
```

**Creates:**
- Firewall rules `mm-<you>-allow` (443/22 from your IP) and `mm-<you>-acme` (80).
- An **e2-standard-4** VM `mm-<you>` on the `default` network, using `ubuntu-2404-lts-amd64` with a 100 GB pd-balanced disk.

All are labelled `mm-deploy=mm-<you>`.

**Remove:** `tools/deploy.sh gcp --destroy`

<details>
<summary>By hand (your own VPC/subnet, or where scripts aren't allowed)</summary>

```bash
NAME=mm-console; MYIP=$(curl -s https://checkip.amazonaws.com)
gcloud compute firewall-rules create $NAME-allow --network <network> --direction INGRESS --action allow \
  --rules tcp:443,tcp:22 --source-ranges $MYIP/32 --target-tags $NAME
gcloud compute firewall-rules create $NAME-acme --network <network> --direction INGRESS --action allow \
  --rules tcp:80 --source-ranges 0.0.0.0/0 --target-tags $NAME
gcloud compute instances create $NAME --zone us-central1-a --machine-type e2-standard-4 \
  --network <network> --subnet <subnet> \
  --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud \
  --boot-disk-size 100GB --boot-disk-type pd-balanced --tags $NAME
```

Then follow [On the VM](#on-the-vm-manual-installs).
</details>

### On the VM (manual installs)

The same steps `tools/cloud-init.yaml` runs, for any Ubuntu VM, including one on-premises:

```bash
ssh ubuntu@<vm-ip>
sudo apt-get update && sudo apt-get install -y docker.io && sudo systemctl enable --now docker
sudo docker network create mm
sudo docker run -d --name mm --network mm --restart unless-stopped -v mm-data:/data \
  -e MM_CONSOLE_SECURE_COOKIE=1 ghcr.io/roachsharath/crdb-migration-console:v1.0.0
DOMAIN=$(curl -s https://checkip.amazonaws.com).sslip.io      # or your own DNS name
printf '%s {\n\treverse_proxy mm:8790\n}\n' "$DOMAIN" | sudo tee /opt/Caddyfile
sudo docker run -d --name caddy --network mm --restart unless-stopped -p 80:80 -p 443:443 \
  -v caddy-data:/data -v /opt/Caddyfile:/etc/caddy/Caddyfile:ro caddy:2
echo "https://$DOMAIN"
```

You don't want a public IP at all? Skip Caddy, publish the console on the VM's localhost only
(`-p 127.0.0.1:8790:8790`), drop `MM_CONSOLE_SECURE_COOKIE`, and reach it through a tunnel:
`ssh -L 8790:localhost:8790 ubuntu@<vm-ip>`, then open http://localhost:8790.

---

## After deploying

1. **Sign in.** Create the admin on the first visit, or use the `MM_ADMIN_EMAIL` password the script printed.
2. **Endpoints.** Add the source and the CockroachDB target. **Test connection** checks privileges, ARCHIVELOG, supplemental logging and TLS.
3. **Tasks.** Create a migration and press the next button until cut-over. Each step writes to the task's Blueprint and log.

Day-to-day commands:

```bash
docker exec -it mm mm doctor                     # the mm command line, same /data
docker logs -f mm                                # console log
docker pull ghcr.io/roachsharath/crdb-migration-console:v1.0.0 \
  && docker rm -f mm && docker run ...           # upgrade (re-run your original command); data stays in mm-data
docker run --rm -v mm-data:/data -v "$PWD":/backup ubuntu tar czf /backup/mm-data.tgz -C / data   # backup
```

On a cloud VM, prefix with `sudo`. To upgrade there, run
`sudo docker pull ghcr.io/roachsharath/crdb-migration-console:v1.0.0 && sudo /opt/mm/start.sh`, which restarts
both containers on the new image and keeps the data.

A restart signs everyone out and marks any running steps as *interrupted*. Replication resumes from its checkpoint.

**Oracle note:** the built-in driver needs Oracle **12.1 or later**. It cannot connect if the listener *requires*
Native Network Encryption; use a TCPS listener instead. See [DEPLOY.md](DEPLOY.md#oracle-connections-no-oracle-client).

---

## Security checklist

- **Never expose port 8790 directly.** Publish it on `127.0.0.1` and put TLS in front (Caddy, or your own reverse proxy and SSO).
- **Firewall.** Keep 443/22 limited to known IPs. If your IP changes, rerun the script or edit the security group / NSG / firewall rule.
- **User data is readable.** It carries the admin password, and `GHCR_TOKEN` if you set one. Anyone who can describe the VM can read it, so change the admin password after the first sign-in.
- **Stored passwords.** Endpoint passwords stay on the server in mode-600 files under `/data`. They are never sent back to the browser.
- **AI is off by default.** If an admin turns it on, only the SQL being converted is sent, with values that look like data masked first. No table data is sent. See [DEPLOY.md › Optional AI](DEPLOY.md#optional-ai).
- **Clean up when the project ends.** Run `tools/deploy.sh <cloud> --destroy`, or delete the `mm-data` volume.

---

## Repository layout

| Directory | What it is | Phase |
|---|---|---|
| `intake/` | 15-question intake form; long questionnaire for customers who cannot run scripts | 0, 1 |
| `collectors/<engine>/` | Read-only collector scripts producing `collector-output.json` + report (C01..C15 sections) | 1 |
| `assess/` | `rules.yaml` rule set, `assess.py`, scoring model | 2 |
| `blueprint/` | Migration Blueprint template, YAML schema, filled PostgreSQL example | all |
| `recipes/` | Phase-by-phase command recipes per source path and per target tier; finalize checklist | 4-11 |
| `skill/` | The `migrate` Claude Code skill (`/migrate intake`, then `/migrate next` until retire) | all |
| `app/`, `bin/`, `tools/console/` | `mm`, the web console and its engines (conversion, PL/SQL rules, proof, tuning) | all |
| `tools/` | `deploy.sh` (cloud VM), `package.sh` (offline bundle), container files, `cloud-init.yaml` | — |
| `lab/` | Practice Oracle and 3-node CockroachDB labs, sample application | — |

## Further reading

- [DEPLOY.md](DEPLOY.md): customer installs. Covers the offline bundle and `install.sh`, CLI-only use, the diagnostic kit for sites with no network access, AI providers, and where state lives.
- [ORACLE-QUICKSTART.md](ORACLE-QUICKSTART.md): an Oracle migration end to end.
- [`recipes/`](recipes/): commands for each source engine and each target tier.
- [`lab/oracle/MOLT-FINDINGS.md`](lab/oracle/MOLT-FINDINGS.md): known limits and workarounds.

## Credits and releases

- Created by **Sharath Kampili** ([@roachsharath](https://github.com/roachsharath)), original author of the
  Migration Method, the `mm` CLI and the Migration Console. Maintained by Lee Long and SaiKiran Kshatriya. See
  [AUTHORS](AUTHORS) and [CITATION.cff](CITATION.cff).
- Copyright Cockroach Labs, Inc. See [NOTICE](NOTICE), including third-party software in the image.
- Releases are versioned (`v1.0.0` is the first) and published as image tags; see [RELEASING.md](RELEASING.md) and
  the Releases page.

# Target tier differences that change a recipe

Read this before Prepare. Intake sets `target_tier`; the skill picks the variants below. Items marked (confirm) should be re-checked against the current Cloud docs at Design time because tier limits move.

| Topic | Self-hosted | Cloud Advanced (Dedicated) | Cloud Standard | Cloud Basic |
|---|---|---|---|---|
| **MOLT Fetch data path** | `--bucket-path` (IMPORT INTO), `--local-path` file server, `--direct-copy`, `--use-copy` | `--bucket-path` or `--direct-copy`; `--local-path` not reachable | same as Advanced | same as Advanced |
| **IMPORT INTO** | yes | yes | yes | yes, but RU-metered and throttled (confirm); prefer `--use-copy` for < 10 GB, Standard for larger |
| **COPY FROM (`--use-copy`, `--direct-copy`)** | user needs `admin` or per-table privileges | `admin` role on the migration user | `admin` | `admin` |
| **Staging bucket auth** | `AUTH=implicit` (node IAM) or specified | `--use-implicit-auth` / `--assume-role` with the cluster's IAM (configure in Console) or specified keys | specified keys or external connection | specified keys |
| **BACKUP/RESTORE self-managed** | full cluster, database, table | database, table (no cluster restore) | database, table | database, table |
| **Managed backups revision history** | n/a | must be disabled while AWS DMS CDC runs | same | same |
| **PCR** | yes (virtualization) | limited access, Advanced <-> Advanced, API only | no | no |
| **LDR** | yes | no | no | no |
| **Changefeeds (failback, live sync)** | yes | yes | yes | yes (RU cost per event) |
| **Private connectivity** | your network | AWS PrivateLink, GCP PSC / VPC peering, Azure Private Link | PrivateLink / PSC | public only, IP allowlist |
| **Cluster settings** | all | most (`SET CLUSTER SETTING` allowed for a documented subset) | few; use `ALTER ROLE ... SET` for session defaults | few |
| **READ COMMITTED** | `sql.txn.read_committed_isolation.enabled` | supported (setting exposed) | supported (confirm setting exposure) | supported (confirm) |
| **Multi-region** | yes | yes | yes | no |
| **Row-level TTL, UDFs, triggers, RLS, vector** | per version | yes | yes | yes |
| **Node/size decision** | your sizing | vCPU per node x nodes x regions | provisioned vCPU (scale before load) | request units; burst limits |
| **Version** | you choose | current or previous production major | current production major | current production major |
| **AWS DMS target endpoint** | host:26257, SSL require/verify-full | host:26257, `sslmode=require` | database field `{routing-id}.{db}` (per docs) | same as Standard |
| **Connection limits** | `server.max_connections_per_gateway` | ~ 4 x vCPU active recommended | per provisioned vCPU | RU-bound |

## Consequences per phase

**Prepare**
- Cloud targets: create the migration SQL user in the Console or via `ccloud cluster user create`; add MOLT host IP to the allowlist (Basic/Standard) or set up PrivateLink; create the bucket in the cluster's region.
- Standard: scale provisioned vCPU up for the load window (IMPORT is CPU-heavy), scale down after Finalize.
- Basic: expect RU throttling; load off-peak; use `--use-copy` and smaller `--export-concurrency`.

**Load**
- Self-hosted in an air-gapped network: `--local-path /data/molt --local-path-listen-addr 0.0.0.0:3000 --local-path-crdb-access-addr molt-host:3000` replaces the bucket.
- Cloud: always a bucket or `--direct-copy`.

**Replicate / Failback**
- Failback webhook (`replicator start`) must be reachable from the CockroachDB cluster nodes: self-hosted, put it on the cluster network; Cloud, expose it on a public HTTPS endpoint with a real certificate (or PrivateLink egress on Advanced).

**Finalize**
- Cluster-wide settings you would set on self-hosted (`sql.defaults.default_int_size`, statement timeouts, `sql.stats.*`) become `ALTER ROLE app_user SET ...` on Standard/Basic.

**CRDB-to-CRDB**
- Into Advanced: BACKUP/RESTORE or PCR (enrolled). Into Standard/Basic: BACKUP/RESTORE, EXPORT/IMPORT, or changefeed + `replicator start` live sync. Into self-hosted from Cloud: BACKUP/RESTORE only.

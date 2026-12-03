# Release and operations

Purpose: how a release is built and published today, how the console is installed, upgraded, backed up and
restarted, and how the internal demo host is operated. Written so a new maintainer can cut a release and keep a
running console healthy without the original author.

- Date: 2026-12-02
- Sources read: `.github/workflows/image.yml` in A and B (full); `DEPLOY.md` (full, B; A differs in image name and
  public/private wording); `tools/container/Containerfile.app`, `entrypoint.sh`; `compose.yaml`; header comments and
  command lines of `install.sh`, `tools/package.sh`, `tools/deploy.sh`, `tools/aws-demo.sh`,
  `tools/aws-demo-container.sh`, `tools/aws-demo-publish.sh`; `tools/console/server.py:1123-1190,2051-2158`;
  annotated tags in A (`git for-each-ref refs/tags`).
- Not read: GitHub settings (branch protection, package visibility, environments). The `gh` CLI was not used,
  so nothing about the live GHCR packages, workflow runs or the demo host is verified. `~/.mm-lab/` (local
  secrets folder) was not opened.
- Conventions: see QUESTIONS-FOR-KT.md. `A:` = only in repo A.

## 1. Release process as it exists

| Step | What happens | Evidence |
|---|---|---|
| Version source | No version constant in the code. The console reads `/opt/mm/VERSION`, written at image build from build arg `MM_VERSION`; outside an image it shows `dev` | `server.py:67-70`; `Containerfile.app:62-63` [read] |
| What sets `MM_VERSION` | CI: the tag name for a tag push (for example `v0.4.3`), otherwise `sha-<full 40-character sha>` | `image.yml:55-56` [read] |
| Cutting a release | Push an annotated `v*` tag. All eight tags (v0.2 to v0.4.3, 2026-11-03 to 2026-11-12) were created by one person [history; see HISTORY.md] | `image.yml:6-10` [read] |
| Build | GitHub Actions `image` job on `ubuntu-latest`: buildx, `linux/amd64` only, GHA layer cache | `image.yml:23-58` [read] |
| Tags pushed | `:latest` on default-branch pushes **and** on tag pushes; `:<tag>` on tags; `:sha-<short>` always | `image.yml:42-45` [read] |
| Registry | A: `ghcr.io/cockroachlabs/migration-console` (comment says private). B: `ghcr.io/roachsharath/crdb-migration-console` (comment says public) | `image.yml:2-3,21` in A and B [read] |
| Auth to registry | `GITHUB_TOKEN` with `packages: write`; no other secrets | `image.yml:12-14,32-36` [read] |
| Smoke test | After push: `docker run` the `sha-` image, poll `/api/health` up to 60 s, print `mm doctor | head -3` | `image.yml:60-66` [read] |
| Unit tests in CI | None | [read]; see TESTS-BASELINE |
| Release notes / changelog | None in the repo; tag annotations only | [read: no CHANGELOG file in A or B] |
| Commits after the last tag | A `master` has 2 commits after v0.4.3 (head 83e5755, 2026-11-26, merge of PR #7 `.mm.env` inline comments). B was created from that state plus a README commit | `git log v0.4.3..master` in A [history] |

Risks in this process:

- `:latest` moves on every push to `main`/`master`, so "latest" is not a release. Deploy docs use `:latest`
  everywhere (`DEPLOY.md:14,44`; `compose.yaml:14`) [read].
- The image is pushed before the smoke test, so a broken image is already published when the test fails. Also,
  `mm doctor | head -3` cannot fail the step, because without `pipefail` the exit status comes from `head`
  [inferred: the workflow sets no `shell:` option].
- In B, `compose.yaml`, `DEPLOY.md`, the `Containerfile.app` comment and `aws-demo-container.sh` default to the
  personal namespace `ghcr.io/roachsharath/...`; A uses `ghcr.io/cockroachlabs/migration-console` throughout and has
  no `roachsharath` reference (ASSET-INVENTORY section 2) [read: grep of A].
- The Oracle Instant Client libraries are copied into the app image from the MOLT image, and `tools/package.sh
  --with-image` ships Instant Client in the toolbox image. The licence check is left to the operator
  (`tools/package.sh:7`; `DEPLOY.md:118-119`) [read] (Q59).

### Suggested release checklist (proposal, not current practice)

1. Run the offline tests (`tools/test_mm_env.py`, `test_plsql_rules.py`, `test_osql.py` with python-oracledb).
2. Run the lab E2E for the Oracle versions in scope (FINDINGS F13-F15 and F17 in particular).
3. Tag `vX.Y.Z` in the canonical repo (Q3), let CI build, then pull `:vX.Y.Z` and run the smoke test by hand.
4. Point deployments at the version tag, not `:latest`.

## 2. Install and run

| Method | Command | State | Evidence |
|---|---|---|---|
| App image | `docker run -d --name mm -p 127.0.0.1:8790:8790 -v mm-data:/data <image>:latest` | volume `/data` | `DEPLOY.md:13-15` [read] |
| Compose | `docker compose up -d`; `--profile lab` adds Oracle 23ai Free; `--profile tls` adds Caddy | volumes `mm-data`, `oracle-data`, `caddy-data` | `compose.yaml:1-8` [read] |
| One cloud VM | `tools/deploy.sh aws\|gcp\|azure [--dry-run]`; `--destroy [--yes]` | VM disk | `tools/deploy.sh:2-11` [read] |
| Customer bundle | `tools/package.sh [--with-image] [--with-wheels]`, then on site `./install.sh [--prefix] [--service]` (systemd user service `mm-console`) | `~/migrations`, `~/.mm-console`, `~/.mm/venv` | `install.sh:2-9`; `DEPLOY.md:109-146` [read] |
| First admin | First browser visit, or `MM_ADMIN_EMAIL` + `MM_ADMIN_PASSWORD` (10+ characters) on first start | `users.json` | `server.py:2075-2087` [read] |
| Process | `tini` then `entrypoint.sh console` then `server.py --host 0.0.0.0 --port 8790`, as uid 10001 | | `Containerfile.app:54,66-69`; `entrypoint.sh` [read] |
| Health | `GET /api/health` (no auth) returns `{ok, version}`; Docker `HEALTHCHECK` every 30 s | | `server.py:1403-1404`; `Containerfile.app:65-66` [read] |

## 3. Day-to-day operations

| Task | How | Evidence |
|---|---|---|
| CLI against the same data | `docker exec -it mm mm <cmd>` (cd to `/data/migrations/<task>` for one task) | `DEPLOY.md:42` [read] |
| Logs | Console: `docker logs -f mm` (stderr; job polling lines suppressed). Each job: `<ws>/logs/console-<time>-<cmd>.log`. Replicator: `<ws>/logs/mm-repl-<task>.log` | `server.py:1331-1333,1223`; `bin/mm:256-257` [read] |
| Concurrency | `MM_CONSOLE_MAX_JOBS` (default 3) running steps; more wait in a queue; one step per task | `server.py:1188-1204` [read] |
| Restart | Signs everyone out (sessions in memory), marks running or queued jobs `interrupted`, resumes replication for tasks with `replicating: true` (native mode only; `MM_CONSOLE_RESUME_REPLICATION=0` disables) | `server.py:1141-1185`; `DEPLOY.md:53-56` [read] |
| Container stop | SIGTERM handler TERMs every Replicator process group and the scratch node, waits up to 7 s for the scratch node, exits | `server.py:2051-2072` [read]. Docker's default stop timeout is 10 s [inferred: Docker default, not set here] |
| Reset a user's password | `server.py --reset-password <user>` prints a temporary password to stdout; restart to sign out sessions | `server.py:2097-2105` [read] |
| Sandbox setup | `server.py --init-sandbox` (writes `sandbox.json` from `lab.sh env`, prints the invite code); `--add-shared-source <id>` reads `MM_SHARED_*` | `server.py:2106-2134` [read] |
| Backup | `docker run --rm -v mm-data:/data -v "$PWD":/backup ubuntu tar czf /backup/mm-data.tgz -C / data`. The archive contains `.mm.env`, `endpoints.json`, `sandbox.json`, `ai.json`, failback keys: treat it as a secret | `DEPLOY.md:45` [read]; contents from STATE-FILES |
| Upgrade | `docker pull ... && docker rm -f mm && docker run ...`; data stays in the volume. Bundle: unpack and re-run `install.sh` | `DEPLOY.md:44,193-195` [read] |
| End of project | Delete `~/migrations`, `~/.mm-console`, the toolbox image, the volume | `DEPLOY.md:188-189` [read] |
| Log retention | None implemented; workspace logs and `jobs.json` (last 500) grow without limit | [inferred]; STATE-FILES section 4 |

## 4. The internal demo host (AWS)

The details come from scripts only; nothing was run (brief rule 2). Account, domain and key identifiers are in
ASSET-INVENTORY, cited as A file:line.

| Script | Purpose | Notes | Evidence |
|---|---|---|---|
| `tools/aws-demo.sh` | Start, stop, tunnel (localhost:8791), deploy the checkout via rsync, reset, status, terminate the demo EC2 instance | State in `~/.mm-lab/aws-demo.env`. The SSH key is `MM_DEMO_KEY` in B and a personal key name in A (`A:tools/aws-demo.sh:16`). Deploys to `~/Migration-Method` on the host and restarts systemd user service `mm-console`; the status command also checks `mm-oracle` and `mm-crdb` | `tools/aws-demo.sh:2-16,54-64` [read] |
| `tools/aws-demo-publish.sh` | Creates the CloudFront distribution with the `X-MM-Origin` secret header and switches the console to sandbox mode on the instance interface | The header comment says to run `~/migration-console/tools/...`, but the systemd unit it writes runs `%h/Migration-Method/...` (see DISCREPANCIES) | `tools/aws-demo-publish.sh:2-12,65` [read] |
| `tools/aws-demo-container.sh` | Moves the demo console from the checkout to the app image (install, upgrade, status, rollback); copies the image over SSH; backs up `~/.mm-console` and `~/migrations` to `~/mm-backup-<time>.tgz` first | Default image is the roachsharath one | `tools/aws-demo-container.sh:2-12,72` [read] |

Which mode the demo host runs today (checkout plus systemd, or container) is [unknown] (Q4-Q8).

## 5. Runbook gaps

- No documented procedure to rotate `MM_CONSOLE_ORIGIN_SECRET`, the invite code (there is a UI route), the lab passwords or `MM_COLLECT` (Q8).
- No monitoring or alerting beyond the container health check; replication health is visible only in the UI (`ext/live`) and `mm replicate status`.
- No procedure for a crashed console during cutover (the job becomes `interrupted`; the Replicator may already be stopped). What to check, and how to resume, is [unknown].
- No documented rollback for a bad image other than pulling an older tag; tags exist only in A.

## Needs confirmation from KT

- Which repo and registry are canonical for releases, and who owns the roachsharath GHCR package (Q1, Q3).
- Whether the cockroachlabs GHCR package is private and who has read access, and whether B is ever released (Q36, Q38).
- How releases were tested before tagging (lab E2E, demo rehearsal), and where that record is kept besides `A:lab/oracle/E2E-v0.3.md`.
- Which image and version run on the demo host now, and how it was deployed (Q4-Q8, Q37).
- Whether `:latest` deployments are acceptable for customers.
- The intended recovery steps after a console crash in the middle of `cutover`.

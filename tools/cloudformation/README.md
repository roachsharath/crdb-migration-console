# Deploy with CloudFormation (AWS console, no command line)

[`migration-console.yaml`](migration-console.yaml) creates the whole setup in your own AWS account and VPC: one EC2
instance running the Migration Console image behind Caddy HTTPS. It is the same setup as `tools/deploy.sh aws`, plus
a choice of private-only access, the admin password in Secrets Manager, and shell access through SSM Session Manager.

## What it creates

| Resource | Details |
|---|---|
| EC2 instance | Ubuntu 24.04, amd64, `m6i.xlarge` by default (4 vCPU / 16 GB), encrypted gp3 root disk (100 GB by default), IMDSv2 only |
| Security group | 443 from the CIDR you give; 80 from anywhere only in `public-letsencrypt` mode (certificate challenge); 22 only if you give a key pair |
| Elastic IP | Public modes only, so the URL stays the same |
| IAM role | SSM Session Manager access, and read access to the admin password secret only |
| Secrets Manager secret | The generated admin password, if you give an admin user name |
| Wait condition | The stack completes only when the console answers its health check |

Containers on the instance: `mm` (the console, data in the Docker volume `mm-data`) and `caddy` (HTTPS).

## Before you start

- An AWS account where you can create EC2, IAM roles, security groups and Secrets Manager secrets.
- A VPC and a subnet:
  - public modes: a public subnet (route to an internet gateway);
  - private mode: any subnet with outbound internet through a NAT gateway (to pull the image), reachable from your
    network over VPN or Direct Connect, or use SSM port forwarding.
- Your IP or corporate range as a CIDR, for example `203.0.113.10/32` (search "what is my IP").
- The instance must reach `ghcr.io` to pull the image. For a site without internet, mirror the image into your own
  registry (ECR) first and set `ImageUri` to it.

## Steps in the AWS console

1. Download `migration-console.yaml` from this folder.
2. Open **CloudFormation > Stacks > Create stack > With new resources (standard)**.
3. Choose **Upload a template file**, select `migration-console.yaml`, then **Next**.
4. Enter a stack name, for example `migration-console`, and fill in the parameters:

   | Parameter | What to enter |
   |---|---|
   | VPC, Subnet | Pick from the lists |
   | How users reach the console | `public-letsencrypt` (trusted certificate on `<ip>.sslip.io`), `public-internal-ca` (browser warning, port 80 closed) or `private` (no public IP) |
   | Who may reach the console | Your IP/32 or your corporate/VPN range. Never `0.0.0.0/0` |
   | Your DNS name | Optional. Leave empty to use `<elastic-ip>.sslip.io` or the private IP |
   | Console image | Keep the pinned release tag |
   | Admin user name | Recommended, for example your email. A password is generated into Secrets Manager |
   | Instance type, disk | Defaults suit about three migrations at once |
   | SSH key pair | Optional; leave empty and use Session Manager |

5. **Next**, keep the defaults, tick **I acknowledge that AWS CloudFormation might create IAM resources**, then
   **Submit**.
6. Wait for **CREATE_COMPLETE** (about 5 to 10 minutes). The stack waits until the console is healthy.
7. Open the **Outputs** tab:
   - **ConsoleUrl**: open it. In `public-letsencrypt` mode the certificate can take a minute after the stack completes.
   - **AdminPasswordSecret**: in Secrets Manager, open the secret and choose **Retrieve secret value**. Sign in as
     the **AdminUser** and change the password under Settings.
   - **ShellAccess**: a shell on the instance in the browser.
   - **PortForward** (private mode): run it on a laptop with the AWS CLI and Session Manager plugin, then open
     `https://localhost:8443`.

## What runs on the instance

Nothing is downloaded from GitHub. The setup script is inside the template (`Instance > UserData`) and runs once on
first boot, as root. [`ec2-setup.sh`](ec2-setup.sh) is the same script with comments, for review or for a manual
install on any Ubuntu 24.04 amd64 host (`sudo MM_DOMAIN=... MM_ACCESS=... bash ec2-setup.sh`). In order, it:

1. Waits for outbound internet (the Elastic IP is attached a few seconds after boot).
2. Installs `docker.io`, `curl` and `unzip` from Ubuntu's package servers and starts Docker.
3. Reads the private IP and region from the instance metadata service (IMDSv2).
4. Picks the HTTPS name: your domain, `<elastic-ip>.sslip.io`, or the private IP.
5. If an admin user was given: installs the AWS CLI and reads the admin password from Secrets Manager.
6. Pulls the console image and runs it as container `mm` (data in volume `mm-data`, restarts on reboot).
7. Writes `/opt/mm/Caddyfile` and runs Caddy (`caddy:2`) on 80/443 in front of the console.
8. Waits for the console's health check and signals CloudFormation (success or failure).

Downloads: Ubuntu packages, the AWS CLI (`awscli.amazonaws.com`, only with an admin user), the console image
(`ghcr.io`) and `caddy:2` (Docker Hub). Log: `/var/log/mm-setup.log`. URL: `/opt/mm/URL`.

### Useful commands on the instance (Session Manager or SSH, then `sudo -i`)

```bash
cat /opt/mm/URL                                   # the console URL
tail -50 /var/log/mm-setup.log                    # what setup did
docker ps                                         # mm and caddy should be Up
docker logs --tail 50 mm                          # console log
docker logs --tail 50 caddy                       # certificate and HTTPS log
docker exec mm curl -s http://127.0.0.1:8790/api/health
docker volume inspect mm-data                     # where the console data lives
```

Upgrade to a new release (data stays in `mm-data`):

```bash
docker pull ghcr.io/roachsharath/crdb-migration-console:<new tag>
docker rm -f mm && docker run -d --name mm --network mm --restart unless-stopped -v mm-data:/data \
  -e MM_CONSOLE_SECURE_COOKIE=1 ghcr.io/roachsharath/crdb-migration-console:<new tag>
```

## Day 2

- **Upgrade:** in Session Manager, `sudo docker pull <new tag>`, then re-create the `mm` container with the same
  options (see `/var/log/mm-setup.log` for the original command). Data stays in the `mm-data` volume.
- **Back up:** create an EBS snapshot of the root volume, or copy the `mm-data` volume.
- **Stop paying:** delete the stack. **This deletes the instance and its disk, including all console data**, so take
  a snapshot first if you need it. The admin secret is scheduled for deletion with Secrets Manager's recovery window.

## If the stack fails

The stack rolls back on failure, which deletes the instance. To keep it for investigation, choose **Preserve
successfully provisioned resources** under stack failure options before you submit. The setup log is
`/var/log/mm-setup.log` on the instance (open it with Session Manager). Common causes: no outbound internet from the
subnet (no internet gateway or NAT), or a private image the instance cannot pull.

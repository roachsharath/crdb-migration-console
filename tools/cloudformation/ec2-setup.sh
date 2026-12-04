#!/bin/bash
# Migration Console: every command the EC2 instance runs, end to end.
#
# This is the same script the CloudFormation template (migration-console.yaml, Instance > UserData) runs once on
# first boot, as root, written out with comments. Use it to review what happens on the instance, or to install the
# console by hand on any Ubuntu 24.04 amd64 host:
#
#   sudo MM_DOMAIN=console.example.com MM_ACCESS=public-letsencrypt bash ec2-setup.sh
#
# Settings (environment variables; the template fills them from its parameters):
#   MM_IMAGE         console image (default: the pinned release)
#   MM_ACCESS        public-letsencrypt | public-internal-ca | private   (default public-internal-ca)
#   MM_DOMAIN        DNS name for HTTPS; empty = <MM_PUBLIC_IP>.sslip.io (public) or the private IP (private)
#   MM_PUBLIC_IP     the Elastic IP (template only)
#   MM_ADMIN_EMAIL   create the console admin at first start (optional)
#   MM_ADMIN_SECRET  Secrets Manager secret ARN holding the admin password (template only), or
#   MM_ADMIN_PASSWORD  the password itself (manual installs)
#   READY_URL        CloudFormation wait-condition URL (template only; empty = don't signal)
#
# Created by Sharath Kampili. Progress is logged to /var/log/mm-setup.log.
exec > >(tee -a /var/log/mm-setup.log) 2>&1
set -uo pipefail
MM_IMAGE="${MM_IMAGE:-ghcr.io/roachsharath/crdb-migration-console:v1.0.0}"
MM_ACCESS="${MM_ACCESS:-public-internal-ca}"
MM_DOMAIN="${MM_DOMAIN:-}"
MM_PUBLIC_IP="${MM_PUBLIC_IP:-}"
MM_ADMIN_EMAIL="${MM_ADMIN_EMAIL:-}"
MM_ADMIN_SECRET="${MM_ADMIN_SECRET:-}"
READY_URL="${READY_URL:-}"

# 1. Report success or failure back to CloudFormation (only when READY_URL is set).
signal() {
  [ -n "$READY_URL" ] || return 0
  curl -s -X PUT -H 'Content-Type:' --data-binary \
    "{\"Status\":\"$1\",\"Reason\":\"$2\",\"UniqueId\":\"console\",\"Data\":\"$2\"}" "$READY_URL"
}
trap 'signal FAILURE "setup failed: see /var/log/mm-setup.log on the instance"' ERR
set -e

# 2. Wait for outbound internet (an Elastic IP is attached a few seconds after boot).
for i in $(seq 60); do curl -fsS --max-time 5 https://ghcr.io >/dev/null 2>&1 && break; sleep 5; done

# 3. Install Docker, curl and unzip from Ubuntu's package servers, and start Docker.
export DEBIAN_FRONTEND=noninteractive
apt-get update -q && apt-get install -y -q docker.io curl unzip
systemctl enable --now docker

# 4. Read the instance's private IP and region from the metadata service (IMDSv2); works off EC2 as a no-op.
PRIVATE_IP=""; REGION=""
if TOKEN=$(curl -fsS --max-time 2 -X PUT http://169.254.169.254/latest/api/token -H 'X-aws-ec2-metadata-token-ttl-seconds: 300' 2>/dev/null); then
  PRIVATE_IP=$(curl -fsS -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/local-ipv4)
  REGION=$(curl -fsS -H "X-aws-ec2-metadata-token: $TOKEN" http://169.254.169.254/latest/meta-data/placement/region)
fi
PRIVATE_IP="${PRIVATE_IP:-$(hostname -I | awk '{print $1}')}"

# 5. Choose the HTTPS name: your domain, else <elastic-ip>.sslip.io (public) or the private IP (private).
if [ -z "$MM_DOMAIN" ]; then
  if [ "$MM_ACCESS" = private ] || [ -z "$MM_PUBLIC_IP" ]; then MM_DOMAIN="$PRIVATE_IP"; else MM_DOMAIN="$MM_PUBLIC_IP.sslip.io"; fi
fi

# 6. Get the admin password: from Secrets Manager (template) or MM_ADMIN_PASSWORD (manual). It is passed to the
#    console once and never written to disk by this script.
ADMIN_PW="${MM_ADMIN_PASSWORD:-}"
if [ -n "$MM_ADMIN_SECRET" ]; then
  curl -fsSL https://awscli.amazonaws.com/awscli-exe-linux-x86_64.zip -o /tmp/awscli.zip
  unzip -q -o /tmp/awscli.zip -d /tmp && /tmp/aws/install --update >/dev/null && rm -rf /tmp/aws /tmp/awscli.zip
  ADMIN_PW=$(aws secretsmanager get-secret-value --region "$REGION" --secret-id "$MM_ADMIN_SECRET" --query SecretString --output text)
fi

# 7. Pull the console image and start it: container "mm", data in the Docker volume "mm-data", restarts on reboot.
docker pull "$MM_IMAGE"
docker network inspect mm >/dev/null 2>&1 || docker network create mm
docker rm -f mm caddy >/dev/null 2>&1 || true
docker run -d --name mm --network mm --restart unless-stopped -v mm-data:/data \
  -e MM_CONSOLE_SECURE_COOKIE=1 -e MM_ADMIN_EMAIL="$MM_ADMIN_EMAIL" -e MM_ADMIN_PASSWORD="$ADMIN_PW" "$MM_IMAGE"
unset ADMIN_PW

# 8. Start Caddy for HTTPS on 443 in front of the console: Let's Encrypt in public-letsencrypt mode, otherwise
#    Caddy's own certificate authority ("tls internal", browser warning).
mkdir -p /opt/mm
tls=""; [ "$MM_ACCESS" != public-letsencrypt ] && tls="tls internal"
printf '%s {\n\t%s\n\treverse_proxy mm:8790\n}\n' "$MM_DOMAIN" "$tls" > /opt/mm/Caddyfile
docker run -d --name caddy --network mm --restart unless-stopped -p 80:80 -p 443:443 \
  -v caddy-data:/data -v /opt/mm/Caddyfile:/etc/caddy/Caddyfile:ro docker.io/library/caddy:2
echo "https://$MM_DOMAIN" > /opt/mm/URL

# 9. Wait until the console answers its health check, then report success (up to 15 minutes).
for i in $(seq 90); do
  if docker exec mm curl -fsS http://127.0.0.1:8790/api/health >/dev/null 2>&1; then
    trap - ERR; signal SUCCESS "https://$MM_DOMAIN"; echo "Migration Console: https://$MM_DOMAIN"; exit 0
  fi
  sleep 10
done
signal FAILURE "the console did not pass its health check in 15 minutes: see /var/log/mm-setup.log"
exit 1

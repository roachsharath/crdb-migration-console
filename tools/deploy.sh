#!/usr/bin/env bash
# One VM in your cloud running the Migration Console (the app image) behind Caddy HTTPS.
#
#   tools/deploy.sh aws|gcp|azure [--dry-run]       create it and print the URL
#   tools/deploy.sh aws|gcp|azure --destroy [--yes] [--dry-run]   delete everything it created (--yes: no prompt)
#
# Uses the cloud's own CLI, already signed in: aws (region from AWS_REGION / aws configure), gcloud (project and
# zone from gcloud config or MM_GCP_ZONE), az (location MM_AZURE_LOCATION, default eastus).
# The VM: Ubuntu 24.04, 4 vCPU / 16 GB / 100 GB disk; cloud-init (tools/cloud-init.yaml) installs Docker and runs
# the image plus Caddy. The firewall admits only your current public IP on 443 (console) and 22 (SSH).
# Port 80 is open to everyone only for the Let's Encrypt HTTP challenge on <ip>.sslip.io (Caddy answers the
# challenge and redirects to 443); --private-tls keeps 80 closed and uses Caddy's own CA (browser warning).
#
# Settings (environment):
#   MM_IMAGE            image to run (default ghcr.io/roachsharath/crdb-migration-console:latest)
#   GHCR_USER/GHCR_TOKEN  pull credentials for the private GHCR image (a token with read:packages); or
#                       --ship-image: copy your local copy of the image over SSH instead (no token on the VM)
#   MM_DOMAIN           your own DNS name instead of <ip>.sslip.io (point it at the VM's IP)
#   MM_ADMIN_EMAIL      create the console admin at boot with a generated password (printed); otherwise the first
#                       visit creates it (only your IP can reach the page)
#   MM_DEPLOY_NAME      resource name prefix (default mm-<your user>), so several people can share an account
#   MM_SSH_KEY          public key for SSH (default ~/.ssh/id_ed25519.pub or id_rsa.pub, if present)
# Note: user data (including GHCR_TOKEN and the admin password) is readable by anyone who can describe the VM.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLOUD="${1:-}"; shift || true
DESTROY=""; DRY=""; TLS=acme; SHIP=""; YES=""
for a in "$@"; do case "$a" in
  --destroy) DESTROY=1;; --dry-run) DRY=1;; --private-tls) TLS=internal;; --ship-image) SHIP=1;; --yes) YES=1;;
  *) echo "unknown option $a"; exit 2;; esac; done
case "$CLOUD" in aws|gcp|azure) ;; *) sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit 2;; esac

NAME="${MM_DEPLOY_NAME:-mm-$(id -un | tr -c 'a-z0-9\n' '-' | cut -c1-20)}"
IMAGE="${MM_IMAGE:-ghcr.io/roachsharath/crdb-migration-console:latest}"
SSH_KEY="${MM_SSH_KEY:-}"
[ -n "$SSH_KEY" ] || for k in ~/.ssh/id_ed25519.pub ~/.ssh/id_rsa.pub; do [ -f "$k" ] && { SSH_KEY="$k"; break; }; done

# run: execute a cloud CLI command, or print it with --dry-run (output placeholders stand in for real values)
run() {
  if [ -n "$DRY" ]; then printf '  $' >&2; printf ' %q' "$@" >&2; echo >&2; echo "${DRY_OUT:-<output>}"; return 0; fi
  "$@"
}
say() { echo "==> $*" >&2; }
need() { [ -n "$DRY" ] || command -v "$1" >/dev/null || { echo "$1 CLI not found: install it and sign in first"; exit 2; }; }

my_ip() {
  local ip; ip="$(curl -fsS --max-time 10 https://checkip.amazonaws.com || curl -fsS --max-time 10 https://api.ipify.org)" || {
    echo "couldn't find your public IP (checkip.amazonaws.com)"; exit 1; }
  echo "$ip" | tr -d '[:space:]'
}

user_data() {   # tools/cloud-init.yaml with the placeholders filled in
  local tpl pw="" v
  tpl="$(cat "$HERE/cloud-init.yaml")"
  if [ -n "${MM_ADMIN_EMAIL:-}" ]; then
    pw="$(LC_ALL=C tr -dc 'A-Za-z0-9' </dev/urandom | head -c 20)"
    echo "console admin: ${MM_ADMIN_EMAIL} / ${pw}" >&2
  fi
  for v in "$IMAGE" "${MM_DOMAIN:-}" "${GHCR_USER:-}" "${GHCR_TOKEN:-}" "${MM_ADMIN_EMAIL:-}"; do
    case "$v" in *"'"*|*$'\n'*) echo "settings can't contain quotes or newlines"; exit 2;; esac
  done
  tpl="${tpl//__MM_IMAGE__/"$IMAGE"}"; tpl="${tpl//__MM_DOMAIN__/"${MM_DOMAIN:-}"}"; tpl="${tpl//__MM_TLS__/"$TLS"}"
  tpl="${tpl//__GHCR_USER__/"${GHCR_USER:-}"}"; tpl="${tpl//__GHCR_TOKEN__/"${GHCR_TOKEN:-}"}"
  tpl="${tpl//__MM_ADMIN_EMAIL__/"${MM_ADMIN_EMAIL:-}"}"; tpl="${tpl//__MM_ADMIN_PASSWORD__/"$pw"}"
  local f; f="$(mktemp "${TMPDIR:-/tmp}/mm-cloud-init.XXXXXX")"; chmod 600 "$f"
  printf '%s\n' "$tpl" >"$f"
  echo "$f"
}

ship_image() {   # $1 = public IP: copy the local image over SSH (no registry token on the VM), then start it
  local ct="" c key="${SSH_KEY%.pub}"
  for c in podman docker; do   # whichever runtime is running and has the image (docker may be installed but stopped)
    command -v "$c" >/dev/null && "$c" image inspect "$IMAGE" >/dev/null 2>&1 && { ct="$c"; break; }
  done
  [ -n "$ct" ] || for c in podman docker; do command -v "$c" >/dev/null && "$c" info >/dev/null 2>&1 && { ct="$c"; break; }; done
  [ -n "$ct" ] || { echo "no running docker or podman to copy the image from"; exit 1; }
  [ -n "$DRY" ] && { echo "  \$ $ct save $IMAGE | ssh ubuntu@$1 sudo docker load; ssh ubuntu@$1 sudo /opt/mm/start.sh" >&2; return 0; }
  "$ct" image inspect "$IMAGE" >/dev/null 2>&1 || "$ct" pull --platform linux/amd64 "$IMAGE"
  say "waiting for SSH and Docker on $1"
  for _ in $(seq 1 60); do
    ssh -i "$key" -o ConnectTimeout=5 -o StrictHostKeyChecking=accept-new "ubuntu@$1" 'command -v docker >/dev/null && test -f /opt/mm/start.sh' 2>/dev/null && break
    sleep 10
  done
  say "copying $IMAGE to the VM (about 0.9 GB)"
  "$ct" save "$IMAGE" | gzip -1 | ssh -i "$key" "ubuntu@$1" 'gunzip | sudo docker load -q'
  ssh -i "$key" "ubuntu@$1" 'sudo /opt/mm/start.sh'
}

finish() {   # $1 = public IP
  local url="https://${MM_DOMAIN:-$1.sslip.io}"
  [ -n "$SHIP" ] && ship_image "$1"
  echo
  echo "VM up at $1. The console needs ~3-5 minutes more (Docker, image pull, certificate):"
  echo "  $url"
  [ -n "$SSH_KEY" ] && echo "  ssh ubuntu@$1   (progress: sudo tail -f /var/log/cloud-init-output.log)"
  [ "$TLS" = internal ] && echo "  (--private-tls: the certificate is from Caddy's own CA; accept the browser warning)"
  echo "Delete everything: $0 $CLOUD --destroy"
}

# ------------------------------------------------------------------ AWS
aws_up() {
  need aws
  local ip ami vpc sg ud iid pub kn=""
  ip="$(my_ip)"; say "AWS $NAME (region ${AWS_REGION:-$(run aws configure get region)}) for $ip"
  DRY_OUT=ami-XXXXXXXX ami="$(run aws ssm get-parameter --name /aws/service/canonical/ubuntu/server/24.04/stable/current/amd64/hvm/ebs-gp3/ami-id \
    --query Parameter.Value --output text)"
  DRY_OUT=vpc-XXXXXXXX vpc="$(run aws ec2 describe-vpcs --filters Name=isDefault,Values=true --query 'Vpcs[0].VpcId' --output text)"
  [ "$vpc" != None ] || { echo "no default VPC in this region; create one (aws ec2 create-default-vpc) or pick another region"; exit 1; }
  DRY_OUT=sg-XXXXXXXX sg="$(run aws ec2 create-security-group --group-name "$NAME" --description "Migration Console ($NAME)" --vpc-id "$vpc" \
    --tag-specifications "ResourceType=security-group,Tags=[{Key=mm-deploy,Value=$NAME}]" --query GroupId --output text)"
  run aws ec2 authorize-security-group-ingress --group-id "$sg" --ip-permissions \
    "IpProtocol=tcp,FromPort=443,ToPort=443,IpRanges=[{CidrIp=$ip/32,Description=console}]" \
    "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$ip/32,Description=ssh}]" >/dev/null
  [ "$TLS" = acme ] && run aws ec2 authorize-security-group-ingress --group-id "$sg" --ip-permissions \
    "IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0,Description=acme-http-challenge}]" >/dev/null
  if [ -n "$SSH_KEY" ]; then
    kn="$NAME"; run aws ec2 import-key-pair --key-name "$kn" --public-key-material "fileb://$SSH_KEY" \
      --tag-specifications "ResourceType=key-pair,Tags=[{Key=mm-deploy,Value=$NAME}]" >/dev/null
  fi
  ud="$(user_data)"
  DRY_OUT=i-XXXXXXXX iid="$(run aws ec2 run-instances --image-id "$ami" --instance-type m6i.xlarge --security-group-ids "$sg" \
    ${kn:+--key-name "$kn"} --user-data "file://$ud" \
    --block-device-mappings 'DeviceName=/dev/sda1,Ebs={VolumeSize=100,VolumeType=gp3,DeleteOnTermination=true}' \
    --metadata-options HttpTokens=required \
    --tag-specifications "ResourceType=instance,Tags=[{Key=Name,Value=$NAME},{Key=mm-deploy,Value=$NAME}]" \
    --query 'Instances[0].InstanceId' --output text)"
  rm -f "$ud"
  run aws ec2 wait instance-running --instance-ids "$iid" >/dev/null
  DRY_OUT=203.0.113.10 pub="$(run aws ec2 describe-instances --instance-ids "$iid" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)"
  finish "$pub"
}

aws_down() {
  need aws
  local iids sg
  say "AWS: deleting $NAME"
  DRY_OUT=i-XXXXXXXX iids="$(run aws ec2 describe-instances --filters "Name=tag:mm-deploy,Values=$NAME" \
    "Name=instance-state-name,Values=pending,running,stopping,stopped" --query 'Reservations[].Instances[].InstanceId' --output text)"
  if [ -n "$iids" ]; then
    run aws ec2 terminate-instances --instance-ids $iids >/dev/null
    run aws ec2 wait instance-terminated --instance-ids $iids >/dev/null
  fi
  DRY_OUT=sg-XXXXXXXX sg="$(run aws ec2 describe-security-groups --filters "Name=tag:mm-deploy,Values=$NAME" --query 'SecurityGroups[].GroupId' --output text)"
  for g in $sg; do run aws ec2 delete-security-group --group-id "$g" >/dev/null; done
  run aws ec2 delete-key-pair --key-name "$NAME" >/dev/null 2>&1 || true
  echo "deleted (instances: ${iids:-none}; security groups: ${sg:-none})"
}

# ------------------------------------------------------------------ GCP
gcp_zone() { echo "${MM_GCP_ZONE:-$( [ -n "$DRY" ] && echo us-central1-a || gcloud config get-value compute/zone 2>/dev/null)}"; }

gcp_up() {
  need gcloud
  local ip zone ud pub
  ip="$(my_ip)"; zone="$(gcp_zone)"; zone="${zone:-us-central1-a}"
  say "GCP $NAME (zone $zone) for $ip"
  run gcloud compute firewall-rules create "$NAME-allow" --network default --direction INGRESS --action allow \
    --rules tcp:443,tcp:22 --source-ranges "$ip/32" --target-tags "$NAME" >/dev/null
  [ "$TLS" = acme ] && run gcloud compute firewall-rules create "$NAME-acme" --network default --direction INGRESS --action allow \
    --rules tcp:80 --source-ranges 0.0.0.0/0 --target-tags "$NAME" >/dev/null
  ud="$(user_data)"
  run gcloud compute instances create "$NAME" --zone "$zone" --machine-type e2-standard-4 \
    --image-family ubuntu-2404-lts-amd64 --image-project ubuntu-os-cloud --boot-disk-size 100GB --boot-disk-type pd-balanced \
    --tags "$NAME" --labels "mm-deploy=$NAME" --metadata-from-file "user-data=$ud" \
    ${SSH_KEY:+--metadata "ssh-keys=ubuntu:$( [ -f "$SSH_KEY" ] && cat "$SSH_KEY")"} >/dev/null
  rm -f "$ud"
  DRY_OUT=203.0.113.10 pub="$(run gcloud compute instances describe "$NAME" --zone "$zone" --format 'get(networkInterfaces[0].accessConfigs[0].natIP)')"
  finish "$pub"
}

gcp_down() {
  need gcloud
  local zone; zone="$(gcp_zone)"; zone="${zone:-us-central1-a}"
  say "GCP: deleting $NAME (zone $zone)"
  run gcloud compute instances delete "$NAME" --zone "$zone" --quiet || true
  run gcloud compute firewall-rules delete "$NAME-allow" "$NAME-acme" --quiet || true
  echo "deleted"
}

# ------------------------------------------------------------------ Azure
azure_up() {
  need az
  local ip loc="${MM_AZURE_LOCATION:-eastus}" rg="$NAME-rg" ud pub prio=100 key=(--generate-ssh-keys)
  [ -n "$SSH_KEY" ] && key=(--ssh-key-values "$SSH_KEY")
  ip="$(my_ip)"; say "Azure $NAME (resource group $rg, $loc) for $ip"
  run az group create -n "$rg" -l "$loc" --tags "mm-deploy=$NAME" >/dev/null
  ud="$(user_data)"
  DRY_OUT=203.0.113.10 pub="$(run az vm create -g "$rg" -n "$NAME" --image Canonical:ubuntu-24_04-lts:server:latest \
    --size Standard_D4s_v5 --os-disk-size-gb 100 --admin-username ubuntu --custom-data "$ud" \
    "${key[@]}" \
    --public-ip-sku Standard --nsg "$NAME-nsg" --nsg-rule NONE --tags "mm-deploy=$NAME" --query publicIpAddress -o tsv)"
  rm -f "$ud"
  run az network nsg rule create -g "$rg" --nsg-name "$NAME-nsg" -n allow-console-ssh --priority $prio --access Allow \
    --protocol Tcp --direction Inbound --source-address-prefixes "$ip/32" --destination-port-ranges 443 22 >/dev/null
  [ "$TLS" = acme ] && run az network nsg rule create -g "$rg" --nsg-name "$NAME-nsg" -n allow-acme-http --priority $((prio + 10)) \
    --access Allow --protocol Tcp --direction Inbound --source-address-prefixes Internet --destination-port-ranges 80 >/dev/null
  finish "$pub"
}

azure_down() {
  need az
  say "Azure: deleting resource group $NAME-rg"
  run az group delete -n "$NAME-rg" --yes
  echo "deleted"
}

[ -n "$DRY" ] && echo "(dry run: nothing is created or deleted; commands are printed)" >&2
if [ -n "$DESTROY" ]; then
  if [ -z "$DRY$YES" ]; then
    [ -t 0 ] || { echo "--destroy needs confirmation: run it in a terminal or add --yes"; exit 1; }
    read -r -p "Delete the $CLOUD resources named $NAME? [y/N] " a; [ "$a" = y ] || { echo "aborted"; exit 1; }
  fi
  "${CLOUD}_down"
else
  "${CLOUD}_up"
fi

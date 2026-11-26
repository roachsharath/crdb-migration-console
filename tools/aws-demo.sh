#!/usr/bin/env bash
# Migration Console demo on AWS: run from your laptop.
#
#   aws-demo.sh start      start the instance, allow SSH from your current IP, wait for the console
#   aws-demo.sh tunnel     open the AWS console at http://localhost:8791 (Ctrl-C closes it)
#   aws-demo.sh deploy     push this checkout, install the app-layer drivers (oracledb, psycopg), restart the console
#   aws-demo.sh ssh        shell on the instance
#   aws-demo.sh reset      empty the CockroachDB target so a fresh migration can be shown live
#   aws-demo.sh status     instance state, IP, services
#   aws-demo.sh stop       stop the instance (no compute charge while stopped)
#   aws-demo.sh terminate  delete the instance, security group and key pair (asks first)
#
# State: ~/.mm-lab/aws-demo.env (instance id, security group, region)..
set -euo pipefail
ENV=~/.mm-lab/aws-demo.env
KEY="${MM_DEMO_KEY:-$HOME/.ssh/mm-demo.pem}"
[ -f "$ENV" ] || { echo "no $ENV: the demo instance hasn't been created"; exit 1; }
# shellcheck disable=SC1090
. "$ENV"
export AWS_REGION="${REGION:-us-east-1}"
LPORT="${MM_DEMO_PORT:-8791}"   # 8790 is usually your local mm-console

ip_of() { aws ec2 describe-instances --instance-ids "$IID" --query 'Reservations[0].Instances[0].PublicIpAddress' --output text; }
state() { aws ec2 describe-instances --instance-ids "$IID" --query 'Reservations[0].Instances[0].State.Name' --output text; }
remote() { ssh -i "$KEY" -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new "ubuntu@$PIP" "$@"; }
save_ip() { PIP=$(ip_of); sed -i '' "s/^PIP=.*/PIP=$PIP/" "$ENV" 2>/dev/null || sed -i "s/^PIP=.*/PIP=$PIP/" "$ENV"; }

allow_my_ip() {
  local me; me="$(curl -s https://checkip.amazonaws.com | tr -d '\n')/32"
  # drop old SSH rules, add the current IP (the security group only ever has one SSH source)
  aws ec2 describe-security-groups --group-ids "$SG" --query 'SecurityGroups[0].IpPermissions[?FromPort==`22`].IpRanges[].CidrIp' --output text | tr '\t' '\n' | while read -r c; do
    if [ -n "$c" ] && [ "$c" != "$me" ]; then aws ec2 revoke-security-group-ingress --group-id "$SG" --protocol tcp --port 22 --cidr "$c" >/dev/null; fi
  done
  aws ec2 authorize-security-group-ingress --group-id "$SG" --ip-permissions "IpProtocol=tcp,FromPort=22,ToPort=22,IpRanges=[{CidrIp=$me,Description=mm-demo-laptop}]" >/dev/null 2>&1 || true
  echo "SSH allowed from $me only"
}

case "${1:-}" in
  start)
    [ "$(state)" = running ] || { aws ec2 start-instances --instance-ids "$IID" >/dev/null; echo "starting $IID..."; aws ec2 wait instance-running --instance-ids "$IID"; }
    save_ip; allow_my_ip
    ssh-keygen -R "$PIP" >/dev/null 2>&1 || true   # a new IP each start; forget any stale host key
    echo -n "waiting for SSH "; until remote true 2>/dev/null; do echo -n .; sleep 5; done; echo " ok"
    echo -n "waiting for the console and databases "
    until remote 'curl -s -o /dev/null localhost:8790/api/setup && cockroach sql --insecure --port 26300 -e "select 1" >/dev/null 2>&1 && podman logs mm-oracle 2>&1 | grep -c "DATABASE IS READY" >/dev/null' 2>/dev/null; do echo -n .; sleep 5; done; echo " ready"
    echo "Next: $0 tunnel   then open http://localhost:$LPORT";;
  tunnel)
    save_ip
    echo "Console: http://localhost:$LPORT   (Ctrl-C to close the tunnel)"
    ssh -i "$KEY" -o StrictHostKeyChecking=accept-new -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -N -L "$LPORT:localhost:8790" "ubuntu@$PIP";;
  deploy)   # push this checkout to the instance, set up the app-layer Python drivers, restart the console
    save_ip
    rsync -az --delete -e "ssh -i $KEY -o StrictHostKeyChecking=accept-new" --exclude .git --exclude __pycache__ \
      "$(cd "$(dirname "$0")/.." && pwd)/" "ubuntu@$PIP:Migration-Method/"
    remote 'set -e; [ -x ~/.mm-lab/venv/bin/python ] || { sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv >/dev/null; python3 -m venv --system-site-packages ~/.mm-lab/venv; }
      ~/.mm-lab/venv/bin/pip install -q --disable-pip-version-check oracledb "psycopg[binary]"
      ~/.mm-lab/venv/bin/python -c "import oracledb, psycopg; print(\"drivers: oracledb\", oracledb.__version__, \"psycopg\", psycopg.__version__)"
      systemctl --user restart mm-console; sleep 2; systemctl --user is-active mm-console'
    echo "deployed to $PIP";;
  ssh) save_ip; remote;;
  reset) save_ip; remote '~/Migration-Method/lab/oracle/lab.sh reset-target';;
  status)
    echo "instance $IID: $(state)  ip: $(ip_of)"
    [ "$(state)" = running ] && { save_ip; remote 'systemctl --user is-active mm-oracle mm-crdb mm-console | paste -sd" " -; ~/Migration-Method/lab/oracle/lab.sh status' || true; };;
  stop) aws ec2 stop-instances --instance-ids "$IID" >/dev/null; echo "stopping $IID (disk is kept; no compute charge while stopped)";;
  terminate)
    read -r -p "Delete instance $IID, security group $SG and key pair mm-demo? [y/N] " a; [ "$a" = y ] || exit 1
    aws ec2 terminate-instances --instance-ids "$IID" >/dev/null; aws ec2 wait instance-terminated --instance-ids "$IID"
    aws ec2 delete-security-group --group-id "$SG"; aws ec2 delete-key-pair --key-name mm-demo
    rm -f "$KEY" "$ENV"; echo "deleted";;
  *) sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'; exit 2;;
esac

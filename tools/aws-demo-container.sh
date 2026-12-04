#!/usr/bin/env bash
# Run the CloudFront demo console from the app image instead of the checkout on the demo host.
#
#   tools/aws-demo-container.sh install [image]   copy the image to the host and switch the console to it
#   tools/aws-demo-container.sh upgrade <image>   swap to another image; console data and workspaces stay
#   tools/aws-demo-container.sh status            container, health, and which console CloudFront reaches
#   tools/aws-demo-container.sh rollback          back to the checkout console (systemd mm-console)
#
# The image goes over SSH (podman save | podman load), so no registry token is stored on the host.
# CloudFront, the security group and the URL don't change: the container listens on port 8790 like the old
# console, keeps sandbox mode and the X-MM-Origin secret, and its scratch CockroachDB stands in for localhost:26300.
# install backs up ~/.mm-console and ~/migrations to ~/mm-backup-<time>.tgz and copies them into the volume once.
# The lab Oracle on the host (mm-oracle) is reached as host.containers.internal:1521; RDS directly.
set -euo pipefail
ENV=~/.mm-lab/aws-demo.env
KEY="${MM_DEMO_KEY:-$HOME/.ssh/mm-demo.pem}"
[ -f "$ENV" ] || { echo "no $ENV: the demo instance hasn't been created"; exit 1; }
# shellcheck disable=SC1090
. "$ENV"
NAME=mm-app; VOL=mm-data
remote() { ssh -i "$KEY" -o ConnectTimeout=10 -o StrictHostKeyChecking=accept-new "ubuntu@$PIP" "$@"; }
ct() { command -v podman || command -v docker; }

ship() {   # stream a local image to the host
  local img="$1"
  "$(ct)" image exists "$img" 2>/dev/null || "$(ct)" pull --platform linux/amd64 "$img"
  echo "==> copying $img to the host (about 1.2 GB)"
  "$(ct)" save "$img" | gzip -1 | remote 'gunzip | podman load -q'
}

run_remote() {   # (re)create the container on the host from IMG
  local img="$1"
  remote IMG="$img" NAME="$NAME" VOL="$VOL" bash -s <<'EOF'
set -euo pipefail
envf=~/.mm-lab/console-app.env
if [ ! -f "$envf" ]; then
  # the settings the systemd console runs with (secret included), now for the container; readable by ubuntu only
  umask 077
  systemctl --user show mm-console -p Environment --value | tr ' ' '\n' \
    | grep -E '^MM_CONSOLE_(MODE|ORIGIN_SECRET|PUBLIC_ORIGIN|SECURE_COOKIE)=' > "$envf"
  echo "MM_LAB_ORACLE_URL=oracle://host.containers.internal:1521" >> "$envf"
fi
if ! podman volume exists "$VOL"; then
  ts=$(date +%Y%m%d-%H%M%S)
  tar czf ~/mm-backup-$ts.tgz -C ~ .mm-console migrations && echo "backup: ~/mm-backup-$ts.tgz"
  podman volume create "$VOL" >/dev/null
  # copy console data and workspaces in, owned by the image's user; the lab Oracle on the host isn't localhost any more
  podman run --rm --user 0 --entrypoint bash -v "$VOL":/data -v ~/.mm-console:/src/console:ro -v ~/migrations:/src/migrations:ro "$IMG" -c '
    mkdir -p /data/console /data/migrations && cp -a /src/console/. /data/console/ && cp -a /src/migrations/. /data/migrations/
    python3 - <<PY
import json, os
p = "/data/console/sandbox.json"
if os.path.exists(p):
    s = json.load(open(p))
    if (s.get("lab_source") or {}).get("host") in ("localhost", "127.0.0.1"):
        s["lab_source"]["host"] = "host.containers.internal"
    json.dump(s, open(p, "w"), indent=1)
PY
    chown -R 10001:10001 /data && chmod 700 /data/console'
fi
podman rm -f "$NAME" >/dev/null 2>&1 || true
systemctl --user stop mm-console 2>/dev/null || true
systemctl --user disable mm-console 2>/dev/null || true
podman run -d --name "$NAME" --restart=always -p 8790:8790 --env-file "$envf" -v "$VOL":/data "$IMG" >/dev/null
systemctl --user enable --now podman-restart.service >/dev/null 2>&1 || true   # bring it back after a reboot
for _ in $(seq 1 30); do curl -fs localhost:8790/api/health && echo && exit 0; sleep 2; done
echo "console didn't answer on :8790; podman logs $NAME:"; podman logs --tail 30 "$NAME"; exit 1
EOF
}

case "${1:-}" in
  install) img="${2:-ghcr.io/roachsharath/crdb-migration-console:v1.0.0}"; ship "$img"; run_remote "$img"
           echo "Console now runs from $img behind https://$(remote 'grep -oP "(?<=MM_CONSOLE_PUBLIC_ORIGIN=).*" ~/.mm-lab/console-app.env')";;
  upgrade) [ -n "${2:-}" ] || { echo "usage: $0 upgrade <image>"; exit 2; }; ship "$2"; run_remote "$2";;
  status)  remote "podman ps -a --filter name=$NAME --format '{{.Names}} {{.Image}} {{.Status}}'; curl -s localhost:8790/api/health; echo;
                   echo \"systemd mm-console: \$(systemctl --user is-active mm-console)\"";;
  rollback) remote "podman rm -f $NAME >/dev/null 2>&1 || true; systemctl --user enable --now mm-console && sleep 2 && curl -s localhost:8790/api/health; echo"
            echo "Back on the checkout console. The volume $VOL is kept (podman volume rm $VOL on the host to drop it).";;
  *) sed -n '2,13p' "$0"; exit 2;;
esac

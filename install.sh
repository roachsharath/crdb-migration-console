#!/usr/bin/env bash
# Install the Migration Method (mm command line + Migration Console) on a Linux or macOS host.
#
#   ./install.sh                     build or load the toolbox, set up Python drivers, install mm and mm-console
#   ./install.sh --prefix /opt/mm    where the mm / mm-console launchers go (default ~/.local)
#   ./install.sh --service           also install a systemd user service for the console (Linux)
#
# Needs: python3 >= 3.10, podman or docker. Internet only if the bundle carries no toolbox image (mm-toolbox.tar)
# or no Python wheels (wheels/): the build pulls MOLT/CockroachDB images and Oracle Instant Client.
# Nothing here connects to a database; migrations start in the console or with `mm start`.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PREFIX="$HOME/.local"; SERVICE=0
while [ $# -gt 0 ]; do case "$1" in
  --prefix) PREFIX="$2"; shift 2;; --service) SERVICE=1; shift;;
  -h|--help) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 0;; *) echo "unknown option $1"; exit 2;; esac; done
VENV="${MM_VENV:-$HOME/.mm/venv}"
say() { printf '\033[1m==>\033[0m %s\n' "$*"; }

say "Checking prerequisites"
command -v python3 >/dev/null || { echo "python3 is required (3.10 or newer)"; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || { echo "python3 3.10 or newer is required"; exit 1; }
CT="$(command -v podman || command -v docker || true)"
[ -n "$CT" ] || { echo "podman or docker is required (MOLT, Replicator and SQL*Plus run in the toolbox container)"; exit 1; }
echo "    python3 $(python3 -c 'import platform; print(platform.python_version())'), container runtime $CT"

say "Python drivers for the application check ($VENV)"
[ -x "$VENV/bin/python" ] || python3 -m venv "$VENV"
if [ -d "$HERE/wheels" ]; then
  "$VENV/bin/pip" install -q --no-index --find-links "$HERE/wheels" oracledb "psycopg[binary]" pyyaml
else
  "$VENV/bin/pip" install -q --disable-pip-version-check oracledb "psycopg[binary]" pyyaml
fi
"$VENV/bin/python" -c 'import oracledb, psycopg, yaml; print("    oracledb", oracledb.__version__, "psycopg", psycopg.__version__)'

say "Toolbox image (MOLT, Replicator, Oracle Instant Client, SQL*Plus, cockroach)"
if [ -f "$HERE/mm-toolbox.tar" ]; then
  "$CT" load -i "$HERE/mm-toolbox.tar" >/dev/null && echo "    loaded from mm-toolbox.tar"
elif "$CT" image inspect mm-toolbox:latest >/dev/null 2>&1; then
  echo "    already present"
else
  arch=(--platform linux/amd64); [ "$(basename "$CT")" = podman ] && arch=(--arch amd64)
  "$CT" build "${arch[@]}" -t mm-toolbox:latest -f "$HERE/tools/container/Containerfile" "$HERE"
fi

say "Launchers in $PREFIX/bin"
mkdir -p "$PREFIX/bin"
for pair in "mm:bin/mm" "mm-console:tools/console/server.py"; do
  name="${pair%%:*}"; target="${pair#*:}"
  cat > "$PREFIX/bin/$name" <<SH
#!/usr/bin/env bash
# installed by $HERE/install.sh
export MM_PYTHON="$VENV/bin/python"
exec "$VENV/bin/python" "$HERE/$target" "\$@"
SH
  chmod +x "$PREFIX/bin/$name"
done
case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) echo "    add $PREFIX/bin to PATH";; esac

if [ "$SERVICE" = 1 ] && command -v systemctl >/dev/null; then
  say "systemd user service mm-console (127.0.0.1:8790)"
  mkdir -p "$HOME/.config/systemd/user"
  cat > "$HOME/.config/systemd/user/mm-console.service" <<UNIT
[Unit]
Description=Migration Console
[Service]
ExecStart=$PREFIX/bin/mm-console --host 127.0.0.1 --port 8790
Restart=on-failure
[Install]
WantedBy=default.target
UNIT
  systemctl --user daemon-reload && systemctl --user enable --now mm-console
  loginctl enable-linger "$USER" 2>/dev/null || true
fi

say "Check"
"$PREFIX/bin/mm" doctor 2>&1 | sed -n '1,6p'
cat <<TXT

Installed. Next:
  mm-console                      web console on http://127.0.0.1:8790 (first visit creates the admin)
  mm start <task> --schema APP    or the command line (see DEPLOY.md)
AI is optional and off in the console until an admin turns it on (Settings).
TXT

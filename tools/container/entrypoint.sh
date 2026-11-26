#!/usr/bin/env bash
# Entrypoint of the app image (Containerfile.app).
#   console (default)   the Migration Console on 0.0.0.0:${MM_PORT:-8790}
#   mm <args>           the mm command line against the same /data (e.g. docker exec mm mm doctor)
#   anything else       run as given (bash, cockroach, molt ...)
set -euo pipefail
mkdir -p "${MM_CONSOLE_HOME:-/data/console}" "${MM_WORKSPACES:-/data/migrations}"
chmod 700 "${MM_CONSOLE_HOME:-/data/console}" 2>/dev/null || true
if [ ! -w /data ]; then
  echo "error: /data is not writable by uid $(id -u). Use a named volume (-v mm-data:/data), or chown the host directory to 10001." >&2
  exit 1
fi
case "${1:-console}" in
  console)
    shift || true
    exec python3 /opt/mm/tools/console/server.py --host "${MM_HOST:-0.0.0.0}" --port "${MM_PORT:-8790}" "$@";;
  mm)
    shift; exec mm "$@";;
  *)
    exec "$@";;
esac

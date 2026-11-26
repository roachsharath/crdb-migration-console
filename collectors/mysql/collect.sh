#!/usr/bin/env bash
# MySQL source collector. Read-only. Produces <outdir>/collector-output.json and collector-report.md.
# Usage: collect.sh "mysql://user:pass@host:3306/dbname" [outdir]
#        MYSQL_LOGIN_PATH=name collect.sh "" [outdir]      (use a mysql_config_editor login path instead of a URL)
# Env:   MYSQL_EXTRA_ARGS   extra args for the mysql client (e.g. --ssl-ca=/path/ca.pem)
#        COLLECTOR_NO_SQL_TEXT=1   drop normalized statement text from C11
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
URL="${1:-}"; OUT="${2:-./mysql-collector-out}"
mkdir -p "$OUT/sections"
command -v mysql >/dev/null || { echo "mysql client not found" >&2; exit 2; }
command -v python3 >/dev/null || { echo "python3 not found" >&2; exit 2; }

ARGS=()
if [[ -n "${MYSQL_LOGIN_PATH:-}" ]]; then
  ARGS+=(--login-path="$MYSQL_LOGIN_PATH")
elif [[ -n "$URL" ]]; then
  eval "$(python3 - "$URL" <<'PY'
import sys, urllib.parse, shlex
u = urllib.parse.urlsplit(sys.argv[1])
if u.scheme not in ("mysql", "mysqlx", "mariadb"): sys.exit("URL must start with mysql://")
print("MYSQL_HOST=%s" % shlex.quote(u.hostname or "127.0.0.1"))
print("MYSQL_PORT=%s" % (u.port or 3306))
print("MYSQL_USER=%s" % shlex.quote(urllib.parse.unquote(u.username or "")))
print("export MYSQL_PWD=%s" % shlex.quote(urllib.parse.unquote(u.password or "")))
print("MYSQL_DB=%s" % shlex.quote(u.path.lstrip("/")))
PY
)" || exit 2
  ARGS+=(-h "$MYSQL_HOST" -P "$MYSQL_PORT" -u "$MYSQL_USER" --protocol=TCP)
  [[ -n "${MYSQL_DB:-}" ]] && ARGS+=(-D "$MYSQL_DB")
else
  echo "need a mysql:// URL or MYSQL_LOGIN_PATH" >&2; exit 2
fi
# shellcheck disable=SC2206
ARGS+=(${MYSQL_EXTRA_ARGS:-})

run_mysql() { mysql "${ARGS[@]}" --batch --raw --default-character-set=utf8mb4 --connect-timeout=15 "$@"; }

VERSION="$(run_mysql -N -e 'SELECT @@version' 2>"$OUT/sections/_connect.err")" || {
  echo "cannot connect: $(cat "$OUT/sections/_connect.err")" >&2; exit 3; }
rm -f "$OUT/sections/_connect.err"
VNUM="$(python3 -c "import re,sys;p=re.findall(r'\d+',sys.argv[1])[:3]+['0','0','0'];print(int(p[0])*10000+int(p[1])*100+int(p[2]))" "$VERSION")"
echo "MySQL $VERSION (version_num=$VNUM) -> $OUT"

INIT=()
if (( VNUM >= 80000 )); then INIT=(--init-command="SET SESSION information_schema_stats_expiry=0"); fi

# File naming: Cnn_section.sql | Cnn_section__part.sql | *.tsv.sql (tabular, converted to JSON) | .vMIN-MAX. version gate | __opt_ part = failure not a redaction
for f in "$HERE"/sql/C*.sql; do
  base="$(basename "$f")"
  if [[ "$base" =~ \.v([0-9]+)-([0-9]+)\. ]]; then
    (( VNUM < BASH_REMATCH[1] || VNUM > BASH_REMATCH[2] )) && continue
  fi
  key="${base%%.*}"                      # Cnn_section__part
  target="$OUT/sections/$key"
  if [[ "$base" == *.tsv.sql ]]; then
    if run_mysql "${INIT[@]}" < "$f" > "$target.tsv" 2> "$target.err"; then
      python3 "$HERE/tsv2json.py" "$target.tsv" > "$target.json" && rm -f "$target.err" "$target.tsv"
    else
      rm -f "$target.tsv"; echo "  [skip] $key: $(head -c 200 "$target.err")"
    fi
  else
    if run_mysql "${INIT[@]}" -N < "$f" > "$target.json" 2> "$target.err" && [[ -s "$target.json" ]]; then
      rm -f "$target.err"
    else
      [[ -s "$target.err" ]] || echo "empty result" > "$target.err"
      rm -f "$target.json"; echo "  [skip] $key: $(head -c 200 "$target.err")"
    fi
  fi
done

python3 "$HERE/render_report.py" "$OUT" mysql
echo "done: $OUT/collector-output.json, $OUT/collector-report.md"

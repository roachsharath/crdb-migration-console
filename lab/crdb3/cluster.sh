#!/usr/bin/env bash
# Local 3-node CockroachDB cluster for the console's "Resilience" demo (node failure during a migration).
# Insecure, everything on 127.0.0.1, separate from the lab target on port 26300 (which this script never touches).
#
#   cluster.sh start              start the 3 nodes (and initialise the cluster the first time)
#   cluster.sh stop               stop all 3 nodes (graceful, forced after 30 s)
#   cluster.sh status             processes + node liveness and range counts (cockroach node status --ranges)
#   cluster.sh kill-node N        crash node N (kill -9: no drain, like a power cut)
#   cluster.sh stop-node N        stop node N gracefully (drains leases first, like a rolling restart)
#   cluster.sh start-node N       bring node N back (it rejoins and catches up from the other replicas)
#   cluster.sh reset              stop everything and delete the stores
#
#   node   SQL port   HTTP (DB Console)   store
#   n1     26401      8401                ~/.mm-lab/crdb3/n1
#   n2     26402      8402                ~/.mm-lab/crdb3/n2
#   n3     26403      8403                ~/.mm-lab/crdb3/n3
#
# Replication factor is CockroachDB's default (3): every range has one replica on each node, so any single node can
# fail and the remaining two still form a majority (2 of 3): reads and writes continue.
#
# ---- Use it as a migration TARGET in the console ----
#   1. cluster.sh start   (or Resilience page > Start cluster)
#   2. Endpoints > Create endpoint > CockroachDB, self-hosted:
#        host localhost, port 26401, user root, no password, database <db> (e.g. appdb), sslmode disable
#      i.e. postgresql://root@localhost:26401/<db>?sslmode=disable
#      (create the database first if the task does not: cockroach sql --insecure --port 26401 -e 'CREATE DATABASE appdb')
#   3. Create a migration task with that target and run the load / replication.
#   4. On the Resilience page, pick the task under "Attach a migration task", start the probe, then crash a node:
#      the load keeps going through the other nodes (MOLT reconnects; any of 26401-26403 accepts SQL).
#   If the task tooling runs in a container, use the host's address instead of localhost.
#
# Env: MM_LAB_HOME (default ~/.mm-lab), MM_CRDB3_CACHE / MM_CRDB3_SQLMEM (default 128MiB each: fine for a small host).
set -euo pipefail
STATE="${MM_LAB_HOME:-$HOME/.mm-lab}/crdb3"
CACHE="${MM_CRDB3_CACHE:-128MiB}"
SQLMEM="${MM_CRDB3_SQLMEM:-128MiB}"
JOIN="127.0.0.1:26401,127.0.0.1:26402,127.0.0.1:26403"
CRDB="$(command -v cockroach || true)"
[ -n "$CRDB" ] || { echo "cockroach binary not found on PATH"; exit 2; }

sqlport() { echo $((26400 + $1)); }
httpport() { echo $((8400 + $1)); }
pidof_node() { local f="$STATE/n$1.pid"; [ -s "$f" ] && cat "$f" || true; }
alive() { local p; p="$(pidof_node "$1")"; [ -n "$p" ] && kill -0 "$p" 2>/dev/null; }
check_n() { case "${1:-}" in 1|2|3) ;; *) echo "node must be 1, 2 or 3"; exit 2;; esac; }
live_host() { for n in 1 2 3; do alive "$n" && { echo "127.0.0.1:$(sqlport "$n")"; return 0; }; done; return 1; }

start_node() {
  local n=$1
  if alive "$n"; then echo "n$n already running (pid $(pidof_node "$n"))"; return 0; fi
  mkdir -p "$STATE/n$n" "$STATE/logs/n$n"; chmod 700 "$STATE"
  # nohup + & instead of --background: --background blocks until the cluster is initialised
  nohup "$CRDB" start --insecure --store="path=$STATE/n$n" \
    --listen-addr="127.0.0.1:$(sqlport "$n")" --http-addr="127.0.0.1:$(httpport "$n")" \
    --join="$JOIN" --cache="$CACHE" --max-sql-memory="$SQLMEM" \
    --log-dir="$STATE/logs/n$n" --pid-file="$STATE/n$n.pid.tmp" >"$STATE/logs/n$n/stdout.log" 2>&1 &
  local bg=$!
  echo "$bg" >"$STATE/n$n.pid"
  for _ in $(seq 1 40); do   # the pid file appears once the node listens
    [ -s "$STATE/n$n.pid.tmp" ] && break
    kill -0 "$bg" 2>/dev/null || { echo "n$n failed to start:"; tail -5 "$STATE/logs/n$n/stdout.log"; return 1; }
    sleep 0.25
  done
  rm -f "$STATE/n$n.pid.tmp"
  echo "n$n started (pid $bg, SQL $(sqlport "$n"), HTTP $(httpport "$n"))"
}

wait_ready() {   # until node N answers SQL (or 60 s)
  local n=$1
  for _ in $(seq 1 120); do
    "$CRDB" sql --insecure --host "127.0.0.1:$(sqlport "$n")" -e "SELECT 1" >/dev/null 2>&1 && return 0
    sleep 0.5
  done
  return 1
}

stop_node() {   # $1 node, $2 signal (TERM = drain and stop, KILL = crash)
  local n=$1 sig=${2:-TERM} p
  p="$(pidof_node "$n")"
  if ! alive "$n"; then echo "n$n is not running"; rm -f "$STATE/n$n.pid"; return 0; fi
  kill "-$sig" "$p" 2>/dev/null || true
  if [ "$sig" = TERM ]; then
    for _ in $(seq 1 60); do kill -0 "$p" 2>/dev/null || break; sleep 0.5; done
    kill -0 "$p" 2>/dev/null && { kill -9 "$p" 2>/dev/null || true; echo "n$n did not stop in 30 s: killed"; }
  else
    for _ in $(seq 1 20); do kill -0 "$p" 2>/dev/null || break; sleep 0.1; done
  fi
  rm -f "$STATE/n$n.pid"
  [ "$sig" = KILL ] && echo "n$n crashed (kill -9, pid $p)" || echo "n$n stopped (pid $p)"
}

cmd="${1:-status}"
case "$cmd" in
  start)
    for n in 1 2 3; do start_node "$n"; done
    if [ ! -f "$STATE/.initialized" ]; then
      out="$("$CRDB" init --insecure --host 127.0.0.1:26401 2>&1)" || true
      if echo "$out" | grep -qiE "initialized|already"; then touch "$STATE/.initialized"; echo "cluster initialised"
      else echo "cockroach init: $out"; fi
    fi
    wait_ready 1 && echo "cluster ready: postgresql://root@localhost:26401/defaultdb?sslmode=disable" || { echo "cluster not answering SQL yet"; exit 1; }
    ;;
  stop)
    # all three at once: stopping them one by one leaves the last node draining without a quorum (it would hang)
    for n in 1 2 3; do stop_node "$n" TERM & done; wait
    ;;
  kill-node) check_n "${2:-}"; stop_node "$2" KILL ;;
  stop-node) check_n "${2:-}"; stop_node "$2" TERM ;;
  start-node)
    check_n "${2:-}"; start_node "$2"
    [ -f "$STATE/.initialized" ] && { wait_ready "$2" && echo "n$2 serving SQL" || echo "n$2 not answering SQL yet"; }
    ;;
  status)
    for n in 1 2 3; do
      if alive "$n"; then echo "n$n  running  pid $(pidof_node "$n")  SQL 127.0.0.1:$(sqlport "$n")  HTTP 127.0.0.1:$(httpport "$n")"
      else echo "n$n  stopped"; fi
    done
    if h="$(live_host)"; then
      echo "liveness (from $h):"
      "$CRDB" node status --insecure --host "$h" --ranges --format=tsv 2>&1 | awk -F'\t' '
        NR == 1 { for (i = 1; i <= NF; i++) c[$i] = i; if (!("is_live" in c)) { print; next }
                  printf "  %-4s %-17s %-8s %-9s %-13s %-12s %s\n", "id", "address", "live", "replicas", "leaseholders", "unavailable", "underreplicated"; next }
        NF > 5  { printf "  %-4s %-17s %-8s %-9s %-13s %-12s %s\n", $c["id"], $c["address"], $c["is_live"], $c["ranges"], $c["replicas_leaseholders"], $c["ranges_unavailable"], $c["ranges_underreplicated"] }
        NF <= 5 { print }' || true
    else echo "no node running"; fi
    ;;
  reset)
    for n in 1 2 3; do stop_node "$n" KILL >/dev/null; done
    rm -rf "$STATE"; echo "removed $STATE"
    ;;
  *) sed -n '2,12p' "$0"; exit 2 ;;
esac

"""Resilience demo: a local 3-node CockroachDB cluster keeps serving reads and writes while a node fails.

Admin only. Drives lab/crdb3/cluster.sh (start/stop/crash/restart nodes) and runs a probe: worker threads doing small
read-after-write transactions through any live node (26401..26403, like a load balancer), recording per-second
successes, errors, failovers and latency for the last 10 minutes. Optionally shows the progress of a migration task
whose target is this cluster.
"""
import json
import os
import socket
import struct
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

SRV = None
PORTS = {1: 26401, 2: 26402, 3: 26403}
HTTP = {1: 8401, 2: 8402, 3: 8403}
KEEP = 600            # seconds of probe history
RATE = 20             # target transactions per second (whole probe)
WORKERS = 4
LIVENESS = {0: "unknown", 1: "dead", 2: "unavailable", 3: "live", 4: "decommissioning", 5: "decommissioned", 6: "draining"}

LOCK = threading.Lock()
BUCKETS = {}          # int second -> {"ok", "err", "fo", "lat": [ms], "gw": {node: n}}
EVENTS = []           # {"t", "kind", "node", "label"}
ERRS = []             # last error messages [{"t", "node", "msg"}]
PROBE = {"running": False, "started": None, "stop": None, "threads": [], "conns": {}}
RANGE_CACHE = {"n": None, "t": 0}
LEASE_CACHE = {"n": None, "t": 0}
ACTION = {"busy": None, "out": "", "rc": None, "t": None}


def init(srv):
    global SRV
    SRV = srv


def cluster_sh():
    return os.path.join(SRV.MM_HOME, "lab", "crdb3", "cluster.sh")


# ------------------------------------------------------------------ minimal PostgreSQL wire client (no driver needed)
class PGError(Exception):
    def __init__(self, msg, code=""):
        super().__init__(msg)
        self.code = code


class PG:
    """Simple-query protocol over a plain socket; enough for an insecure CockroachDB (root, trust auth)."""

    def __init__(self, host, port, db="defaultdb", user="root", timeout=5.0):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        params = b"".join(k.encode() + b"\0" + v.encode() + b"\0" for k, v in
                          (("user", user), ("database", db), ("application_name", "mm-resilience-probe"))) + b"\0"
        self.s.sendall(struct.pack("!ii", 8 + len(params), 196608) + params)
        self._until_ready()

    def _read(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("connection closed by server")
            buf += chunk
        return buf

    def _msg(self):
        t, ln = struct.unpack("!ci", self._read(5))
        return t, self._read(ln - 4)

    def _until_ready(self):
        rows, err = [], None
        while True:
            t, b = self._msg()
            if t == b"R":
                code = struct.unpack("!i", b[:4])[0]
                if code != 0:
                    raise PGError(f"server wants authentication (code {code}); the demo cluster must be insecure")
            elif t == b"E":
                f = {x[:1]: x[1:].decode(errors="replace") for x in b.split(b"\0") if x}
                err = PGError(f.get(b"M", "error"), f.get(b"C", ""))
            elif t == b"D":
                n = struct.unpack("!h", b[:2])[0]
                pos, row = 2, []
                for _ in range(n):
                    ln = struct.unpack("!i", b[pos:pos + 4])[0]
                    pos += 4
                    row.append(None if ln < 0 else b[pos:pos + ln].decode(errors="replace"))
                    pos += max(ln, 0)
                rows.append(row)
            elif t == b"Z":
                if err:
                    raise err
                return rows

    def query(self, sql):
        q = sql.encode() + b"\0"
        self.s.sendall(b"Q" + struct.pack("!i", 4 + len(q)) + q)
        return self._until_ready()

    def close(self):
        try:
            self.s.sendall(b"X" + struct.pack("!i", 4))
        except OSError:
            pass
        try:
            self.s.close()
        except OSError:
            pass


# ------------------------------------------------------------------ cluster status
def http_json(node, path, timeout=1.5):
    with urllib.request.urlopen(f"http://127.0.0.1:{HTTP[node]}{path}", timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def node_up(node):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{HTTP[node]}/health?ready=1", timeout=1.0) as r:
            return "ready" if r.status == 200 else "up"
    except urllib.error.HTTPError:
        return "up"            # process answers but is not ready (e.g. draining, or cluster not initialised)
    except Exception:
        return "down"


def cluster_status():
    state = os.path.join(os.environ.get("MM_LAB_HOME", os.path.expanduser("~/.mm-lab")), "crdb3")
    nodes = []
    for n in (1, 2, 3):
        nodes.append({"n": n, "sql": PORTS[n], "http": HTTP[n], "proc": node_up(n), "node_id": None, "liveness": None,
                      "replicas": None, "leaseholders": None, "unavailable": None, "underreplicated": None})
    view_from, ranges = None, {"unavailable": None, "underreplicated": None}
    for n in (1, 2, 3):
        if nodes[n - 1]["proc"] == "down":
            continue
        try:
            d = http_json(n, "/_status/nodes")
        except Exception:
            continue
        view_from = n
        live = d.get("livenessByNodeId") or {}
        tot_u = tot_ur = 0
        for nd in d.get("nodes", []):
            addr = (nd.get("desc", {}).get("address") or {}).get("addressField", "")
            port = int(addr.rsplit(":", 1)[-1]) if ":" in addr else 0
            card = next((x for x in nodes if x["sql"] == port), None)
            if not card:
                continue
            nid = nd["desc"]["nodeId"]
            lv = LIVENESS.get(live.get(str(nid), 0), "unknown")
            m = {}
            for s in nd.get("storeStatuses", []):
                for k, v in (s.get("metrics") or {}).items():
                    m[k] = m.get(k, 0) + v
            card.update(node_id=nid, liveness=lv, replicas=int(m.get("replicas", 0)), leaseholders=int(m.get("replicas.leaseholders", 0)),
                        unavailable=int(m.get("ranges.unavailable", 0)), underreplicated=int(m.get("ranges.underreplicated", 0)))
            if lv == "live":      # range health is reported by each range's leaseholder; a dead node's numbers are stale
                tot_u += card["unavailable"]
                tot_ur += card["underreplicated"]
            else:
                card["stale"] = True
        ranges = {"unavailable": tot_u, "underreplicated": tot_ur}
        break
    total = RANGE_CACHE["n"] if time.time() - RANGE_CACHE["t"] < 15 else None
    if view_from and total is None:
        try:
            c = PG("127.0.0.1", PORTS[view_from], timeout=2)
            try:
                total = int(c.query("SELECT count(*) FROM [SHOW CLUSTER RANGES]")[0][0])
                RANGE_CACHE.update(n=total, t=time.time())
            finally:
                c.close()
        except Exception:
            total = None
    lease = None
    if view_from:
        if time.time() - LEASE_CACHE["t"] < 5:
            lease = LEASE_CACHE["n"]
        else:
            try:
                c = PG("127.0.0.1", PORTS[view_from], timeout=2)
                try:
                    r = c.query("SELECT lease_holder FROM [SHOW RANGES FROM TABLE resilience.probe WITH DETAILS] LIMIT 1")
                    nid = int(r[0][0]) if r and r[0][0] else None
                    lease = next((x["n"] for x in nodes if x["node_id"] == nid), None)
                finally:
                    c.close()
            except Exception:
                lease = None
            LEASE_CACHE.update(n=lease, t=time.time())
    return {"nodes": nodes, "view_from": view_from, "probe_leaseholder": lease, "ranges": dict(ranges, total=total),
            "initialized": os.path.exists(os.path.join(state, ".initialized")), "store": state,
            "live": sum(1 for x in nodes if x["proc"] != "down")}


# ------------------------------------------------------------------ probe
def _bucket(sec):
    b = BUCKETS.get(sec)
    if b is None:
        b = BUCKETS[sec] = {"ok": 0, "err": 0, "fo": 0, "lat": [], "gw": {}}
        for k in [k for k in BUCKETS if k < sec - KEEP]:
            del BUCKETS[k]
    return b


def _record(ok, ms=None, node=None, failover=False, msg=None):
    now = time.time()
    with LOCK:
        b = _bucket(int(now))
        if ok:
            b["ok"] += 1
            b["lat"].append(ms)
            b["gw"][node] = b["gw"].get(node, 0) + 1
        else:
            b["err"] += 1
            ERRS.append({"t": now, "node": node, "msg": (msg or "")[:200]})
            del ERRS[:-20]
        if failover:
            b["fo"] += 1


def _event(kind, node, label):
    with LOCK:
        EVENTS.append({"t": time.time(), "kind": kind, "node": node, "label": label})
        del EVENTS[:-100]


def _ensure_schema():
    last = None
    for n in (1, 2, 3):
        try:
            c = PG("127.0.0.1", PORTS[n], timeout=10)
            try:
                c.query("CREATE DATABASE IF NOT EXISTS resilience")
                c.query("CREATE TABLE IF NOT EXISTS resilience.probe (id UUID PRIMARY KEY, gateway INT NOT NULL, "
                        "worker INT NOT NULL, ts TIMESTAMPTZ NOT NULL DEFAULT now(), payload STRING) "
                        "WITH (ttl_expire_after = '1 hour')")
                return
            finally:
                c.close()
        except Exception as e:
            last = e
    raise ValueError(f"cluster not reachable on 26401-26403 ({last}); start it first")


def _worker(wid, stop):
    order = [1 + (wid + i) % 3 for i in range(3)]   # workers start spread over the nodes, like a load balancer
    node, conn = None, None
    interval = WORKERS / RATE
    nxt = time.time()

    def connect():
        nonlocal node, conn
        for cand in ([node] if node else []) + [x for x in order if x != node]:
            try:
                conn = PG("127.0.0.1", PORTS[cand], db="resilience", timeout=10)
                node = cand
                return True
            except Exception:
                continue
        conn = None
        return False

    last_home_try = time.time()
    while not stop.is_set():
        nxt += interval
        if conn is not None and node != order[0] and time.time() - last_home_try > 10:
            last_home_try = time.time()      # like a pool recycling connections: go back to the home node once it is up
            try:
                c2 = PG("127.0.0.1", PORTS[order[0]], db="resilience", timeout=2)
                c2.query("SELECT 1")
                conn.close()
                conn, node = c2, order[0]
            except Exception:
                pass
        if conn is None and not connect():
            _record(False, node=None, msg="no node accepts connections")
        else:
            failover, attempts = False, 0
            while attempts < 2 and not stop.is_set():
                attempts += 1
                rid = str(uuid.uuid4())
                t0 = time.perf_counter()
                try:
                    rows = conn.query(f"BEGIN; INSERT INTO probe (id, gateway, worker, payload) VALUES ('{rid}', {node}, {wid}, 'x'); "
                                      f"SELECT id FROM probe WHERE id = '{rid}'; COMMIT")
                    if not rows or rows[0][0] != rid:
                        raise PGError("read-after-write returned no row")
                    _record(True, (time.perf_counter() - t0) * 1000, node, failover)
                    break
                except PGError as e:     # SQL-level error: the connection still works
                    try:
                        conn.query("ROLLBACK")
                    except Exception:
                        pass
                    if e.code == "40001" and attempts < 2:   # serialization retry, the normal CockroachDB client loop
                        continue
                    _record(False, node=node, msg=f"{e.code} {e}")
                    break
                except (OSError, ConnectionError) as e:   # node gone / timed out: reconnect elsewhere and retry once
                    old = node
                    try:
                        conn.close()
                    except Exception:
                        pass
                    conn = None
                    order_ = [x for x in order if x != old] + [old]
                    node = None
                    for cand in order_:
                        try:
                            conn = PG("127.0.0.1", PORTS[cand], db="resilience", timeout=10)
                            node = cand
                            break
                        except Exception:
                            continue
                    if conn is None or attempts >= 2:
                        _record(False, node=old, msg=f"n{old}: {type(e).__name__}: {e}")
                        break
                    failover = True
        with LOCK:
            PROBE["conns"][wid] = node if conn else None
        delay = nxt - time.time()
        if delay > 0:
            stop.wait(delay)
        else:
            nxt = time.time()       # fell behind (stall): don't burst to catch up
    if conn:
        conn.close()
    with LOCK:
        PROBE["conns"].pop(wid, None)


def probe_start():
    with LOCK:
        if PROBE["running"]:
            return
    _ensure_schema()
    stop = threading.Event()
    ths = [threading.Thread(target=_worker, args=(i, stop), daemon=True, name=f"resilience-probe-{i}") for i in range(WORKERS)]
    with LOCK:
        PROBE.update(running=True, started=time.time(), stop=stop, threads=ths)
    for t in ths:
        t.start()
    _event("probe", None, "probe started")


def probe_stop():
    with LOCK:
        if not PROBE["running"]:
            return
        stop = PROBE["stop"]
        PROBE.update(running=False, stop=None)
    stop.set()
    _event("probe", None, "probe stopped")


def series(window):
    now = int(time.time())
    out = []
    with LOCK:
        for s in range(now - window, now):          # the current second is still filling up
            b = BUCKETS.get(s)
            if not b:
                out.append([s, 0, 0, 0, None, None, {}])
                continue
            lat = sorted(b["lat"])
            p = (lambda q: round(lat[min(len(lat) - 1, int(q * len(lat)))], 1)) if lat else (lambda q: None)
            out.append([s, b["ok"], b["err"], b["fo"], p(0.5), p(0.99), dict(b["gw"])])
        tot = {"ok": sum(b["ok"] for b in BUCKETS.values()), "err": sum(b["err"] for b in BUCKETS.values()),
               "fo": sum(b["fo"] for b in BUCKETS.values())}
        ev = [e for e in EVENTS if e["t"] >= now - window]
        errs = list(ERRS[-8:])
        probe = {"running": PROBE["running"], "started": PROBE["started"], "rate": RATE, "workers": WORKERS,
                 "conns": dict(PROBE["conns"])}
    return {"now": now, "points": out, "events": ev, "totals": tot, "errors": errs, "probe": probe}


# ------------------------------------------------------------------ attached migration task
def task_targets_here(name):
    try:
        tgt = SRV.env_display(SRV.ws_of(name)).get("target", "")
    except Exception:
        return None
    u = urllib.parse.urlparse(tgt)
    if u.hostname in ("localhost", "127.0.0.1", "::1") and u.port in PORTS.values():
        return {"port": u.port, "db": u.path.lstrip("/") or "defaultdb"}
    return None


def attachable(user):
    out = []
    for name in sorted(SRV.jload("tasks.json", {})):
        if SRV.can_see(user, name) and os.path.isdir(os.path.join(SRV.WORKSPACES, name)):
            t = task_targets_here(name)
            if t:
                out.append(dict(t, name=name))
    return out


def task_progress(user, name):
    if not SRV.can_see(user, name):
        raise ValueError("no such task")
    tg = task_targets_here(name)
    if not tg:
        raise ValueError("this task's target is not the 3-node demo cluster")
    t = SRV.read_task(name)
    out = {"name": name, "db": tg["db"], "phases": [{"label": p["label"], "status": p["status"]} for p in t["phases"]],
           "next": (t.get("next") or {}).get("label"), "job": t.get("job"), "tables": None}
    db = tg["db"].replace('"', "")
    for n in (1, 2, 3):            # row counts on the target, through any live node
        try:
            c = PG("127.0.0.1", PORTS[n], db=db, timeout=3)
            try:
                rows = c.query("SELECT table_name, estimated_row_count FROM [SHOW TABLES] WHERE type = 'table' ORDER BY 1")
                out["tables"] = [{"table": r[0], "rows": int(r[1] or 0)} for r in rows][:40]
                out["via"] = n
            finally:
                c.close()
            break
        except Exception as e:
            out["tables_error"] = str(e)[:200]
    return out


# ------------------------------------------------------------------ actions (cluster.sh)
def run_action(args, label, kind=None, node=None):
    with LOCK:
        if ACTION["busy"]:
            raise ValueError(f"busy: {ACTION['busy']}")
        ACTION.update(busy=label, out="", rc=None, t=time.time())
    if kind and kind != "start-node" and kind != "cluster-start":
        _event(kind, node, label)       # failures are marked when they happen; starts once the node serves SQL

    def go():
        try:
            r = subprocess.run(["bash", cluster_sh()] + args, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
            out, rc = (r.stdout + r.stderr).strip(), r.returncode
        except Exception as e:
            out, rc = f"{type(e).__name__}: {e}", 1
        with LOCK:
            ACTION.update(busy=None, out=out[-3000:], rc=rc)
        if kind == "start-node" and rc == 0:
            _event("node-back", node, f"n{node} back, serving SQL")
        elif kind == "cluster-start" and rc == 0:
            _event("node-back", None, "cluster started")
    threading.Thread(target=go, daemon=True).start()


# ------------------------------------------------------------------ routes
def _admin(user):
    return SRV.is_admin(user)


def h_status(h, user, m, q):
    if not _admin(user):
        return 403, {"error": "admin only"}
    window = max(60, min(KEEP, int((q.get("window") or ["300"])[0])))
    body = {"cluster": cluster_status(), "action": dict(ACTION), **series(window)}
    task = (q.get("task") or [""])[0]
    if task:
        try:
            body["task"] = task_progress(user, task)
        except Exception as e:
            body["task"] = {"name": task, "error": str(e)[:300]}
    return 200, body


def h_cluster(h, user, m, q):
    if not _admin(user):
        return 403, {"error": "admin only"}
    act = m.group(1)
    if act in ("stop", "reset"):
        probe_stop()
    run_action([act], {"start": "starting the cluster", "stop": "stopping the cluster", "reset": "deleting the cluster"}[act],
               kind="cluster-start" if act == "start" else "cluster", node=None)
    return 200, {"ok": True}


def h_node(h, user, m, q):
    if not _admin(user):
        return 403, {"error": "admin only"}
    n, act = int(m.group(1)), m.group(2)
    label = {"kill": f"n{n} crashed (kill -9)", "stop": f"n{n} stopped (graceful drain)", "start": f"n{n} starting"}[act]
    run_action([{"kill": "kill-node", "stop": "stop-node", "start": "start-node"}[act], str(n)], label,
               kind={"kill": "kill", "stop": "stop-node", "start": "start-node"}[act], node=n)
    return 200, {"ok": True}


def h_probe(h, user, m, q):
    if not _admin(user):
        return 403, {"error": "admin only"}
    if m.group(1) == "start":
        probe_start()
    elif m.group(1) == "stop":
        probe_stop()
    else:
        with LOCK:
            BUCKETS.clear()
            EVENTS.clear()
            ERRS.clear()
    return 200, {"ok": True}


def h_tasks(h, user, m, q):
    if not _admin(user):
        return 403, {"error": "admin only"}
    return 200, {"tasks": attachable(user)}


ROUTES = [
    ("GET", r"^/api/x/resilience/status$", h_status),
    ("POST", r"^/api/x/resilience/cluster/(start|stop|reset)$", h_cluster),
    ("POST", r"^/api/x/resilience/node/([123])/(kill|stop|start)$", h_node),
    ("POST", r"^/api/x/resilience/probe/(start|stop|clear)$", h_probe),
    ("GET", r"^/api/x/resilience/tasks$", h_tasks),
]

"""Live view of a migration: the cut-over step strip with its write-freeze clock, full-load throughput per table,
and replication progress sampled every 10 s into WORKSPACES/<task>/x-live/metrics.jsonl."""
import glob
import json
import os
import re
import threading
import time
import urllib.request

SRV = None
SAMPLE_EVERY = 10            # seconds between replication samples
METRICS_CAP = 1_000_000      # bytes; the file is trimmed to its newest ~60% when it grows past this
ANSI = re.compile(r"\x1b\[[0-9;]*m")
STEPS = [("freeze", "Freeze writes"), ("drain", "Drain replication"), ("reload", "Reload tables"), ("daterepair", "DATE repair"),
         ("verify", "Final verify"), ("fks", "FKs & sequences"), ("switch", "Switch the app"), ("app", "App proof")]
_LOAD_CACHE = {}             # log path -> (mtime, size, parsed)
_LOCK = threading.Lock()


def init(srv):
    global SRV
    SRV = srv
    threading.Thread(target=_sampler, name="mmx-live-sampler", daemon=True).start()


# ------------------------------------------------------------------ helpers
def _state(ws):
    try:
        return json.load(open(os.path.join(ws, "mm-state.json")))
    except (OSError, ValueError):
        return {}


def _task_ws(user, name):
    ws = SRV.ws_of(name)                      # validates the name
    if not SRV.can_see(user, name) or not os.path.isdir(ws):
        return None
    return ws


def _ts_of(path):
    """Epoch from a log name such as cutover-20261102-104150.log or console-20261029-132221-cutover.log."""
    m = re.search(r"(\d{8}-\d{6})", os.path.basename(path))
    if not m:
        return os.path.getmtime(path)
    try:
        return time.mktime(time.strptime(m.group(1), "%Y%m%d-%H%M%S"))
    except ValueError:
        return os.path.getmtime(path)


def _state_ts(s):
    try:
        return time.mktime(time.strptime(s, "%Y%m%d-%H%M%S"))
    except (TypeError, ValueError):
        return None


def _num(s):
    try:
        return int(str(s).replace(",", ""))
    except ValueError:
        return None


# ------------------------------------------------------------------ replication sampler
def _metrics(port):
    try:
        txt = urllib.request.urlopen(f"http://localhost:{int(port)}/_/varz", timeout=3).read().decode(errors="replace")
    except Exception:
        return None
    m = {}
    for line in txt.splitlines():
        if line and not line.startswith("#"):
            k, _, v = line.rpartition(" ")
            m[k] = v
    return m


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def _reading(port):
    """Same counters as `mm replicate status` (repl_progress), plus what's received but not yet applied."""
    m = _metrics(port)
    if not m:
        return {"t": round(time.time(), 1), "up": False}
    applied = sum(_f(v) for k, v in m.items() if k.startswith("core_sweep_mutations_applied_total"))
    inflight = _f(m.get("oraclelogminer_num_inflight_transactions_in_memory"))
    received = {}
    for k, v in m.items():
        if k.startswith("core_receive_batch_mutations_total"):
            t = re.search(r'table="([^"]+)"', k)
            received[t.group(1) if t else "?"] = received.get(t.group(1) if t else "?", 0) + int(_f(v))
    rec = {"t": round(time.time(), 1), "up": True, "applied": int(applied), "inflight": int(inflight),
           "received": sum(received.values()), "by_table": received}
    # freshness and lag: when the last apply sweep succeeded, and Replicator's source-lag histogram (cumulative sum/count;
    # the route turns two samples into the average lag of the changes seen in between)
    sweep = [_f(v) for k, v in m.items() if k.startswith("core_sweep_success_timestamp_seconds")]
    if sweep and max(sweep) > 0:
        rec["sweep_age_s"] = round(max(0.0, time.time() - max(sweep)), 1)
    ls = sum(_f(v) for k, v in m.items() if k.startswith("oraclelogminer_source_lag_from_row_modification_seconds_sum"))
    lc = sum(_f(v) for k, v in m.items() if k.startswith("oraclelogminer_source_lag_from_row_modification_seconds_count"))
    if lc:
        rec["lag_sum"], rec["lag_count"] = round(ls, 3), int(lc)
    rec["errors"] = int(sum(_f(v) for k, v in m.items() if k.startswith("apply_errors_total")))
    return rec


def _append(ws, rec):
    d = os.path.join(ws, "x-live")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "metrics.jsonl")
    with _LOCK:
        with open(p, "a") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")
        if os.path.getsize(p) > METRICS_CAP:
            lines = open(p).read().splitlines()
            keep = lines[-max(1, int(len(lines) * 0.6)):]
            tmp = p + ".tmp"
            with open(tmp, "w") as f:
                f.write("\n".join(keep) + "\n")
            os.replace(tmp, p)


def sample_once():
    root = SRV.WORKSPACES
    n = 0
    if not os.path.isdir(root):
        return 0
    for name in sorted(os.listdir(root)):
        ws = os.path.join(root, name)
        st = _state(ws)
        if not st.get("replicating") or not st.get("metrics_port"):
            continue
        try:
            rec = _reading(st["metrics_port"])
            rec["port"] = st["metrics_port"]
            _append(ws, rec)
            n += 1
        except Exception as e:   # one bad workspace must not stop the others
            print(f"live sampler: {name}: {e}")
    return n


def _sampler():
    while True:
        try:
            sample_once()
        except Exception as e:
            print(f"live sampler: {e}")
        time.sleep(SAMPLE_EVERY)


def _series(ws, since=0.0, limit=720):
    p = os.path.join(ws, "x-live", "metrics.jsonl")
    pts = []
    if os.path.exists(p):
        with _LOCK:
            lines = open(p, errors="replace").read().splitlines()
        for l in lines:
            try:
                r = json.loads(l)
            except ValueError:
                continue
            if r.get("t", 0) > since:
                r.pop("by_table", None)
                pts.append(r)
    if len(pts) > limit:                       # keep the shape: every k-th point plus the newest
        k = -(-len(pts) // limit)
        last = pts[-1]
        pts = pts[::k]
        if pts[-1] is not last:
            pts.append(last)
    return pts


def repl_route(h, user, m, q):
    ws = _task_ws(user, m.group(1))
    if not ws:
        return 404, {"error": "no such task"}
    st = _state(ws)
    hours = min(48.0, max(0.1, _f((q.get("hours") or ["6"])[0]) or 6))
    pts = _series(ws, since=time.time() - hours * 3600)
    cur = None
    if st.get("replicating") and st.get("metrics_port"):
        cur = _reading(st["metrics_port"])
    last_up = next((p for p in reversed(pts) if p.get("up")), None)
    rate = None
    ups = [p for p in pts if p.get("up")]
    if len(ups) >= 2 and ups[-1]["t"] > ups[-2]["t"]:
        rate = round(max(0, ups[-1]["applied"] - ups[-2]["applied"]) / (ups[-1]["t"] - ups[-2]["t"]), 2)
    src = cur if cur and cur.get("up") else last_up
    lag = None                                   # average source lag of the changes applied between the last two samples
    if len(ups) >= 2 and ups[-1].get("lag_count", 0) > ups[-2].get("lag_count", 0):
        lag = round((ups[-1]["lag_sum"] - ups[-2].get("lag_sum", 0)) / (ups[-1]["lag_count"] - ups[-2].get("lag_count", 0)), 1)
    return 200, {"path": st.get("path"), "replicating": bool(st.get("replicating")), "port": st.get("metrics_port"),
                 "now": time.time(), "every": SAMPLE_EVERY, "points": pts, "current": cur, "rate_per_s": rate, "lag_s": lag,
                 "by_table": (src or {}).get("by_table") or {},
                 "pending": max(0, src["received"] - src["applied"]) if src and src.get("up") else None}


# ------------------------------------------------------------------ full load
def _parse_load_log(path):
    st_ = os.stat(path)
    c = _LOAD_CACHE.get(path)
    if c and c[0] == st_.st_mtime and c[1] == st_.st_size:
        return c[2]
    tables, run = {}, 0
    with open(path, errors="replace") as f:
        for line in f:
            if not line.startswith("{") or ('"fetch.table.complete"' not in line and "data extraction from source complete" not in line
                                            and '"fetch.start"' not in line):
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if e.get("event_name") == "fetch.start":
                run += 1
                continue
            t = (e.get("table_name") or e.get("table") or "").split(".")[-1].strip('"')
            if not t:
                continue
            r = tables.setdefault(t, {"table": t, "pass": run})
            if e.get("event_name") == "fetch.table.complete":
                r.update(rows=e.get("rows"), ms=e.get("duration_ms"), ok=e.get("success", True), at=e.get("datetime"))
            else:
                r.setdefault("rows", e.get("num_rows"))
                r["export_ms"] = e.get("export_duration_ms")
    out = []
    for r in tables.values():
        ms = r.get("ms") or r.get("export_ms") or 0
        rows = r.get("rows") or 0
        out.append({"table": r["table"], "rows": rows, "seconds": round(ms / 1000, 2) if ms else None,
                    "rows_per_s": round(rows / (ms / 1000)) if ms else None, "ok": r.get("ok", True), "source": "MOLT Fetch"})
    _LOAD_CACHE[path] = (st_.st_mtime, st_.st_size, out)
    return out


def load_route(h, user, m, q):
    ws = _task_ws(user, m.group(1))
    if not ws:
        return 404, {"error": "no such task"}
    st = _state(ws)
    L = st.get("load") or {}
    logs = sorted(glob.glob(os.path.join(ws, "logs", "load-*.log")), key=_ts_of)
    tables = _parse_load_log(logs[-1]) if logs else []
    seen = {t["table"] for t in tables}
    for p in L.get("passes") or []:             # side-loads (object types) aren't MOLT Fetch: take them from the state
        if p.get("name", "").startswith("side-load"):
            for t in p.get("tables") or []:
                if t not in seen and p.get("rows") is not None:
                    secs = p.get("seconds") or 0
                    tables.append({"table": t, "rows": p["rows"], "seconds": secs, "rows_per_s": round(p["rows"] / secs) if secs else None,
                                   "ok": p.get("ok", True), "source": "side-load"})
    tables.sort(key=lambda r: -(r["rows"] or 0))
    rows, secs = L.get("rows"), L.get("seconds")
    if rows is None and tables:
        rows = sum(t["rows"] or 0 for t in tables)
    job = SRV.current_job(os.path.basename(ws))
    return 200, {"tables": tables, "rows": rows, "seconds": secs, "rows_per_s": round(rows / secs) if rows and secs else None,
                 "mbps": st.get("measured_rate_mbps"), "finished": L.get("finished"),
                 "passes": [{k: p.get(k) for k in ("name", "rows", "seconds", "ok")} for p in L.get("passes") or []],
                 "log": os.path.basename(logs[-1]) if logs else None,
                 "running": bool(job and job["status"] == "running" and job["cmd"].split()[1:2] in (["load"], ["auto"]))}


# ------------------------------------------------------------------ cut-over
def _new_result(path):
    return {"steps": {k: {"key": k, "label": l, "seen": False, "detail": ""} for k, l in STEPS}, "order": [], "path": path,
            "numbers": {}, "error": None, "freeze_minutes": None, "failed": False}


def _see(r, key, detail=None):
    s = r["steps"][key]
    if not s["seen"]:
        s["seen"] = True
        r["order"].append(key)
    if detail:
        s["detail"] = detail


def parse_human(text, r):
    """Lines printed by bin/mm cmd_cutover (the console job log)."""
    cur = None
    nb = r["numbers"]
    for raw in text.splitlines():
        if raw.startswith("{"):
            continue
        l = ANSI.sub("", raw).rstrip()
        s = l.strip()
        if re.match(r"^1\. Has the application stopped writing", s):
            _see(r, "freeze", "writes frozen" if "[auto-yes]" in s or "[y/N]" not in s else "waiting for confirmation"); cur = "freeze"
        elif s.startswith("==> 2. Drain replication"):
            _see(r, "drain", "waiting for in-flight transactions"); cur = "drain"
        elif s.startswith("==> 2b. Reload") or s.startswith("==> 2c. Reload"):
            _see(r, "reload"); cur = "reload"
            m = re.search(r"2b\. Reload tables without a primary key[^:]*: (.*)$", s)
            tl = [x.strip() for x in m.group(1).split(",")] if m else []
            m2 = re.search(r"2c\. Reload (\S+)", s)
            if m2:
                tl.append(m2.group(1))
            nb.setdefault("reloaded_tables", [])
            nb["reloaded_tables"] += [t for t in tl if t and t not in nb["reloaded_tables"]]
            r["steps"]["reload"]["detail"] = ", ".join(nb["reloaded_tables"])
        elif s.startswith("==> 2d. DATE repair"):
            _see(r, "daterepair", "restoring the time of day"); cur = "daterepair"
        elif s.startswith("==> 3. Final verify"):
            _see(r, "verify", "comparing every table"); cur = "verify"
        elif s.startswith("==> 4. Foreign keys and sequences"):
            m = re.search(r"\((\d+) statements\)", s)
            if m:
                nb["fk_statements"] = int(m.group(1))
            _see(r, "fks", f"{m.group(1)} statements" if m else ""); cur = "fks"
        elif "sequences set from live Oracle values" in s:
            _see(r, "fks", "sequences set from live Oracle values"); cur = "fks"
        elif s.startswith("==> 5. Switch the application"):
            m = re.search(r"Write freeze so far: ([\d.]+) min", s)
            if m:
                r["freeze_minutes"] = float(m.group(1))
            t = re.search(r"\(([^)]*)\)", s)
            _see(r, "switch", f"point the app at CockroachDB ({t.group(1)})" if t else "point the app at CockroachDB"); cur = "switch"
        elif s.startswith("==> 6. Application"):
            _see(r, "app", "proving the app's statements on both databases"); cur = "app"
        elif s.startswith("error:"):
            r["error"] = s[6:].strip(); r["failed"] = True
        elif "the switch is blocked" in s:
            r["error"] = s.lstrip("✗ ").strip(); r["failed"] = True
        else:
            m = re.search(r"drained: ([\d,]+) changes applied", s)
            if m:
                nb["drained"] = _num(m.group(1))
                eq = re.search(r"equal on (\d+) replicated tables", s)
                r["steps"]["drain"]["detail"] = f"{m.group(1)} changes applied" + (f"; {eq.group(1)} tables equal" if eq else "")
                continue
            if cur == "reload":
                m = re.search(r"([\d,]+) rows in ([\d.]+)s", s)
                if m:
                    nb["reloaded_rows"] = nb.get("reloaded_rows", 0) + _num(m.group(1))
            elif cur == "daterepair":
                m = re.search(r"(\S+): ([\d,]+) row\(s\) restored", s)
                if m:
                    nb["repaired_rows"] = nb.get("repaired_rows", 0) + _num(m.group(2))
                    r["steps"]["daterepair"]["detail"] = f"{nb['repaired_rows']:,} rows restored"
            elif cur == "verify":
                m = re.match(r"^([✓✗]) (\S+)\s+([\d,]+)/([\d,]+)\s+missing", s)
                if m:
                    nb["tables_total"] = nb.get("tables_total", 0) + 1
                    nb["tables_matched"] = nb.get("tables_matched", 0) + (m.group(1) == "✓")
                    r["steps"]["verify"]["detail"] = f"{nb['tables_matched']}/{nb['tables_total']} tables match"
            elif cur == "fks" and s.startswith("✓ applied"):
                r["steps"]["fks"]["detail"] = (f"{nb['fk_statements']} statements applied" if nb.get("fk_statements") else "applied")
    return r


def parse_commands(path, ws, st, r, t0):
    """A cut-over run from the command line keeps only its tools' output (logs/cutover-*.log): rebuild the steps from
    the commands it ran and the results mm saved in mm-state.json."""
    nb = r["numbers"]
    _see(r, "freeze", "writes frozen")
    if st.get("path") == "online" and st.get("metrics_port"):
        _see(r, "drain", "replication drained and stopped (count not in this log)")
    with open(path, errors="replace") as f:
        for line in f:
            if not line.startswith("### "):
                continue
            if line.startswith("### molt fetch") and "--table-filter" in line:
                m = re.search(r"--table-filter (\S+)", line)
                tl = m.group(1).split("|") if m else []
                _see(r, "reload")
                nb.setdefault("reloaded_tables", [])
                nb["reloaded_tables"] += [t for t in tl if t not in nb["reloaded_tables"]]
            m = re.search(r"/logs/sideload-([a-z0-9_$#]+)\.sql", line)
            if m:
                _see(r, "reload")
                nb.setdefault("reloaded_tables", [])
                if m.group(1).upper() not in nb["reloaded_tables"]:
                    nb["reloaded_tables"].append(m.group(1).upper())
            if re.search(r"/logs/daterepair-[a-z0-9_$#]+\.sql", line):
                _see(r, "daterepair")
            if "finalize-cutover.sql" in line:
                _see(r, "fks")
    if nb.get("reloaded_tables"):
        r["steps"]["reload"]["detail"] = ", ".join(nb["reloaded_tables"])
    if r["steps"]["daterepair"]["seen"] and st.get("date_repair"):
        nb["repaired_rows"] = sum(x.get("rows") or 0 for x in st["date_repair"])
        r["steps"]["daterepair"]["detail"] = f"{nb['repaired_rows']:,} rows restored"
    V = st.get("verify") or {}
    vt = _state_ts(V.get("at"))
    if V and vt and vt >= t0 - 5:
        _see(r, "verify", V.get("summary", ""))
        tbl = V.get("tables") or []
        nb["tables_total"] = len(tbl)
        nb["tables_matched"] = sum(1 for x in tbl if not (x.get("missing") or x.get("mismatch") or x.get("extra")))
        if not V.get("ok"):
            r["failed"] = True; r["error"] = "final verify found differences: the switch is blocked"
    if r["steps"]["fks"]["seen"] and st.get("finalize_deferred"):
        nb["fk_statements"] = len(st["finalize_deferred"])
        r["steps"]["fks"]["detail"] = f"{nb['fk_statements']} statements applied"
    C = st.get("cutover") or {}
    ct = _state_ts(C.get("at"))
    if C and ct and ct >= t0 - 5:
        r["freeze_minutes"] = C.get("freeze_minutes")
        _see(r, "switch", "point the app at CockroachDB")
    elif not r["failed"]:
        r["failed"] = True; r["error"] = r["error"] or "this cut-over run didn't reach the switch"
    return r


def _finish(r, running, ok):
    """Statuses from what the log shows: earlier steps done, the newest one running (or failed), the rest pending."""
    keys = [k for k, _ in STEPS]
    last = max((keys.index(k) for k in r["order"]), default=-1)
    online = r["path"] == "online"
    out = []
    for i, k in enumerate(keys):
        s = r["steps"][k]
        if s["seen"]:
            if i < last or k == "switch":       # the switch is an instruction to a person: done once printed
                st_ = "done"
            elif running:
                st_ = "running"
            else:
                st_ = "failed" if r["failed"] or not ok else "done"
        elif i < last:
            st_ = "skipped"
            s["detail"] = s["detail"] or ("not needed" if online or k not in ("drain", "reload", "daterepair") else "offline path: not needed")
        else:
            st_ = "pending" if running or r["failed"] or not ok else "skipped"
            if st_ == "skipped":
                s["detail"] = s["detail"] or "not needed"
        out.append({"key": k, "label": s["label"], "status": st_, "detail": s["detail"]})
    return out


def _log_text(path, cap=4_000_000):
    with open(path, errors="replace") as f:
        f.seek(max(0, os.path.getsize(path) - cap))
        return f.read()


def cutover_route(h, user, m, q):
    name = m.group(1)
    ws = _task_ws(user, name)
    if not ws:
        return 404, {"error": "no such task"}
    st = _state(ws)
    r = _new_result(st.get("path"))
    job = SRV.current_job(name)
    jlog = None
    if job and job["cmd"].split()[1:2] == ["cutover"]:
        with SRV.LOCK:
            jlog = (SRV.JOBS.get(job["id"]) or {}).get("log")
    now = time.time()
    res = {"task": name, "now": now, "path": st.get("path")}
    if job and jlog and os.path.exists(jlog) or job and job["status"] == "queued" and job["cmd"].split()[1:2] == ["cutover"]:
        running = job["status"] in ("running", "queued")
        if jlog and os.path.exists(jlog):
            parse_human(_log_text(jlog), r)
        started, ended = job["started"], job["ended"]
        ok = job["status"] == "succeeded"
        res.update(source="job", status=job["status"], log=os.path.basename(jlog or ""))
    else:
        logs = os.path.join(ws, "logs")
        human = []
        for p in sorted(glob.glob(os.path.join(logs, "console-*-cutover.log")), key=_ts_of):
            txt = _log_text(p)
            if re.search(r"1\. Has the application stopped writing.*\[auto-yes\]", ANSI.sub("", txt)):
                human.append((p, txt))
        cmds = sorted(glob.glob(os.path.join(logs, "cutover-*.log")), key=_ts_of)
        if not human and not cmds:
            res.update(source=None)
            return 200, res
        use_cmd = cmds and (not human or _ts_of(cmds[-1]) > _ts_of(human[-1][0]) + 120)
        running = False
        if use_cmd:
            p = cmds[-1]
            started = _ts_of(p)
            parse_commands(p, ws, st, r, started)
            res.update(source="commands")
        else:
            p, txt = human[-1]
            started = _ts_of(p)
            parse_human(txt, r)
            if not r["steps"]["switch"]["seen"] and not r["failed"]:
                r["failed"] = True; r["error"] = r["error"] or "the run stopped before the switch"
            res.update(source="log")
        ended = os.path.getmtime(p)
        ok = not r["failed"] and r["steps"]["switch"]["seen"]
        res.update(status="succeeded" if ok else "failed", log=os.path.basename(p))
    if r["freeze_minutes"] is None and not running:
        C = st.get("cutover") or {}
        ct = _state_ts(C.get("at"))
        if C.get("freeze_minutes") is not None and ct and ct >= started - 5:
            r["freeze_minutes"] = C["freeze_minutes"]
    steps = _finish(r, running, ok)
    if r["failed"] and not running and not any(s["status"] == "failed" for s in steps):
        nxt = next((s for s in steps if s["status"] == "pending"), None)
        if nxt:
            nxt["status"] = "failed"
    res.update(running=running, started=started, ended=ended, steps=steps, numbers=r["numbers"], error=r["error"],
               freeze_minutes=r["freeze_minutes"], frozen_live=running and r["freeze_minutes"] is None)
    return 200, res


ROUTES = [("GET", r"^/api/x/live/cutover/([a-z0-9-]+)$", cutover_route),
          ("GET", r"^/api/x/live/load/([a-z0-9-]+)$", load_route),
          ("GET", r"^/api/x/live/repl/([a-z0-9-]+)$", repl_route)]

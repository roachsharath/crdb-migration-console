"""Failback: after cut-over, keep the original Oracle schema in step with CockroachDB so the application can switch back.

The work is `mm failback plan|start|status|repair|stop` (bin/mm): a CockroachDB changefeed per task sends every change
to MOLT Replicator (`replicator start`, in the toolbox container), which applies it to Oracle. This file only exposes
those steps to the console, as jobs of the task (SRV.start_job), plus a read-only status call.
"""
import glob
import os
import subprocess
import sys

SRV = None


def init(srv):
    global SRV
    SRV = srv


ACTIONS = {"plan": ["failback", "plan"], "start": ["failback", "start"], "repair": ["failback", "repair"],
           "stop": ["failback", "stop"], "stop-now": ["failback", "stop", "--no-drain"]}


def _state(name):
    import json
    p = os.path.join(SRV.ws_of(name), "mm-state.json")
    return json.load(open(p)) if os.path.exists(p) else {}


def _env(ws):
    # like the console's own steps: connections only from the task's .mm.env, never from the console's environment
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT", "MM_FAILBACK"))}
    env.update(MM_WORKSPACE=ws, PYTHONUNBUFFERED="1")
    return env


def _log_tail(ws, n=60):
    logs = sorted(glob.glob(os.path.join(ws, "logs", "console-*-failback.log")), key=os.path.getmtime)
    if not logs:
        return None, ""
    with open(logs[-1], errors="replace") as f:
        lines = f.read().splitlines()[-n:]
    return os.path.basename(logs[-1]), SRV.ANSI.sub("", "\n".join(lines))


def _check(user, name):
    SRV.ws_of(name)                      # validates the name
    if not SRV.can_see(user, name):
        return (403, {"error": "forbidden"})
    if not os.path.exists(os.path.join(SRV.ws_of(name), "blueprint.yaml")):
        raise FileNotFoundError(name)
    return None


def info(h, user, m, q):
    name = m.group(1)
    deny = _check(user, name)
    if deny:
        return deny
    st, ws = _state(name), SRV.ws_of(name)
    job = SRV.current_job(name)
    log_name, tail = _log_tail(ws)
    return 200, {"cutover": st.get("cutover"), "failback": {k: v for k, v in (st.get("failback") or {}).items()},
                 "schema": st.get("schema"), "job": job if job and job["cmd"].startswith("mm failback") else None,
                 "log": log_name, "tail": tail}


def status(h, user, m, q):
    name = m.group(1)
    deny = _check(user, name)
    if deny:
        return deny
    ws = SRV.ws_of(name)
    if not (_state(name).get("failback") or {}):
        return 200, {"text": "Failback hasn't been started for this task."}
    args = [sys.executable, SRV.MM_BIN, "failback", "status"] + (["--no-counts"] if q.get("quick") else [])
    try:
        r = subprocess.run(args, capture_output=True, text=True, env=_env(ws), cwd=ws, timeout=240)
        txt = r.stdout + r.stderr
    except subprocess.TimeoutExpired:
        txt = "status took longer than 4 minutes (large tables?): try the quick status, or `mm failback status` in a terminal"
    return 200, {"text": SRV.ANSI.sub("", txt)}


def action(h, user, m, q):
    name, act = m.group(1), m.group(2)
    deny = _check(user, name)
    if deny:
        return deny
    if act not in ACTIONS:
        raise ValueError(f"unknown failback action {act}")
    st = _state(name)
    if act in ("plan", "start") and not st.get("cutover"):
        raise ValueError("failback runs after cut-over: cut over first")
    if act == "start" and (st.get("failback") or {}).get("running"):
        raise ValueError("failback is already running")
    if act in ("repair", "stop", "stop-now") and not st.get("failback"):
        raise ValueError("failback was never started for this task")
    return 200, {"job": SRV.start_job(name, ACTIONS[act])}


ROUTES = [("GET", r"^/api/x/failback/([a-z0-9-]+)$", info),
          ("GET", r"^/api/x/failback/([a-z0-9-]+)/status$", status),
          ("POST", r"^/api/x/failback/([a-z0-9-]+)/(plan|start|repair|stop|stop-now)$", action)]

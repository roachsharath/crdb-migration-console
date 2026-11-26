"""PL/SQL tab: convert the task's PL/SQL (rules first, then AI), compile it on a scratch copy of the target and prove it on both databases.

Runs app/plsql.py for the task workspace in a background thread (one run per task); results live in the workspace under
x-plsql/ (plsql.json, plsql-report.md, converted.sql, run.log). AI follows the console's setting (SRV.ai_cfg / ai_env):
"Convert with AI" is refused while it is off; extract, "Convert with rules" and compile & prove never need it.
"""
import json
import os
import re
import subprocess
import threading
import time

SRV = None
RUNS = {}            # task -> {"action", "status", "started", "ended", "by", "error", "unit"}
LOCK = threading.Lock()
MAX_RUNS = 3         # PL/SQL runs at once on this console (each may call the model and builds a scratch database)
ACTIONS = ("extract", "translate", "convert", "prove")
UNIT_RE = re.compile(r"^[A-Za-z0-9_$#. ]{1,200}$")
URL_KEYS = ("MM_SOURCE_URL", "MM_APP_SOURCE_URL", "MM_TARGET_URL", "MM_SOURCE_SCHEMA", "MM_WORKSPACE")


def init(srv):
    global SRV
    SRV = srv


def _task(user, name):
    ws = SRV.ws_of(name)                       # ValueError on a bad name -> 400
    if not SRV.can_see(user, name):
        return None, (403, {"error": "not your task"})
    if not os.path.exists(os.path.join(ws, "mm-state.json")):
        return None, (404, {"error": "no such task"})
    return ws, None


def _out(ws, f):
    return os.path.join(ws, "x-plsql", f)


def _tail(path, n=6000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def _ai():
    c = SRV.ai_cfg()
    return {"enabled": c["provider"] != "off", "label": SRV.aiconvert.describe(c) if c["provider"] != "off" else c.get("why", "off")}


def get_state(h, user, m, q):
    name = m.group(1)
    ws, err = _task(user, name)
    if err:
        return err
    data = None
    if os.path.exists(_out(ws, "plsql.json")):
        try:
            data = json.load(open(_out(ws, "plsql.json")))
        except ValueError:
            data = None
    run = dict(RUNS.get(name) or {})
    if run:
        run["log"] = _tail(_out(ws, "run.log"))
    return 200, {"data": data, "run": run or None, "ai": _ai(),
                 "files": {f: os.path.exists(_out(ws, f)) for f in ("plsql-report.md", "converted.sql", "plsql.json")}}


def _runner(name, ws, action, unit, env):
    py = SRV.mm.app_python()
    tool = os.path.join(SRV.MM_HOME, "app", "plsql.py")
    steps = []
    if action == "extract" or not os.path.exists(_out(ws, "plsql.json")):
        steps.append(["extract"])
    if action in ("translate", "convert") and not unit:
        steps.append(["translate"])             # rules first: AI only gets what has no faithful rule-based rewrite
    if action == "convert":
        steps.append(["convert"] + (["--unit", unit] if unit else []))
    if action in ("translate", "convert", "prove"):
        steps.append(["prove"])                # a conversion only counts once it compiles and is proven
    if action == "convert" and not unit:
        steps.append(["retry"])                # one more round for what didn't compile or differs, with the error fed back
    os.makedirs(os.path.join(ws, "x-plsql"), exist_ok=True)
    err = None
    with open(_out(ws, "run.log"), "w") as logf:
        logf.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {action}{' ' + unit if unit else ''}\n")
        for st in steps:
            if st == ["retry"]:
                try:
                    sm = json.load(open(_out(ws, "plsql.json")))["summary"]
                except (OSError, ValueError, KeyError):
                    break
                if not (sm.get("compile_failed") or sm.get("differs")):
                    break
                for st2 in (["convert"], ["prove"]):
                    steps.append(st2)
                continue
            logf.write(f"$ plsql.py {' '.join(st)}\n"); logf.flush()
            try:
                r = subprocess.run([py, tool, st[0], ws] + st[1:], stdout=subprocess.PIPE, stderr=logf, text=True, env=env,
                                   stdin=subprocess.DEVNULL, timeout=3600)
            except Exception as e:     # timeout, missing interpreter
                err = f"{st[0]}: {e}"
                break
            logf.write(r.stdout); logf.flush()
            if r.returncode:
                lines = [ln for ln in _tail(_out(ws, "run.log"), 2000).splitlines() if ln.strip()]
                err = f"{st[0]}: " + (lines[-1] if lines else f"exit {r.returncode}")
                break
    with LOCK:
        RUNS[name].update(status="failed" if err else "succeeded", ended=time.time(), error=err)


def start_run(h, user, m, q):
    name = m.group(1)
    ws, err = _task(user, name)
    if err:
        return err
    b = h.body() or {}
    action = b.get("action")
    if action not in ACTIONS:
        raise ValueError("action: extract, translate, convert or prove")
    unit = b.get("unit") or None
    if unit is not None and (not isinstance(unit, str) or not UNIT_RE.match(unit)):
        raise ValueError("bad unit id")
    if action == "convert":
        c = SRV.ai_cfg()
        if c["provider"] == "off":
            raise ValueError("AI is off (" + c.get("why", "turned off") + "): conversion needs it. "
                             + ("Turn it on in Settings." if SRV.is_admin(user) else "Ask the admin to turn it on in Settings.")
                             + " Extract, Convert with rules and Compile & prove work without it.")
    if SRV.is_scratch(SRV.task_target_url(ws)):   # like a phase step: compile/prove need the built-in CockroachDB running
        try:
            SRV.scratch_up()
        except Exception as e:
            return 503, {"error": f"the built-in CockroachDB didn't start: {e}"}
    env = {k: v for k, v in os.environ.items() if k not in URL_KEYS}     # the workspace's .mm.env decides the connections
    env = SRV.ai_env(env)
    if action == "convert":
        env["MM_PLSQL_AI_LABEL"] = SRV.aiconvert.describe(SRV.ai_cfg())
    with LOCK:
        cur = RUNS.get(name)
        if cur and cur.get("status") == "running":
            return 409, {"error": "a PL/SQL run is already going for this task"}
        if sum(1 for r in RUNS.values() if r.get("status") == "running") >= MAX_RUNS:
            return 409, {"error": f"{MAX_RUNS} PL/SQL runs are going on this console; try again in a few minutes"}
        RUNS[name] = {"action": action, "unit": unit, "status": "running", "started": time.time(), "by": user, "error": None}
    threading.Thread(target=_runner, args=(name, ws, action, unit, env), daemon=True).start()
    return 202, {"ok": True, "action": action}


def get_file(h, user, m, q):
    name, f = m.group(1), m.group(2)
    ws, err = _task(user, name)
    if err:
        return err
    p = _out(ws, f)
    if not os.path.exists(p):
        return 404, {"error": "not produced yet"}
    ctype = "application/json" if f.endswith(".json") else "text/plain; charset=utf-8"
    return 200, open(p, "rb").read(), ctype, {"Content-Disposition": f'inline; filename="{name}-{f}"'}


ROUTES = [
    ("GET", r"^/api/x/plsql/([a-z0-9][a-z0-9-]{1,40})$", get_state),
    ("POST", r"^/api/x/plsql/([a-z0-9][a-z0-9-]{1,40})/run$", start_run),
    ("GET", r"^/api/x/plsql/([a-z0-9][a-z0-9-]{1,40})/file/(plsql-report\.md|converted\.sql|plsql\.json)$", get_file),
]

#!/usr/bin/env python3
"""Migration Console: a local web UI over `mm`.

  mm-console [--port 8790] [--host 127.0.0.1]

Pages: sign-in, endpoints (source/target, test connection), migration tasks
(phase pipeline, run next step, live log), migration plan, diagnostic kit.

Security model: binds to localhost by default; local users with PBKDF2-hashed
passwords in ~/.mm-console/users.json; session cookie (HttpOnly, SameSite=Strict);
endpoint passwords stored only in ~/.mm-console/endpoints.json and each task's
.mm.env (both chmod 600) and never sent back to the browser.

Sandbox mode (MM_CONSOLE_MODE=sandbox) is the shared, team-facing deployment:
  - self sign-up needs an @cockroachlabs.com address and the invite code
  - every user gets the lab Oracle as source and their own CockroachDB database
    (sbx_<name>) as target; endpoints can't be added or edited except by the admin
  - users see only their own tasks; one online replication runs at a time
  - lab controls: live writes on/off, run the DBA script as the lab DBA, reset sandbox
  - behind CloudFront: requests must carry the X-MM-Origin secret header
    (MM_CONSOLE_ORIGIN_SECRET), MM_CONSOLE_PUBLIC_ORIGIN is the https host, and
    sign-in/sign-up are rate-limited.
  Initialise once with:  server.py --init-sandbox   (reads the lab connection details)
"""
import argparse
import base64
import hashlib
import hmac
import http.cookies
import ipaddress
import socket
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.realpath(__file__))
MM_HOME = os.path.dirname(os.path.dirname(HERE))
MM_BIN = os.path.join(MM_HOME, "bin", "mm")
HOME = os.environ.get("MM_CONSOLE_HOME", os.path.expanduser("~/.mm-console"))
WORKSPACES = os.environ.get("MM_WORKSPACES", os.path.expanduser("~/migrations"))
ANSI = re.compile(r"\x1b\[[0-9;]*m")
MODE = os.environ.get("MM_CONSOLE_MODE", "local")
SANDBOX = MODE == "sandbox"
PUBLIC_ORIGIN = os.environ.get("MM_CONSOLE_PUBLIC_ORIGIN", "")          # e.g. d123.cloudfront.net
ORIGIN_SECRET = os.environ.get("MM_CONSOLE_ORIGIN_SECRET", "")          # CloudFront adds it as X-MM-Origin
SECURE_COOKIE = os.environ.get("MM_CONSOLE_SECURE_COOKIE") == "1"
ALLOWED_EMAIL = re.compile(os.environ.get("MM_CONSOLE_EMAIL_RE", r"^[a-z0-9._%+-]+@cockroachlabs\.com$"))
LAB_SH = os.path.join(MM_HOME, "lab", "oracle", "lab.sh")
IN_CONTAINER = os.environ.get("MM_IN_CONTAINER") == "1"   # the app image (tools/container/Containerfile.app)
# the built-in scratch CockroachDB: a single insecure node inside the app image, started on demand
SCRATCH_PORT = int(os.environ.get("MM_SCRATCH_CRDB_PORT", "26300"))
SCRATCH_STORE = os.environ.get("MM_SCRATCH_CRDB_STORE", "/data/crdb")
SERVER_AI_KEY = os.environ.get("ANTHROPIC_API_KEY", "")   # jobs never inherit it; ai_cfg hands it out by the admin's rules
LAB_ORACLE_URL = os.environ.get("MM_LAB_ORACLE_URL", "")   # oracle://host:port of a lab started elsewhere (compose --profile lab)
try:
    VERSION = open(os.path.join(MM_HOME, "VERSION")).read().strip() or "dev"   # written by the image build
except OSError:
    VERSION = "dev"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")

# reuse mm's helpers (toolbox runner, the Oracle client osql, URL handling) for connection tests
_loader = importlib.machinery.SourceFileLoader("mmcli", MM_BIN)
_spec = importlib.util.spec_from_loader("mmcli", _loader)
mm = importlib.util.module_from_spec(_spec)
_loader.exec_module(mm)


def _raise(msg):
    raise SystemExit(msg)


mm.die = _raise   # mm.die prints and exits; inside the console we want the message as an exception

os.makedirs(HOME, exist_ok=True)
os.chmod(HOME, 0o700)
SESSIONS = {}
JOBS = {}
LOCK = threading.Lock()
FAILS = {}    # client -> [timestamps] of failed sign-in / sign-up attempts


# ------------------------------------------------------------------ storage
def jload(name, default):
    p = os.path.join(HOME, name)
    return json.load(open(p)) if os.path.exists(p) else default


FILE_LOCK = threading.RLock()   # users/endpoints/tasks files are read-modify-written from several threads


def jupdate(name, default, fn):
    """Atomic read-modify-write of a state file: concurrent sign-ups must not overwrite each other."""
    with FILE_LOCK:
        data = jload(name, default)
        out = fn(data)
        jsave(name, data)
        return out


def jsave(name, data):
    p = os.path.join(HOME, name)
    with open(p + ".tmp", "w") as f:
        json.dump(data, f, indent=1)
    os.chmod(p + ".tmp", 0o600)
    os.replace(p + ".tmp", p)


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_bytes(16)
    return base64.b64encode(salt).decode() + "$" + base64.b64encode(hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)).decode()


def check_pw(pw, stored):
    salt_b64, _ = stored.split("$", 1)
    return hmac.compare_digest(hash_pw(pw, base64.b64decode(salt_b64)), stored)


def throttled(client):
    now = time.time()
    FAILS[client] = [t for t in FAILS.get(client, []) if now - t < 600]
    return len(FAILS[client]) >= 8


def failed(client):
    FAILS.setdefault(client, []).append(time.time())


# ------------------------------------------------------------------ users and sandboxes
def user_rec(user):
    return jload("users.json", {}).get(user, {})


def is_admin(user):
    return not SANDBOX or user_rec(user).get("role") == "admin"


def slug_of(user):
    return user_rec(user).get("slug") or re.sub(r"[^a-z0-9]+", "-", user.split("@")[0].lower()).strip("-")[:20] or "user"


def sandbox_db(user):
    return "sbx_" + slug_of(user).replace("-", "_")


def lab_schema(user):
    """Each sandbox user migrates their own copy of the lab schema (MM_<NAME>); the admin uses APP."""
    if not SANDBOX or is_admin(user):
        return "APP"
    return user_rec(user).get("lab_schema") or ("MM_" + slug_of(user).upper().replace("-", "_"))[:30]


def create_lab_schema(user):
    """Runs in the background after sign-up (about a minute): copy of APP with every object type, ~60k rows."""
    schema = lab_schema(user)

    def mark(status):
        def f(users):
            if user in users:
                users[user]["lab_schema"] = schema
                users[user]["lab_schema_status"] = status
        jupdate("users.json", {}, f)
    mark("creating")
    r = lab_run(["schema-create", schema, "--customers", "5000"], timeout=1800)
    mark("ready" if r.returncode == 0 and "ready" in r.stdout and "ORA-" not in r.stdout else "failed: " + (r.stdout + r.stderr)[-200:])


def sandbox_cfg():
    return jload("sandbox.json", {})


def sandbox_endpoints(user):
    """In sandbox mode every user gets the shared lab Oracle and their own CockroachDB database."""
    cfg = sandbox_cfg()
    src = dict(cfg.get("lab_source", {}), id="lab-oracle", role="source", description="Shared lab Oracle 23ai (schema APP, 575k rows)")
    tgt = dict(cfg.get("lab_target", {}), id="my-cockroachdb", role="target", database=sandbox_db(user),
               description=f"Your own CockroachDB database ({sandbox_db(user)})")
    eps = {"lab-oracle": src, "my-cockroachdb": tgt}
    for sid, sh in (cfg.get("shared_sources") or {}).items():   # e.g. the demo's RDS 19c, admin-configured
        eps[sid] = dict({k: v for k, v in sh.items() if k != "app_password"}, id=sid, role="source")
    return eps


def locked_ids():
    return {"lab-oracle", "my-cockroachdb"} | set((sandbox_cfg().get("shared_sources") or {}))


def own_endpoints(user):
    """Endpoints a sandbox user added themselves (their own databases), keyed by id."""
    return {e["id"]: e for e in jload("endpoints.json", {}).values() if e.get("owner") == user}


def builtin_endpoints():
    """Inside the app image: the scratch CockroachDB, plus the lab Oracle when MM_LAB_ORACLE_URL points at one.
    Saving an endpoint with the same id replaces the built-in one."""
    if not IN_CONTAINER:
        return {}
    eps = {"scratch-cockroachdb": scratch_endpoint()}
    if LAB_ORACLE_URL and os.environ.get("MM_LAB_MOLT_PW"):
        u = urllib.parse.urlparse(LAB_ORACLE_URL)
        eps["lab-oracle"] = {"id": "lab-oracle", "engine": "oracle", "role": "source", "host": u.hostname, "port": str(u.port or 1521),
                             "service": u.path.strip("/") or "FREEPDB1", "cdb_service": os.environ.get("MM_LAB_CDB", "FREE"),
                             "username": "c##migration_user", "password": os.environ["MM_LAB_MOLT_PW"],
                             "description": "Lab Oracle (schema APP; started next to this container)"}
    return eps


def endpoints_for(user):
    if not SANDBOX:
        return dict(builtin_endpoints(), **jload("endpoints.json", {}))
    eps = sandbox_endpoints(user)
    eps.update(own_endpoints(user))
    return eps


def ep_key(user, ep_id):
    return f"{user}/{ep_id}" if SANDBOX else ep_id


def check_reachable_host(host, admin):
    """The shared console runs inside a company AWS account: user endpoints must be public addresses,
    so it can't be pointed at internal networks or the instance metadata service."""
    if admin or not SANDBOX:
        return
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        raise ValueError(f"can't resolve {host}: the shared console needs a public DNS name or IP")
    for a in addrs:
        ip = ipaddress.ip_address(a)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise ValueError(f"{host} resolves to {a}, a private/internal address. The shared console can only reach public "
                             "endpoints (e.g. CockroachDB Cloud, a public RDS instance). For on-prem or private databases, "
                             "run mm-console inside that network.")


def cert_path(user, ep_id):
    d = os.path.join(HOME, "scratch", "certs")   # under scratch: the toolbox mounts it for connection tests
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, re.sub(r"[^a-zA-Z0-9_.-]", "_", f"{user}-{ep_id}") + ".crt")


def ensure_sandbox_db(user):
    tgt = sandbox_endpoints(user)["my-cockroachdb"]
    url, _ = endpoint_url(dict(tgt, database="defaultdb"))
    r = crdb_cli(url, f"CREATE DATABASE IF NOT EXISTS {sandbox_db(user)}")
    if r.returncode:
        raise RuntimeError("couldn't create your sandbox database: " + r.stderr.strip()[-200:])


def can_see(user, name):
    if not SANDBOX or is_admin(user):
        return True
    return jload("tasks.json", {}).get(name, {}).get("created_by") == user


def replication_holder(schema=None, source=None):
    """Task currently replicating from this source schema, if any. Different schemas replicate side by side."""
    if not os.path.isdir(WORKSPACES):
        return None
    meta = jload("tasks.json", {})
    for n in os.listdir(WORKSPACES):
        p = os.path.join(WORKSPACES, n, "mm-state.json")
        if os.path.exists(p):
            try:
                st = json.load(open(p))
            except ValueError:
                continue
            if st.get("replicating") and (schema is None or (st.get("schema") == schema and meta.get(n, {}).get("source_key") == source)):
                return n
    return None


def lab_unavailable():
    """Why the Oracle practice lab can't be used from here, or None. Inside the app image there's no container
    runtime to run Oracle next to the console: point MM_LAB_ORACLE_URL at a lab started elsewhere (lab.sh up)."""
    if not os.path.exists(LAB_SH):
        return "the Oracle lab isn't part of this installation"
    if IN_CONTAINER and not LAB_ORACLE_URL:
        return ("the Oracle practice lab doesn't run inside this container. Start it next to it (docker compose --profile lab up -d, "
                "or lab/oracle/lab.sh up on the host) and restart the console with MM_LAB_ORACLE_URL=oracle://<host>:1521 "
                "plus the lab passwords (MM_LAB_SYS_PW, MM_LAB_APP_PW, MM_LAB_COLLECT_PW, MM_LAB_MOLT_PW), or use your own Oracle as the source.")
    return None


def lab_run(args, timeout=180):
    """lab.sh, or a CompletedProcess-like failure explaining why the lab isn't available here."""
    why = lab_unavailable()
    if why:
        return subprocess.CompletedProcess(args, 2, "", why)
    return subprocess.run(["bash", LAB_SH, *args], capture_output=True, text=True, timeout=timeout)


# ------------------------------------------------------------------ built-in scratch CockroachDB
SCRATCH_LOCK = threading.Lock()
SCRATCH_PROC = []   # the node this console started, so a container stop can shut it down cleanly


def scratch_up():
    """Start the in-container single node (port SCRATCH_PORT, store SCRATCH_STORE) unless it is already serving."""
    with SCRATCH_LOCK:
        base = ["cockroach", "sql", "--insecure", "--host", f"127.0.0.1:{SCRATCH_PORT}", "-e"]
        if subprocess.run(base + ["SELECT 1"], capture_output=True, timeout=30).returncode == 0:
            return True
        if not shutil.which("cockroach"):
            raise RuntimeError("no cockroach binary to start the scratch CockroachDB")
        os.makedirs(SCRATCH_STORE, exist_ok=True)
        with open(os.path.join(os.path.dirname(SCRATCH_STORE.rstrip("/")) or ".", "crdb.log"), "a") as f:
            SCRATCH_PROC[:] = [subprocess.Popen(["cockroach", "start-single-node", "--insecure", f"--store={SCRATCH_STORE}",
                              f"--listen-addr=127.0.0.1:{SCRATCH_PORT}", "--http-addr=127.0.0.1:8300",
                              "--cache=.15", "--max-sql-memory=.15"],
                             stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True)]
        for _ in range(60):
            time.sleep(1)
            if subprocess.run(base + ["CREATE DATABASE IF NOT EXISTS appdb"], capture_output=True, timeout=30).returncode == 0:
                print(f"scratch CockroachDB up on 127.0.0.1:{SCRATCH_PORT} (store {SCRATCH_STORE})", flush=True)
                return True
        raise RuntimeError(f"the scratch CockroachDB didn't start; see {os.path.dirname(SCRATCH_STORE.rstrip('/'))}/crdb.log")


def is_scratch(url_or_ep):
    """True when a CockroachDB URL or endpoint points at the built-in scratch node (only inside the app image)."""
    if not IN_CONTAINER:
        return False
    if isinstance(url_or_ep, dict):
        host, port = url_or_ep.get("host"), str(url_or_ep.get("port") or 26257)
    else:
        u = urllib.parse.urlparse(url_or_ep or "")
        host, port = u.hostname, str(u.port or 26257)
    return host in ("localhost", "127.0.0.1") and port == str(SCRATCH_PORT)


def scratch_endpoint():
    """Inside the app image the scratch node is offered as a ready-made target endpoint."""
    return {"id": "scratch-cockroachdb", "engine": "cockroachdb", "role": "target", "host": "localhost", "port": str(SCRATCH_PORT),
            "database": "appdb", "sslmode": "disable", "username": "root", "password": "", "deployment": "local",
            "description": "Built-in scratch CockroachDB (single node inside this container; for trials and validation, not production)"}


def crdb_cli(url, sql):
    if is_scratch(url):
        scratch_up()
    return subprocess.run(["cockroach", "sql", "--url", url, "-e", sql], capture_output=True, text=True)


def lab_status(schema="APP"):
    r = lab_run(["status", "--schema", schema], timeout=60)
    m = re.search(r"workload=(\w+)", r.stdout)
    lv = re.search(r"level=(\w+)", r.stdout)
    return {"workload": (m.group(1) == "true") if m else None, "level": lv.group(1) if lv else None,
            "replicating_task": replication_holder(schema, "lab-oracle"), "schema": schema}


def env_display(ws):
    """Source/target of a task as shown in the UI (no passwords), read from its .mm.env."""
    out = {}
    p = os.path.join(ws, ".mm.env")
    if os.path.exists(p):
        for line in open(p):
            m = re.match(r"\s*(?:export\s+)?(MM_SOURCE_URL|MM_TARGET_URL)=['\"]?(.*?)['\"]?\s*$", line)
            if m and m.group(2):
                u = urllib.parse.urlparse(m.group(2))
                out["source" if "SOURCE" in m.group(1) else "target"] = f"{u.scheme}://{urllib.parse.unquote(u.username or '')}@{u.hostname}:{u.port}{u.path}"
    return out


# ------------------------------------------------------------------ application login (proving PL/SQL and application SQL)
def env_lines(ws):
    p = os.path.join(ws, ".mm.env")
    return open(p).read().splitlines() if os.path.exists(p) else []


def env_value(ws, key):
    for line in env_lines(ws):
        m = re.match(r"\s*(?:export\s+)?" + key + r"=['\"]?(.*?)['\"]?\s*$", line)
        if m and m.group(1):
            return m.group(1)
    return ""


def auto_app_login(meta):
    """Lab and shared demo sources get their application login from the console: users don't manage it."""
    return meta.get("source") == "lab-oracle" or "/" not in (meta.get("source_key") or "/")


def app_login_info(ws, meta):
    u = urllib.parse.urlparse(env_value(ws, "MM_APP_SOURCE_URL"))
    return {"app_login": bool(u.username), "app_login_user": urllib.parse.unquote(u.username or "") or None,
            "app_login_auto": auto_app_login(meta)}


def app_login_url(ws, username, password):
    """oracle://user:pass@<host>:<port>/<PDB service> of the task's source (from MM_SOURCE_URL)."""
    s = urllib.parse.urlparse(env_value(ws, "MM_SOURCE_URL"))
    if not s.hostname:
        raise ValueError("this task has no Oracle source URL")
    q = lambda x: urllib.parse.quote(x, safe="")
    return "oracle://%s:%s@%s:%s%s" % (q(username), q(password), s.hostname, s.port or 1521, s.path)


def check_app_login_fields(b):
    user, pw = (b.get("app_username") or "").strip(), b.get("app_password") or ""
    if not user:
        return None, None
    if not IDENT.match(user):
        raise ValueError("application login: the Oracle user name (letters, digits, _ $ #)")
    if not pw:
        raise ValueError("application login: the password is required")
    return user, pw


def write_app_login(ws, url):
    """Replace (or with url=None remove) MM_APP_SOURCE_URL in the task's .mm.env."""
    lines = [ln for ln in env_lines(ws) if not re.match(r"\s*(?:export\s+)?MM_APP_SOURCE_URL=", ln)]
    if url:
        lines.append(f"MM_APP_SOURCE_URL='{url}'")
    p = os.path.join(ws, ".mm.env")
    with open(p + ".tmp", "w") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(p + ".tmp", 0o600)
    os.replace(p + ".tmp", p)


def test_app_login(ws, url, schema):
    """Connect as the application login and check it can run the schema's code: {"ok", "message", "user"}."""
    scratch = os.path.join(HOME, "scratch")
    os.makedirs(scratch, exist_ok=True)
    try:
        out = mm.sqlplus(scratch, url, f"""SET HEADING OFF FEEDBACK OFF PAGESIZE 0 LINESIZE 400
SELECT 'ONE|'||1 FROM dual;
SELECT 'USER|'||USER FROM dual;
SELECT 'EXEC|'||COUNT(*) FROM all_procedures WHERE owner = '{schema}' AND object_type IN ('PACKAGE','PROCEDURE','FUNCTION');
SELECT 'ANY|'||COUNT(*) FROM session_privs WHERE privilege = 'EXECUTE ANY PROCEDURE';""")
    except SystemExit as e:
        msg = mm.redact(str(e))[:300]
        if "ORA-01017" in msg:
            msg = "wrong user name or password (ORA-01017)"
        return {"ok": False, "message": f"Couldn't sign in to Oracle with that login: {msg}. Nothing was saved."}
    v = {ln.split("|")[0]: ln.split("|")[1] for ln in out.split() if "|" in ln}
    who, n = v.get("USER", "?"), int(v.get("EXEC", "0") or 0)
    if who == schema or n > 0 or v.get("ANY", "0") != "0":
        what = "it owns the schema" if who == schema else f"it can run {n} of {schema}'s packages/procedures/functions" if n else "it has EXECUTE ANY PROCEDURE"
        return {"ok": True, "user": who, "message": f"Signed in as {who}: {what}. Saved: proofs of PL/SQL and application SQL run as {who}."}
    # nothing visible: fine if the schema has no PL/SQL at all (the login still runs the application statements)
    try:
        cnt = mm.sqlplus(scratch, env_value(ws, "MM_SOURCE_URL"), f"""SET HEADING OFF FEEDBACK OFF PAGESIZE 0
SELECT 'N|'||COUNT(*) FROM dba_objects WHERE owner = '{schema}' AND object_type IN ('PACKAGE','PROCEDURE','FUNCTION');""")
        total = int(next((ln.split("|")[1] for ln in cnt.split() if ln.startswith("N|")), "1"))
    except (SystemExit, ValueError):
        total = 1
    if total == 0:
        return {"ok": True, "user": who, "message": f"Signed in as {who}. {schema} has no PL/SQL; application statements will be proven as {who}."}
    return {"ok": False, "user": who, "message": f"Signed in as {who}, but it can't run any of {schema}'s packages, procedures or functions. "
            f"Use the schema owner ({schema}) or the application's user, or GRANT EXECUTE on them to {who}. Nothing was saved."}


# ------------------------------------------------------------------ endpoints
def endpoint_url(ep):
    user = urllib.parse.quote(ep["username"], safe="")
    pw = urllib.parse.quote(ep.get("password", ""), safe="")
    if ep["engine"] == "oracle":
        return (f"oracle://{user}:{pw}@{ep['host']}:{ep.get('port') or 1521}/{ep['service']}",
                f"oracle://{user}:{pw}@{ep['host']}:{ep.get('port') or 1521}/{ep['cdb_service']}" if ep.get("cdb_service") else "")
    params = {"sslmode": ep.get("sslmode") or "verify-full"}
    if ep.get("ca_file"):
        params["sslrootcert"] = ep["ca_file"]
    q = urllib.parse.urlencode(params)
    return (f"postgresql://{user}:{pw}@{ep['host']}:{ep.get('port') or 26257}/{ep.get('database') or 'defaultdb'}?{q}", "")


def public_ep(ep):
    # collect_url / app_password carry credentials of shared sources: they stay on the server
    e = {k: v for k, v in ep.items() if k not in ("password", "ca_pem", "ca_file", "owner", "collect_url", "app_password")}
    e["has_password"] = bool(ep.get("password"))
    e["has_ca"] = bool(ep.get("ca_pem"))
    return e


def test_endpoint(ep):
    """Connect through the toolbox and report what the migration needs to know."""
    scratch = os.path.join(HOME, "scratch")
    os.makedirs(scratch, exist_ok=True)
    url, cdb = endpoint_url(ep)
    checks = []
    t0 = time.time()
    try:
        if ep["engine"] == "oracle":
            out = mm.sqlplus(scratch, url, """SET HEADING OFF FEEDBACK OFF PAGESIZE 0 LINESIZE 400
SELECT 'VERSION|'||version_full FROM v$instance;
SELECT 'DB|'||name||'|'||cdb||'|'||log_mode||'|'||supplemental_log_data_min||'|'||supplemental_log_data_pk||'|'||force_logging FROM v$database;
SELECT 'USER|'||USER FROM dual;
SELECT 'PRIV|'||COUNT(*) FROM session_privs WHERE privilege IN ('SELECT ANY TABLE','SELECT ANY DICTIONARY','FLASHBACK ANY TABLE','LOGMINING');
SELECT 'ROLE|'||COUNT(*) FROM session_roles WHERE role = 'SELECT_CATALOG_ROLE';""")
            v = {l.split("|")[0]: l.split("|")[1:] for l in out.split() if "|" in l}
            ver = (v.get("VERSION") or ["?"])[0]
            name, cdbflag, log_mode, smin, spk, force = (v.get("DB") or ["?"] * 6)
            checks += [
                {"name": "Connected", "ok": True, "detail": f"Oracle {ver} as {(v.get('USER') or ['?'])[0]} ({name}, CDB={cdbflag})"},
                {"name": "Supported version (19c/21c)", "ok": ver.startswith(("19", "21")), "warn": not ver.startswith(("19", "21")),
                 "detail": "outside MOLT's supported list; mm adds --allowUnsupportedOracleVersion" if not ver.startswith(("19", "21")) else ver},
                {"name": "Migration privileges", "ok": int((v.get("PRIV") or ["0"])[0]) >= 3, "detail": f"{(v.get('PRIV') or ['0'])[0]} of 4 (SELECT ANY TABLE, SELECT ANY DICTIONARY, FLASHBACK ANY TABLE, LOGMINING)"},
                {"name": "SELECT_CATALOG_ROLE (schema export)", "ok": (v.get("ROLE") or ["0"])[0] != "0",
                 "detail": "granted" if (v.get("ROLE") or ["0"])[0] != "0" else "missing: GRANT SELECT_CATALOG_ROLE TO <migration user>; (Convert needs it for DBMS_METADATA)"},
                {"name": "ARCHIVELOG (online path)", "ok": log_mode == "ARCHIVELOG", "warn": True, "detail": log_mode},
                {"name": "Supplemental logging: minimal + primary key (online)", "ok": smin in ("YES", "IMPLICIT") and spk == "YES", "warn": True, "detail": f"min={smin} pk={spk}"},
                {"name": "FORCE LOGGING (online)", "ok": force == "YES", "warn": True, "detail": force},
            ]
            if cdb:
                mm.sqlplus(scratch, cdb, "SET HEADING OFF FEEDBACK OFF\nSELECT 1 FROM dual;")
                checks.append({"name": "CDB connection (LogMiner)", "ok": True, "detail": ep["cdb_service"]})
        else:
            db = ep.get("database") or "defaultdb"
            if is_scratch(ep):
                scratch_up()
            # never put the URL in os.environ: steps started at the same moment would inherit it
            r = mm.run(["cockroach", "sql", "--url", mm.for_container(url), "--format=tsv", "-e",
                        "SELECT version(); SELECT current_user(); SHOW DATABASES;"
                        f" SELECT 'CANCREATE|' || has_database_privilege('{db}', 'CREATE')::STRING;"], scratch, check=False, quiet=True)
            if r.returncode:
                raise SystemExit(r.stderr.strip()[-300:])
            lines = r.stdout.splitlines()
            ver = next((l for l in lines if l.startswith("CockroachDB")), "?")
            dbs = [l.split("\t")[0] for l in lines if "\t" in l]
            cancreate = next((l.split("|")[1] for l in lines if l.startswith("CANCREATE|")), "?")
            cloud = (ep.get("deployment") or "").startswith("cloud")
            tls = ep.get("sslmode") or "verify-full"
            checks += [
                {"name": "Connected (signed in)", "ok": True, "detail": ver.split("(")[0].strip() + f" as {ep.get('username')}"},
                {"name": f"Database {db} exists", "ok": db in dbs, "warn": True, "detail": "will be used for the migration" if db in dbs else f"create it first: CREATE DATABASE {db};"},
                {"name": f"Can create tables in {db}", "ok": cancreate == "true", "warn": cancreate == "?",
                 "detail": "yes" if cancreate == "true" else f"GRANT CREATE ON DATABASE {db} TO {ep.get('username')};"},
                {"name": "TLS", "ok": tls != "disable", "warn": not cloud, "detail": tls + (" (CA certificate supplied)" if ep.get("ca_pem") else "")
                 + (": CockroachDB Cloud requires TLS" if cloud and tls == "disable" else "")},
            ]
    except SystemExit as e:
        checks.append({"name": "Connected", "ok": False, "detail": mm.redact(str(e))[:400]})
    hard_fail = any(not c["ok"] and not c.get("warn") for c in checks)
    return {"ok": not hard_fail, "seconds": round(time.time() - t0, 1), "checks": checks, "tested_at": time.strftime("%Y-%m-%d %H:%M")}


# ------------------------------------------------------------------ tasks
PHASES = ["intake", "collect", "assess", "design", "convert", "prepare", "load", "replicate", "finalize", "verify", "cutover", "retire"]
LABEL = {"intake": "Create", "collect": "Diagnose", "assess": "Assess", "design": "Decide path", "convert": "Convert schema",
         "prepare": "Prepare", "load": "Full load", "replicate": "Replicate (CDC)", "finalize": "Finalize", "verify": "Validate",
         "cutover": "Cut over", "retire": "Retire"}


def ws_of(name):
    if not NAME_RE.match(name or ""):
        raise ValueError("bad task name")
    return os.path.join(WORKSPACES, name)


def read_task(name):
    import yaml
    ws = ws_of(name)
    bp = yaml.safe_load(open(os.path.join(ws, "blueprint.yaml")))
    st = json.load(open(os.path.join(ws, "mm-state.json"))) if os.path.exists(os.path.join(ws, "mm-state.json")) else {}
    meta = jload("tasks.json", {}).get(name, {})
    phases = [{"key": s["name"], "label": LABEL.get(s["name"], s["name"]), "status": s["status"], "evidence": s.get("evidence"),
               "started": s.get("started"), "finished": s.get("finished")} for s in bp["status"]]
    nxt = next((p for p in phases if p["status"] != "done"), None)
    job = current_job(name)
    return {"name": name, "customer": bp["summary"].get("customer") or meta.get("customer"), "meta": meta, "phases": phases,
            "next": nxt, "state": {k: st.get(k) for k in ("schema", "path", "recommended_path", "scn", "scn_choice", "replicating", "downtime_minutes",
                                                           "measured_rate_mbps", "load", "verify", "cutover", "app", "auto_decisions")},
            "app_source": app_source(name, meta),
            "files": {f: os.path.exists(os.path.join(ws, f)) for f in ("report.html", "leftovers/leftovers.json", "schema/edit-log.md",
                                                                       "schema/target.sql", "schema/finalize.sql", "schema/source-dba.sql",
                                                                       "assessment/assessment.json", "BLUEPRINT.md", "schema/retire-dba.sql",
                                                                       "collector/collector-report.md", "app/app-inventory.json", "app/app-report.md",
                                                                       "app/tune-report.md", "app/tune.sql", "DECISIONS.md",
                                                                       "sizing/sizing.json", "sizing/create-cluster.md")},
            "job": job, "connections": env_display(ws), **app_login_info(ws, meta)}


SAMPLE_APP = os.path.join(MM_HOME, "lab", "oracle", "sample-app")
APP_UPLOAD_MAX = 20 * 1024 * 1024          # zip as uploaded
APP_UNZIPPED_MAX = 200 * 1024 * 1024


def app_source(name, meta=None):
    """Where the task's application code is: an uploaded zip, or the lab's sample app for tasks on the lab Oracle."""
    meta = meta if meta is not None else jload("tasks.json", {}).get(name, {})
    up = os.path.join(ws_of(name), "app-src")
    if os.path.isdir(up) and os.listdir(up):
        return {"kind": "upload", "path": up, "label": meta.get("app_upload_name") or "uploaded code"}
    if os.path.exists(os.path.join(ws_of(name), "app", "uploaded-report.json")):
        return {"kind": "report", "path": None, "label": meta.get("app_report_name") or "uploaded code report"}
    if meta.get("source") == "lab-oracle" and os.path.isdir(SAMPLE_APP):
        return {"kind": "sample", "path": SAMPLE_APP, "label": "lab sample app (Java, MyBatis, Python)"}
    return None


def unpack_app(ws, data, filename):
    """Extract an uploaded zip into ws/app-src."""
    return unpack_zip(os.path.join(ws, "app-src"), data)


def unpack_zip(dst, data):
    """Extract a zip into dst: no absolute paths, no '..', no links, bounded size."""
    shutil.rmtree(dst, ignore_errors=True)
    os.makedirs(dst)
    total, n = 0, 0
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            if info.is_dir() or name.startswith("/") or ".." in name.split("/") or (info.external_attr >> 16) & 0o170000 == 0o120000:
                continue
            total += info.file_size
            if total > APP_UNZIPPED_MAX:
                shutil.rmtree(dst, ignore_errors=True)
                raise ValueError("the unzipped code is larger than 200 MB; upload the modules that talk to the database")
            out = os.path.realpath(os.path.join(dst, name))
            if not out.startswith(os.path.realpath(dst) + os.sep):
                continue
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(info) as src, open(out, "wb") as f:
                shutil.copyfileobj(src, f)
            n += 1
    return n


# ------------------------------------------------------------------ explore: application, source, target (read-only)
APPS = {
    "acme-financial": {"path": os.path.join(MM_HOME, "lab", "oracle", "demo", "acme-app"), "runnable": True,
                       "title": "Acme Financial: Python service, one package per schema (10 schemas on Oracle 19c)"},
    "lab-sample": {"path": os.path.join(MM_HOME, "lab", "oracle", "sample-app"), "runnable": False,
                   "title": "Lab sample app: Java (Spring JDBC), MyBatis, Python job on the lab schema"},
}
TEXT_EXT = (".py", ".java", ".xml", ".yml", ".yaml", ".md", ".txt", ".sql", ".properties", ".json", ".cfg", ".toml")
TRAFFIC = {}    # app id -> {"proc", "log", "started", "by"}
KITRUNS = {}    # run id -> {"user", "kind", "status", "dir", "started", "ended", "label", "error"}
IDENT = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]{0,127}$")


def apps_for(user):
    """Built-in applications plus the ones imported in the console (each user sees their own; the admin sees all)."""
    out = {k: dict(v, builtin=True) for k, v in APPS.items() if os.path.isdir(v["path"])}
    for k, v in jload("apps.json", {}).items():
        if (not SANDBOX or v.get("owner") == user or is_admin(user)) and os.path.isdir(v["path"]):
            out[k] = dict(v, runnable=False, builtin=False)
    return out


def app_files(app_id, apps=None):
    root = (apps or APPS)[app_id]["path"]
    out = []
    for d, dirs, files in os.walk(root):
        dirs[:] = sorted(x for x in dirs if not x.startswith((".", "__")))
        for f in sorted(files):
            if f.endswith(TEXT_EXT):
                p = os.path.join(d, f)
                out.append({"path": os.path.relpath(p, root), "bytes": os.path.getsize(p)})
    return out


def app_file(app_id, rel, apps=None):
    root = os.path.realpath((apps or APPS)[app_id]["path"])
    p = os.path.realpath(os.path.join(root, rel))
    if not p.startswith(root + os.sep) or not p.endswith(TEXT_EXT) or not os.path.isfile(p):
        raise ValueError("no such file")
    return open(p, errors="replace").read()[:200000]


def app_source_ep():
    """The shared source the demo application runs on (its schema owners use the shared app password)."""
    for sid, sh in (sandbox_cfg().get("shared_sources") or {}).items():
        if sh.get("app_password"):
            return sid, sh
    raise ValueError("no shared source with application credentials is configured")


def app_env():
    sid, sh = app_source_ep()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT"))}
    env.update(ACME_DB=f"{sh['host']}:{sh['port']}/{sh['service']}", ACME_PASSWORD=sh["app_password"], PYTHONUNBUFFERED="1")
    return env


def traffic_status(app_id):
    t = TRAFFIC.get(app_id)
    if not t:
        return {"running": False}
    running = t["proc"].poll() is None
    tail = ""
    try:
        tail = open(t["log"], errors="replace").read()[-2000:]
    except OSError:
        pass
    last = [l for l in tail.splitlines() if "written" in l]
    return {"running": running, "started": t["started"], "by": t["by"], "last": last[-1] if last else "starting…",
            "error": None if running or t["proc"].returncode in (0, -15) else tail[-400:]}


def csv_sections(out):
    """osql/SQL*Plus output with 'PROMPT ##name' markers and SET MARKUP CSV ON -> {name: {"cols": [...], "rows": [[...]]}}."""
    import csv as _csv
    res, cur, buf = {}, None, []
    def flush():
        if cur is not None:
            rows = [r for r in _csv.reader(io.StringIO("\n".join(buf))) if r]
            res[cur] = {"cols": rows[0] if rows else [], "rows": rows[1:] if rows else []}
    for line in out.splitlines():
        if line.startswith("##"):
            flush(); cur, buf = line[2:].strip(), []
        elif cur is not None and line.strip():
            buf.append(line)
    flush()
    return res


def explore_schemas(user, ep):
    """Which schemas a user may browse on a source: the shared source's list, their lab schema, or everything non-system."""
    sh = (sandbox_cfg().get("shared_sources") or {}).get(ep["id"]) if SANDBOX else None
    if sh and sh.get("schemas"):
        return sh["schemas"]
    if SANDBOX and ep["id"] == "lab-oracle" and not is_admin(user):
        return [lab_schema(user)]
    return None


def explore_oracle(user, ep, table=None):
    scratch = os.path.join(HOME, "scratch"); os.makedirs(scratch, exist_ok=True)
    url, _ = endpoint_url(ep)
    schemas = explore_schemas(user, ep)
    own = ("owner IN (" + ",".join(f"'{x}'" for x in schemas) + ")") if schemas else \
          "owner IN (SELECT username FROM dba_users WHERE oracle_maintained = 'N' AND username NOT IN ('RDSADMIN','RDSSEC','RDS_DATAGUARD','RDSCRYPTO','OPS$RDSDB','MM_COLLECT','MIGRATOR'))"
    head = "SET MARKUP CSV ON QUOTE ON\nSET FEEDBACK OFF PAGESIZE 50000 LINESIZE 32767 LONG 2000\n" \
           "ALTER SESSION SET NLS_DATE_FORMAT = 'YYYY-MM-DD HH24:MI:SS';\nALTER SESSION SET NLS_TIMESTAMP_FORMAT = 'YYYY-MM-DD HH24:MI:SS.FF3';\n"
    if table:
        sch, _, tab = table.partition(".")
        if not (IDENT.match(sch) and IDENT.match(tab)) or (schemas and sch.upper() not in schemas):
            raise ValueError("pick a table from the list")
        # first 10 rows in primary-key order, like the CockroachDB side, so the two Rows views show the same rows
        pk = csv_sections(mm.sqlplus(scratch, url, head + "PROMPT ##pk\nSELECT cc.column_name FROM dba_constraints c JOIN dba_cons_columns cc "
                                     "ON cc.owner = c.owner AND cc.constraint_name = c.constraint_name "
                                     f"WHERE c.owner = '{sch.upper()}' AND c.table_name = '{tab.upper()}' AND c.constraint_type = 'P' "
                                     "ORDER BY cc.position;")).get("pk", {}).get("rows", [])
        order = (" ORDER BY " + ", ".join(f'"{r[0]}"' for r in pk if r and IDENT.match(r[0]))) if pk else ""
        out = mm.sqlplus(scratch, url, head + f'PROMPT ##rows\nSELECT * FROM (SELECT * FROM "{sch.upper()}"."{tab.upper()}"{order}) WHERE ROWNUM <= 10;\n'
                                       f"PROMPT ##count\nSELECT COUNT(*) AS rows_now FROM \"{sch.upper()}\".\"{tab.upper()}\";")
        return csv_sections(out)
    out = mm.sqlplus(scratch, url, head + f"""PROMPT ##database
SELECT i.version_full AS version, d.name AS database, d.cdb, d.log_mode, d.force_logging,
       d.supplemental_log_data_min AS supplemental_min, d.supplemental_log_data_pk AS supplemental_pk FROM v$instance i, v$database d;
PROMPT ##schemas
SELECT t.owner AS schema, COUNT(*) AS tables, SUM(NVL(t.num_rows, 0)) AS est_rows,
       ROUND((SELECT NVL(SUM(bytes), 0) FROM dba_segments s WHERE s.owner = t.owner) / 1048576) AS mb
FROM dba_tables t WHERE t.{own} GROUP BY t.owner ORDER BY t.owner;
PROMPT ##objects
SELECT owner AS schema, object_type, COUNT(*) AS objects FROM dba_objects WHERE {own}
  AND object_type NOT IN ('TABLE','INDEX','LOB','TABLE PARTITION','INDEX PARTITION','LOB PARTITION') GROUP BY owner, object_type ORDER BY 1, 2;
PROMPT ##tables
SELECT t.owner AS schema, t.table_name, NVL(t.num_rows, 0) AS est_rows,
       (SELECT COUNT(*) FROM dba_constraints c WHERE c.owner = t.owner AND c.table_name = t.table_name AND c.constraint_type = 'P') AS has_pk,
       (SELECT COUNT(*) FROM dba_tab_columns c WHERE c.owner = t.owner AND c.table_name = t.table_name AND c.data_type = 'DATE') AS date_cols
FROM dba_tables t WHERE t.{own} AND t.table_name NOT IN (SELECT mview_name FROM dba_mviews m WHERE m.owner = t.owner) ORDER BY 1, 2;""")
    return csv_sections(out)


def explore_crdb(user, ep, table=None):
    scratch = os.path.join(HOME, "scratch"); os.makedirs(scratch, exist_ok=True)
    url, _ = endpoint_url(ep)
    db = ep.get("database") or "defaultdb"
    if is_scratch(ep):
        scratch_up()
    def q(sql):
        r = mm.run(["cockroach", "sql", "--url", mm.for_container(url), "--format=csv", "-e", sql], scratch, check=False, quiet=True)
        if r.returncode:
            raise ValueError(r.stderr.strip()[-300:])
        import csv as _csv
        rows = [x for x in _csv.reader(io.StringIO(r.stdout)) if x]
        return {"cols": rows[0] if rows else [], "rows": rows[1:]}
    if table:
        sch, _, tab = table.partition(".")
        if not (IDENT.match(sch) and IDENT.match(tab)):
            raise ValueError("pick a table from the list")
        return {"rows": q(f'SELECT * FROM "{db}"."{sch}"."{tab}" ORDER BY PRIMARY KEY "{db}"."{sch}"."{tab}" LIMIT 10'),
                "count": q(f'SELECT count(*) AS rows_now FROM "{db}"."{sch}"."{tab}"')}
    exists = q(f"SELECT count(*) AS n FROM [SHOW DATABASES] WHERE database_name = '{db}'")["rows"][0][0] != "0"
    res = {"database": q("SELECT version() AS version"), "info": {"cols": ["database", "exists"], "rows": [[db, "yes" if exists else "not yet (created with the first task)"]]}}
    if exists:
        res["tables"] = q(f"SELECT schema_name AS schema, table_name, estimated_row_count AS est_rows FROM [SHOW TABLES FROM \"{db}\"] "
                          "WHERE schema_name NOT IN ('crdb_internal','pg_catalog','information_schema','pg_extension') AND type <> 'sequence' ORDER BY 1, 2")
    return res


def save_run(r):
    json.dump({k: v for k, v in r.items()}, open(os.path.join(r["dir"], "run.json"), "w"))


def load_runs():
    """Kit results survive restarts and redeploys (each run keeps run.json next to its files)."""
    import glob
    for f in glob.glob(os.path.join(HOME, "kits", "*", "*", "run.json")):
        try:
            r = json.load(open(f))
            if r.get("status") == "running":
                r.update(status="failed", error="the console restarted while it ran")
            KITRUNS[r["id"]] = r
        except (OSError, ValueError, KeyError):
            pass


def kit_run(user, kind, label, fn, background=True):
    rid = secrets.token_hex(6)
    d = os.path.join(HOME, "kits", slug_of(user) if SANDBOX else "local", rid)
    os.makedirs(d, exist_ok=True)
    KITRUNS[rid] = {"id": rid, "user": user, "kind": kind, "label": label, "status": "running", "dir": d,
                    "started": time.time(), "ended": None, "error": None}
    save_run(KITRUNS[rid])
    def go():
        try:
            fn(d)
            KITRUNS[rid]["status"] = "done"
        except BaseException as e:   # mm.die raises SystemExit
            KITRUNS[rid].update(status="failed", error=str(e)[-400:])
        KITRUNS[rid]["ended"] = time.time()
        save_run(KITRUNS[rid])
    if background:
        threading.Thread(target=go, daemon=True).start()
    else:
        go()
    return rid


def kit_upload(text):
    """A kit result the customer sent back: an Oracle collector-output.json or a code app-inventory.json."""
    try:
        doc = json.loads(text)
    except ValueError:
        raise ValueError("that isn't a JSON file from one of the kits")
    if (doc.get("meta") or {}).get("engine") == "oracle":
        def fn(d):
            out = os.path.join(d, "out"); os.makedirs(out, exist_ok=True)
            json.dump(doc, open(os.path.join(out, "collector-output.json"), "w"), indent=1)
            subprocess.run([sys.executable, os.path.join(MM_HOME, "collectors", "render_report.py"), out, "oracle"], capture_output=True, timeout=120)
        m = doc["meta"]
        return "oracle", f"Oracle diagnostic result for {m.get('database') or '?'} ({m.get('collected_at', '')[:10]}, by {m.get('collected_by') or '?'})", fn
    if isinstance(doc.get("items"), list):
        import appscan
        def fn(d):
            out = os.path.join(d, "out"); os.makedirs(out, exist_ok=True)
            doc["summary"] = appscan.summarize(doc)
            json.dump(doc, open(os.path.join(out, "app-inventory.json"), "w"), indent=1)
            open(os.path.join(out, "app-report.md"), "w").write(appscan.report(doc, doc["summary"]))
        return "code", f"Code diagnostic result for {doc.get('name') or '?'} ({doc.get('scanned_at', '')[:10]})", fn
    raise ValueError("that isn't a collector-output.json (Oracle kit) or an app-inventory.json (code kit)")


def kit_files(r):
    names = {"oracle": ("collector-report.md", "collector-output.json"), "code": ("app-report.md", "app-inventory.json")}[r["kind"]]
    out = os.path.join(r["dir"], "out")
    return [{"name": n, "bytes": os.path.getsize(os.path.join(out, n))} for n in names if os.path.exists(os.path.join(out, n))]


def run_oracle_kit(ep):
    url, _ = endpoint_url(ep)
    sh = (sandbox_cfg().get("shared_sources") or {}).get(ep["id"]) if SANDBOX else None
    if sh and sh.get("collect_url"):
        url = sh["collect_url"]   # the read-only diagnostic user, as a customer's DBA would create it
    def fn(d):
        out = os.path.join(d, "out")
        cmd, local = mm.collector_cmd(url, out)
        r = mm.run(cmd, d, log=os.path.join(d, "kit.log"), check=False, quiet=True, local=local)
        if not os.path.exists(os.path.join(out, "collector-output.json")):
            raise RuntimeError("the collector produced no output: " + (r.stdout or "")[-300:])
    return fn


def run_code_kit(app_id, use_ai, apps=None):
    def fn(d):
        root = (apps or APPS)[app_id]["path"]
        py = mm.app_python()
        r = subprocess.run([py, os.path.join(MM_HOME, "app", "appscan.py"), root, "--out", os.path.join(d, "out"), "--name", app_id],
                           capture_output=True, text=True, timeout=600)
        if r.returncode:
            raise RuntimeError(r.stderr[-300:])
        if use_ai and ai_cfg()["provider"] != "off":
            r = subprocess.run([py, os.path.join(MM_HOME, "app", "aiconvert.py"), os.path.join(d, "out", "app-inventory.json"), "--limit", "80"],
                               capture_output=True, text=True, timeout=1800, env=ai_env(dict(os.environ)))
            if r.returncode:
                raise RuntimeError("AI step: " + r.stderr[-300:])
    return fn


# ------------------------------------------------------------------ extensions
# A feature can live in its own files: tools/console/ext/<name>.py adds API routes, tools/console/ext/<name>.js adds
# pages, menu items, task tabs and buttons. Removing a feature's files removes the feature.
EXT_DIR = os.path.join(HERE, "ext")
EXT_ROUTES = []   # (method, compiled regex, handler(h, user, m, q) -> (code, body[, ctype[, headers]]))
EXT_ERRORS = {}


def load_extensions():
    import importlib.util as _iu
    if not os.path.isdir(EXT_DIR):
        return
    me_mod = sys.modules[__name__]
    for fn in sorted(os.listdir(EXT_DIR)):
        if not fn.endswith(".py") or fn.startswith("_"):
            continue
        try:
            spec = _iu.spec_from_file_location(f"mmext_{fn[:-3]}", os.path.join(EXT_DIR, fn))
            mod = _iu.module_from_spec(spec); spec.loader.exec_module(mod)
            if hasattr(mod, "init"):
                mod.init(me_mod)
            for meth, rx, fn_ in getattr(mod, "ROUTES", []):
                EXT_ROUTES.append((meth, re.compile(rx), fn_))
        except Exception as e:   # a broken feature must not take the console down
            EXT_ERRORS[fn] = f"{type(e).__name__}: {e}"
            print(f"extension {fn} not loaded: {e}", file=sys.stderr)


# ------------------------------------------------------------------ optional AI
# Off unless the admin turns it on. Everything else (diagnostic, MOLT, proof, tuning) never needs it.
sys.path.insert(0, os.path.join(MM_HOME, "app"))
import aiconvert   # noqa: E402

AI_PROVIDERS = ("off", "cli", "anthropic", "command")
AI_RATE = {}            # user -> [timestamps] for the assistant


def ai_settings():
    return jload("ai.json", {"provider": "anthropic"} if SERVER_AI_KEY else {"provider": "off"})


def ai_cfg():
    """The model configuration jobs and the assistant use, from the admin's choice."""
    a = ai_settings()
    p = a.get("provider", "off")
    if p == "anthropic" and a.get("api_key"):
        return {"provider": "anthropic", "api_key": a["api_key"], "model": a.get("model") or "claude-opus-5-5"}
    # ANTHROPIC_API_KEY given to the console (docker run -e): used until the admin saves a key or turns AI off
    if SERVER_AI_KEY and (p == "anthropic" or "provider" not in a):
        return {"provider": "anthropic", "api_key": SERVER_AI_KEY, "model": a.get("model") or "claude-opus-5-5"}
    if p == "command" and a.get("command"):
        return {"provider": "command", "command": a["command"]}
    if p == "cli":
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_AI_", "ANTHROPIC_API_KEY"))}
        c = aiconvert.config(env)
        return c if c["provider"] == "cli" else {"provider": "off", "why": "Claude Code isn't installed on this server"}
    return {"provider": "off", "why": "turned off in Settings"}


def ai_env(env):
    """Strip whatever AI access the server process has and give a job exactly the admin's choice."""
    env = {k: v for k, v in env.items() if not k.startswith(("MM_AI_", "ANTHROPIC_API_KEY"))}
    c = ai_cfg()
    if c["provider"] == "off":
        env["MM_AI_OFF"] = "1"
    elif c["provider"] == "anthropic":
        env.update(ANTHROPIC_API_KEY=c["api_key"], MM_AI_MODEL=c["model"])
    else:
        env["MM_AI_CMD"] = c["command"]
    return env


ASSISTANT_PROMPT = """You are the migration assistant inside the Migration Console (Oracle -> CockroachDB, built on MOLT).
Answer the engineer's question about this migration task. Be concise and specific; say when you are unsure.
If you propose SQL, give one CockroachDB statement in a ```sql block and remind them that it only counts once
the console proves it (Application tab: Ask AI converts and proves; or mm appverify). Never claim a result you weren't shown.

Task: {task}
{item}
Target schema (excerpt):
{ddl}

Conversation so far:
{history}

Engineer: {message}
"""


def assistant_context(name, item_id):
    ws = ws_of(name)
    t = read_task(name)
    st = t["state"]
    done = [p["label"] for p in t["phases"] if p["status"] == "done"]
    task = (f"schema {st.get('schema')}, path {st.get('path') or st.get('recommended_path')}, steps done: {', '.join(done) or 'none'}, "
            f"next: {(t.get('next') or {}).get('label', 'complete')}; validation: {(st.get('verify') or {}).get('summary', 'not run')}; "
            f"application: {json.dumps((st.get('app') or {}).get('proof') or {})}")
    lo = os.path.join(ws, "leftovers", "leftovers.json")
    if os.path.exists(lo):
        task += "\nLeftover list (objects MOLT won't move): " + "; ".join(
            f"{x['kind']} {x['object']}: {x['handling']}" for x in json.load(open(lo))["leftovers"][:15])
    item = ""
    inv = os.path.join(ws, "app", "app-inventory.json")
    if item_id and os.path.exists(inv):
        it = next((i for i in json.load(open(inv))["items"] if i["id"] == item_id), None)
        if it:
            sql, _ = aiconvert.mask(it["sql"][:3000])
            conv = it.get("rewrite") or (it.get("ai") or {}).get("sql") or ""
            import rules as _rules
            titles = {r["id"]: r["title"] for r in _rules.RULES}
            cons = ", ".join(f"{r} {titles.get(r, '')}".strip() for r in it["rules"]) or "none"
            item = (f"Selected statement ({it['file']}:{it['line']}, class {it['cls']}, Oracle constructs found: {cons}):\n"
                    f"{sql}\nCurrent conversion: {aiconvert.mask(conv[:3000])[0] or 'none'}\n"
                    f"Proof on both databases: {json.dumps(it.get('proof') or {})[:600]}")
    ddl = ""
    tp = os.path.join(ws, "schema", "target.sql")
    if os.path.exists(tp):
        ddl = re.sub(r"--[^\n]*", "", open(tp).read())[:6000]
    return task, item, ddl


def attach_report(name, inv):
    """Keep the part of an application report that belongs to this task's schema: statements in a source folder
    named after the schema (acme/crm/... for ACME_CRM). A report with no such folders applies whole."""
    import appscan
    ws = ws_of(name)
    st = json.load(open(os.path.join(ws, "mm-state.json")))
    sch = st["schema"].lower()
    keys = {sch, sch.split("_", 1)[-1]}
    mine = [i for i in inv["items"] if keys & set(i.get("file", "").lower().replace("\\", "/").split("/"))]
    code = [c for c in inv.get("code", []) if keys & set(c.get("file", "").lower().split("/"))] or inv.get("code", [])
    scoped = dict(inv, items=mine or inv["items"], code=code if mine else inv.get("code", []))
    from rules import auto_rewrite, classify   # the kit may predate a rule: classify again with this console's rules
    for it in scoped["items"]:
        it.pop("compile", None); it.pop("proof", None); it.pop("applied", None)
        if it.get("kind") in ("dml", "view"):
            cls, hits = classify(it["sql"], "dml")
            it["cls"], it["rules"] = cls, [h["id"] for h in hits]
            rw = auto_rewrite(it["sql"], hits) if cls == "easy" else None
            if rw and rw != it["sql"]:
                it["rewrite"] = rw
            else:
                it.pop("rewrite", None)
    scoped["summary"] = appscan.summarize(scoped)
    os.makedirs(os.path.join(ws, "app"), exist_ok=True)
    json.dump(inv, open(os.path.join(ws, "app", "uploaded-report.json"), "w"))
    json.dump(scoped, open(os.path.join(ws, "app", "app-inventory.json"), "w"), indent=1)
    open(os.path.join(ws, "app", "app-report.md"), "w").write(appscan.report(scoped, scoped["summary"]))
    jupdate("tasks.json", {}, lambda d: d.setdefault(name, {}).pop("app_upload_name", None))
    shutil.rmtree(os.path.join(ws, "app-src"), ignore_errors=True)   # a report replaces uploaded code
    return {"statements": scoped["summary"]["unique"], "scoped": bool(mine)}


CODE_KIT_README = """# Code diagnostic kit (CockroachDB migration)

Finds the SQL in your application code and rates how much of it needs to change for CockroachDB. It runs on your
machine with Python 3 only; the code is read, never changed, and doesn't leave the machine.

    python3 app/appscan.py /path/to/your/code --out out              # inventory + report, no network
    python3 app/aiconvert.py out/app-inventory.json                  # optional: AI conversion suggestions

Upload `out/app-inventory.json` in the Migration Console (task > Application > Upload code report); with "all my
tasks" ticked, each task gets the statements in the folder named after its schema. Read `out/app-report.md` first:
it lists every statement found (file and line, the SQL text, Easy / Medium / Hard).

AI is optional. aiconvert.py uses ANTHROPIC_API_KEY, MM_AI_CMD (any command that takes a prompt and prints the
answer) or Claude Code if installed. It sends the SQL statements with data-like string values masked, never your
files or table data. Suggestions are only accepted after the console proves them on both databases.
"""


def code_kit():
    buf = io.BytesIO()
    root = "crdb-code-diagnostic"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for fn in ("rules.py", "extract.py", "appscan.py", "aiconvert.py"):
            z.write(os.path.join(MM_HOME, "app", fn), f"{root}/app/{fn}")
        z.writestr(f"{root}/README.md", CODE_KIT_README)
    return buf.getvalue()


def scn_args(b):
    """The CDC starting point chosen in the console: an SCN or a source time, plus an optional checkpoint reset."""
    scn, at = str(b.get("scn") or "").strip(), str(b.get("scn_time") or "").strip()
    if scn and not re.match(r"^\d{1,20}$", scn):
        raise ValueError("the SCN must be a whole number")
    if at and not re.match(r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2})?$", at):
        raise ValueError("the time must look like 2026-11-03 14:00:00")
    if scn and at:
        raise ValueError("choose an SCN or a time, not both")
    return (["--scn", scn] if scn else ["--scn-time", at.replace("T", " ")] if at else []) + (["--reset"] if b.get("reset") and (scn or at) else [])


def sizing_args(b):
    """Sizing knobs from the console, checked like scn_args before they reach `mm size`."""
    spec = {"growth": (float, 1, 10), "peak_factor": (float, 1, 20), "regions": (int, 1, 9), "rf": (int, 3, 5), "vcpu_per_node": (int, 2, 64)}
    args = []
    for k, (typ, lo, hi) in spec.items():
        v = str(b.get(k) if b.get(k) is not None else "").strip()
        if not v:
            continue
        if not re.match(r"^\d{1,3}(\.\d{1,2})?$" if typ is float else r"^\d{1,2}$", v) or not lo <= typ(v) <= hi:
            raise ValueError(f"{k.replace('_', ' ')} must be a number from {lo} to {hi}")
        if k == "rf" and v not in ("3", "5"):
            raise ValueError("replication factor must be 3 or 5")
        if k == "vcpu_per_node" and v not in ("2", "4", "8", "16", "32", "48", "64"):
            raise ValueError("vCPU per node must be 2, 4, 8, 16, 32, 48 or 64")
        args += ["--" + k.replace("_", "-"), v]
    return args


def next_action(t):
    """What the big button does for the next phase."""
    n = t["next"]
    if not n:
        return None
    path = t["state"].get("path")
    m = {"collect": ["diagnose"], "assess": ["diagnose"], "convert": ["convert"], "prepare": ["prepare"], "load": ["load"],
         "replicate": ["replicate", "start"] if path == "online" else None, "finalize": ["finalize"], "verify": ["verify"],
         "cutover": ["cutover"], "retire": ["retire"]}
    return m.get(n["key"])


# ------------------------------------------------------------------ jobs
def current_job(name):
    with LOCK:
        js = [j for j in JOBS.values() if j["task"] == name]
    if not js:
        return None
    j = max(js, key=lambda x: x["started"])
    return {k: j[k] for k in ("id", "cmd", "status", "rc", "started", "ended")}


JOB_KEYS = ("id", "task", "cmd", "status", "rc", "started", "ended", "log", "args")


def save_jobs():
    """jobs.json in the console home: the step history survives a console or container restart. Caller holds LOCK."""
    keep = sorted(JOBS.values(), key=lambda j: j["started"])[-500:]
    jsave("jobs.json", {j["id"]: {k: j.get(k) for k in JOB_KEYS} for j in keep})


def load_jobs():
    """At start-up: steps that were running or queued when the console stopped are marked interrupted."""
    n = 0
    for jid, j in jload("jobs.json", {}).items():
        if j.get("status") in ("running", "queued"):
            j.update(status="interrupted", ended=j.get("ended") or time.time())
            n += 1
        JOBS[jid] = j
    with LOCK:
        save_jobs()
    if n:
        print(f"{n} step(s) were interrupted by the restart (shown as interrupted on their task)", flush=True)


def task_target_url(ws):
    p = os.path.join(ws, ".mm.env")
    if os.path.exists(p):
        m = re.search(r"^\s*(?:export\s+)?MM_TARGET_URL=['\"]?(.*?)['\"]?\s*$", open(p).read(), re.M)
        return m.group(1) if m else ""
    return ""


def resume_replication():
    """After a restart (container restart: every process is gone) put back the Replicators that were running.
    One still alive (only the console restarted) is simply reattached through its pidfile."""
    if os.environ.get("MM_CONSOLE_RESUME_REPLICATION", "1") != "1" or not os.path.isdir(WORKSPACES):
        return
    for n in sorted(os.listdir(WORKSPACES)):
        ws = os.path.join(WORKSPACES, n)
        try:
            st = json.load(open(os.path.join(ws, "mm-state.json")))
        except (OSError, ValueError):
            continue
        if not st.get("replicating") or not NAME_RE.match(n):
            continue
        if mm.bg_native() and mm.bg_status(ws, mm.repl_name(st)):
            print(f"{n}: replicator still running ({mm.bg_status(ws, mm.repl_name(st))}); reattached", flush=True)
            continue
        if not mm.bg_native():
            continue   # container mode: the toolbox container has its own restart story (podman ps)
        try:
            jid = start_job(n, ["replicate", "start"])
            print(f"{n}: replicator was running before the restart; resuming from its checkpoint (job {jid})", flush=True)
        except Exception as e:
            print(f"{n}: couldn't resume replication: {e}", flush=True)


MAX_JOBS = int(os.environ.get("MM_CONSOLE_MAX_JOBS", "3"))   # heavy steps at once; more wait in a queue
QUEUE = []


def start_job(name, args, confirmed=False):
    ws = ws_of(name)
    with LOCK:
        if any(j["task"] == name and j["status"] in ("running", "queued") for j in JOBS.values()):
            raise RuntimeError("a step is already running for this task")
        jid = secrets.token_hex(6)
        if sum(1 for j in JOBS.values() if j["status"] == "running") >= MAX_JOBS:
            JOBS[jid] = {"id": jid, "task": name, "cmd": "mm " + " ".join(args), "status": "queued", "rc": None,
                         "started": time.time(), "ended": None, "log": None, "args": args}
            QUEUE.append((jid, name, args, confirmed))
            save_jobs()
            return jid
    return _launch(jid, name, args, confirmed)


def _next_in_queue():
    with LOCK:
        if not QUEUE or sum(1 for j in JOBS.values() if j["status"] == "running") >= MAX_JOBS:
            return
        jid, name, args, confirmed = QUEUE.pop(0)
    _launch(jid, name, args, confirmed)


def _launch(jid, name, args, confirmed):
    ws = ws_of(name)
    if is_scratch(task_target_url(ws)):
        try:
            scratch_up()   # on demand: the first step that needs the built-in CockroachDB starts it
        except Exception as e:
            print(f"scratch CockroachDB: {e}", file=sys.stderr, flush=True)
    with LOCK:
        log = os.path.join(ws, "logs", f"console-{time.strftime('%Y%m%d-%H%M%S')}-{args[0]}.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        # a step gets its connections only from its own task's .mm.env, never from the console's environment
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT"))}
        env = ai_env(env)   # AI exactly as the admin set it (off by default)
        env.update(MM_WORKSPACE=ws, PYTHONUNBUFFERED="1")
        if confirmed:
            env["MM_YES"] = "1"
        f = open(log, "w")
        proc = subprocess.Popen([sys.executable, MM_BIN, *args], stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, cwd=ws)
        JOBS[jid] = {"id": jid, "task": name, "cmd": "mm " + " ".join(args), "proc": proc, "log": log, "status": "running",
                     "rc": None, "started": time.time(), "ended": None, "fh": f, "args": args}
        save_jobs()

    def wait():
        rc = proc.wait()
        with LOCK:
            j = JOBS[jid]
            j.update(status="succeeded" if rc == 0 else "failed", rc=rc, ended=time.time())
            j["fh"].close()
            save_jobs()
        _next_in_queue()
    threading.Thread(target=wait, daemon=True).start()
    return jid


def job_log(jid, offset):
    with LOCK:
        j = JOBS.get(jid)
    if not j:
        return None
    if j["status"] == "queued":
        ahead = next((i for i, q in enumerate(QUEUE) if q[0] == jid), 0)
        return {"text": "", "offset": offset, "status": "running", "queued": ahead + 1, "rc": None, "cmd": j["cmd"]}
    with open(j["log"], errors="replace") as f:
        f.seek(offset)
        txt = f.read()
        pos = f.tell()
    return {"text": ANSI.sub("", txt), "offset": pos, "status": j["status"], "rc": j["rc"], "cmd": j["cmd"]}


# ------------------------------------------------------------------ diagnostic kit
def diagnostic_kit():
    buf = io.BytesIO()
    root = "crdb-oracle-diagnostic"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for base, _, files in os.walk(os.path.join(MM_HOME, "collectors", "oracle")):
            for fn in files:
                p = os.path.join(base, fn)
                z.write(p, os.path.join(root, os.path.relpath(p, MM_HOME)))
        z.write(os.path.join(MM_HOME, "collectors", "render_report.py"), f"{root}/collectors/render_report.py")
        z.write(os.path.join(MM_HOME, "bin", "osql"), f"{root}/bin/osql")   # the Oracle client: pure Python, no Instant Client
        z.writestr(f"{root}/01-create-diagnostic-user.sql", GRANTS_SQL)
        z.writestr(f"{root}/README.md", KIT_README)
    return buf.getvalue()


GRANTS_SQL = """-- Run as SYSDBA inside the PDB you want to migrate (or CDB$ROOT for a non-CDB).
-- Creates a read-only user that can only read the data dictionary: no access to table data.
CREATE USER mm_collect IDENTIFIED BY "<choose-a-strong-password>";
GRANT CREATE SESSION TO mm_collect;
GRANT SELECT_CATALOG_ROLE TO mm_collect;
GRANT SELECT ANY DICTIONARY TO mm_collect;
-- Drop it afterwards:  DROP USER mm_collect;
"""

KIT_README = """# CockroachDB migration: Oracle diagnostic kit

Read-only. It queries Oracle data-dictionary views (DBA_*, V$) and writes a JSON
summary of object counts, types, PL/SQL size, workload shape and replication
prerequisites. It reads no table data and changes nothing.

## 1. Create the read-only user (DBA, 1 minute)
Run `01-create-diagnostic-user.sql` as SYSDBA in the PDB.

## 2. Run the collector (1 to 5 minutes)

No Oracle client is needed: the kit's bin/osql talks to Oracle through python-oracledb
in thin mode (pure Python). It needs Oracle 12.1 or later, and it can't use Oracle
Native Network Encryption: if the listener requires NNE, connect over TLS (TCPS) or use option C.

Option A, any machine with python3 3.9+:

    python3 -m pip install oracledb
    bash collectors/oracle/collect.sh "mm_collect/<password>@//<db-host>:1521/<PDB_SERVICE>" ./out

Option B, docker/podman (nothing to install):

    docker run --rm -v "$PWD":/kit -w /kit python:3.12-slim \\
      bash -c 'pip -q install oracledb && bash collectors/oracle/collect.sh "mm_collect/<password>@//<db-host>:1521/<PDB_SERVICE>" ./out'

Option C, a machine with SQL*Plus (Oracle Instant Client) and python3:

    MM_SQLPLUS=sqlplus bash collectors/oracle/collect.sh "mm_collect/<password>@//<db-host>:1521/<PDB_SERVICE>" ./out

Optional: `COLLECTOR_NO_SQL_TEXT=1` leaves SQL statement text out;
`MM_ORACLE_AWR=1` adds 7 days of AWR history (only if Diagnostics Pack is licensed).

## 3. Review and send
Read `out/collector-report.md`, then send `out/collector-output.json` to your
Cockroach Labs contact. It contains object names and counts only.
"""


# ------------------------------------------------------------------ HTTP
class H(BaseHTTPRequestHandler):
    server_version = "MigrationConsole/1.0"

    def log_message(self, fmt, *args):
        if "/api/jobs/" not in (args[0] if args else ""):
            sys.stderr.write("%s %s\n" % (time.strftime("%H:%M:%S"), fmt % args))

    # helpers
    def send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 50 * 1024 * 1024:
            raise ValueError("request too large")
        raw = self.rfile.read(n) if n else b""
        return json.loads(raw or b"{}")

    def user(self):
        c = http.cookies.SimpleCookie(self.headers.get("Cookie") or "")
        sid = c.get("mmsid")
        s = SESSIONS.get(sid.value) if sid else None
        if s and s["exp"] > time.time():
            s["exp"] = time.time() + 8 * 3600
            return s["user"]
        # --- SSO hook (trusted-header sign-in; documented at the top of ext/brand.py, which supplies SSO_USER).
        # Off unless MM_CONSOLE_TRUSTED_EMAIL_HEADER is set; only honoured from an authenticating proxy on this host.
        _sso_hdr = os.environ.get("MM_CONSOLE_TRUSTED_EMAIL_HEADER", "").strip()
        if _sso_hdr and self.client_address[0] in ("127.0.0.1", "::1") and self.headers.get(_sso_hdr) and callable(globals().get("SSO_USER")):
            return globals()["SSO_USER"](self, self.headers.get(_sso_hdr))
        # --- end SSO hook
        return None

    def same_origin(self):
        o = self.headers.get("Origin")
        return not o or urllib.parse.urlparse(o).netloc in (self.headers.get("Host"), PUBLIC_ORIGIN)

    def client(self):
        """Viewer address: CloudFront's X-Forwarded-For is only trusted once the origin secret has been checked."""
        if ORIGIN_SECRET and self.headers.get("X-MM-Origin") == ORIGIN_SECRET:
            return (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or self.client_address[0]
        return self.client_address[0]

    def origin_ok(self):
        # direct (non-CloudFront) access is only allowed from this machine, e.g. through the SSH tunnel
        if not ORIGIN_SECRET or self.client_address[0] in ("127.0.0.1", "::1"):
            return True
        return hmac.compare_digest(self.headers.get("X-MM-Origin") or "", ORIGIN_SECRET)

    # routing
    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        u = urllib.parse.urlparse(self.path)
        path, q = u.path, urllib.parse.parse_qs(u.query)
        try:
            if method == "GET" and path == "/api/health":   # no sign-in or origin secret: HEALTHCHECK, load balancers, the host
                return self.send(200, {"ok": True, "version": VERSION})
            if not self.origin_ok():
                return self.send(403, {"error": "forbidden"})
            if method == "GET" and path in ("/", "/index.html"):
                return self.send(200, open(os.path.join(HERE, "index.html"), "rb").read(), "text/html; charset=utf-8",
                                 headers={"Cache-Control": "no-store"})   # a redeploy shows up on the next load
            if path == "/api/setup" and method == "GET":
                return self.send(200, {"needs_setup": not jload("users.json", {}), "mode": MODE,
                                       "signup": SANDBOX and bool(sandbox_cfg().get("invite"))})
            if path == "/api/setup" and method == "POST":
                b = self.body()
                if not re.match(r"^[A-Za-z0-9._-]{3,40}$", b.get("username", "")) or len(b.get("password", "")) < 10:
                    return self.send(400, {"error": "username 3+ characters, password 10+ characters"})
                rec_ = {"pw": hash_pw(b["password"]), "created": time.time(), "role": "admin", "slug": "admin"}

                def first(users):
                    if users:
                        return False
                    users[b["username"]] = rec_
                    return True
                if not jupdate("users.json", {}, first):
                    return self.send(403, {"error": "already set up"})
                return self.login(b["username"])
            if path == "/api/signup" and method == "POST":
                if not SANDBOX or not sandbox_cfg().get("invite"):
                    return self.send(403, {"error": "sign-up is not enabled"})
                if not self.same_origin():
                    return self.send(403, {"error": "cross-origin request refused"})
                if throttled(self.client()):
                    return self.send(429, {"error": "too many attempts; try again in 10 minutes"})
                b = self.body()
                email = (b.get("email") or "").strip().lower()
                if not hmac.compare_digest(b.get("invite") or "", sandbox_cfg()["invite"]):
                    failed(self.client()); time.sleep(1)
                    return self.send(403, {"error": "that invite code isn't valid"})
                if not ALLOWED_EMAIL.match(email):
                    return self.send(400, {"error": "use your @cockroachlabs.com email address"})
                if len(b.get("password") or "") < 10:
                    return self.send(400, {"error": "password: 10 or more characters"})
                pw_hash = hash_pw(b["password"])

                def add(users):
                    if email in users:
                        return False
                    slug = base = re.sub(r"[^a-z0-9]+", "-", email.split("@")[0]).strip("-")[:20] or "user"
                    taken = {u.get("slug") for u in users.values()}
                    i = 2
                    while slug in taken:
                        slug = f"{base[:17]}-{i}"; i += 1
                    users[email] = {"pw": pw_hash, "created": time.time(), "role": "user", "slug": slug, "name": (b.get("name") or "")[:80]}
                    return True
                if not jupdate("users.json", {}, add):
                    return self.send(400, {"error": "an account with that email exists; sign in instead"})
                ensure_sandbox_db(email)
                threading.Thread(target=create_lab_schema, args=(email,), daemon=True).start()
                return self.login(email)
            if path == "/api/login" and method == "POST":
                if throttled(self.client()):
                    return self.send(429, {"error": "too many attempts; try again in 10 minutes"})
                b = self.body()
                name = (b.get("username") or "").strip()
                users = jload("users.json", {})
                name = name if name in users else name.lower()
                u_ = users.get(name)
                if not u_ or not check_pw(b.get("password", ""), u_["pw"]):
                    failed(self.client()); time.sleep(1)
                    return self.send(401, {"error": "incorrect username or password"})
                return self.login(name)
            if path == "/api/logout" and method == "POST":
                c = http.cookies.SimpleCookie(self.headers.get("Cookie") or "")
                if c.get("mmsid"):
                    SESSIONS.pop(c["mmsid"].value, None)
                return self.send(200, {"ok": True}, headers={"Set-Cookie": f"mmsid=; Max-Age=0; Path=/; HttpOnly; SameSite=Strict{'; Secure' if SECURE_COOKIE else ''}"})

            user = self.user()
            if not user:
                return self.send(401, {"error": "sign in"})
            if method != "GET" and not self.same_origin():
                return self.send(403, {"error": "cross-origin request refused"})
            return self.api(method, path, q, user)
        except (ValueError, KeyError, RuntimeError) as e:
            return self.send(400, {"error": str(e)})
        except FileNotFoundError as e:
            return self.send(404, {"error": f"not found: {os.path.basename(str(e.filename or e))}"})
        except Exception as e:  # keep the console alive; show the error
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})

    def login(self, username):
        sid = secrets.token_urlsafe(32)
        SESSIONS[sid] = {"user": username, "exp": time.time() + 8 * 3600}
        return self.send(200, {"ok": True, "user": username},
                         headers={"Set-Cookie": f"mmsid={sid}; Path=/; HttpOnly; SameSite=Strict; Max-Age=28800{'; Secure' if SECURE_COOKIE else ''}"})

    def api(self, method, path, q, user):
        if path == "/api/me":
            return self.send(200, {"user": user, "toolbox": bool(mm.runtime()), "mm_home": MM_HOME, "mode": MODE,
                                   "admin": is_admin(user), "name": user_rec(user).get("name") or user,
                                   "sandbox_db": sandbox_db(user) if SANDBOX else None, "lab_schema": lab_schema(user),
                                   "lab_schema_status": "ready" if lab_schema(user) == "APP" else user_rec(user).get("lab_schema_status", "missing")})
        if path == "/api/lab/schema" and method == "POST" and SANDBOX:
            st_ = user_rec(user).get("lab_schema_status", "missing")
            if st_ == "creating":
                raise RuntimeError("your lab schema is being created; give it a minute")
            if st_ == "ready":
                raise RuntimeError("your lab schema already exists")
            threading.Thread(target=create_lab_schema, args=(user,), daemon=True).start()
            return self.send(200, {"ok": True, "schema": lab_schema(user)})
        if path == "/api/lab" and method == "GET":
            if lab_unavailable():
                return self.send(200, {"unavailable": lab_unavailable()})
            return self.send(200, lab_status(lab_schema(user)) if SANDBOX or os.path.exists(LAB_SH) else {})
        if path == "/api/lab/workload" and method == "POST":
            b = self.body()
            act, level = b.get("action"), b.get("level") or "light"
            if act not in ("start", "stop") or level not in ("light", "heavy"):
                raise ValueError("start (light|heavy) or stop")
            r = lab_run(["workload", act] + ([level] if act == "start" else []) + ["--schema", lab_schema(user)])
            return self.send(200 if r.returncode == 0 else 500, {"text": ANSI.sub("", r.stdout + r.stderr).strip()})
        if path == "/api/sandbox/reset" and method == "POST" and SANDBOX:
            for n, meta in jload("tasks.json", {}).items():
                if meta.get("created_by") == user and replication_holder(lab_schema(user), "lab-oracle") == n:
                    raise RuntimeError(f"task {n} is replicating; stop it (or cut over) first")
            tgt = sandbox_endpoints(user)["my-cockroachdb"]
            url, _ = endpoint_url(dict(tgt, database="defaultdb"))
            r = crdb_cli(url, f"DROP DATABASE IF EXISTS {sandbox_db(user)} CASCADE; CREATE DATABASE {sandbox_db(user)};")
            if r.returncode:
                raise RuntimeError(r.stderr.strip()[-200:])
            return self.send(200, {"ok": True, "database": sandbox_db(user)})

        # ---- endpoints
        if path == "/api/apps" and method == "GET":
            apps = apps_for(user)
            return self.send(200, [{"id": k, "title": v["title"], "runnable": v["runnable"], "builtin": v["builtin"], "files": app_files(k, apps),
                                    "owner": v.get("owner"), "traffic": traffic_status(k) if v["runnable"] else None} for k, v in apps.items()])
        if path == "/api/apps/import" and method == "POST":
            b = self.body()
            app_id = re.sub(r"[^a-z0-9-]+", "-", str(b.get("name") or "").lower()).strip("-")[:40]
            if not app_id or app_id in APPS:
                raise ValueError("give the application a name (letters, digits, dashes) that isn't already taken")
            data = base64.b64decode(b.get("content") or "")
            if not data or len(data) > APP_UPLOAD_MAX or not zipfile.is_zipfile(io.BytesIO(data)):
                raise ValueError("upload a zip of up to 20 MB")
            cur = jload("apps.json", {}).get(app_id)
            if cur and cur.get("owner") != user and not is_admin(user):
                raise ValueError("that name is taken")
            dst = os.path.join(HOME, "apps", app_id)
            n = unpack_zip(dst, data)
            title = str(b.get("title") or "").strip()[:120] or f"Imported application ({n} files)"
            jupdate("apps.json", {}, lambda d: d.__setitem__(app_id, {"title": title, "path": dst, "owner": user,
                                                                     "created": time.strftime("%Y-%m-%d %H:%M"), "files": n}))
            return self.send(200, {"id": app_id, "files": n})
        m = re.match(r"^/api/apps/([a-z0-9-]+)/(file|run|traffic|delete)$", path)
        if m:
            app_id, what = m.groups()
            apps = apps_for(user)
            if app_id not in apps:
                return self.send(404, {"error": "no such application"})
            if what == "file":
                return self.send(200, {"path": q.get("path", [""])[0], "text": app_file(app_id, q.get("path", [""])[0], apps)})
            if what == "delete" and method == "POST":
                if apps[app_id]["builtin"]:
                    raise ValueError("built-in applications can't be removed")
                shutil.rmtree(apps[app_id]["path"], ignore_errors=True)
                jupdate("apps.json", {}, lambda d: d.pop(app_id, None))
                return self.send(200, {"ok": True})
            if not apps[app_id]["runnable"]:
                raise ValueError("this application is for browsing and scanning (running needs a known entry point)")
            if what == "run" and method == "POST":
                t0 = time.time()
                r = subprocess.run([mm.app_python(), "-m", "acme", "report"], cwd=APPS[app_id]["path"], env=app_env(),
                                   capture_output=True, text=True, timeout=180)
                return self.send(200, {"ok": r.returncode == 0, "output": (r.stdout + r.stderr)[-8000:], "seconds": round(time.time() - t0, 1),
                                       "source": app_source_ep()[0]})
            if what == "traffic" and method == "GET":
                return self.send(200, traffic_status(app_id))
            if what == "traffic" and method == "POST":
                b = self.body()
                cur = TRAFFIC.get(app_id)
                if b.get("action") == "stop":
                    if cur and cur["proc"].poll() is None:
                        cur["proc"].terminate()
                        try:
                            cur["proc"].wait(timeout=20)
                        except subprocess.TimeoutExpired:
                            cur["proc"].kill()
                    return self.send(200, traffic_status(app_id))
                if cur and cur["proc"].poll() is None:
                    raise RuntimeError("live traffic is already running")
                rate = max(1, min(int(b.get("rate") or 5), 20))
                log = os.path.join(HOME, f"traffic-{app_id}.log")
                proc = subprocess.Popen([mm.app_python(), "-m", "acme", "workload", "--rate", str(rate)], cwd=APPS[app_id]["path"],
                                        env=app_env(), stdout=open(log, "w"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
                TRAFFIC[app_id] = {"proc": proc, "log": log, "started": time.time(), "by": user}
                return self.send(200, traffic_status(app_id))
        m = re.match(r"^/api/endpoints/([A-Za-z0-9_.-]+)/explore$", path)
        if m and method == "POST":
            ep = endpoints_for(user).get(m.group(1))
            if not ep:
                return self.send(404, {"error": "no such endpoint"})
            table = self.body().get("table")
            try:
                data = explore_oracle(user, ep, table) if ep["engine"] == "oracle" else explore_crdb(user, ep, table)
            except SystemExit as e:
                raise ValueError(str(e)[-300:])
            return self.send(200, {"engine": ep["engine"], "data": data})
        if path == "/api/kit/runs" and method == "GET":
            return self.send(200, [{k: v for k, v in r.items() if k != "dir"} | {"files": kit_files(r)}
                                   for r in sorted(KITRUNS.values(), key=lambda r: -r["started"]) if r["user"] == user or is_admin(user)])
        if path == "/api/kit/upload" and method == "POST":
            b = self.body()
            kind, label, fn = kit_upload(b.get("content") or "")
            name = re.sub(r"[^\w. -]", "", str(b.get("filename") or ""))[:60]
            rid = kit_run(user, kind, f"{label}, uploaded{(' as ' + name) if name else ''}", fn, background=False)
            return self.send(200, {"run": rid, "kind": kind, "status": KITRUNS[rid]["status"], "error": KITRUNS[rid]["error"]})
        if path == "/api/kit/oracle/run" and method == "POST":
            ep = endpoints_for(user).get(self.body().get("endpoint", ""))
            if not ep or ep["engine"] != "oracle":
                raise ValueError("pick an Oracle source endpoint")
            return self.send(200, {"run": kit_run(user, "oracle", f"Oracle diagnostic kit on {ep['id']}", run_oracle_kit(ep))})
        if path == "/api/kit/code/run" and method == "POST":
            b = self.body()
            apps = apps_for(user)
            if b.get("app") not in apps:
                raise ValueError("pick an application")
            use_ai = bool(b.get("ai"))
            return self.send(200, {"run": kit_run(user, "code", f"Code diagnostic kit on {b['app']}" + (" with AI" if use_ai else ""),
                                                  run_code_kit(b["app"], use_ai, apps))})
        m = re.match(r"^/api/kit/runs/([a-f0-9]+)(?:/(file|use))?$", path)
        if m:
            r = KITRUNS.get(m.group(1))
            if not r or not (r["user"] == user or is_admin(user)):
                return self.send(404, {"error": "no such run"})
            if m.group(2) == "file":
                name = q.get("name", [""])[0]
                if name not in [f["name"] for f in kit_files(r)]:
                    raise ValueError("no such file")
                body = open(os.path.join(r["dir"], "out", name), "rb").read()
                disp = {"Content-Disposition": f'attachment; filename="{name}"'} if q.get("download") else None
                return self.send(200, body, "application/json" if name.endswith(".json") else "text/plain; charset=utf-8", headers=disp)
            if m.group(2) == "use" and method == "POST":
                if r["status"] != "done":
                    raise ValueError("the run hasn't finished")
                mine = [n for n in sorted(os.listdir(WORKSPACES)) if os.path.exists(os.path.join(WORKSPACES, n, "blueprint.yaml"))
                        and can_see(user, n) and (not SANDBOX or jload("tasks.json", {}).get(n, {}).get("created_by") == user)]
                done = {}
                if r["kind"] == "code":
                    inv = json.load(open(os.path.join(r["dir"], "out", "app-inventory.json")))
                    for n in mine:
                        done[n] = attach_report(n, inv)["statements"]
                        jupdate("tasks.json", {}, lambda d, n=n: d.setdefault(n, {}).update(app_report_name=r["label"]))
                else:   # Oracle result: start Diagnose from it on every task that hasn't run one
                    src = os.path.join(r["dir"], "out", "collector-output.json")
                    for n in mine:
                        if next((p["status"] for p in read_task(n)["phases"] if p["key"] == "collect"), "") == "done":
                            continue
                        dst = os.path.join(ws_of(n), "collector"); os.makedirs(dst, exist_ok=True)
                        shutil.copy(src, os.path.join(dst, "collector-output.json"))
                        start_job(n, ["diagnose", "--from-file", os.path.join(dst, "collector-output.json")])
                        done[n] = "diagnose started"
                return self.send(200, {"tasks": done})
            return self.send(200, {k: v for k, v in r.items() if k != "dir"} | {"files": kit_files(r)})
        if path == "/api/ai" and method == "GET":
            c = ai_cfg()
            return self.send(200, {"enabled": c["provider"] != "off", "label": aiconvert.describe(c), "why": c.get("why")})
        if path == "/api/account/password" and method == "POST":
            b = self.body()
            rec_ = user_rec(user)
            if not check_pw(b.get("current", ""), rec_.get("pw", "")):
                time.sleep(1)
                return self.send(400, {"error": "the current password isn't right"})
            if len(b.get("new", "")) < 10:
                raise ValueError("use at least 10 characters")
            jupdate("users.json", {}, lambda us: us[user].update(pw=hash_pw(b["new"])))
            for sid in [k for k, v in SESSIONS.items() if v["user"] == user]:   # sign out other sessions of this user
                if sid != (http.cookies.SimpleCookie(self.headers.get("Cookie") or "").get("mmsid") or type("x", (), {"value": None})).value:
                    SESSIONS.pop(sid, None)
            return self.send(200, {"ok": True})
        if path == "/api/settings/invite":
            if not is_admin(user) or not SANDBOX:
                return self.send(403, {"error": "admin only, shared console"})
            if method == "POST":   # a new code: the old one stops working for new sign-ups (existing accounts are unaffected)
                code = "-".join(secrets.token_hex(2) for _ in range(3))
                jupdate("sandbox.json", {}, lambda c: c.__setitem__("invite", code))
                os.chmod(os.path.join(HOME, "sandbox.json"), 0o600)
            return self.send(200, {"invite": sandbox_cfg().get("invite", ""), "domain": "@cockroachlabs.com",
                                   "url": os.environ.get("MM_CONSOLE_PUBLIC_ORIGIN", "")})
        if path.startswith("/api/settings/ai"):
            if not is_admin(user):
                return self.send(403, {"error": "admin only"})
            if path == "/api/settings/ai" and method == "GET":
                a = ai_settings()
                env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_AI_", "ANTHROPIC_API_KEY"))}
                return self.send(200, {"provider": a.get("provider", "off"), "model": a.get("model", ""), "command": a.get("command", ""),
                                       "has_key": bool(a.get("api_key") or SERVER_AI_KEY), "cli_found": aiconvert.config(env)["provider"] == "cli"})
            if path == "/api/settings/ai" and method == "POST":
                b = self.body()
                if b.get("provider") not in AI_PROVIDERS:
                    raise ValueError("provider: off, cli, anthropic or command")
                def upd(a):
                    a["provider"] = b["provider"]
                    a["model"] = (b.get("model") or "").strip()[:80]
                    a["command"] = (b.get("command") or "").strip()[:300]
                    if b.get("api_key"):
                        a["api_key"] = b["api_key"].strip()
                    if b.get("clear_key"):
                        a.pop("api_key", None)
                jupdate("ai.json", {"provider": "off"}, upd)
                os.chmod(os.path.join(HOME, "ai.json"), 0o600)
                c = ai_cfg()
                return self.send(200, {"enabled": c["provider"] != "off", "label": aiconvert.describe(c), "why": c.get("why")})
            if path == "/api/settings/ai/test" and method == "POST":
                c = ai_cfg()
                t0 = time.time()
                try:
                    out = aiconvert.ask("Reply with exactly the word OK.", c, timeout=180)
                except Exception as e:
                    return self.send(200, {"ok": False, "detail": str(e)[:300]})
                return self.send(200, {"ok": "OK" in out.upper(), "detail": out.strip()[:200], "seconds": round(time.time() - t0, 1)})
        if path == "/api/endpoints" and method == "GET":
            return self.send(200, [dict(public_ep(e), locked=SANDBOX and e["id"] in locked_ids())
                                   for e in endpoints_for(user).values()])
        if path == "/api/endpoints" and method == "POST":
            b = self.body()
            eps = jload("endpoints.json", {})
            if not NAME_RE.match(b.get("id", "")):
                raise ValueError("identifier: lower-case letters, digits and dashes")
            if SANDBOX and b["id"] in locked_ids():
                raise ValueError("that identifier is reserved for the lab endpoints")
            check_reachable_host(b.get("host") or "", is_admin(user))
            if b.get("engine") not in ("oracle", "cockroachdb") or not b.get("host") or not b.get("username"):
                raise ValueError("engine, host and username are required")
            if b["engine"] == "oracle" and not b.get("service"):
                raise ValueError("Oracle needs the PDB service name")
            key = ep_key(user, b["id"])
            old = eps.get(key, {})
            ep = {k: b.get(k) for k in ("id", "engine", "role", "host", "port", "service", "cdb_service", "database", "sslmode",
                                       "username", "description", "deployment", "flavor")}
            ep["password"] = b.get("password") or old.get("password", "")
            ep["last_test"] = old.get("last_test")
            if SANDBOX:
                ep["owner"] = user
            pem = (b.get("ca_pem") or "").strip()
            if pem:
                if "BEGIN CERTIFICATE" not in pem or len(pem) > 20000:
                    raise ValueError("CA certificate: paste the PEM text (-----BEGIN CERTIFICATE----- ...)")
                ep["ca_pem"] = pem
            elif old.get("ca_pem") and not b.get("clear_ca"):
                ep["ca_pem"] = old["ca_pem"]
            if ep.get("ca_pem"):
                ep["ca_file"] = cert_path(user, b["id"])
                with open(ep["ca_file"], "w") as f:
                    f.write(ep["ca_pem"] + "\n")
            jupdate("endpoints.json", {}, lambda d: d.__setitem__(key, ep))
            return self.send(200, public_ep(ep))
        m = re.match(r"^/api/endpoints/([a-z0-9-]+)(/test)?$", path)
        if m:
            eps = endpoints_for(user)
            ep = eps.get(m.group(1)) or (_ for _ in ()).throw(ValueError("no such endpoint"))
            if m.group(2) and method == "POST":
                if SANDBOX and m.group(1) == "my-cockroachdb":
                    ensure_sandbox_db(user)
                if SANDBOX and m.group(1) not in locked_ids():
                    check_reachable_host(ep["host"], is_admin(user))   # re-check: DNS can change after saving
                res = test_endpoint(ep)
                key = ep_key(user, m.group(1))
                jupdate("endpoints.json", {}, lambda d: d[key].__setitem__("last_test", {"ok": res["ok"], "at": res["tested_at"]}) if key in d else None)
                return self.send(200, res)
            if method == "DELETE":
                if SANDBOX and m.group(1) in locked_ids():
                    raise ValueError("the lab endpoints can't be deleted")
                jupdate("endpoints.json", {}, lambda d: d.pop(ep_key(user, m.group(1)), None))
                return self.send(200, {"ok": True})

        # ---- tasks
        if path == "/api/tasks" and method == "GET":
            out = []
            if os.path.isdir(WORKSPACES):
                for n in sorted(os.listdir(WORKSPACES)):
                    if NAME_RE.match(n) and os.path.exists(os.path.join(WORKSPACES, n, "blueprint.yaml")) and can_see(user, n):
                        try:
                            t = read_task(n)
                            out.append({k: t[k] for k in ("name", "customer", "next", "state", "job", "meta")} | {"done": sum(p["status"] == "done" for p in t["phases"])})
                        except Exception as e:
                            out.append({"name": n, "error": str(e)})
            return self.send(200, out)
        if path == "/api/tasks" and method == "POST":
            b = self.body()
            name = b.get("name", "")
            if SANDBOX and not name.startswith(slug_of(user) + "-"):
                name = f"{slug_of(user)}-{name}"[:41]   # task names are per user in the shared console
            ws = ws_of(name)
            if os.path.exists(os.path.join(ws, "blueprint.yaml")):
                raise ValueError("a task with that name exists")
            eps = endpoints_for(user)
            if SANDBOX:
                ensure_sandbox_db(user)
            src, tgt = eps.get(b.get("source")), eps.get(b.get("target"))
            if not src or src["engine"] != "oracle" or not tgt or tgt["engine"] != "cockroachdb":
                raise ValueError("pick an Oracle source endpoint and a CockroachDB target endpoint")
            schema = (b.get("schema") or "").upper()
            app_user, app_pw = check_app_login_fields(b)
            if SANDBOX and src["id"] == "lab-oracle" and not is_admin(user):
                if user_rec(user).get("lab_schema_status") != "ready":
                    raise ValueError("your lab Oracle schema isn't ready yet (Dashboard › Lab controls)")
                schema = lab_schema(user)   # sandbox users migrate their own copy of the lab schema
            shared = (sandbox_cfg().get("shared_sources") or {}).get(src["id"]) if SANDBOX else None
            if shared and shared.get("schemas") and schema not in shared["schemas"]:
                raise ValueError(f"{src['id']} offers these schemas: {', '.join(shared['schemas'])}")
            if not re.match(r"^[A-Z][A-Z0-9_$#]{0,127}$", schema):
                raise ValueError("schema: the Oracle schema (owner) to migrate")
            args = [sys.executable, MM_BIN, "start", name, "--schema", schema, "--target", b.get("tier") or "self-hosted",
                    "--customer", b.get("customer") or name]
            if b.get("downtime_minutes"):
                args += ["--downtime-minutes", str(int(b["downtime_minutes"]))]
            r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, MM_WORKSPACES=WORKSPACES))
            if r.returncode:
                raise RuntimeError(ANSI.sub("", r.stderr or r.stdout)[-300:])
            if tgt.get("ca_pem"):   # the toolbox only sees the workspace, so the CA certificate goes with the task
                os.makedirs(os.path.join(ws, "certs"), exist_ok=True)
                with open(os.path.join(ws, "certs", "target-ca.crt"), "w") as f:
                    f.write(tgt["ca_pem"] + "\n")
                tgt = dict(tgt, ca_file=os.path.join(ws, "certs", "target-ca.crt"))
            su, scdb = endpoint_url(src)
            tu, _ = endpoint_url(tgt)
            with open(os.path.join(ws, ".mm.env"), "w") as f:
                f.write(f"# written by the Migration Console from endpoints {src['id']} and {tgt['id']}\n")
                f.write(f"MM_SOURCE_URL='{su}'\nMM_TARGET_URL='{tu}'\n")
                if scdb:
                    f.write(f"MM_SOURCE_CDB_URL='{scdb}'\n")
                if src.get("flavor") == "rds":
                    f.write("MM_SOURCE_FLAVOR='rds'\n")
                if shared and shared.get("app_password"):   # shared demo source: app statements run as the schema owner
                    f.write("MM_APP_SOURCE_URL='oracle://%s:%s@%s:%s/%s'\n" % (schema, urllib.parse.quote(shared["app_password"], safe=""),
                                                                           src["host"], src["port"], src["service"]))
                if src["id"] == "lab-oracle":   # lab: application statements run as the schema owner, so writes are proven too
                    r2 = lab_run(["app-url", schema], timeout=60)
                    if r2.returncode == 0 and r2.stdout.startswith("oracle://"):
                        f.write(f"MM_APP_SOURCE_URL='{r2.stdout.strip()}'\n")
                elif app_user and not shared:   # the user's own Oracle: a login that can run the schema's code and statements
                    f.write("MM_APP_SOURCE_URL='oracle://%s:%s@%s:%s/%s'\n" % (urllib.parse.quote(app_user, safe=""), urllib.parse.quote(app_pw, safe=""),
                                                                           src["host"], src.get("port") or 1521, src["service"]))
            os.chmod(os.path.join(ws, ".mm.env"), 0o600)
            new_meta = {"source": src["id"], "target": tgt["id"], "source_key": src["id"] if src["id"] == "lab-oracle" or shared else f"{user}/{src['id']}",
                           "created_by": user, "created": time.strftime("%Y-%m-%d %H:%M"),
                           "app_users": b.get("app_users", ""), "customer": b.get("customer")}
            jupdate("tasks.json", {}, lambda d: d.__setitem__(name, new_meta))
            return self.send(200, read_task(name))
        m = re.match(r"^/api/tasks/([a-z0-9-]+)(/[A-Za-z0-9/._-]+)?$", path)   # file paths are checked against an allow-list below
        if m:
            name, sub = m.group(1), (m.group(2) or "")
            ws = ws_of(name)
            if not can_see(user, name) or not os.path.exists(os.path.join(ws, "blueprint.yaml")):
                return self.send(404, {"error": f"no task called {name}" + (f" (on this console your tasks start with {slug_of(user)}-)" if SANDBOX else "")})
            if sub == "" and method == "GET":
                t = read_task(name)
                t["action"] = next_action(t)
                return self.send(200, t)
            if sub == "/run" and method == "POST":
                b = self.body()
                act = b.get("action") or []
                allowed = {("diagnose",), ("decide", "offline"), ("decide", "online"), ("convert",), ("prepare",), ("load",),
                           ("replicate", "start"), ("replicate", "stop"), ("finalize",), ("verify",), ("cutover",), ("retire",), ("report", "--no-open"),
                           ("app",), ("auto",)}
                if len(act) == 2 and act[0] == "appconvert-item" and re.match(r"^[0-9a-f]{10}$", act[1] or ""):
                    if ai_cfg()["provider"] == "off":
                        raise ValueError("AI is off: an admin can turn it on in Settings. Everything else works without it.")
                    jid = start_job(name, ["appconvert", "--only", act[1], "--verify"])
                    return self.send(200, {"job": jid})
                if tuple(act) not in allowed:
                    raise ValueError("unknown action")
                args = list(act)
                if act in (["app"], ["auto"]):
                    src = app_source(name)
                    if act == ["app"] and not src:
                        raise ValueError("upload the application code first (a zip of the modules that use the database)")
                    if act == ["app"] and next((p["status"] for p in read_task(name)["phases"] if p["key"] == "verify"), None) != "done":
                        raise ValueError("the application check proves statements on the migrated data: run it after Validate")
                    if act == ["auto"]:
                        args += (["--app", src["path"]] if src and src["path"] else ["--app-report"] if src else []) + \
                                (["--writes-frozen"] if b.get("confirmed") else [])
                    elif src["path"]:
                        args += [src["path"]]
                if act == ["replicate", "start"]:
                    tm = jload("tasks.json", {}).get(name, {})
                    sch = json.load(open(os.path.join(ws, "mm-state.json"))).get("schema")
                    holder = replication_holder(sch, tm.get("source_key"))
                    if holder and holder != name:
                        raise RuntimeError(f"task {holder} is already replicating schema {sch} from this source; "
                                           "one replication per schema at a time")
                    args += scn_args(b)
                if act == ["load"]:
                    au = jload("tasks.json", {}).get(name, {}).get("app_users")
                    if au and re.match(r"^[A-Za-z0-9_#$,]+$", au):
                        args += ["--app-users", au]
                jid = start_job(name, args, confirmed=bool(b.get("confirmed")))
                return self.send(200, {"job": jid})
            if sub == "/app-login" and method in ("POST", "DELETE"):
                # the Oracle login proofs run as (PL/SQL and application statements); tested before it is saved
                meta = jload("tasks.json", {}).get(name, {})
                if auto_app_login(meta):
                    raise ValueError("this task's source is the lab or a shared demo database: the console signs in as the schema owner for you")
                b = self.body() if method == "POST" else {}
                app_user, app_pw = check_app_login_fields(b)
                if not app_user:
                    write_app_login(ws, None)
                    return self.send(200, {"ok": True, "message": "Application login removed: proofs will run as the migration user.", **app_login_info(ws, meta)})
                sch = json.load(open(os.path.join(ws, "mm-state.json"))).get("schema") or ""
                url = app_login_url(ws, app_user, app_pw)
                res = test_app_login(ws, url, sch.upper())
                if res["ok"]:
                    write_app_login(ws, url)
                return self.send(200 if res["ok"] else 400, {**res, "error": None if res["ok"] else res["message"], **app_login_info(ws, meta)})
            if sub == "/lab-dba" and method == "POST":
                # lab only: play the customer's DBA and run the script Prepare wrote
                p = os.path.join(ws, "schema", "source-dba.sql")
                if jload("tasks.json", {}).get(name, {}).get("source") != "lab-oracle":
                    raise ValueError("only for tasks on the lab Oracle; for your own database, give the script to its DBA")
                if not os.path.exists(p):
                    raise ValueError("no DBA script for this task")
                r = lab_run(["dba", p], timeout=120)
                return self.send(200 if r.returncode == 0 else 500, {"text": ANSI.sub("", r.stdout + r.stderr).strip()[-1500:]})
            if sub == "/scn-check" and method == "POST":
                # read-only checks on the source before CDC starts at a chosen SCN or time (online path only)
                args = ["scn", "check", "--json"] + [x for x in scn_args(self.body()) if x != "--reset"]
                args = [("--time" if x == "--scn-time" else x) for x in args if x != "--scn"]
                env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT"))}
                r = subprocess.run([sys.executable, MM_BIN, *args], capture_output=True, text=True, env={**env, "MM_WORKSPACE": ws}, timeout=120)
                try:
                    return self.send(200, json.loads(r.stdout.strip().splitlines()[-1]))
                except Exception:
                    return self.send(500, {"error": ANSI.sub("", r.stdout + r.stderr).strip()[-600:] or "SCN check failed"})
            if sub == "/sizing" and method == "POST":
                # recalculate with the knobs from the Sizing tab; reads only the collector output in the workspace
                if (current_job(name) or {}).get("status") in ("running", "queued"):
                    raise RuntimeError("a step is running for this task: recalculate when it finishes")
                env = {k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT"))}
                r = subprocess.run([sys.executable, MM_BIN, "size", "--json", *sizing_args(self.body())], capture_output=True, text=True,
                                   env={**env, "MM_WORKSPACE": ws}, timeout=120)
                try:
                    return self.send(200, json.loads(r.stdout.strip().splitlines()[-1]))
                except Exception:
                    return self.send(400, {"error": ANSI.sub("", r.stdout + r.stderr).strip()[-600:] or "sizing failed"})
            if sub == "/status" and method == "GET":
                r = subprocess.run([sys.executable, MM_BIN, "replicate", "status"], capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if not k.startswith(("MM_SOURCE", "MM_TARGET", "MM_COLLECT"))}, "MM_WORKSPACE": ws}, timeout=60)
                return self.send(200, {"text": ANSI.sub("", r.stdout + r.stderr)})
            if sub == "/diagnostic-upload" and method == "POST":
                b = self.body()
                doc = json.loads(b.get("content") or "{}")
                if (doc.get("meta") or {}).get("engine") != "oracle":
                    raise ValueError("that isn't an Oracle collector-output.json from the diagnostic kit")
                os.makedirs(os.path.join(ws, "collector"), exist_ok=True)
                p = os.path.join(ws, "collector", "collector-output.json")
                json.dump(doc, open(p, "w"), indent=1)
                jid = start_job(name, ["diagnose", "--from-file", p])
                return self.send(200, {"job": jid})
            if sub == "/assistant" and method == "POST":
                c = ai_cfg()
                if c["provider"] == "off":
                    raise ValueError("AI is off: an admin can turn it on in Settings. Everything else works without it.")
                now = time.time()
                AI_RATE[user] = [x for x in AI_RATE.get(user, []) if now - x < 3600] + [now]
                if len(AI_RATE[user]) > 40:
                    raise RuntimeError("assistant limit: 40 questions an hour")
                b = self.body()
                msg = str(b.get("message") or "").strip()[:2000]
                if not msg:
                    raise ValueError("ask a question")
                item_id = b.get("item") if re.match(r"^[0-9a-f]{10}$", str(b.get("item") or "")) else None
                hist = "\n".join(f"{'Engineer' if h.get('role') == 'user' else 'Assistant'}: {str(h.get('text', ''))[:1500]}"
                                 for h in (b.get("history") or [])[-6:]) or "(none)"
                task_txt, item_txt, ddl = assistant_context(name, item_id)
                prompt = ASSISTANT_PROMPT.format(task=task_txt, item=item_txt, ddl=ddl or "(not converted yet)", history=hist, message=msg)
                t0 = time.time()
                answer = aiconvert.ask(prompt, c, timeout=300).strip()
                with open(os.path.join(ws, "logs", "assistant.jsonl"), "a") as f:   # audit trail per task
                    f.write(json.dumps({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "user": user, "provider": aiconvert.describe(c),
                                        "item": item_id, "question": msg, "answer": answer}) + "\n")
                return self.send(200, {"answer": answer, "provider": aiconvert.describe(c), "seconds": round(time.time() - t0, 1)})
            if sub == "/app-report-upload" and method == "POST":
                b = self.body()
                try:
                    inv = json.loads(b.get("content") or "")
                    assert isinstance(inv.get("items"), list)
                except Exception:
                    raise ValueError("that isn't an app-inventory.json from the code diagnostic kit")
                targets = [name]
                if b.get("apply_all"):   # one report for the whole application: every task of this user gets its schema's part
                    targets = [n for n in sorted(os.listdir(WORKSPACES)) if can_see(user, n) and
                               os.path.exists(os.path.join(WORKSPACES, n, "blueprint.yaml")) and
                               (not SANDBOX or jload("tasks.json", {}).get(n, {}).get("created_by") == user)]
                fname = re.sub(r"[^\w. -]", "", str(b.get("filename") or "app-inventory.json"))[:80]
                out = {}
                for n in targets:
                    out[n] = attach_report(n, inv)
                    jupdate("tasks.json", {}, lambda d, n=n: d.setdefault(n, {}).update(app_report_name=fname))
                return self.send(200, {"tasks": out})
            if sub == "/app-upload" and method == "POST":
                b = self.body()
                data = base64.b64decode(b.get("content") or "")
                if not data or len(data) > APP_UPLOAD_MAX:
                    raise ValueError("upload a zip of up to 20 MB")
                if not zipfile.is_zipfile(io.BytesIO(data)):
                    raise ValueError("that isn't a zip file")
                n = unpack_app(ws, data, b.get("filename"))
                fname = re.sub(r"[^\w. -]", "", str(b.get("filename") or "code.zip"))[:80]
                jupdate("tasks.json", {}, lambda d: d.setdefault(name, {}).update(app_upload_name=fname))
                return self.send(200, {"files": n})
            if sub.startswith("/file/") and method == "GET":
                rel = sub[len("/file/"):]
                ok_files = {"report.html": "text/html; charset=utf-8", "leftovers/leftovers.json": "application/json",
                            "schema/edit-log.md": "text/plain; charset=utf-8", "schema/target.sql": "text/plain; charset=utf-8",
                            "schema/finalize.sql": "text/plain; charset=utf-8", "schema/source-dba.sql": "text/plain; charset=utf-8",
                            "schema/retire-dba.sql": "text/plain; charset=utf-8", "assessment/assessment.json": "application/json",
                            "BLUEPRINT.md": "text/plain; charset=utf-8", "collector/collector-report.md": "text/plain; charset=utf-8",
                            "app/app-inventory.json": "application/json", "app/app-report.md": "text/plain; charset=utf-8",
                            "app/tune-report.md": "text/plain; charset=utf-8", "app/tune.sql": "text/plain; charset=utf-8",
                            "DECISIONS.md": "text/plain; charset=utf-8", "sizing/sizing.json": "application/json",
                            "sizing/create-cluster.md": "text/plain; charset=utf-8"}
                if rel not in ok_files:
                    raise ValueError("file not available")
                return self.send(200, open(os.path.join(ws, rel), "rb").read(), ok_files[rel],
                                 headers={"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"} if rel.endswith(".html") else None)
        m = re.match(r"^/api/jobs/([a-f0-9]+)$", path)
        if m:
            r = job_log(m.group(1), int((q.get("offset") or ["0"])[0]))
            return self.send(200, r) if r else self.send(404, {"error": "no such job"})
        if path == "/api/code-kit":
            return self.send(200, code_kit(), "application/zip",
                             headers={"Content-Disposition": 'attachment; filename="crdb-code-diagnostic.zip"'})
        if path == "/api/diagnostic-kit":
            return self.send(200, diagnostic_kit(), "application/zip",
                             headers={"Content-Disposition": 'attachment; filename="crdb-oracle-diagnostic.zip"'})
        if path == "/api/ext" and method == "GET":
            js = sorted(f for f in os.listdir(EXT_DIR) if f.endswith(".js")) if os.path.isdir(EXT_DIR) else []
            return self.send(200, {"scripts": js, "errors": EXT_ERRORS if is_admin(user) else {}})
        m = re.match(r"^/ext/([a-z0-9_-]+\.js)$", path)
        if m and method == "GET" and os.path.exists(os.path.join(EXT_DIR, m.group(1))):
            return self.send(200, open(os.path.join(EXT_DIR, m.group(1)), "rb").read(), "application/javascript; charset=utf-8",
                             headers={"Cache-Control": "no-store"})
        for meth, rx, fn_ in EXT_ROUTES:
            mm_ = rx.match(path)
            if mm_ and meth == method:
                res = fn_(self, user, mm_, q)
                return self.send(*res)
        return self.send(404, {"error": "not found"})


def on_container_stop(signum, frame):
    """docker stop: TERM to Replicators and the scratch node so they stop cleanly within the stop timeout.
    Replication stays marked as running in the task, so the next start resumes it from its checkpoint."""
    import signal as _sig
    procs = []
    if os.path.isdir(WORKSPACES):
        for n in os.listdir(WORKSPACES):
            ws = os.path.join(WORKSPACES, n)
            for pidf in (os.listdir(os.path.join(ws, "run")) if os.path.isdir(os.path.join(ws, "run")) else []):
                info = mm.bg_info(ws, pidf[:-4]) if pidf.endswith(".pid") else None
                if info and mm.pid_alive(info["pid"], info.get("exe", "replicator")):
                    procs.append(info["pid"])
    procs += [p.pid for p in SCRATCH_PROC if p.poll() is None]
    for pid in procs:
        try:
            os.killpg(pid, _sig.SIGTERM)
        except OSError:
            pass
    t0 = time.time()
    while time.time() - t0 < 7 and any(p.poll() is None for p in SCRATCH_PROC):
        time.sleep(0.2)
    sys.exit(0)


def bootstrap_admin():
    """MM_ADMIN_EMAIL + MM_ADMIN_PASSWORD create the administrator on first start (unattended installs);
    without them the first visitor creates it in the browser."""
    email, pw = os.environ.get("MM_ADMIN_EMAIL", "").strip().lower(), os.environ.get("MM_ADMIN_PASSWORD", "")
    if not email or jload("users.json", {}):
        return
    if len(pw) < 10:
        print("MM_ADMIN_EMAIL is set but MM_ADMIN_PASSWORD is shorter than 10 characters; create the admin in the browser", file=sys.stderr)
        return
    rec_ = {"pw": hash_pw(pw), "created": time.time(), "role": "admin", "slug": "admin"}
    if jupdate("users.json", {}, lambda us: False if us else us.__setitem__(email, rec_) or True):
        print(f"administrator {email} created from MM_ADMIN_EMAIL", flush=True)


def main():
    ap = argparse.ArgumentParser(description="Migration Console")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    ap.add_argument("--init-sandbox", action="store_true", help="write sandbox.json from the lab and print the invite code")
    ap.add_argument("--reset-password", metavar="USER", help="set a new temporary password for a console user and print it")
    ap.add_argument("--add-shared-source", metavar="ID", help="add a locked Oracle source every sandbox user can migrate from "
                    "(URL in MM_SHARED_SOURCE_URL, schemas in MM_SHARED_SCHEMAS, optional MM_SHARED_APP_PASSWORD for app SQL)")
    a = ap.parse_args()
    if a.reset_password:
        users = jload("users.json", {})
        if a.reset_password not in users:
            sys.exit(f"no user {a.reset_password}; users: {', '.join(users)}")
        pw = secrets.token_urlsafe(12)
        jupdate("users.json", {}, lambda us: us[a.reset_password].update(pw=hash_pw(pw)))
        print(f"temporary password for {a.reset_password}: {pw}\n(restart the console to sign out existing sessions; "
              "then sign in and change it in Settings > Your account)")
        return
    if a.add_shared_source:
        u = urllib.parse.urlparse(os.environ["MM_SHARED_SOURCE_URL"])
        cfg = sandbox_cfg()
        cfg.setdefault("shared_sources", {})[a.add_shared_source] = {
            "engine": "oracle", "host": u.hostname, "port": str(u.port or 1521), "service": u.path.lstrip("/"),
            "username": urllib.parse.unquote(u.username), "password": urllib.parse.unquote(u.password or ""),
            "flavor": os.environ.get("MM_SHARED_FLAVOR", "rds"), "schemas": os.environ.get("MM_SHARED_SCHEMAS", "").split(),
            "description": os.environ.get("MM_SHARED_DESCRIPTION", "Shared Oracle source"),
            "app_password": os.environ.get("MM_SHARED_APP_PASSWORD", ""),
            "collect_url": os.environ.get("MM_SHARED_COLLECT_URL", "")}
        jsave("sandbox.json", cfg)
        os.chmod(os.path.join(HOME, "sandbox.json"), 0o600)
        print(f"shared source {a.add_shared_source} added ({len(cfg['shared_sources'][a.add_shared_source]['schemas'])} schemas)")
        return
    if a.init_sandbox:
        env = subprocess.run(["bash", LAB_SH, "env"], capture_output=True, text=True, check=True).stdout
        urls = dict(re.findall(r"export (MM_\w+)='([^']*)'", env))
        src, cdb, tgt = (urllib.parse.urlparse(urls[k]) for k in ("MM_SOURCE_URL", "MM_SOURCE_CDB_URL", "MM_TARGET_URL"))
        cfg = sandbox_cfg()
        cfg.update({
            "invite": cfg.get("invite") or "-".join(secrets.token_hex(2) for _ in range(3)),
            "lab_source": {"engine": "oracle", "host": src.hostname, "port": str(src.port), "service": src.path.lstrip("/"),
                           "cdb_service": cdb.path.lstrip("/"), "username": urllib.parse.unquote(src.username),
                           "password": urllib.parse.unquote(src.password or "")},
            "lab_target": {"engine": "cockroachdb", "host": tgt.hostname, "port": str(tgt.port), "sslmode": "disable",
                           "username": urllib.parse.unquote(tgt.username or "root"), "password": ""}})
        jsave("sandbox.json", cfg)
        print(f"sandbox initialised in {HOME}/sandbox.json; invite code: {cfg['invite']}")
        return
    if IN_CONTAINER:   # 0.0.0.0 inside the container is reachable only through the published port
        print("note: anyone who can reach the published port sees the sign-in page; publish it on 127.0.0.1 "
              "(-p 127.0.0.1:8790:8790) or put TLS in front (compose --profile tls, tools/deploy.sh) beyond this machine", file=sys.stderr)
    elif a.host not in ("127.0.0.1", "localhost"):
        print("warning: listening beyond localhost; put it behind TLS", file=sys.stderr)
    if IN_CONTAINER:
        import signal as _sig
        _sig.signal(_sig.SIGTERM, on_container_stop)
    bootstrap_admin()
    load_runs()
    load_jobs()
    load_extensions()
    srv = ThreadingHTTPServer((a.host, a.port), H)
    print(f"Migration Console {VERSION} on http://{a.host}:{a.port}  (Ctrl-C to stop)", flush=True)
    threading.Thread(target=resume_replication, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

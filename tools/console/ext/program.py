"""Program summary: every migration task the user can see, rolled up for a customer executive.

  GET  /api/x/program/summary     headline numbers, status per task, findings, decisions, cost model, project plan
  POST /api/x/program/settings    save the cost and plan inputs (per user), returns the recomputed cost and plan
  GET  /api/x/program/report      standalone, print-friendly HTML report (?inline=1 opens it instead of downloading)

The cost and plan inputs live in SRV.HOME/x-program/<user-slug>.json. Everything else is read from the task
workspaces (read-only).
"""
import html
import json
import math
import os
import re
import time

SRV = None


def init(srv):
    global SRV
    SRV = srv


# ------------------------------------------------------------------ small helpers
def _j(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _ts(s):
    """'20261102-123011' -> '2026-11-02 12:30'."""
    m = re.match(r"^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})", str(s or ""))
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4)}:{m.group(5)}" if m else str(s or "")


def e(s):
    return html.escape(str(s if s is not None else ""), quote=True)


def fint(n):
    return f"{int(round(_num(n))):,}"


def money(n):
    n = _num(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1e6:
        return f"{sign}${n / 1e6:,.2f}M"
    return f"{sign}${n:,.0f}"


def money_short(n):
    n = _num(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    if n >= 1e6:
        return f"{sign}${n / 1e6:.1f}M"
    if n >= 1e3:
        return f"{sign}${n / 1e3:.0f}k"
    return f"{sign}${n:.0f}"


def fpayback(m):
    if m is None:
        return "no payback at these inputs"
    if m > 120:
        return "over 10 years"
    return f"{m / 12:.1f} years" if m >= 24 else f"{m:.1f} months"


def fbytes(b):
    b = _num(b)
    for unit, d in (("TB", 1e12), ("GB", 1e9), ("MB", 1e6)):
        if b >= d:
            return f"{b / d:,.1f} {unit}"
    return f"{b / 1e3:,.0f} KB" if b else "unknown"


def fmin(m):
    m = _num(m)
    if m < 1:
        return f"{m * 60:.0f} s"
    if m < 90:
        return f"{m:.1f} min"
    return f"{m / 60:.1f} h"


EDITIONS = {"EE": "Enterprise Edition", "ENTERPRISE": "Enterprise Edition", "SE": "Standard Edition", "SE2": "Standard Edition 2",
            "STANDARD": "Standard Edition", "XE": "Express Edition", "FREE": "Free (developer) edition", "PE": "Personal Edition"}

FLAG_TITLES = {
    "NO_PRIMARY_KEY": "Tables without a primary key", "NO_KEY_AT_ALL": "Tables with no key at all",
    "SEQUENTIAL_PK_HOTSPOT": "Sequence-led primary keys (write hotspot)", "UNSUPPORTED_TYPE": "Data types with no direct equivalent",
    "IDENTIFIER_OVER_30": "Object names longer than 30 characters", "IDENTIFIERS_OVER_30": "Object names longer than 30 characters",
    "SEQUENCES_NOT_MIGRATED": "Sequences to recreate at cut-over", "PLSQL_REWRITE_C": "PL/SQL that needs redesign",
    "PLSQL_REWRITE_B": "PL/SQL that needs manual edits", "TRIGGERS_PRESENT": "Triggers to rewrite or move",
    "TABLES_WITHOUT_PK": "Tables replication cannot key", "DB_LINKS": "Database links", "VPD_POLICIES": "Row-level security (VPD) policies",
    "XMLTYPE": "XMLType columns", "AQ_IN_USE": "Advanced Queuing in use", "JAVA_IN_DB": "Java stored in the database",
    "NOARCHIVELOG": "ARCHIVELOG mode off", "NO_SUPPLEMENTAL_LOGGING": "Supplemental logging off",
}

PHASE_KEYS = ["intake", "collect", "assess", "design", "convert", "prepare", "load", "replicate", "finalize", "verify", "cutover", "retire"]


def visible_tasks(user):
    out = []
    if not os.path.isdir(SRV.WORKSPACES):
        return out
    for n in sorted(os.listdir(SRV.WORKSPACES)):
        if SRV.NAME_RE.match(n) and os.path.exists(os.path.join(SRV.WORKSPACES, n, "blueprint.yaml")) and SRV.can_see(user, n):
            out.append(n)
    return out


def _flag_hits(collector, schema):
    """High/medium diagnostic flags that concern this schema (objects are SCHEMA.OBJECT or SCHEMA:TYPE)."""
    out = []
    if not isinstance(collector, dict):
        return out
    pre = (schema or "").upper()
    for sec, body in collector.items():
        if not isinstance(body, dict):
            continue
        for f in body.get("_flags") or []:
            if not isinstance(f, dict) or not _num(f.get("count")):
                continue
            objs = f.get("objects") or []
            if objs and pre:
                objs = [o for o in objs if str(o).upper().startswith((pre + ".", pre + ":"))]
                if not objs:
                    continue
            out.append({"code": f.get("code") or sec, "severity": f.get("severity") or "low", "message": f.get("message") or "",
                        "objects": [str(o) for o in objs], "count": len(objs) if objs else int(_num(f.get("count")))})
    return out


def _decisions_md(ws):
    out = []
    try:
        for line in open(os.path.join(ws, "DECISIONS.md")):
            m = re.match(r"^\s*-\s+\*\*(.+?)\*\*:\s*(.+?)(?:\s+\((\d{8}-\d{6})\))?\s*$", line)
            if m:
                out.append({"phase": m.group(1), "text": m.group(2), "at": m.group(3) or ""})
    except OSError:
        pass
    return out


def task_facts(name):
    try:
        t = SRV.read_task(name)
    except Exception as x:   # a broken workspace must not hide the rest of the program
        return {"name": name, "error": f"{type(x).__name__}: {x}"}
    ws = SRV.ws_of(name)
    st = _j(os.path.join(ws, "mm-state.json")) or {}
    col = _j(os.path.join(ws, "collector", "collector-output.json"))
    lo = _j(os.path.join(ws, "leftovers", "leftovers.json")) or {}
    inv = _j(os.path.join(ws, "app", "app-inventory.json"))
    asm = (_j(os.path.join(ws, "assessment", "assessment.json")) or {}).get("migration") or {}
    ph = {p["key"]: p["status"] for p in t["phases"]}
    done = sum(1 for p in t["phases"] if p["status"] == "done")
    schema = st.get("schema") or t["state"].get("schema") or ""
    path = st.get("path") or ""
    rec = st.get("recommended_path") or (lo.get("path") or {}).get("recommendation") or ""
    nxt = t.get("next")
    if not nxt:
        status, step = "complete", "Complete"
    elif t.get("job") and t["job"].get("status") == "running":
        status, step = "running", nxt["label"]
    elif nxt["status"] == "blocked":
        status, step = "blocked", nxt["label"]
    elif nxt["status"] == "waiting-approval":
        status, step = "waiting", nxt["label"]
    else:
        status, step = ("not-started" if done <= 1 else "in-progress"), nxt["label"]
    if ph.get("cutover") == "done" and ph.get("retire") != "done":
        status, step = "live", "Live on CockroachDB (retire Oracle next)"

    meta = (col or {}).get("meta") or {}
    c01 = (col or {}).get("C01_object_inventory") or {}
    seg = next((s.get("bytes") for s in c01.get("segment_bytes_by_owner") or [] if str(s.get("owner", "")).upper() == schema.upper()), None)
    lpath = lo.get("path") or {}
    data_bytes = _num(lpath.get("data_bytes")) or _num(seg) or _num(c01.get("total_application_bytes"))

    load = st.get("load") or {}
    ver = st.get("verify") or {}
    vt = [x for x in ver.get("tables") or [] if isinstance(x, dict)]
    tmatch = sum(1 for x in vt if not _num(x.get("missing")) and not _num(x.get("mismatch")) and not _num(x.get("extra")))
    dates = [x for x in ver.get("dates") or [] if isinstance(x, dict)]
    rows_validated = sum(int(_num(x.get("ok"))) for x in vt)

    app = st.get("app") or {}
    proof = app.get("proof") or {}
    a = None
    if inv or app.get("scan"):
        s = (inv or {}).get("summary") or {}
        by = s.get("by_cls") or (app.get("scan") or {}).get("code") or {}
        items = (inv or {}).get("items") or []
        statements = int(_num(proof.get("statements"))) or int(_num(s.get("unique"))) or int(_num((app.get("scan") or {}).get("distinct_statements")))
        if not proof and items:   # proof not run yet: count from the inventory
            from collections import Counter
            c = Counter((i.get("proof") or {}).get("status") for i in items)
            proof = {"match": c.get("match", 0), "manual": c.get("manual", 0), "unconverted": c.get("unconverted", 0)} if any(c.get(k) for k in ("match", "manual", "unconverted")) else {}
        match, manual, unconv = (int(_num(proof.get(k))) for k in ("match", "manual", "unconverted"))
        a = {"statements": statements, "proven": bool(proof), "match": match, "manual": manual, "unconverted": unconv,
             "not_proven": max(0, statements - match - manual - unconv) if proof else statements,
             "hours": _num(s.get("hours")) or _num((app.get("scan") or {}).get("hours")),
             "split": {"easy": int(_num(by.get("easy"))), "medium": int(_num(by.get("medium"))), "hard": int(_num(by.get("hard"))),
                       "ok": int(_num(by.get("ok")))},
             "hours_config": _num(s.get("hours_config")),
             "tune": app.get("tune") or None}
        sp = a["split"]
        a["hours_split"] = {"easy": round(sp["easy"] * 0.1, 1), "medium": round(sp["medium"] * 1.0, 1), "hard": round(sp["hard"] * 8.0, 1),
                            "config": round(a["hours_config"], 1)}
        if not a["hours"]:
            a["hours"] = round(sum(a["hours_split"].values()), 1)

    decisions = [{"phase": d.get("phase"), "text": d.get("decision"), "why": d.get("why"), "at": d.get("at")}
                 for d in st.get("auto_decisions") or [] if isinstance(d, dict)]
    for d in _decisions_md(ws):   # DECISIONS.md repeats the automatic decisions as "decision. why"
        low = d["text"].strip().lower()
        if any(str(x["phase"]).lower() == d["phase"].lower() and low.startswith(str(x["text"] or "").strip().lower()) for x in decisions if x["text"]):
            continue
        decisions.append({"phase": d["phase"], "text": d["text"], "why": "", "at": d["at"]})

    sizing = asm.get("sizing") or {}
    return {
        "name": name, "customer": t.get("customer") or "", "schema": schema, "source": (t.get("meta") or {}).get("source") or "",
        "path": path, "recommended_path": rec, "status": status, "step": step, "done": done, "phases": ph,
        "diagnosed": ph.get("collect") == "done" or bool(col), "converted": ph.get("convert") == "done",
        "oracle": {"version": meta.get("version") or "", "version_full": meta.get("version_full") or "", "edition": meta.get("edition") or "",
                   "flavor": meta.get("flavor") or "", "cpu_count": int(_num(meta.get("cpu_count"))),
                   "db": meta.get("db_unique_name") or meta.get("database") or "", "database": meta.get("database") or "",
                   "rac": int(_num(meta.get("rac_instance_count"))) or 1} if (meta.get("version") or meta.get("cpu_count")) else None,
        "data_bytes": data_bytes, "tables_est": int(_num(c01.get("table_count"))), "rows_est": int(_num(c01.get("total_est_rows"))),
        "rows_loaded": int(_num(load.get("rows"))), "load_seconds": _num(load.get("seconds")),
        "rate_mbps": _num(st.get("measured_rate_mbps")) or None, "rate_assumed": _num(lpath.get("rate_mbps")) or 20.0,
        "estimate_minutes": _num((lpath.get("estimate_minutes") or {}).get("total")) or None,
        "window_minutes": _num(st.get("downtime_minutes")) or _num(lpath.get("window_minutes")) or None,
        "verify": {"ran": bool(ver), "ok": bool(ver.get("ok")), "summary": ver.get("summary") or "", "tables": len(vt), "tables_match": tmatch,
                   "rows_validated": rows_validated, "dates": len(dates), "dates_ok": sum(1 for x in dates if x.get("ok"))} if ver else None,
        "freeze_minutes": _num((st.get("cutover") or {}).get("freeze_minutes")) if (st.get("cutover") or {}).get("freeze_minutes") is not None else None,
        "cutover_at": _ts((st.get("cutover") or {}).get("at")),
        "app": a,
        "effort": {"db_days": _num(asm.get("effort_days")), "routine_days": _num(asm.get("routine_days")),
                   "complexity": asm.get("complexity") or ""} if asm else None,
        "vcpus": int(_num(sizing.get("vcpus_total"))) or None,
        "flags": _flag_hits(col, schema),
        "leftovers": [x for x in lo.get("leftovers") or [] if isinstance(x, dict)],
        "decisions": decisions,
    }


# ------------------------------------------------------------------ program roll-up
def rollup(facts):
    ok = [f for f in facts if not f.get("error")]
    h = {"tasks": len(ok), "complete": sum(1 for f in ok if f["status"] in ("complete", "live")),
         "schemas": len({(f["source"], f["schema"]) for f in ok if f["schema"]}),
         "rows_loaded": sum(f["rows_loaded"] for f in ok), "rows_validated": 0, "validated_tasks": 0,
         "tables": 0, "tables_match": 0, "dates": 0, "dates_ok": 0, "freezes": [],
         "statements": 0, "match": 0, "manual": 0, "unconverted": 0, "not_proven": 0, "app_tasks": 0,
         "effort_db_h": 0.0, "effort_routine_h": 0.0, "effort_app_h": 0.0, "data_bytes": sum(f["data_bytes"] for f in ok)}
    for f in ok:
        v = f["verify"]
        if v:
            h["validated_tasks"] += 1
            h["tables"] += v["tables"]; h["tables_match"] += v["tables_match"]
            h["dates"] += v["dates"]; h["dates_ok"] += v["dates_ok"]
            h["rows_validated"] += v["rows_validated"]
        if f["path"] == "online" and f["freeze_minutes"] is not None:
            h["freezes"].append({"task": f["name"], "schema": f["schema"], "minutes": f["freeze_minutes"]})
        if f["app"]:
            h["app_tasks"] += 1
            for k in ("statements", "match", "manual", "unconverted", "not_proven"):
                h[k] += f["app"][k]
            h["effort_app_h"] += f["app"]["hours"]
        if f["effort"]:
            h["effort_db_h"] += f["effort"]["db_days"] * 8
            h["effort_routine_h"] += f["effort"]["routine_days"] * 8
    h["effort_h"] = round(h["effort_db_h"] + h["effort_routine_h"] + h["effort_app_h"], 1)
    for k in ("effort_db_h", "effort_routine_h", "effort_app_h"):
        h[k] = round(h[k], 1)

    # key findings: high-severity diagnostic flags, merged across tasks
    fl = {}
    for f in ok:
        for x in f["flags"]:
            g = fl.setdefault(x["code"], {"code": x["code"], "title": FLAG_TITLES.get(x["code"]) or x["code"].replace("_", " ").capitalize(),
                                          "severity": x["severity"], "message": x["message"], "objects": [], "tasks": [], "count": 0})
            g["tasks"].append(f["name"])
            g["count"] += x["count"]
            for o in x["objects"]:
                if o not in g["objects"]:
                    g["objects"].append(o)
    sev = {"high": 0, "medium": 1, "low": 2}
    flags = sorted(fl.values(), key=lambda g: (sev.get(g["severity"], 3), -len(g["tasks"]), -max(len(g["objects"]), g["count"])))
    findings = [g for g in flags if g["severity"] == "high"][:8]
    medium = sum(1 for g in flags if g["severity"] == "medium")

    # leftovers that need a person
    lo = {}
    for f in ok:
        for x in f["leftovers"]:
            if x.get("mode") == "auto" or str(x.get("status", "open")).lower() in ("done", "closed", "resolved"):
                continue
            k = (x.get("kind"), x.get("object"))
            g = lo.setdefault(k, {"kind": x.get("kind") or "", "object": x.get("object") or "", "handling": x.get("handling") or "",
                                  "owner": x.get("owner") or "unassigned", "mode": x.get("mode") or "", "tasks": []})
            g["tasks"].append(f["name"])
    leftovers = sorted(lo.values(), key=lambda g: (g["mode"] != "manual", g["owner"], g["object"]))
    auto_lo = sum(1 for f in ok for x in f["leftovers"] if x.get("mode") == "auto")

    # decisions (newest first, de-duplicated across tasks and DECISIONS.md)
    dec = {}
    for f in ok:
        for d in f["decisions"]:
            k = (str(d["phase"]).lower(), str(d["text"]).strip().lower())
            g = dec.setdefault(k, {"phase": d["phase"], "text": d["text"], "why": d.get("why") or "", "at": d.get("at") or "", "tasks": []})
            if f["name"] not in g["tasks"]:
                g["tasks"].append(f["name"])
            if (d.get("at") or "") > g["at"]:
                g["at"] = d["at"]
            if d.get("why") and not g["why"]:
                g["why"] = d["why"]
    decisions = sorted(dec.values(), key=lambda g: g["at"], reverse=True)
    for d in decisions:
        d["at"] = _ts(d["at"])
    tuning = []
    for f in ok:
        tn = (f["app"] or {}).get("tune") or {}
        for d in tn.get("decisions") or []:
            if isinstance(d, list) and len(d) >= 3:
                tuning.append({"task": f["name"], "id": d[0], "text": d[1], "where": "applied in the database" if d[2] == "applied" else "application change"})
    return {"headline": h, "findings": findings, "medium_findings": medium, "leftovers": leftovers, "auto_leftovers": auto_lo,
            "decisions": decisions, "tuning": tuning}


def narrative(h, facts):
    ok = [f for f in facts if not f.get("error")]
    if not ok:
        return "No migration tasks yet. Create a task to start the program."
    s = [f"{h['tasks']} Oracle schema{'s are' if h['tasks'] != 1 else ' is'} in this CockroachDB migration program"
         + (f"; {h['complete']} {'are' if h['complete'] != 1 else 'is'} already running on CockroachDB." if h["complete"] else ".")]
    if h["rows_loaded"]:
        s.append(f"{fint(h['rows_loaded'])} rows have been copied" + (
            f" and {h['tables_match']} of {h['tables']} tables match Oracle row for row" if h["tables"] else ""
        ) + (f", with {h['dates_ok']} of {h['dates']} DATE columns identical to the second." if h["dates"] else "."))
    if h["freezes"]:
        mx = max(x["minutes"] for x in h["freezes"])
        s.append(f"Online cut-overs needed a write freeze of at most {fmin(mx)}; the application kept running during the copy.")
    if h["statements"]:
        s.append(f"Of {fint(h['statements'])} distinct application SQL statements, {fint(h['match'])} were proven to return identical results "
                 f"on both databases" + (f", {fint(h['manual'])} need an application change" if h["manual"] else "")
                 + (f" and {fint(h['unconverted'])} are not converted yet" if h["unconverted"] else "") + ".")
    if h["effort_h"]:
        s.append(f"Estimated engineering effort for the whole program: about {fint(h['effort_h'])} hours.")
    return " ".join(s)


# ------------------------------------------------------------------ cost model
TIER_RATES = {"standard": 0.092, "mission": 0.162}
TIER_LABEL = {"standard": "Standard", "mission": "Mission Critical", "custom": "Custom rate"}
COST_FIELDS = {"licenses": (0, 100000), "price": (0, 10_000_000), "support_pct": (0, 100), "other_oracle": (0, 1e10),
               "vcpus": (0, 100000), "rate": (0, 100), "other_crdb": (0, 1e10), "hours": (0, 1e7), "hourly": (0, 100000)}


def cost_defaults(facts, h):
    srcs = {}
    for f in facts:
        o = f.get("oracle")
        if o:
            srcs.setdefault((o["db"], o["database"]), o)
    licenses = sum(max(1, math.ceil(o["cpu_count"] * o["rac"] * 0.5)) for o in srcs.values()) if srcs else 2
    eds = sorted({(o["edition"] or "").upper() for o in srcs.values() if o["edition"]})
    se = bool(eds) and all(x.startswith("SE") or x == "STANDARD" for x in eds)
    vc = max([f["vcpus"] for f in facts if f.get("vcpus")] or [12])
    return {"licenses": licenses, "price": 17500 if se else 47500, "support_pct": 22, "other_oracle": 0,
            "tier": "standard", "vcpus": vc, "rate": TIER_RATES["standard"], "other_crdb": 0,
            "hours": round(h["effort_h"]) or 80, "hourly": 200}, {
        "sources": [{"database": o["database"] or o["db"], "edition": EDITIONS.get((o["edition"] or "").upper(), o["edition"] or "unknown"),
                     "version": o["version_full"] or o["version"], "cpu_count": o["cpu_count"], "rac": o["rac"]} for o in srcs.values()],
        "editions": eds, "data_bytes": h["data_bytes"],
        "licenses_basis": ("; ".join(f"{o['database'] or o['db']}: {o['cpu_count'] * o['rac']} CPUs × 0.5 core factor" for o in srcs.values())
                           if srcs else "no CPU count from a diagnostic yet: 2 assumed"),
        "vcpus_basis": (f"assessment sizing: {vc} vCPUs in total" if any(f.get("vcpus") for f in facts) else "3 nodes × 4 vCPUs, the smallest production cluster"),
        "hours_basis": (f"schema {fint(h['effort_db_h'])} h + PL/SQL {fint(h['effort_routine_h'])} h + application {fint(h['effort_app_h'])} h"
                        if h["effort_h"] else "no assessment yet: 80 h assumed"),
        "free_edition": any(x in ("FREE", "XE") for x in eds)}


def cost_model(defaults, saved):
    c = dict(defaults)
    for k, (lo, hi) in COST_FIELDS.items():
        if k in saved:
            c[k] = min(hi, max(lo, _num(saved[k], defaults[k])))
    if saved.get("tier") in TIER_LABEL:
        c["tier"] = saved["tier"]
        if c["tier"] in TIER_RATES and "rate" not in saved:
            c["rate"] = TIER_RATES[c["tier"]]
    oracle = c["licenses"] * c["price"] * c["support_pct"] / 100 + c["other_oracle"]
    crdb = c["vcpus"] * c["rate"] * 8760 + c["other_crdb"]
    one = c["hours"] * c["hourly"]
    sav = oracle - crdb
    years = [{"year": y, "oracle": oracle * y, "crdb": crdb * y + one} for y in (1, 2, 3)]
    pbm = (one / (sav / 12)) if sav > 0 else None
    return {"payback_text": fpayback(pbm), "inputs": c, "edited": sorted(k for k in saved if k in COST_FIELDS or k == "tier"),
            "oracle_annual": oracle, "oracle_support": c["licenses"] * c["price"] * c["support_pct"] / 100,
            "crdb_annual": crdb, "crdb_compute": c["vcpus"] * c["rate"] * 8760, "one_time": one,
            "savings_annual": sav, "payback_months": (one / (sav / 12)) if sav > 0 else None,
            "three_year": years, "three_year_savings": 3 * sav - one}


# ------------------------------------------------------------------ project plan
HOURS_PER_WEEK = 30   # productive hours per person per week
OWNERS = {"crl": "Cockroach Labs", "dba": "Customer DBA", "app": "Customer application team"}


def _status(vals):
    vals = list(vals)
    if vals and all(vals):
        return "done"
    return "in-progress" if any(vals) else "not-started"


def plan_model(facts, h, people, start=""):
    ok = [f for f in facts if not f.get("error")]
    p = max(1, min(50, int(people)))
    rows, assumptions = [], [
        f"{p} {'person' if p == 1 else 'people'} on the migration team, {HOURS_PER_WEEK} productive hours each per week.",
        "Durations scale with team size for effort-driven work (schema conversion, data migration, application changes, testing); "
        "discovery, cut-over windows and hypercare do not.",
    ]
    wk = 0.0

    def add(key, label, start_w, dur, owners, status, detail="", indent=False, milestone=False):
        rows.append({"key": key, "label": label, "start": round(start_w, 2), "weeks": round(dur, 1), "owners": owners,
                     "owner": owners[0], "status": status, "detail": detail, "indent": indent, "milestone": milestone})

    n = len(ok) or 1
    # 1. discovery
    diag = [f["diagnosed"] for f in ok]
    add("discovery", "Discovery", wk, 1.0, ["crl", "dba"], _status(diag) if ok else "not-started",
        f"read-only Oracle diagnostic on {sum(diag)} of {len(ok)} schema{'s' if len(ok) != 1 else ''}" if ok else "run the diagnostic kit")
    wk += 1.0
    # 2. schema conversion
    eff = sum((f["effort"]["db_days"] + f["effort"]["routine_days"]) * 8 for f in ok if f["effort"])
    missing = [f["name"] for f in ok if not f["effort"]]
    eff += 24 * len(missing)
    if missing:
        assumptions.append(f"No assessment yet for {', '.join(missing)}: 3 person-days of schema work assumed for each.")
    dur = max(1.0, eff / (p * HOURS_PER_WEEK))
    add("schema", "Schema conversion", wk, dur, ["crl", "dba"], _status(f["converted"] for f in ok) if ok else "not-started",
        f"{fint(eff)} h: tables, types, sequences, PL/SQL and triggers from the assessment")
    conv_end = wk + dur
    # 3. data migration, one row per task, up to `p` tasks side by side
    add("data", "Data migration", conv_end, 0, ["crl", "dba"], _status(f["phases"].get("verify") == "done" for f in ok) if ok else "not-started",
        "rehearsal loads, then the production copy and validation")
    data_idx = len(rows) - 1
    lanes = [conv_end] * min(p, n)
    for i, f in enumerate(ok):
        rate = f["rate_mbps"] or f["rate_assumed"]
        load_min = (f["load_seconds"] / 60) if f["load_seconds"] else ((f["data_bytes"] / 1e6 / rate / 60) if f["data_bytes"] else None)
        hrs = 12 + 3 * ((load_min or 60) / 60) + (6 if f["path"] == "online" else 0)   # setup + 3 loads + replication set-up
        d = max(0.4, hrs / HOURS_PER_WEEK)
        li = min(range(len(lanes)), key=lambda j: lanes[j])
        s0 = lanes[li]
        lanes[li] = s0 + d
        how = (f"measured {rate:g} MB/s" if f["rate_mbps"] else f"assumed {rate:g} MB/s")
        det = f"{fbytes(f['data_bytes'])}, load {fmin(load_min) if load_min is not None else 'not estimated'} ({how})"
        if f["path"] == "online":
            det += ", plus change replication"
        add("data-" + f["name"], f"{f['schema']} ({f['name']})" if f["schema"] else f["name"], s0, d, ["dba", "crl"],
            "done" if f["phases"].get("verify") == "done" else ("in-progress" if f["phases"].get("load") == "done" or f["phases"].get("prepare") == "done" else "not-started"),
            det, indent=True)
    data_end = max(lanes) if ok else conv_end + 1
    rows[data_idx]["weeks"] = round(data_end - conv_end, 1)
    if not ok:
        rows[data_idx]["weeks"] = 1.0
    assumptions.append("Each schema: about 12 hours of set-up and three loads (two rehearsals and the production copy); online schemas add "
                       "6 hours for change replication. Load times use the measured rate where a load ran, otherwise 20 MB/s.")
    # 4. application changes
    apps = [f for f in ok if f["app"]]
    ah = sum(f["app"]["hours"] for f in apps)
    sp = {k: sum(f["app"]["hours_split"][k] for f in apps) for k in ("easy", "medium", "hard", "config")}
    cnt = {k: sum(f["app"]["split"][k] for f in apps) for k in ("easy", "medium", "hard")}
    manual = sum(f["app"]["manual"] for f in apps)
    unconv = sum(f["app"]["unconverted"] for f in apps)
    no_app = [f["name"] for f in ok if not f["app"]]
    if no_app:
        assumptions.append(f"No application check for {', '.join(no_app)}: application effort for {'it' if len(no_app) == 1 else 'them'} is not included.")
    adur = max(1.0 if ah else 0.6, ah / (p * HOURS_PER_WEEK))
    det = (f"{fint(ah)} h: Easy {cnt['easy']} statements ({sp['easy']:g} h), Medium {cnt['medium']} ({sp['medium']:g} h), "
           f"Hard {cnt['hard']} ({sp['hard']:g} h), drivers and configuration {sp['config']:g} h"
           + (f"; {manual} statement{'s' if manual != 1 else ''} change in application code" if manual else "")
           + (f"; {unconv} not converted yet" if unconv else "")) if apps else "no application check yet"
    app_status = "not-started" if not apps else ("done" if all(f["app"]["proven"] and not f["app"]["manual"] and not f["app"]["unconverted"] and not f["app"]["not_proven"] for f in apps) else "in-progress")
    add("app", "Application changes", conv_end, adur, ["app", "crl"], app_status, det)
    assumptions.append("Application effort per distinct SQL statement: Easy 0.1 h, Medium 1 h, Hard 8 h, plus driver and configuration work.")
    # 5. testing and rehearsal
    t0 = max(data_end, conv_end + adur)
    tdur = max(1.0, (20 + 10 * n) / (p * HOURS_PER_WEEK) + 0.5)
    add("test", "Testing and rehearsal", t0, tdur, ["app", "dba", "crl"], _status(f["phases"].get("verify") == "done" for f in ok) if ok else "not-started",
        "functional and performance tests on CockroachDB, a full cut-over rehearsal per batch")
    w = t0 + tdur
    # 6. cut-over windows, one per batch (offline schemas together, online schemas together)
    batches = {}
    for f in ok:
        batches.setdefault(f["path"] or f["recommended_path"] or "undecided", []).append(f)
    order = [b for b in ("offline", "online", "undecided") if b in batches]
    last = w
    for i, b in enumerate(order):
        fs = batches[b]
        if b == "online":
            fr = [f["freeze_minutes"] for f in fs if f["freeze_minutes"] is not None]
            det = f"{len(fs)} schema{'s' if len(fs) != 1 else ''}; write freeze " + (f"{fmin(max(fr))} measured" if fr else "of a few minutes")
        elif b == "offline":
            est = [f["estimate_minutes"] for f in fs if f["estimate_minutes"]]
            det = f"{len(fs)} schema{'s' if len(fs) != 1 else ''}; application offline about {fmin(sum(est))}" if est else f"{len(fs)} schemas; downtime window"
        else:
            det = f"{len(fs)} schema{'s' if len(fs) != 1 else ''}; path not decided yet"
        add("cut-" + b, f"Cut-over: {b} batch" if b != "undecided" else "Cut-over: path to decide", w + i, 0.2, ["crl", "dba", "app"],
            _status(f["phases"].get("cutover") == "done" for f in fs), det, milestone=True)
        last = w + i + 0.2
    if not order:
        add("cut", "Cut-over", w, 0.2, ["crl", "dba", "app"], "not-started", "one window per batch", milestone=True)
        last = w + 0.2
    assumptions.append("One cut-over window per batch: offline schemas move together in a downtime window, online schemas together behind a short write freeze.")
    # 7. hypercare
    add("hypercare", "Hypercare", last, 2.0, ["crl", "dba"], _status(f["phases"].get("retire") == "done" for f in ok) if ok and any(
        f["phases"].get("cutover") == "done" for f in ok) else "not-started", "watch performance and errors, then retire Oracle")
    total = max(r["start"] + r["weeks"] for r in rows)
    return {"people": p, "start": start, "rows": rows, "weeks": round(total, 1), "assumptions": assumptions, "owners": OWNERS}


# ------------------------------------------------------------------ SVG (same code for the page and the report)
UI = {"fg": "var(--fg)", "muted": "var(--muted)", "line": "var(--line)", "soft": "var(--soft)", "panel": "var(--panel)", "bad": "var(--bad)",
      "crl": "var(--accent)", "dba": "var(--info, #0972d3)", "app": "var(--warn, #8d6605)", "oracle": "var(--bad)", "crdb": "var(--accent)",
      "once": "var(--muted)", "font": "inherit"}
PRINT = {"fg": "#16191f", "muted": "#5f6b7a", "line": "#d5dbdb", "soft": "#f6f7f9", "panel": "#fff", "bad": "#c8321b",
         "crl": "#6933ff", "dba": "#0972d3", "app": "#c98a00", "oracle": "#c8321b", "crdb": "#6933ff", "once": "#a3acb9",
         "font": "Inter, -apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"}


def _fill(c):
    return f'style="fill:{c}"'


def gantt_svg(plan, pal):
    rows = plan["rows"]
    weeks = max(1, math.ceil(plan["weeks"]))
    lw, rh, top, W = 250, 26, 30, 920
    cw = (W - lw - 10) / weeks
    H = top + rh * len(rows) + 40
    start = None
    if plan.get("start"):
        try:
            start = time.mktime(time.strptime(plan["start"], "%Y-%m-%d"))
        except ValueError:
            start = None
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Project plan, {weeks} weeks" '
         f'xmlns="http://www.w3.org/2000/svg" style="font-family:{pal["font"]};font-size:12px">']
    step = 1 if weeks <= 26 else (2 if weeks <= 52 else 4)
    for w in range(0, weeks + 1):
        x = lw + w * cw
        o.append(f'<line x1="{x:.1f}" y1="{top - 6}" x2="{x:.1f}" y2="{top + rh * len(rows)}" style="stroke:{pal["line"]};stroke-width:{1 if w % step == 0 else 0.4}"/>')
        if w < weeks and w % step == 0:
            lab = f"W{w + 1}" if not start else time.strftime("%b %d", time.localtime(start + w * 7 * 86400))
            o.append(f'<text x="{x + 3:.1f}" y="{top - 10}" {_fill(pal["muted"])} font-size="10.5">{e(lab)}</text>')
    for i, r in enumerate(rows):
        y = top + i * rh
        if i % 2 == 0:
            o.append(f'<rect x="0" y="{y}" width="{W}" height="{rh}" {_fill(pal["soft"])} opacity="0.6"/>')
        lab = r["label"] if len(r["label"]) <= 34 else r["label"][:33] + "…"
        o.append(f'<text x="{18 if r["indent"] else 6}" y="{y + 17}" {_fill(pal["fg"] if not r["indent"] else pal["muted"])} '
                 f'font-weight="{400 if r["indent"] else 600}"><title>{e(r["label"])}: {e(r["detail"])}</title>{e(lab)}</text>')
        x = lw + r["start"] * cw
        wdt = max(3.0, r["weeks"] * cw)
        col = pal[r["owner"]]
        op = "1" if r["status"] != "done" else "0.55"
        if r["milestone"]:
            cx, cy = x + 5, y + rh / 2
            o.append(f'<path d="M{cx:.1f} {cy - 8:.1f} L{cx + 8:.1f} {cy:.1f} L{cx:.1f} {cy + 8:.1f} L{cx - 8:.1f} {cy:.1f} Z" {_fill(col)} opacity="{op}">'
                     f'<title>{e(r["label"])}: {e(r["detail"])}</title></path>')
        else:
            o.append(f'<rect x="{x:.1f}" y="{y + 6}" width="{wdt:.1f}" height="{rh - 12}" rx="3" {_fill(col)} opacity="{op}">'
                     f'<title>{e(r["label"])}: {r["weeks"]:g} weeks. {e(r["detail"])}</title></rect>')
        if r["status"] == "done":
            o.append(f'<text x="{x + (16 if r["milestone"] else wdt + 4):.1f}" y="{y + 17}" {_fill(pal["muted"])} font-size="11">done</text>')
    ly = top + rh * len(rows) + 24
    lx = lw
    for k in ("crl", "dba", "app"):
        o.append(f'<rect x="{lx}" y="{ly - 10}" width="12" height="12" rx="2" {_fill(pal[k])}/><text x="{lx + 17}" y="{ly}" {_fill(pal["fg"])}>{e(OWNERS[k])}</text>')
        lx += 30 + 7 * len(OWNERS[k])
    o.append(f'<text x="{lx}" y="{ly}" {_fill(pal["muted"])}>faded = done · ◆ = cut-over window</text></svg>')
    return "".join(o)


def cost_svg(cost, pal):
    W, H, left, bottom, top = 640, 300, 70, 44, 26
    yrs = cost["three_year"]
    mx = max([y["oracle"] for y in yrs] + [y["crdb"] for y in yrs] + [1])
    mag = 10 ** math.floor(math.log10(mx))
    nice = next(m * mag for m in (1, 2, 2.5, 5, 10) if m * mag >= mx)
    ph = H - bottom - top
    sc = ph / nice
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Cumulative cost over three years" '
         f'xmlns="http://www.w3.org/2000/svg" style="font-family:{pal["font"]};font-size:12px;max-width:{W}px">']
    for i in range(5):
        v = nice * i / 4
        y = H - bottom - v * sc
        o.append(f'<line x1="{left}" y1="{y:.1f}" x2="{W - 10}" y2="{y:.1f}" style="stroke:{pal["line"]};stroke-width:1"/>'
                 f'<text x="{left - 8}" y="{y + 4:.1f}" text-anchor="end" {_fill(pal["muted"])} font-size="11">{e(money_short(v))}</text>')
    gw = (W - left - 20) / 3
    bw = min(64, gw / 3)
    for i, y in enumerate(yrs):
        gx = left + i * gw + (gw - 2 * bw - 10) / 2
        ho = y["oracle"] * sc
        o.append(f'<rect x="{gx:.1f}" y="{H - bottom - ho:.1f}" width="{bw:.1f}" height="{ho:.1f}" rx="2" {_fill(pal["oracle"])}>'
                 f'<title>Oracle, year {y["year"]}: {money(y["oracle"])}</title></rect>'
                 f'<text x="{gx + bw / 2:.1f}" y="{H - bottom - ho - 6:.1f}" text-anchor="middle" {_fill(pal["fg"])} font-size="11">{e(money_short(y["oracle"]))}</text>')
        cx = gx + bw + 10
        once = cost["one_time"] * sc
        run = (y["crdb"] - cost["one_time"]) * sc
        o.append(f'<rect x="{cx:.1f}" y="{H - bottom - run:.1f}" width="{bw:.1f}" height="{run:.1f}" rx="2" {_fill(pal["crdb"])}>'
                 f'<title>CockroachDB subscription, years 1 to {y["year"]}: {money(y["crdb"] - cost["one_time"])}</title></rect>'
                 f'<rect x="{cx:.1f}" y="{H - bottom - run - once:.1f}" width="{bw:.1f}" height="{once:.1f}" {_fill(pal["once"])}>'
                 f'<title>Migration effort (one time): {money(cost["one_time"])}</title></rect>'
                 f'<text x="{cx + bw / 2:.1f}" y="{H - bottom - run - once - 6:.1f}" text-anchor="middle" {_fill(pal["fg"])} font-size="11">{e(money_short(y["crdb"]))}</text>'
                 f'<text x="{gx + bw + 5:.1f}" y="{H - bottom + 18}" text-anchor="middle" {_fill(pal["fg"])} font-weight="600">Year {y["year"]}</text>')
    o.append(f'<line x1="{left}" y1="{H - bottom}" x2="{W - 10}" y2="{H - bottom}" style="stroke:{pal["muted"]};stroke-width:1"/>')
    lx = left
    for col, lab in ((pal["oracle"], "Oracle (cumulative)"), (pal["crdb"], "CockroachDB (cumulative)"), (pal["once"], "Migration effort (one time)")):
        o.append(f'<rect x="{lx}" y="{H - 14}" width="11" height="11" rx="2" {_fill(col)}/><text x="{lx + 16}" y="{H - 4}" {_fill(pal["fg"])} font-size="11.5">{e(lab)}</text>')
        lx += 30 + 6.6 * len(lab)
    o.append("</svg>")
    return "".join(o)


# ------------------------------------------------------------------ settings, assembly
def _settings_path(user):
    d = os.path.join(SRV.HOME, "x-program")
    os.makedirs(d, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return os.path.join(d, re.sub(r"[^a-z0-9-]", "-", SRV.slug_of(user)) + ".json")


def load_settings(user):
    s = _j(_settings_path(user)) or {}
    return {"cost": s.get("cost") if isinstance(s.get("cost"), dict) else {}, "plan": s.get("plan") if isinstance(s.get("plan"), dict) else {}}


def build(user, settings=None):
    names = visible_tasks(user)
    facts = [task_facts(n) for n in names]
    ok = [f for f in facts if not f.get("error")]
    r = rollup(facts)
    s = settings or load_settings(user)
    cdef, cctx = cost_defaults(ok, r["headline"])
    cost = cost_model(cdef, s["cost"])
    cost["context"] = cctx
    cost["defaults"] = cdef
    people = int(_num(s["plan"].get("people"), 3)) or 3
    start = s["plan"].get("start") if re.match(r"^\d{4}-\d{2}-\d{2}$", str(s["plan"].get("start") or "")) else ""
    plan = plan_model(ok, r["headline"], people, start)
    customers = sorted({f["customer"] for f in ok if f["customer"]})
    tasks = [{"name": f["name"], "error": f.get("error")} if f.get("error") else
             {k: f[k] for k in ("name", "customer", "schema", "source", "path", "recommended_path", "status", "step", "done", "rows_loaded",
                                "verify", "freeze_minutes", "cutover_at", "data_bytes", "estimate_minutes", "window_minutes", "diagnosed")}
             | {"app": {k: f["app"][k] for k in ("statements", "match", "manual", "unconverted", "not_proven", "proven", "hours")} if f["app"] else None}
             for f in facts]
    return {"generated": time.strftime("%Y-%m-%d %H:%M"), "customers": customers, "tasks": tasks,
            "headline": r["headline"], "tiles": tiles(r["headline"]), "narrative": narrative(r["headline"], facts), "findings": r["findings"],
            "medium_findings": r["medium_findings"], "leftovers": r["leftovers"], "auto_leftovers": r["auto_leftovers"],
            "decisions": r["decisions"], "tuning": r["tuning"], "cost": cost, "plan": plan,
            "svg": {"gantt": gantt_svg(plan, UI), "cost": cost_svg(cost, UI)}}


def brand(h, user):
    """The optional brand extension (GET /api/x/brand -> {customer, logo_data_url}); absent or failing is fine."""
    for meth, rx, fn in getattr(SRV, "EXT_ROUTES", []):
        m = rx.match("/api/x/brand")
        if meth == "GET" and m:
            try:
                res = fn(h, user, m, {})
                if res and res[0] == 200 and isinstance(res[1], dict):
                    logo = str(res[1].get("logo_data_url") or "")
                    ok = re.match(r"^data:image/(png|jpeg|jpg|gif|webp|svg\+xml);base64,[A-Za-z0-9+/=\s]+$", logo) and len(logo) < 3_000_000
                    return {"customer": str(res[1].get("customer") or "")[:120], "logo_data_url": logo if ok else ""}
            except Exception:
                pass
    return {"customer": "", "logo_data_url": ""}


def tiles(h):
    """Headline numbers: (label, value, detail), shared by the page and the report."""
    fr = h["freezes"]
    tiles = [
        ("Schemas", fint(h["tasks"]), f"{h['complete']} live on CockroachDB" if h["complete"] else "in progress"),
        ("Rows migrated and validated", fint(h["rows_validated"] or h["rows_loaded"]),
         (f"{fint(h['rows_loaded'])} in the initial copy" + ("; includes changes replicated since" if h["rows_validated"] > h["rows_loaded"] else ""))
         if h["rows_validated"] else ("copied; validation not run yet" if h["rows_loaded"] else "no data copied yet")),
        ("Tables matching", f"{h['tables_match']}/{h['tables']}" if h["tables"] else "–", "row-for-row comparison with Oracle" if h["tables"] else "validation not run yet"),
        ("DATE columns identical", f"{h['dates_ok']}/{h['dates']}" if h["dates"] else "–", "checksums, min and max compared" if h["dates"] else "no DATE checks yet"),
        ("Write freeze (online)", fmin(max(x["minutes"] for x in fr)) if fr else "–", ", ".join(f"{x['task']} {fmin(x['minutes'])}" for x in fr) if fr else "no online cut-over yet"),
        ("App SQL proven identical", f"{fint(h['match'])}/{fint(h['statements'])}" if h["statements"] else "–", "same results on both databases" if h["statements"] else "no application check yet"),
        ("App changes / not converted", f"{fint(h['manual'])} / {fint(h['unconverted'])}" if h["statements"] else "–", "statements that move into application code"),
        ("Estimated effort", f"{fint(h['effort_h'])} h" if h["effort_h"] else "–", f"schema {fint(h['effort_db_h'])} h · PL/SQL {fint(h['effort_routine_h'])} h · app {fint(h['effort_app_h'])} h"),
    ]
    return [{"k": k, "v": v, "d": d} for k, v, d in tiles]


# ------------------------------------------------------------------ report
REPORT_CSS = """
@page{size:A4;margin:16mm 14mm}
*{box-sizing:border-box}
body{margin:0;background:#eef0f3;color:#16191f;font:13.5px/1.55 Inter,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
.page{max-width:980px;margin:24px auto;background:#fff;padding:44px 52px;border-radius:10px;box-shadow:0 4px 24px rgba(0,0,0,.08)}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:24px;border-bottom:3px solid #6933ff;padding-bottom:18px;margin-bottom:26px}
header img{max-height:54px;max-width:200px}
.eyebrow{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:#6933ff;font-weight:700}
h1{font-size:28px;line-height:1.2;margin:6px 0 4px;letter-spacing:-.01em}
h2{font-size:18px;margin:34px 0 10px;padding-bottom:6px;border-bottom:1px solid #e3e6ea;break-after:avoid}
h3{font-size:14px;margin:18px 0 6px}
.sub{color:#5f6b7a;margin:0}
.lead{font-size:15px;line-height:1.6;background:#f6f3ff;border-left:4px solid #6933ff;padding:14px 18px;border-radius:6px;margin:0 0 22px}
.tiles{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:0 0 8px}
.tile{border:1px solid #e3e6ea;border-radius:8px;padding:12px 14px;break-inside:avoid}
.tile .k{font-size:11.5px;color:#5f6b7a;text-transform:uppercase;letter-spacing:.04em}
.tile .v{font-size:24px;font-weight:700;margin-top:2px;letter-spacing:-.01em}
.tile .d{font-size:12px;color:#5f6b7a}
table{width:100%;border-collapse:collapse;margin:6px 0 4px;font-size:12.5px}
th,td{text-align:left;padding:7px 9px;border-bottom:1px solid #e9ecef;vertical-align:top}
th{font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:#5f6b7a;background:#f6f7f9}
tr{break-inside:avoid}
.num{text-align:right;font-variant-numeric:tabular-nums}
.chip{display:inline-block;padding:1px 8px;border-radius:10px;font-size:11.5px;font-weight:600;background:#eef0f3;color:#5f6b7a;white-space:nowrap}
.ok{background:#e6f4e8;color:#1d7a2b}.warn{background:#fff3d6;color:#8a6100}.bad{background:#fdeceb;color:#b42d16}.run{background:#e8f2fc;color:#0b62b4}
.mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px}
.muted{color:#5f6b7a}.small{font-size:12px}
.cols{display:grid;grid-template-columns:1fr 1fr;gap:22px}
.note{font-size:12px;color:#5f6b7a;border:1px dashed #d5dbdb;border-radius:6px;padding:8px 12px;margin:8px 0}
ul{margin:6px 0;padding-left:20px}li{margin:3px 0}
.chart{margin:10px 0;break-inside:avoid}
footer{margin-top:36px;padding-top:12px;border-top:1px solid #e3e6ea;font-size:11.5px;color:#5f6b7a;display:flex;justify-content:space-between}
.toolbar{max-width:980px;margin:16px auto 0;text-align:right}.toolbar button{font:inherit;padding:7px 16px;border-radius:16px;border:1px solid #6933ff;background:#6933ff;color:#fff;cursor:pointer}
.pb{break-before:page}
@media print{body{background:#fff}.page{box-shadow:none;margin:0;max-width:none;padding:0;border-radius:0}.toolbar{display:none}}
@media (max-width:760px){.page{padding:24px 18px;margin:0;border-radius:0}.tiles{grid-template-columns:1fr 1fr}.cols{grid-template-columns:1fr}}
"""

STATUS_TXT = {"complete": ("Complete", "ok"), "live": ("Live on CockroachDB", "ok"), "running": ("Running", "run"), "blocked": ("Blocked", "bad"),
              "waiting": ("Waiting for a decision", "warn"), "in-progress": ("In progress", "run"), "not-started": ("Not started", "")}
PLAN_STATUS = {"done": ("Done", "ok"), "in-progress": ("In progress", "run"), "not-started": ("Planned", "")}


def _chip(txt, cls=""):
    return f'<span class="chip {cls}">{e(txt)}</span>'


def _validation(v):
    if not v:
        return _chip("Not run yet")
    t = f"{v['tables_match']}/{v['tables']} tables" + (f", {v['dates_ok']}/{v['dates']} DATE cols" if v["dates"] else "")
    return _chip(t, "ok" if v["ok"] else "bad")


def _app_cell(a):
    if not a:
        return '<span class="muted">No application check</span>'
    if not a["proven"]:
        return f"{fint(a['statements'])} statements found, proof not run"
    return f"{fint(a['match'])}/{fint(a['statements'])} identical" + (f", {a['manual']} app changes" if a["manual"] else "") + (
        f", {a['unconverted']} not converted" if a["unconverted"] else "")


def report_html(d, br, user_name):
    h = d["headline"]
    c = d["cost"]
    ci = c["inputs"]
    pl = d["plan"]
    cust = br.get("customer") or ", ".join(d["customers"]) or "Oracle to CockroachDB"
    logo = f'<img src="{e(br["logo_data_url"])}" alt="{e(cust)} logo">' if br.get("logo_data_url") else ""
    o = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(cust)}: Oracle to CockroachDB program summary</title><style>{REPORT_CSS}</style></head><body>
<div class="toolbar"><button onclick="window.print()">Print or save as PDF</button></div>
<div class="page">
<header><div><div class="eyebrow">Oracle → CockroachDB migration</div><h1>{e(cust)}: program summary</h1>
<p class="sub">Prepared {e(d['generated'])}{(' by ' + e(user_name)) if user_name else ''} · {h['tasks']} schema{'s' if h['tasks'] != 1 else ''} · {fbytes(h['data_bytes'])} of Oracle data</p></div>{logo}</header>
<p class="lead">{e(d['narrative'])}</p>
<div class="tiles">""" + "".join(f'<div class="tile"><div class="k">{e(t["k"])}</div><div class="v">{e(t["v"])}</div><div class="d">{e(t["d"])}</div></div>' for t in d["tiles"]) + "</div>"]

    o.append("<h2>Status by schema</h2><table><tr><th>Schema</th><th>Path</th><th>Step</th><th class=num>Rows</th><th>Validation</th><th>Application</th><th>Freeze</th></tr>")
    for t in d["tasks"]:
        if t.get("error"):
            o.append(f'<tr><td>{e(t["name"])}</td><td colspan=6 class="muted">could not be read: {e(t["error"])}</td></tr>')
            continue
        st, cls = STATUS_TXT.get(t["status"], (t["status"], ""))
        path = t["path"] or (f"{t['recommended_path']} (recommended)" if t["recommended_path"] else "not decided")
        o.append(f'<tr><td><b>{e(t["schema"])}</b><div class="muted small">{e(t["name"])}</div></td><td>{e(path)}</td>'
                 f'<td>{_chip(st, cls)}<div class="muted small">{e(t["step"]) if t["status"] not in ("complete", "live") else ""}</div></td>'
                 f'<td class=num>{fint(t["rows_loaded"]) if t["rows_loaded"] else "–"}</td><td>{_validation(t["verify"])}</td><td>{_app_cell(t["app"])}</td>'
                 f'<td>{fmin(t["freeze_minutes"]) if t["freeze_minutes"] is not None else ("offline window" if t["path"] == "offline" else "–")}</td></tr>')
    o.append("</table>")

    o.append('<h2>Key findings</h2>')
    if d["findings"]:
        o.append("<table><tr><th>Finding</th><th>What it means</th><th>Objects</th></tr>")
        for g in d["findings"]:
            objs = ", ".join(g["objects"][:6]) + (f" and {len(g['objects']) - 6} more" if len(g["objects"]) > 6 else "")
            o.append(f'<tr><td><b>{e(g["title"])}</b></td><td class="small">{e(g["message"])}</td><td class="mono">{e(objs) or e(str(g["count"]) + " found")}</td></tr>')
        o.append("</table>")
        if d["medium_findings"]:
            o.append(f'<p class="muted small">Plus {d["medium_findings"]} medium-severity finding{"s" if d["medium_findings"] != 1 else ""} handled during conversion (see each task\'s diagnostic).</p>')
    else:
        o.append('<p class="muted">No high-severity findings' + (" yet: run the diagnostic on each schema." if not any(t.get("diagnosed") for t in d["tasks"] if not t.get("error")) else ".") + "</p>")

    o.append("<h3>Objects that need an owner</h3>")
    if d["leftovers"]:
        o.append("<table><tr><th>Object</th><th>Kind</th><th>How it is handled</th><th>Owner</th></tr>")
        for g in d["leftovers"]:
            o.append(f'<tr><td class="mono">{e(g["object"])}</td><td>{e(g["kind"].replace("_", " "))}</td><td class="small">{e(g["handling"])}</td>'
                     f'<td>{_chip(g["owner"], "warn" if g["mode"] == "manual" else "")}</td></tr>')
        o.append("</table>")
        if d["auto_leftovers"]:
            o.append(f'<p class="muted small">{d["auto_leftovers"]} further item{"s are" if d["auto_leftovers"] != 1 else " is"} handled automatically by the migration scripts.</p>')
    else:
        o.append('<p class="muted">Nothing outstanding.</p>')

    o.append("<h2>Decisions taken</h2>")
    if d["decisions"] or d["tuning"]:
        if d["decisions"]:
            o.append("<table><tr><th>When</th><th>Step</th><th>Decision</th><th>Why</th></tr>")
            for g in d["decisions"][:20]:
                o.append(f'<tr><td class="small muted" style="white-space:nowrap">{e(g["at"])}</td><td>{e(g["phase"])}</td><td><b>{e(g["text"])}</b>'
                         f'<div class="muted small">{e(", ".join(g["tasks"]))}</div></td><td class="small">{e(g["why"])}</td></tr>')
            o.append("</table>")
        if d["tuning"]:
            o.append("<h3>Performance tuning</h3><ul>" + "".join(
                f'<li><b>{e(x["text"])}</b> <span class="muted small">({e(x["where"])}, {e(x["task"])})</span></li>' for x in d["tuning"]) + "</ul>")
    else:
        o.append('<p class="muted">No decisions recorded yet.</p>')

    # cost
    o.append('<h2 class="pb">Cost and payback</h2><div class="note">Illustrative only: list prices, before discounts, taxes or hardware. '
             'Replace the inputs with your contract figures.</div><div class="cols"><div><table>')
    for k, v in (("Oracle processor licenses", fint(ci["licenses"])), ("License list price per processor", money(ci["price"])),
                 ("Annual support", f"{ci['support_pct']:g}% of license"), ("Other annual Oracle costs", money(ci["other_oracle"])),
                 ("CockroachDB plan", TIER_LABEL.get(ci["tier"], ci["tier"])), ("CockroachDB vCPUs", fint(ci["vcpus"])),
                 ("Price per vCPU-hour", f"${ci['rate']:.3f}"), ("Other annual CockroachDB costs", money(ci["other_crdb"])),
                 ("Migration effort", f"{fint(ci['hours'])} h × {money(ci['hourly'])}/h")):
        o.append(f"<tr><td>{e(k)}</td><td class=num>{e(v)}</td></tr>")
    pb = c["payback_months"]
    o.append("</table></div><div><table>"
             f"<tr><td>Oracle, per year</td><td class=num><b>{money(c['oracle_annual'])}</b></td></tr>"
             f"<tr><td>CockroachDB, per year</td><td class=num><b>{money(c['crdb_annual'])}</b></td></tr>"
             f"<tr><td>Savings per year</td><td class=num><b>{money(c['savings_annual'])}</b></td></tr>"
             f"<tr><td>Migration (one time)</td><td class=num>{money(c['one_time'])}</td></tr>"
             f"<tr><td>Payback</td><td class=num><b>{fpayback(pb)}</b></td></tr>"
             f"<tr><td>Net over three years</td><td class=num><b>{money(c['three_year_savings'])}</b></td></tr></table>")
    if c["context"]["sources"]:
        o.append('<p class="muted small">From the diagnostic: ' + "; ".join(
            f"{e(s['database'])}: Oracle {e(s['version'])}, {e(s['edition'])}, {s['cpu_count']} CPUs" for s in c["context"]["sources"]) + ".</p>")
    o.append(f'</div></div><div class="chart">{cost_svg(c, PRINT)}</div>')

    # plan
    start_txt = f", starting {pl['start']}" if pl["start"] else ""
    o.append(f'<h2 class="pb">Project plan</h2><p class="muted">About {pl["weeks"]:g} weeks with {pl["people"]} {"person" if pl["people"] == 1 else "people"}{e(start_txt)}.</p>'
             f'<div class="chart">{gantt_svg(pl, PRINT)}</div>'
             "<table><tr><th>Phase</th><th>Weeks</th><th>Owners</th><th>Status</th><th>Basis</th></tr>")
    for r in pl["rows"]:
        st, cls = PLAN_STATUS.get(r["status"], (r["status"], ""))
        o.append(f'<tr><td>{"&nbsp;&nbsp;&nbsp;" if r["indent"] else "<b>"}{e(r["label"])}{"" if r["indent"] else "</b>"}</td>'
                 f'<td class=num>{"1 day" if r["milestone"] else format(r["weeks"], "g")}</td><td class="small">{e(", ".join(OWNERS[x] for x in r["owners"]))}</td>'
                 f'<td>{_chip(st, cls)}</td><td class="small muted">{e(r["detail"])}</td></tr>')
    o.append("</table><h3>Assumptions</h3><ul>" + "".join(f"<li>{e(a)}</li>" for a in pl["assumptions"]) + "</ul>")
    o.append(f'<footer><span>Generated by the Migration Console from migration evidence (diagnostic, validation and application proof).</span><span>{e(d["generated"])}</span></footer></div></body></html>')
    return "".join(o)


# ------------------------------------------------------------------ routes
def h_summary(h, user, m, q):
    return 200, build(user)


def _clean_settings(b):
    cost = {}
    for k, (lo, hi) in COST_FIELDS.items():
        if k in (b.get("cost") or {}) and (b["cost"][k] not in (None, "")):
            v = _num(b["cost"][k], None)
            if v is None or v != v:
                raise ValueError(f"{k} must be a number")
            cost[k] = min(hi, max(lo, v))
    if (b.get("cost") or {}).get("tier") in TIER_LABEL:
        cost["tier"] = b["cost"]["tier"]
    plan = {}
    pb = b.get("plan") or {}
    if "people" in pb:
        plan["people"] = max(1, min(50, int(_num(pb["people"], 3))))
    if pb.get("start"):
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(pb["start"])):
            raise ValueError("start date must be YYYY-MM-DD")
        plan["start"] = pb["start"]
    return {"cost": cost, "plan": plan}


def h_settings(h, user, m, q):
    b = h.body()
    if not isinstance(b, dict):
        raise ValueError("expected a JSON object")
    cur = load_settings(user)
    new = _clean_settings(b)
    if b.get("reset") == "cost":
        cur["cost"] = {}
    elif "cost" in b:
        cur["cost"] = new["cost"]
    if "plan" in b:
        cur["plan"] = new["plan"]
    p = _settings_path(user)
    with SRV.FILE_LOCK:
        with open(p + ".tmp", "w") as f:
            json.dump(cur, f, indent=1)
        os.chmod(p + ".tmp", 0o600)
        os.replace(p + ".tmp", p)
    d = build(user, cur)
    return 200, {k: d[k] for k in ("cost", "plan", "svg")}


def h_report(h, user, m, q):
    d = build(user)
    br = brand(h, user)
    name = SRV.user_rec(user).get("name") or user
    body = report_html(d, br, name)
    slug = re.sub(r"[^a-z0-9]+", "-", (br.get("customer") or (d["customers"][0] if d["customers"] else "program")).lower()).strip("-")[:40] or "program"
    disp = "inline" if (q.get("inline") or [""])[0] == "1" else "attachment"
    fn = f"{slug}-migration-summary-{time.strftime('%Y-%m-%d')}.html"
    return 200, body, "text/html; charset=utf-8", {"Content-Disposition": f'{disp}; filename="{fn}"',
                                                     "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'"}


ROUTES = [
    ("GET", r"^/api/x/program/summary$", h_summary),
    ("POST", r"^/api/x/program/settings$", h_settings),
    ("GET", r"^/api/x/program/report$", h_report),
]

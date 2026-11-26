#!/usr/bin/env python3
"""mm appconvert: AI conversion of application SQL that the rules can't rewrite safely.

  aiconvert.py <app-inventory.json> [--schema target.sql] [--limit N] [--batch 8] [--include-plsql]

Picks Medium/Hard statements (and Easy ones whose rule rewrite didn't compile), hottest first, and asks
the model for CockroachDB SQL with the same semantics. The model's answer is never trusted on its own:
`prove.py compile` and `prove.py equivalence` decide whether it's accepted.

AI is optional. Model access, first that works (MM_AI_OFF=1 turns it off whatever is installed):
  MM_AI_CMD           any command that reads a prompt as its last argument and prints the answer
  ANTHROPIC_API_KEY   Anthropic Messages API (model MM_AI_MODEL, default claude-opus-5-5)
  claude / roachdev   Claude Code CLI in print mode (the user's configured provider: Vertex, Bedrock, API)
Without it, Easy rules + compile/prove + tuning still run; Medium/Hard stay listed for conversion.

What is sent: the SQL statements (literals that look like personal data masked first) and the target DDL.
No table data, no source files.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request

PROMPT = """You convert Oracle SQL taken from an application into CockroachDB SQL (PostgreSQL dialect, CockroachDB v26).
Return ONLY a JSON array, one object per input statement, in the same order:
  {{"id": "<id>", "sql": "<CockroachDB SQL or empty>", "confidence": "high|medium|low", "manual": true|false, "notes": "<one short sentence>"}}

Rules:
- Preserve the exact semantics, including Oracle-specific behaviour:
  * Oracle treats '' as NULL (col = '' is never true; use IS NULL where that was the intent).
  * ROWNUM is applied before ORDER BY in the same query block; translate to LIMIT/row_number() accordingly.
  * DECODE matches NULL = NULL; CASE does not.
  * (+) outer joins become ANSI LEFT/RIGHT JOINs on the correct side.
  * CONNECT BY becomes WITH RECURSIVE (keep LEVEL / path columns if used).
  * MERGE INTO becomes INSERT ... ON CONFLICT (...) DO UPDATE when there is a matching unique key.
- Migration decisions already made on the target: Oracle DATE columns are TIMESTAMP(0); NUMBER key columns are INT8;
  sequences are called as nextval('seq'); table and column names are lower case, unquoted; the schema is on search_path.
- Keep bind placeholders exactly as written (?, :name, :1, %s, #{{x}}); don't invent values.
- SYSDATE -> localtimestamp, SYSTIMESTAMP -> current_timestamp, NVL -> COALESCE, FROM DUAL removed.
- If a statement can't be expressed safely in SQL on CockroachDB (database links, DBMS_/UTL_ packages, Oracle Text,
  XML DB, autonomous transactions, in-database ML), set "manual": true, "sql": "" and say what must move into the application.
{schema}
Statements:
{items}
"""


def config(env=None):
    """Which model to use: {"provider": off|command|anthropic|cli, ...}. From the environment unless given."""
    env = os.environ if env is None else env
    if env.get("MM_AI_OFF") == "1":
        return {"provider": "off"}
    if env.get("MM_AI_CMD"):
        return {"provider": "command", "command": env["MM_AI_CMD"]}
    if env.get("ANTHROPIC_API_KEY"):
        return {"provider": "anthropic", "api_key": env["ANTHROPIC_API_KEY"], "model": env.get("MM_AI_MODEL") or "claude-opus-5-5"}
    for c in (["claude", "-p"], ["roachdev", "claude", "--", "-p"]):
        if shutil.which(c[0]):
            return {"provider": "cli", "command": " ".join(c)}
    return {"provider": "off", "why": "no model access found"}


def describe(cfg):
    p = cfg["provider"]
    if p == "anthropic":
        return f"Anthropic API ({cfg.get('model')})"
    if p == "cli":
        return f"Claude Code on this machine ({(cfg.get('command') or 'claude').split()[0]})"
    return {"off": "off", "command": "custom command"}.get(p, p)


def model_cmd():   # kept for callers that only need to know whether a model is reachable
    c = config()
    return (c.get("command") or "").split() or None if c["provider"] in ("command", "cli") else None


def ask(prompt, cfg=None, timeout=600):
    cfg = cfg or config()
    if cfg["provider"] == "off":
        raise RuntimeError("AI is off (" + cfg.get("why", "turned off") + ")")
    if cfg["provider"] == "anthropic":
        req = urllib.request.Request("https://api.anthropic.com/v1/messages", method="POST", headers={
            "x-api-key": cfg["api_key"], "anthropic-version": "2023-06-01", "content-type": "application/json"},
            data=json.dumps({"model": cfg.get("model") or "claude-opus-5-5", "max_tokens": 8000,
                             "messages": [{"role": "user", "content": prompt}]}).encode())
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "".join(b.get("text", "") for b in json.load(r)["content"])
    r = subprocess.run(cfg["command"].split() + [prompt], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
    if r.returncode:
        raise RuntimeError((r.stderr or r.stdout)[-300:])
    return r.stdout


SENSITIVE = re.compile(r"'((?:''|[^'])*)'")


def mask(sql):
    """Replace string literals that look like data (emails, long digit runs, long text) with placeholders.
    Short codes and format masks ('A', 'YYYY-MM-DD') stay: the conversion needs them."""
    found = []
    def sub(m):
        v = m.group(1)
        if "@" in v or re.search(r"\d{6,}", v) or len(v) > 30:
            found.append(m.group(0))
            return f"'__mm_lit_{len(found)}__'"
        return m.group(0)
    return SENSITIVE.sub(sub, sql), found


def unmask(sql, found):
    for i, lit in enumerate(found, 1):
        sql = sql.replace(f"'__mm_lit_{i}__'", lit)
    return sql


def parse(answer):
    m = re.search(r"\[.*\]", answer, re.S)
    if not m:
        raise ValueError("no JSON array in the model's answer")
    return json.loads(m.group(0))


def schema_context(path, limit=12000):
    if not path or not os.path.exists(path):
        return ""
    ddl = open(path).read()
    ddl = re.sub(r"--[^\n]*", "", ddl)
    return "\nTarget schema (already migrated):\n" + ddl[:limit] + "\n"


def candidates(inv, include_plsql=False, only=None):
    if only:   # one statement on request (console "Ask AI"): asked again even if it has an answer
        return [it for it in inv["items"] if it["id"] == only][:1]
    seen, out = set(), []
    for it in inv["items"]:
        if it["kind"] in ("ddl", "data") or (it["kind"] == "plsql" and not include_plsql):
            continue
        comp = it.get("compile", {})
        needs = it["cls"] in ("medium", "hard") or (it["cls"] == "easy" and not comp.get("rewrite", {}).get("ok", True)) \
            or (it["cls"] == "ok" and comp and not comp.get("sql", {}).get("ok", True))
        if not needs or it.get("ai") or it.get("_skip_ai") or it["fingerprint"] in seen:
            continue
        seen.add(it["fingerprint"])
        out.append(it)
    # hottest first (runtime executions), then application code before scripts
    out.sort(key=lambda i: (-(i.get("runtime") or {}).get("executions", 0), i["source"] != "code"))
    return out


def convert(inv_path, schema=None, limit=40, batch=8, include_plsql=False, only=None):
    inv = json.load(open(inv_path))
    todo = candidates(inv, include_plsql, only)[:limit]
    ctx = schema_context(schema)
    by_fp = {}
    done = 0
    for k in range(0, len(todo), batch):
        chunk = todo[k:k + batch]
        masked = {it["id"]: mask(it["sql"][:3000]) for it in chunk}
        items = "\n".join(f'- id={it["id"]}: {masked[it["id"]][0]}' for it in chunk)
        try:
            answers = {a["id"]: a for a in parse(ask(PROMPT.format(schema=ctx, items=items)))}
            for i, a in answers.items():
                if i in masked and a.get("sql"):
                    a["sql"] = unmask(a["sql"], masked[i][1])
        except Exception as e:  # keep going: one bad batch shouldn't stop the run
            print(f"batch {k // batch + 1}: {e}", file=sys.stderr)
            continue
        for it in chunk:
            a = answers.get(it["id"])
            if a:
                by_fp[it["fingerprint"]] = {k2: a.get(k2) for k2 in ("sql", "confidence", "manual", "notes")}
                done += 1
        print(f"converted {done}/{len(todo)}", file=sys.stderr)
    for it in inv["items"]:                  # same statement elsewhere in the code gets the same answer
        if it["fingerprint"] in by_fp:
            it["ai"] = by_fp[it["fingerprint"]]
    json.dump(inv, open(inv_path, "w"), indent=1)
    return {"asked": len(todo), "answered": done,
            "manual": sum(1 for v in by_fp.values() if v.get("manual")),
            "converted": sum(1 for v in by_fp.values() if v.get("sql") and not v.get("manual"))}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inventory", nargs="?")
    ap.add_argument("--schema")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--include-plsql", action="store_true")
    ap.add_argument("--only", help="convert just this statement id")
    ap.add_argument("--check", action="store_true", help="print which model would be used and exit")
    a = ap.parse_args()
    if a.check:
        c = config()
        print(json.dumps({"enabled": c["provider"] != "off", "provider": describe(c)}))
        sys.exit(0 if c["provider"] != "off" else 1)
    print(json.dumps(convert(a.inventory, a.schema, a.limit, a.batch, a.include_plsql, a.only)))


if __name__ == "__main__":
    main()

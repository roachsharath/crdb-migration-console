#!/usr/bin/env python3
"""Assemble sections/*.json into collector-output.json and render collector-report.md.

Usage: render_report.py <outdir> <engine> [collector_version]
Engine-agnostic: works for any collector that follows collectors/README.md.
Shared by every engine directory (their render_report.py files are shims that exec this one).

File conventions in <outdir>/sections/:
  Cnn_section.json            section
  Cnn_section__part.json      section["part"]
  Cnn_section__opt_part.json  optional part; a missing/failed opt part is not a redaction
  C00_meta*.json              merged into meta
  *.err                       failure, recorded in meta.redactions (unless opt or _scratch)
"""
import datetime as dt
import glob
import json
import os
import re
import sys

SECTION_ORDER = [
    "C01_object_inventory", "C02_tables_without_pk", "C03_pk_types", "C04_type_histogram",
    "C05_collation", "C06_sequences", "C07_routines", "C08_partitioning_special",
    "C09_constraints_indexes", "C10_privileges", "C11_workload", "C12_cdc_prereqs",
    "C13_open_txn_ddl", "C14_features_extensions", "C15_network_target",
]
TITLES = {
    "C01_object_inventory": "Object inventory and sizes",
    "C02_tables_without_pk": "Tables without a primary key",
    "C03_pk_types": "Primary key types and hotspot risk",
    "C04_type_histogram": "Column data types",
    "C05_collation": "Collation, encoding and identifiers",
    "C06_sequences": "Sequences and identity columns",
    "C07_routines": "Routines, triggers and rules",
    "C08_partitioning_special": "Partitioning and special relations",
    "C09_constraints_indexes": "Constraints and indexes",
    "C10_privileges": "Roles and privileges",
    "C11_workload": "Workload profile",
    "C12_cdc_prereqs": "Change data capture prerequisites",
    "C13_open_txn_ddl": "Transactions, locks and DDL cadence",
    "C14_features_extensions": "Extensions and server features",
    "C15_network_target": "Server, network and target",
}
SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
MAX_ROWS = 40
MAX_CELL = 90
SECRET_RE = re.compile(r"(password|passwd|pwd|secret|token|sslkey)(\s*[=:]\s*)(['\"]?)[^'\"\s,;&]+", re.I)


def load_sections(outdir):
    sections = {}
    redactions = []
    meta = {}
    for path in sorted(glob.glob(os.path.join(outdir, "sections", "*.json"))):
        name = os.path.basename(path)[:-5]
        try:
            with open(path) as fh:
                raw = fh.read().strip()
            value = json.loads(raw) if raw else None
        except Exception as exc:  # malformed output still must not abort the run
            redactions.append({"section": name, "reason": f"unparseable output: {exc}"})
            value = None
        if name.startswith("C00"):
            if isinstance(value, dict):
                meta.update(value)
            continue
        if name.startswith("_"):
            continue  # wrapper scratch files such as _connect
        base, _, part = name.partition("__")
        if part:
            if part.startswith("opt_"):
                part = part[4:]  # optional part: present when privileges allowed it
            sections.setdefault(base, {})
            if sections[base] is None:
                sections[base] = {}
            sections[base][part] = value
        else:
            if base in sections and isinstance(sections[base], dict) and isinstance(value, dict):
                value.update(sections[base])
            sections[base] = value
    for path in sorted(glob.glob(os.path.join(outdir, "sections", "*.err"))):
        name = os.path.basename(path)[:-4]
        with open(path, errors="replace") as fh:
            reason = fh.read().strip()
        reason = SECRET_RE.sub(r"\1\2\3***", reason)
        reason = re.sub(r"^psql:\S+?\.sql:\d+:\s*", "", reason)
        if name.startswith("_"):
            continue
        base, _, part = name.partition("__")
        if part.startswith("opt_"):
            continue  # optional parts (extra privileges) are not redactions when they fail
        reason = re.sub(r"^psql:\S+?\.sql:\d+:\s*", "", reason)
        redactions.append({"section": base + (f".{part}" if part else ""), "reason": reason[:400]})
        if part:
            sections.setdefault(base, {})
            if isinstance(sections[base], dict):
                sections[base][part] = None
        else:
            sections.setdefault(base, None)
    for name in SECTION_ORDER:
        sections.setdefault(name, None)
    return meta, sections, redactions


def collect_flags(sections):
    flags = []
    for name in SECTION_ORDER:
        sec = sections.get(name)
        if not isinstance(sec, dict):
            continue
        for f in sec.get("_flags") or []:
            if f.get("count") == 0:   # rule evaluated and found nothing
                continue
            f = dict(f)
            f["section"] = name
            flags.append(f)
        for part, val in sec.items():
            if isinstance(val, dict):
                for f in val.get("_flags") or []:
                    if f.get("count") == 0:
                        continue
                    f = dict(f)
                    f["section"] = f"{name}.{part}"
                    flags.append(f)
    flags.sort(key=lambda f: (SEV_ORDER.get(str(f.get("severity")).lower(), 9), f["section"]))
    return flags


def fmt_scalar(v):
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        return f"{v:,.3f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    s = str(v).replace("\n", " ").replace("|", "\\|")
    return s if len(s) <= MAX_CELL else s[: MAX_CELL - 1] + "…"


def human_bytes_key(key):
    return key.endswith("_bytes") or key == "bytes"


def fmt_value(key, v):
    if human_bytes_key(key) and isinstance(v, (int, float)) and v is not None:
        n = float(v)
        for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
            if n < 1024 or unit == "TiB":
                return f"{n:,.1f} {unit}" if unit != "B" else f"{int(n):,} B"
            n /= 1024
    return fmt_scalar(v)


def render_table(rows, out):
    rows = [r for r in rows if isinstance(r, dict)]
    if not rows:
        out.append("_(none)_\n")
        return
    cols = []
    for r in rows:
        for k in r.keys():
            if k not in cols:
                cols.append(k)
    out.append("| " + " | ".join(cols) + " |")
    out.append("|" + "---|" * len(cols))
    for r in rows[:MAX_ROWS]:
        out.append("| " + " | ".join(fmt_value(c, r.get(c)) if not isinstance(r.get(c), (list, dict)) else fmt_scalar(json.dumps(r.get(c))) for c in cols) + " |")
    if len(rows) > MAX_ROWS:
        out.append(f"\n_{len(rows) - MAX_ROWS:,} more rows in collector-output.json_")
    out.append("")


def render_obj(obj, out, depth=0):
    scalars = [(k, v) for k, v in obj.items() if not isinstance(v, (list, dict)) and k != "_flags"]
    if scalars:
        out.append("| key | value |")
        out.append("|---|---|")
        for k, v in scalars:
            out.append(f"| {k} | {fmt_value(k, v)} |")
        out.append("")
    for k, v in obj.items():
        if k == "_flags" or not isinstance(v, (list, dict)):
            continue
        hdr = "#" * min(4 + depth, 6)
        if isinstance(v, dict):
            out.append(f"{hdr} {k}\n")
            render_obj(v, out, depth + 1)
        elif v and all(isinstance(x, dict) for x in v):
            out.append(f"{hdr} {k} ({len(v):,})\n")
            render_table(v, out)
        elif v and all(not isinstance(x, (dict, list)) for x in v):
            shown = ", ".join(fmt_scalar(x) for x in v[:50])
            more = f" … (+{len(v) - 50:,})" if len(v) > 50 else ""
            out.append(f"**{k}** ({len(v):,}): {shown}{more}\n")
        elif not v:
            out.append(f"**{k}**: _(none)_\n")
        else:
            out.append(f"**{k}**: see collector-output.json\n")


def render(meta, sections, redactions, outdir):
    out = []
    engine = meta.get("engine", "unknown")
    out.append(f"# Source collector report: {engine} / {meta.get('database', '?')}\n")
    out.append("| key | value |\n|---|---|")
    for k in ("engine", "flavor", "version", "database", "collected_by", "is_superuser", "collected_at", "collector_version", "in_recovery"):
        if k in meta:
            out.append(f"| {k} | {fmt_scalar(meta[k])} |")
    out.append("")
    if redactions:
        out.append("## Sections not collected\n")
        out.append("| section | reason |\n|---|---|")
        for r in redactions:
            out.append(f"| {r['section']} | {fmt_scalar(r['reason'])} |")
        out.append("")
    flags = collect_flags(sections)
    out.append("## Findings summary\n")
    if not flags:
        out.append("_No flags raised by the collector. Assessment rules will still run on the full data._\n")
    else:
        counts = {}
        for f in flags:
            counts[f.get("severity")] = counts.get(f.get("severity"), 0) + 1
        out.append(", ".join(f"{k}: {v}" for k, v in sorted(counts.items(), key=lambda kv: SEV_ORDER.get(kv[0], 9))) + "\n")
        out.append("| severity | code | count | section | message |\n|---|---|---|---|---|")
        for f in flags:
            out.append(f"| {f.get('severity')} | {f.get('code')} | {fmt_scalar(f.get('count'))} | {f['section']} | {fmt_scalar(f.get('message'))} |")
        out.append("")
        out.append("### Flagged objects\n")
        for f in flags:
            objs = f.get("objects") or []
            if objs:
                shown = ", ".join(str(o) for o in objs[:30])
                more = f" … (+{len(objs) - 30:,})" if len(objs) > 30 else ""
                out.append(f"- **{f.get('code')}**: {shown}{more}")
        out.append("")
    for name in SECTION_ORDER:
        out.append(f"## {name}: {TITLES.get(name, name)}\n")
        sec = sections.get(name)
        if sec is None:
            out.append("_not collected_\n")
            continue
        if isinstance(sec, dict):
            render_obj(sec, out)
        elif isinstance(sec, list):
            render_table(sec, out)
        else:
            out.append(f"{fmt_scalar(sec)}\n")
    with open(os.path.join(outdir, "collector-report.md"), "w") as fh:
        fh.write("\n".join(out))


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    outdir, engine = sys.argv[1], sys.argv[2]
    version = sys.argv[3] if len(sys.argv) > 3 else "0.1.0"
    existing = os.path.join(outdir, "collector-output.json")
    if not os.path.isdir(os.path.join(outdir, "sections")) and os.path.exists(existing):
        # a result the customer sent back (kit run elsewhere): render the report from it, never rewrite it
        doc = json.load(open(existing))
        meta = doc.get("meta") or {}
        sections = {k: v for k, v in doc.items() if k != "meta"}
        render(meta, sections, meta.get("redactions") or [], outdir)
        print(f"rendered from collector-output.json ({sum(1 for v in sections.values() if v is not None)} sections)")
        return
    meta, sections, redactions = load_sections(outdir)
    meta.setdefault("engine", engine)
    meta["collected_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    meta["collector_version"] = version
    meta["redactions"] = redactions
    doc = {"meta": meta}
    for name in SECTION_ORDER:
        doc[name] = sections.get(name)
    text = json.dumps(doc, indent=1, default=str)
    if SECRET_RE.search(text):
        text = SECRET_RE.sub(r"\1\2\3***", text)
    with open(os.path.join(outdir, "collector-output.json"), "w") as fh:
        fh.write(text)
    render(meta, sections, redactions, outdir)
    flags = collect_flags(sections)
    print(f"assembled {sum(1 for n in SECTION_ORDER if sections.get(n) is not None)}/{len(SECTION_ORDER)} sections, {len(flags)} flags, {len(redactions)} redactions")


if __name__ == "__main__":
    main()

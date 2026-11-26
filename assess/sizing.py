#!/usr/bin/env python3
"""Cluster sizing: collector output -> CockroachDB nodes, vCPU, RAM and disk, with the math shown.

  size(doc, overrides=None) -> dict    doc: raw collector-output.json or the normalized model (assess.py)
  create_cluster_md(result, name, ccloud_help=None) -> str    ccloud command, Helm values, VM spec list
  render_text(result) -> str           the table `mm size` prints

  sizing.py <collector-output.json> [--growth X] [--peak-factor X] [--regions N] [--rf N]
            [--vcpu-per-node N] [--rate-mbps X] [--json]      print a sizing without a workspace

Constants live in sizing.yaml (PLAN-docker-sizing-scn.md section 3). size() reads nothing else: it works on
Oracle (C01 application bytes, C11 sysstat/osstat, optional AWR peaks) and, through the normalized model,
on PostgreSQL/MySQL/SQL Server/CockroachDB (storage plus peak_qps when the collector has it).
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GB, GiB, MiB, TB = 1e9, 1024 ** 3, 1024 ** 2, 1e12
KNOBS = ("growth", "peak_factor", "regions", "rf", "vcpu_per_node")   # what mm size / the console let you change


def constants(path=None):
    """sizing.yaml is flat `key: value  # comment` lines, so no PyYAML is needed."""
    out = {}
    for line in open(path or os.path.join(HERE, "sizing.yaml")):
        line = line.split("#", 1)[0].strip()
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = json.loads(v.strip())
    return out


def g(d, path, default=None):
    cur = d
    for p in path.split("."):
        if isinstance(cur, dict) and cur.get(p) is not None:
            cur = cur[p]
        else:
            return default
    return cur


def num(v):
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def fmt(n, d=1):
    return f"{n:,.{d}f}".rstrip("0").rstrip(".") if isinstance(n, float) else f"{n:,}"


# ----------------------------------------------------------------- inputs
def facts(doc):
    """What sizing reads, from either document shape. Display-only details come from the raw collector part."""
    if "meta" in doc:   # raw collector output: normalize it (same model assess.py uses)
        sys.path.insert(0, HERE)
        from normalize import normalize
        n, raw = normalize(json.loads(json.dumps(doc))), doc
    else:
        n, raw = doc, doc.get("_raw") or {}
    wl, c01 = n.get("C11_workload") or {}, raw.get("C01_object_inventory") or {}
    eng = str(g(raw, "meta.engine") or n.get("engine") or "").lower()
    f = {"engine": eng, "database": g(raw, "meta.database") or n.get("database"), "collected_at": g(raw, "meta.collected_at"),
         "scoped_to_schema": g(raw, "meta.scoped_to_schema"),
         "data_bytes": num(g(n, "C01_object_inventory.summary.application_bytes") or g(n, "C01_object_inventory.summary.total_size_bytes")),
         "rows": num(c01.get("total_est_rows") or g(n, "C01_object_inventory.summary.total_rows")), "lob_bytes": num(c01.get("lob_total_bytes")),
         "uptime_hours": num(wl.get("uptime_hours") or g(raw, "C11_workload.database.window_hours")),
         "avg_qps": num(wl.get("avg_qps")), "avg_tps": num(wl.get("avg_tps")), "peak_qps": num(wl.get("peak_qps")),
         "peak_source": wl.get("peak_source") or ("collector" if wl.get("peak_qps") else None),
         "source_cpus": num(wl.get("source_cpus")), "source_busy_cpus": num(wl.get("source_busy_cpus")),
         "sessions": num(wl.get("peak_connections")), "change_bytes_per_hour": num(wl.get("change_bytes_per_hour")),
         "commits": num(g(raw, "C11_workload.sysstat.user commits")), "executions": num(g(raw, "C11_workload.sysstat.execute count")),
         "needs_advanced": []}
    tgt = n.get("C15_network_target") or {}
    if tgt.get("transfer_path") == "pcr":
        f["needs_advanced"].append("Physical Cluster Replication needs Advanced or self-hosted")
    if tgt.get("private_connectivity_required"):
        f["needs_advanced"].append("private connectivity: Standard or Advanced")
    return f


def inputs_table(f):
    rows = [{"name": "Application data", "value": f"{f['data_bytes'] / GB:,.2f} GB" + (
        f" ({f['rows'] / 1e6:.1f}M estimated rows" + (f", {f['lob_bytes'] / 1e6:.0f} MB LOBs)" if f["lob_bytes"] else ")") if f["rows"] else ""),
        "source": "C01 object inventory" + (f" (schema {f['scoped_to_schema']})" if f["scoped_to_schema"] else "")}]
    if f["uptime_hours"]:
        rows.append({"name": "Uptime sampled", "value": f"{fmt(f['uptime_hours'])} h", "source": "C11 instance uptime / statistics window"})
    if f["executions"] or f["commits"]:
        rows.append({"name": "Commits / statements", "value": f"{int(f['commits']):,} / {int(f['executions']):,} -> {fmt(f['avg_tps'])} TPS, "
                     f"{f['avg_qps']:,.0f} QPS average", "source": "C11 sysstat ÷ uptime"})
    elif f["avg_qps"]:
        rows.append({"name": "Average statements/sec", "value": fmt(f["avg_qps"]), "source": "C11 workload"})
    if f["peak_source"] == "awr":
        rows.append({"name": "Peak statements/sec", "value": fmt(f["peak_qps"]), "source": "AWR busiest snapshot (7 days)"})
    elif f["peak_source"] == "collector" and not f["avg_qps"]:
        rows.append({"name": "Peak transactions/sec", "value": fmt(f["peak_qps"]), "source": "C11 workload (peak_qps)"})
    if f["source_cpus"]:
        rows.append({"name": "Source CPU busy", "value": f"{f['source_busy_cpus'] / f['source_cpus']:.1%} of {int(f['source_cpus'])} CPUs -> "
                     f"{f['source_busy_cpus']:.2f} vCPU", "source": "C11 osstat BUSY/(BUSY+IDLE) x NUM_CPUS"})
    if f["change_bytes_per_hour"]:
        rows.append({"name": "Redo / WAL", "value": f"{f['change_bytes_per_hour'] / 1e6:.0f} MB/hour", "source": "C11 change volume"})
    rows.append({"name": "Sessions", "value": f"{int(f['sessions']):,}", "source": "C11 sessions at collection time"})
    return rows


# ----------------------------------------------------------------- the calculation
def size(doc, overrides=None):
    o = {k: v for k, v in (overrides or {}).items() if v not in (None, "")}
    k = constants()
    k.update({x: v for x, v in o.items() if x in k})
    regions, forced = int(o.get("regions") or 1), int(o.get("vcpu_per_node") or 0)
    f = facts(doc)
    steps = []

    def step(name, formula, value):
        steps.append({"step": name, "formula": formula, "value": value})
        return value

    # 1. storage (decimal GB, like the source's byte counts)
    data_gb = f["data_bytes"] / GB
    storage_gb = data_gb * k["overhead"] * k["rf"] / k["max_disk_util"] * k["growth"]
    step("Storage", f"{data_gb:,.2f} GB x {k['overhead']} (indexes/MVCC) x {k['rf']} (replicas) ÷ {k['max_disk_util']} (disk use) "
         f"x {k['growth']} (growth)", f"{storage_gb:,.2f} GB")
    # 2. peak load
    if f["peak_source"] == "awr":
        peak = f["peak_qps"]
        step("Peak statements/sec", "AWR busiest snapshot", fmt(peak))
    elif f["avg_qps"]:
        peak = f["avg_qps"] * k["peak_factor"]
        step("Peak statements/sec", f"{f['avg_qps']:,.1f} average x {k['peak_factor']} (peak factor)", f"{peak:,.0f}")
    else:
        peak = f["peak_qps"]
        if peak:
            step("Peak load", "peak_qps from the collector (no average available)", fmt(peak))
    cpu_qps = peak / k["qps_per_vcpu"]
    cpu_src = f["source_busy_cpus"] * k["oracle_cpu_factor"]
    if peak:
        step("vCPUs for peak load", f"{peak:,.0f} ÷ {k['qps_per_vcpu']} per vCPU", f"{cpu_qps:.2f}")
    if f["source_busy_cpus"]:
        step("vCPUs from source CPU", f"{f['source_busy_cpus']:.2f} busy CPUs x {k['oracle_cpu_factor']}", f"{cpu_src:.2f}")
    cpus = max(cpu_qps, cpu_src)
    step("vCPUs needed", "the larger of the two" if peak and f["source_busy_cpus"] else "no workload statistics" if not cpus else "", f"{cpus:.2f}")
    # 3. nodes and node shape
    min_nodes = max(k["min_nodes"] * regions, k["rf"])
    nodes_storage = math.ceil(storage_gb / (k["max_storage_per_node_tb"] * 1000)) if storage_gb else 0
    base = max(min_nodes, nodes_storage)
    for v in ([forced] if forced else k["vcpu_choices"]):
        nodes_cpu = math.ceil(cpus / v)
        disk_need = storage_gb * GB / GiB / max(base, nodes_cpu)
        if nodes_cpu <= base and disk_need <= v * k["disk_gib_per_vcpu"]:
            break   # smallest shape where CPU doesn't add nodes and the disk fits the shape
    nodes = max(base, nodes_cpu)
    nodes = math.ceil(nodes / regions) * regions
    per_region = f" ({k['min_nodes']} per region x {regions})" if regions > 1 else ""
    step("Nodes", f"max({min_nodes} resilience{per_region}, {storage_gb:,.0f} GB ÷ {k['max_storage_per_node_tb'] * 1000:,.0f} GB per node = "
         f"{nodes_storage}, {cpus:.2f} vCPU ÷ {v} per node = {nodes_cpu})" + (f", rounded to a multiple of {regions} regions" if regions > 1 else ""), nodes)
    # 4. per node
    disk = max(k["min_disk_gib"], math.ceil(storage_gb * GB / GiB / nodes))
    step("vCPU per node", "forced" if forced else f"smallest of {k['vcpu_choices']} that keeps the node count low "
         f"and holds the disk ({k['disk_gib_per_vcpu']} GiB per vCPU)", v)
    step("RAM per node", f"{v} vCPU x {k['ram_gib_per_vcpu']} GiB", f"{v * k['ram_gib_per_vcpu']} GiB")
    step("Disk per node", f"{storage_gb * GB / GiB:,.1f} GiB ÷ {nodes} nodes, at least {k['min_disk_gib']} GiB", f"{disk:,} GiB")
    step("IOPS per node", f"{v} vCPU x {k['iops_per_vcpu']}", f"{v * k['iops_per_vcpu']:,}")
    # 5. connections
    total = nodes * v
    pooler = f["sessions"] > k["pooler_sessions_per_vcpu"] * total
    step("Connection pooler", f"{int(f['sessions'])} sessions vs {k['pooler_sessions_per_vcpu']} x {total} vCPUs", "recommended" if pooler else "not needed")
    # CockroachDB Cloud: Standard while the data and shape allow it
    logical_gib = f["data_bytes"] * k["overhead"] * k["growth"] / GiB
    std_vcpus = max(k["standard_min_vcpus"], math.ceil(cpus))
    if f["needs_advanced"] and any("Advanced or self-hosted" in x for x in f["needs_advanced"]):
        tier = "Advanced"
    elif regions == 1 and logical_gib * GiB <= k["standard_max_data_tb"] * TB:
        tier = "Standard"
    else:
        tier = "Advanced"
    step("CockroachDB Cloud plan", f"Standard up to {k['standard_max_data_tb']} TB of data after growth in one region, else Advanced",
         f"{tier}" + (f" ({std_vcpus} provisioned vCPUs)" if tier == "Standard" else f" ({nodes} x {v} vCPU)"))
    # bulk load time
    rate, measured = num(o.get("measured_rate_mbps")), bool(num(o.get("measured_rate_mbps")))
    if not measured:
        rate = k["import_mbps_per_8vcpu"] * total / 8
    load_min = max(1, math.ceil(f["data_bytes"] / (rate * MiB) / 60)) if f["data_bytes"] else 0
    how = "measured by mm load" if measured else f"{k['import_mbps_per_8vcpu']} MB/s per 8 vCPUs"
    step("Bulk load time", f"{data_gb:,.2f} GB at {rate:,.0f} MB/s ({how})", f"about {load_min} min")

    # confidence
    up = f["uptime_hours"]
    if f["peak_source"] == "awr":
        conf = ("High", "peak load comes from AWR (the busiest snapshot of the last 7 days)")
    elif up >= k["min_uptime_hours_for_medium"] and (f["avg_qps"] or f["peak_qps"]):
        conf = ("Medium", f"averages over {up / 24:.0f} days of uptime; the peak is estimated as average x {k['peak_factor']} "
                          "(AWR, if licensed, gives the real peak)")
    elif not (f["avg_qps"] or f["peak_qps"] or f["source_busy_cpus"]):
        conf = ("Low", "no workload statistics: sized from storage only")
    else:
        conf = ("Low", f"only {fmt(up)} hours of uptime were sampled. Re-run the kit on a source that has been up 7+ days."
                       if up else "the sampling window is unknown, so the averages may not be representative")

    assumptions = [f"Data size from the collector; indexes, MVCC history and encoding add {k['overhead'] - 1:.0%} on CockroachDB.",
                   f"Data grows x{k['growth']} over the sizing horizon; disks stay under {k['max_disk_util']:.0%} full.",
                   f"One CockroachDB vCPU serves about {k['qps_per_vcpu']:,} statements/sec of typical OLTP."]
    if f["source_busy_cpus"]:
        assumptions.append(f"Source CPU use is the average since instance start; each busy source CPU needs {k['oracle_cpu_factor']} CockroachDB vCPUs.")
    if f["peak_source"] != "awr" and f["avg_qps"]:
        assumptions.append(f"Peak = average x {k['peak_factor']}: averages hide busy hours (AWR, if licensed, replaces this).")
    if f["scoped_to_schema"]:
        assumptions.append(f"Data counts schema {f['scoped_to_schema']} only; workload statistics cover the whole database, "
                           "so CPU may be oversized if other schemas share it.")
    assumptions.append("Bulk load rate measured by mm load." if measured else
                       f"Bulk load rate assumed at {k['import_mbps_per_8vcpu']} MB/s per 8 vCPUs; mm load measures the real one.")
    assumptions += f["needs_advanced"]
    assumptions.append("Estimates until calibrated on real estates: confirm with a load test before sign-off.")

    rec = {"nodes": nodes, "vcpu_per_node": v, "vcpus_total": total, "ram_gib_per_node": v * k["ram_gib_per_vcpu"], "disk_gib_per_node": disk,
           "iops_per_node": v * k["iops_per_vcpu"], "storage_gb_total": round(storage_gb, 2), "regions": regions, "rf": k["rf"],
           "nodes_per_region": nodes // regions, "pooler": pooler, "cloud_tier": tier, "cloud_standard_vcpus": std_vcpus,
           "cloud_storage_gib_limit": max(10, math.ceil(logical_gib)), "est_load_minutes": load_min,
           "load_rate_mbps": round(rate, 1), "load_rate_measured": measured, "vcpus_needed": round(cpus, 2), "peak_qps": round(peak, 1)}
    return {"engine": f["engine"], "database": f["database"], "collected_at": f["collected_at"], "scoped_to_schema": f["scoped_to_schema"],
            "params": {"growth": k["growth"], "peak_factor": k["peak_factor"], "regions": regions, "rf": k["rf"], "vcpu_per_node": forced or None},
            "inputs": inputs_table(f), "steps": steps, "recommendation": rec,
            "confidence": {"level": conf[0], "reason": conf[1]}, "assumptions": assumptions, "constants": k}


# ----------------------------------------------------------------- outputs
def summary_line(r):
    c = r["recommendation"]
    return (f"{c['nodes']} nodes x {c['vcpu_per_node']} vCPU, {c['ram_gib_per_node']} GiB RAM, {c['disk_gib_per_node']:,} GiB disk each"
            + (f" ({c['regions']} regions)" if c["regions"] > 1 else "")
            + (f", or CockroachDB Cloud Standard at {c['cloud_standard_vcpus']} vCPUs" if c["cloud_tier"] == "Standard" else ", CockroachDB Cloud Advanced"))


def render_text(r):
    c, cf = r["recommendation"], r["confidence"]
    w, vw = max(len(s["step"]) for s in r["steps"]), max(len(str(s["value"])) for s in r["steps"])
    out = ["Inputs"] + [f"  {x['name']:<22} {x['value']}" for x in r["inputs"]]
    out += ["", "Calculation"] + [f"  {s['step']:<{w}}  {str(s['value']):<{vw}}  {s['formula']}" for s in r["steps"]]
    out += ["", "Recommendation", f"  {summary_line(r)}",
            f"  IOPS {c['iops_per_node']:,} per node · pooler {'recommended' if c['pooler'] else 'not needed'} · bulk load about {c['est_load_minutes']} min",
            "", f"Confidence: {cf['level']}: {cf['reason']}"]
    return "\n".join(out)


def ccloud_flags(help_text):
    import re
    return set(re.findall(r"--([a-z][a-z0-9-]+)", help_text or ""))


def create_cluster_md(r, name="migration-target", ccloud_help=None, ccloud_version=None):
    """Hand-off: ccloud command (only flags the installed ccloud has), Helm values, VM spec list."""
    c = r["recommendation"]
    have = ccloud_flags(ccloud_help) if ccloud_help else None
    name = "".join(ch if ch.isalnum() or ch == "-" else "-" for ch in (name or "migration-target").lower())[:40].strip("-") or "migration-target"
    regions = ["us-east-1"] if c["regions"] == 1 else [f"REGION{i + 1}" for i in range(c["regions"])]

    def cmd(plan, positional, flags):
        kept = [(f, v) for f, v in flags if have is None or f in have]
        dropped = [f for f, _ in flags if have is not None and f not in have]
        line = f"ccloud cluster create {plan} {name} {' '.join(positional)} " + " ".join(f"--{f} {v}" for f, v in kept)
        return line.strip(), dropped

    adv, adv_drop = cmd("ADVANCED", [f"{x}:{c['nodes_per_region']}" for x in regions],
                        [("cloud", "AWS"), ("vcpus", c["vcpu_per_node"]), ("storage-gib", c["disk_gib_per_node"])])
    # Standard takes provisioned capacity only: ccloud 0.8.23 refuses --storage-gib-limit together with --provisioned-vcpus
    std, std_drop = cmd("STANDARD", regions[:1], [("cloud", "AWS"), ("provisioned-vcpus", c["cloud_standard_vcpus"])])
    L = [f"# Create the target cluster: {r.get('database') or ''}", "",
         f"Sizing: **{summary_line(r)}**. Confidence **{r['confidence']['level']}**: {r['confidence']['reason']}", "",
         "## CockroachDB Cloud", ""]
    if have is None:
        L += ["> `ccloud` wasn't installed where this was generated: check the flags with `ccloud cluster create --help` before running.", ""]
    else:
        L += [f"Flags checked against the installed ccloud{f' ({ccloud_version})' if ccloud_version else ''}." +
              (f" Not available there, left out: {', '.join('--' + x for x in adv_drop + std_drop)}." if adv_drop or std_drop else ""), ""]
    order = [("Standard", std, "provisioned capacity for the whole cluster; storage grows with the data, no limit to set"),
             ("Advanced", adv, f"`region:nodes`; {c['vcpu_per_node']} vCPU and {c['disk_gib_per_node']} GiB storage per node")]
    if c["cloud_tier"] != "Standard":
        order = order[::-1] if c["regions"] == 1 else order[1:]   # this sizing is single-region on Standard only
    for i, (plan, line, why) in enumerate(order):
        L += [f"**{plan}**{' (recommended)' if i == 0 else ''}: {why}.", "", "```sh", line, "```", ""]
    L += [f"Change the cloud (`--cloud AWS|GCP|AZURE`) and region{'s' if c['regions'] > 1 else ''} to the customer's"
          + (", replacing REGION1.. with real region names" if c["regions"] > 1 else "") + ".", "",
          "## Self-hosted on Kubernetes (cockroachdb Helm chart)", "", "```yaml",
          "statefulset:", f"  replicas: {c['nodes']}", "  resources:",
          f"    requests: {{cpu: \"{c['vcpu_per_node']}\", memory: \"{c['ram_gib_per_node']}Gi\"}}",
          f"    limits: {{cpu: \"{c['vcpu_per_node']}\", memory: \"{c['ram_gib_per_node']}Gi\"}}",
          "storage:", "  persistentVolume:", f"    size: {c['disk_gib_per_node']}Gi",
          "conf:", "  cache: \"25%\"", "  max-sql-memory: \"25%\"", "```", "",
          f"Use a storage class that provides at least {c['iops_per_node']:,} IOPS per volume.", "",
          "## Self-hosted on VMs", "",
          f"- {c['nodes']} VMs" + (f", {c['nodes_per_region']} in each of {c['regions']} regions" if c["regions"] > 1 else "") + ", spread over 3 availability zones",
          f"- each {c['vcpu_per_node']} vCPU, {c['ram_gib_per_node']} GiB RAM",
          f"- each a {c['disk_gib_per_node']:,} GiB SSD with at least {c['iops_per_node']:,} IOPS and {c['vcpu_per_node'] * 30} MB/s",
          f"- replication factor {c['rf']}; a TCP load balancer in front of port 26257",
          "- a connection pooler (PgBouncer) in front" if c["pooler"] else "- no connection pooler needed for today's session count",
          "", "Settings: https://www.cockroachlabs.com/docs/stable/recommended-production-settings", ""]
    return "\n".join(L)


def blueprint_block(r, path="sizing/sizing.json"):
    c = r["recommendation"]
    return {"nodes": c["nodes"], "vcpu_per_node": c["vcpu_per_node"], "storage_gb_per_node": round(c["storage_gb_total"] / c["nodes"], 1),
            "ram_gib_per_node": c["ram_gib_per_node"], "disk_gib_per_node": c["disk_gib_per_node"], "iops_per_node": c["iops_per_node"],
            "regions": [] if c["regions"] == 1 else [f"region-{i + 1}" for i in range(c["regions"])], "pooler": c["pooler"],
            "cloud_tier": c["cloud_tier"], "confidence": r["confidence"]["level"], "est_load_minutes": c["est_load_minutes"],
            "tier_notes": summary_line(r), "source": path}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("collector")
    for x in KNOBS:
        ap.add_argument("--" + x.replace("_", "-"), type=float if x in ("growth", "peak_factor") else int)
    ap.add_argument("--rate-mbps", type=float, help="measured bulk load rate (MB/s)")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    r = size(json.load(open(a.collector)), {**{x: getattr(a, x) for x in KNOBS}, "measured_rate_mbps": a.rate_mbps})
    print(json.dumps(r, indent=1) if a.json else render_text(r))


if __name__ == "__main__":
    main()

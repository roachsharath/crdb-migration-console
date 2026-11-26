#!/usr/bin/env python3
"""Normalize raw collector output (collectors/README.md contract) into the model the rules read.

The rules in rules.yaml evaluate against a compact, engine-neutral model (see
sample/collector-output.sample.json): a `tables` list with per-table facts, plus a handful
of doc-level keys (C05_collation_identifiers, C06_sequences_identity, C08_storage_structures,
C10_privileges_roles, C11_workload, C12_cdc_prerequisites, C13_long_txn_ddl,
C14_extensions_features, C15_network_target). Collectors emit richer, engine-specific JSON.
This module bridges the two.

    normalize(raw_doc, intake=None) -> normalized_doc

Adapters: postgresql and cockroachdb were built from executed collector runs. mysql, oracle
and sqlserver are shape-derived from their sql/*.sql files and NOT executed; they use
tolerant field lookups and record what they could not derive in `_normalize_notes`.
Anything a rule needs that the collector did not provide is left absent (rules use get()
defaults), never guessed.
"""
import copy
import json
import re
import sys

MB = 1024 ** 2
SEQ_KINDS = {"sequence", "serial", "identity", "auto_increment", "sequence_default", "sequence_trigger", "identity_column"}
TEMPORAL_KINDS = {"temporal", "timestamp", "datetime", "date"}
UDT_KINDS = {"composite", "domain", "enum", "user_defined_type", "udt", "object", "varray", "nested_table", "alias_type", "table_type"}


# ----------------------------------------------------------------- tolerant access
def g(d, path, default=None):
    cur = d
    for p in path.split("."):
        if isinstance(cur, dict) and p in cur and cur[p] is not None:
            cur = cur[p]
        else:
            return default
    return cur


def pick(d, *keys, default=None):
    if not isinstance(d, dict):
        return default
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def num(v, default=0):
    if v is None:
        return default
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, (int, float)):
        return v
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return default


def truthy(v):
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "on", "y", "t")
    return bool(v)


def as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        for k in ("list", "items", "tables", "rows", "objects"):
            if isinstance(v.get(k), list):
                return v[k]
    return []


def count_of(v):
    if isinstance(v, list):
        return len(v)
    if isinstance(v, dict):
        return num(pick(v, "count", "total", "n"), len(as_list(v)))
    return int(num(v))


def split_obj(obj):
    """'schema.table' -> (schema, table); 'schema.table.col' -> (schema, table) with col dropped."""
    parts = str(obj).split(".")
    if len(parts) >= 2:
        return parts[0], parts[1]
    return "public", parts[0]


def table_key(row, *keys):
    obj = pick(row, *keys, "object", "table", "table_name", "from_table", "name")
    if obj is None:
        return None
    s, t = split_obj(obj)
    return f"{s}.{t}"


def col_name(row):
    obj = pick(row, "object", "column", "name")
    if obj and str(obj).count(".") >= 2:
        return str(obj).split(".")[2]
    return pick(row, "column_name", "column", "name", default="")


# ----------------------------------------------------------------- model
def new_table(key):
    s, t = split_obj(key)
    return {
        "schema": s, "name": t, "rows": 0, "size_bytes": 0, "lob_bytes": 0, "max_lob_bytes": 0,
        "has_pk": True, "unique_not_null_index": False, "pk_columns": [], "columns": [], "indexes": [],
        "fks": [], "checks": [], "triggers": 0, "rules": 0, "partitioned": False, "partition_type": "",
        "inherits": False, "has_children": False, "unlogged": False, "rls": False, "deferrable_fks": 0,
        "exclusion_constraints": 0, "foreign_table": False,
    }


class Model:
    def __init__(self, raw):
        meta = raw.get("meta") or {}
        self.raw = raw
        self.doc = {
            "engine": meta.get("engine"), "version": meta.get("version"), "database": meta.get("database"),
            "collected_at": meta.get("collected_at"), "flavor": meta.get("flavor"),
            "C01_object_inventory": {"summary": {}, "tables": []},
            "C04_type_histogram": {}, "C05_collation_identifiers": {}, "C06_sequences_identity": {"sequences": []},
            "C07_routines": {"items": []}, "C08_storage_structures": {}, "C10_privileges_roles": {},
            "C11_workload": {}, "C12_cdc_prerequisites": {}, "C13_long_txn_ddl": {},
            "C14_extensions_features": {"extensions": [], "features": {}}, "C15_network_target": {},
            "_normalize_notes": [],
        }
        self.tables = {}
        self.partitions = set()      # child partitions folded into parents at finish()
        self.c01_complete = False    # True when C01 listed every table; others created later are views/mviews and dropped
        self.c01_names = set()

    def note(self, msg):
        self.doc["_normalize_notes"].append(msg)

    def t(self, key):
        if key not in self.tables:
            self.tables[key] = new_table(key)
        return self.tables[key]

    def column(self, tkey, name, ctype, **extra):
        t = self.t(tkey)
        for c in t["columns"]:
            if c["name"] == name:
                c.update({k: v for k, v in extra.items() if v is not None})
                if ctype and not c.get("type"):
                    c["type"] = ctype
                return c
        c = {"name": name, "type": str(ctype or "").lower()}
        c.update({k: v for k, v in extra.items() if v is not None})
        t["columns"].append(c)
        return c

    def index(self, tkey, name, itype="btree", **extra):
        t = self.t(tkey)
        for i in t["indexes"]:
            if i.get("name") == name:
                i.update(extra)
                return i
        i = {"name": name, "type": str(itype or "btree").lower(), "primary": False}
        i.update(extra)
        t["indexes"].append(i)
        return i

    def _fold_partitions(self):
        parents = [k for k, t in self.tables.items() if t.get("partitioned")]
        for ck in sorted(self.partitions):
            child = self.tables.pop(ck, None)
            if not child:
                continue
            s, n = split_obj(ck)
            cands = [p for p in parents if split_obj(p)[0] == s and n.startswith(split_obj(p)[1])]
            if not cands:
                continue
            parent = self.tables[max(cands, key=len)]
            for f in ("triggers", "rules", "deferrable_fks", "exclusion_constraints"):
                parent[f] = max(parent[f], child[f])
            parent["rows"] += child["rows"] if parent["rows"] == 0 else 0
            if not parent["fks"] and child["fks"]:
                parent["fks"] = child["fks"]
            for c in child["columns"]:
                self.column(max(cands, key=len), c["name"], c.get("type"), **{k: v for k, v in c.items() if k not in ("name", "type")})
            for i in child["indexes"]:
                if not i.get("primary"):
                    self.index(max(cands, key=len), i["name"], i["type"], **{k: v for k, v in i.items() if k not in ("name", "type")})

    def finish(self):
        self._fold_partitions()
        if self.c01_complete and self.c01_names:
            extra = [k for k in self.tables if k not in self.c01_names]
            for k in extra:
                self.tables.pop(k)
            if extra:
                self.note(f"dropped {len(extra)} non-table relation(s) referenced by other sections (views/mviews): {', '.join(sorted(extra)[:10])}")
        tables = sorted(self.tables.values(), key=lambda x: (x["schema"], x["name"]))
        summ = self.doc["C01_object_inventory"]["summary"]
        summ.setdefault("tables", len(tables))
        summ.setdefault("total_size_bytes", sum(int(num(t["size_bytes"])) for t in tables))
        summ.setdefault("total_rows", sum(int(num(t["rows"])) for t in tables))
        self.doc["C01_object_inventory"]["tables"] = tables
        self.doc["_raw"] = self.raw
        return self.doc


def base_type(ctype):
    """'timestamp(3) without time zone' -> 'timestamp'; 'timestamp with time zone' -> 'timestamptz'; 'DATETIME2(7)' -> 'datetime2'."""
    c = str(ctype or "").lower().strip()
    c = re.sub(r"\(.*?\)", "", c).strip()
    if c.startswith("timestamp") and "with time zone" in c and "without" not in c:
        return "timestamptz"
    if c.startswith("timestamp"):
        return "timestamp"
    if c.startswith("time ") or c == "time":
        return "time"
    return c.split(" ")[0] if c else c


def is_seq_kind(kind):
    k = str(kind or "").lower()
    return k in SEQ_KINDS or "auto_increment" in k or "identity" in k or k.startswith("sequence")


def udt_kind_of(category):
    c = str(category or "").lower()
    for k in ("composite", "domain", "enum"):
        if k in c:
            return k
    if c in UDT_KINDS or "udt" in c or "user_defined" in c or "object" == c:
        return "udt"
    return None


# ----------------------------------------------------------------- shared pieces used by several adapters
def apply_pk_columns(m, rows):
    """rows: [{object, column_name, data_type, key_kind|is_auto_increment|is_temporal, position}]"""
    for r in rows or []:
        k = table_key(r)
        if not k:
            continue
        kind = str(pick(r, "key_kind", "leading_key_kind", default="")).lower()
        seq = is_seq_kind(kind) or truthy(pick(r, "is_auto_increment", "is_identity", default=False))
        temporal = kind in TEMPORAL_KINDS or truthy(pick(r, "is_temporal", default=False))
        ctype = str(pick(r, "data_type", "column_type", "type_name", default="")).lower()
        if not seq and not temporal and re.match(r"^(timestamp|datetime|date)", ctype):
            temporal = True
        m.t(k)["pk_columns"].append({
            "name": pick(r, "column_name", "column", default=col_name(r)), "type": ctype,
            "position": int(num(pick(r, "position", default=len(m.t(k)["pk_columns"]) + 1))),
            "is_sequential": bool(seq or temporal), "key_kind": kind,
            "sharded": truthy(pick(r, "pk_sharded", "sharded", default=False)),
        })
    for t in m.tables.values():
        if t["pk_columns"]:
            t["pk_columns"].sort(key=lambda c: c["position"])
            lead = t["pk_columns"][0]
            if lead.get("sharded"):
                for c in t["pk_columns"]:
                    c["is_sequential"] = False
            m.index(f"{t['schema']}.{t['name']}", "__primary__", "btree", primary=True, leading_type=base_type(lead["type"]))


def apply_temporal_indexes(m, rows):
    for r in rows or []:
        k = table_key(r)
        if k:
            m.index(k, pick(r, "index_name", "name", default="idx"), "btree",
                    leading_type=base_type(pick(r, "data_type", "leading_type", default="timestamp")),
                    leading_column=pick(r, "leading_column", "column_name"))


def apply_flagged_columns(m, rows, type_keys=("data_type", "type_name", "column_type", "base_type"), cat_keys=("category", "flag", "type_family")):
    for r in rows or []:
        k = table_key(r)
        if not k:
            continue
        cat = pick(r, *cat_keys, default="")
        ctype = pick(r, *type_keys, default=cat)
        m.column(k, col_name(r), ctype, udt_kind=udt_kind_of(cat), category=str(cat).lower() or None,
                 generated=truthy(pick(r, "generated", "is_generated", "computed", default=False)) or None)


def apply_fks(m, rows):
    for f in rows or []:
        k = table_key(f, "from_table", "table", "object")
        if not k:
            continue
        deferrable = truthy(pick(f, "is_deferrable", "deferrable", default=False))
        t = m.t(k)
        t["fks"].append({
            "name": pick(f, "constraint_name", "constraint", "name"), "to": pick(f, "to_table", "referenced_table", "references"),
            "cross_schema": truthy(pick(f, "cross_schema", default=False)),
            "cross_database": truthy(pick(f, "cross_database", "cross_db", default=False)),
            "deferrable": deferrable, "on_delete": pick(f, "on_delete", "delete_rule"),
            "not_trusted": truthy(pick(f, "not_trusted", "is_not_trusted", "disabled", default=False)),
        })
        if deferrable:
            t["deferrable_fks"] += 1


def apply_checks_per_table(m, rows):
    for r in rows or []:
        k = table_key(r)
        if k:
            n = int(num(pick(r, "check_constraints", "checks", "n", "count", default=1)))
            m.t(k)["checks"].extend({"uses_function": False} for _ in range(max(1, n)))


def apply_routines(m, rows, default_language, kind_key=("kind", "type", "routine_type", "object_type"), lines_key=("lines", "line_count", "total_lines")):
    items = m.doc["C07_routines"]["items"]
    for r in rows or []:
        kind = str(pick(r, *kind_key, default="function")).lower().replace(" ", "_")
        if kind == "package_body":
            pass
        items.append({
            "name": pick(r, "object", "name", "routine", default=""), "kind": kind,
            "language": str(pick(r, "language", default=default_language)).lower(),
            "lines": int(num(pick(r, *lines_key, default=0))),
            "has_commit": truthy(pick(r, "has_txn_control", "txn_control", "has_commit", default=False)),
            "score": pick(r, "score", "complexity"),
            "dynamic_sql": truthy(pick(r, "has_dynamic_sql", "dynamic_sql", default=False)),
        })


def apply_triggers(m, rows, per_table=True, keys=("object", "table", "table_name")):
    for tr in rows or []:
        k = table_key(tr, *keys)
        if k:
            m.t(k)["triggers"] += 1


def top_sql_from(section, list_keys, text_keys=("text", "query", "sql_text", "digest_text", "query_sql_text", "statement"),
                 calls_keys=("calls", "executions", "count_star", "execution_count", "exec_count"),
                 mean_keys=("mean_ms", "mean_time_ms", "elapsed_per_exec_ms", "avg_duration_ms", "avg_ms", "mean_exec_time_ms")):
    out, seen = [], set()
    for lk in list_keys:
        for q in as_list(g(section, lk)):
            text = str(pick(q, *text_keys, default=""))
            if not text or text in seen:
                continue
            seen.add(text)
            out.append({"text": text[:2000], "calls": int(num(pick(q, *calls_keys, default=0))),
                        "mean_ms": float(num(pick(q, *mean_keys, default=0))), "source": lk})
    return out


def merge_intake(m, intake):
    """Intake answers land in C15_network_target (the rules read target facts from there)."""
    tgt = m.doc["C15_network_target"]
    intake = intake or {}
    for k, v in intake.items():
        if k == "exclude_tables":
            continue
        tgt.setdefault(k, v)
    tier = str(pick(intake, "target_tier", "target_deployment", default="")).lower()
    if tier:
        tgt["target_tier"] = "advanced" if tier in ("dedicated", "advanced") else ("selfhosted" if tier.replace("-", "") in ("selfhosted", "self_hosted") else tier)
    if "needs_replication" not in intake:
        dt = intake.get("downtime_tolerance_min")
        if dt is not None:
            tgt["needs_replication"] = num(dt) < 240
    tgt.setdefault("source_reachable", True)
    excl = set(intake.get("exclude_tables") or [])
    for t in m.tables.values():
        if f"{t['schema']}.{t['name']}" in excl or t["name"] in excl:
            t["excluded"] = True


# ================================================================= PostgreSQL (built from executed runs, PG 18 fixture)
def adapt_postgresql(raw, m):
    c01, c02, c03, c04 = raw.get("C01_object_inventory") or {}, raw.get("C02_tables_without_pk") or {}, raw.get("C03_pk_types") or {}, raw.get("C04_type_histogram") or {}
    c05, c06, c07, c08 = raw.get("C05_collation") or {}, raw.get("C06_sequences") or {}, raw.get("C07_routines") or {}, raw.get("C08_partitioning_special") or {}
    c09, c10, c11, c12 = raw.get("C09_constraints_indexes") or {}, raw.get("C10_privileges") or {}, raw.get("C11_workload") or {}, raw.get("C12_cdc_prereqs") or {}
    c13, c14, c15 = raw.get("C13_open_txn_ddl") or {}, raw.get("C14_features_extensions") or {}, raw.get("C15_network_target") or {}

    partitions = m.partitions
    m.c01_complete = True
    for r in as_list(c01.get("tables")):
        k = table_key(r)
        if r.get("is_partition"):
            partitions.add(k)
            continue
        m.c01_names.add(k)
        t = m.t(k)
        t.update(rows=int(num(r.get("est_rows"))), size_bytes=int(num(r.get("total_bytes"))),
                 lob_bytes=int(num(r.get("toast_bytes"))), unlogged=truthy(r.get("is_unlogged")),
                 partitioned=str(r.get("kind")) == "partitioned_table")
    if partitions:
        m.note(f"postgresql: {len(partitions)} child partitions folded into their parents (not listed as tables)")
    # partitioned parents: add child sizes
    for p in as_list(c08.get("partitioned_tables")):
        k = table_key(p)
        t = m.t(k)
        t.update(partitioned=True, partition_type=str(p.get("strategy", "")).lower())
        if num(p.get("total_bytes")) > t["size_bytes"]:
            t["size_bytes"] = int(num(p.get("total_bytes")))
    m.doc["C01_object_inventory"]["summary"].update({
        "tables": len([1 for r in as_list(c01.get("tables")) if not r.get("is_partition")]),
        "total_size_bytes": int(num(g(c01, "summary.total_bytes"))), "database_bytes": int(num(c01.get("database_bytes"))),
    })
    m.note("postgresql: max_lob_bytes not collected (toast bytes used as lob_bytes)")

    for r in as_list(c02.get("tables")):
        k = table_key(r)
        if k in partitions:
            continue
        t = m.t(k)
        t["has_pk"] = False
        t["unique_not_null_index"] = truthy(r.get("has_candidate_key"))

    apply_pk_columns(m, as_list(c03.get("pk_all_columns")))
    apply_temporal_indexes(m, c03.get("temporal_leading_indexes"))
    apply_flagged_columns(m, c04.get("flagged_columns"))
    m.note("postgresql: only flagged columns are listed per table (C04.flagged_columns); plain int8/text/uuid columns are not enumerated")
    m.doc["C04_type_histogram"] = {h["category"]: h.get("columns", 0) for h in as_list(c04.get("histogram")) if isinstance(h, dict) and "category" in h}
    for gc in as_list(c09.get("generated_columns")):
        m.column(table_key(gc), col_name(gc), gc.get("data_type"), generated=True)

    apply_fks(m, g(c09, "foreign_keys.list"))
    apply_checks_per_table(m, g(c09, "check_constraints.per_table"))
    for fd in as_list(c09.get("function_defaults")):
        pass  # column defaults using functions are fine in CRDB (now(), gen_random_uuid())
    for e in as_list(c09.get("exclusion_constraints")):
        m.t(table_key(e))["exclusion_constraints"] += 1
    for r in as_list(c09.get("row_level_security")):
        m.t(table_key(r))["rls"] = True
    idx = c09.get("indexes") or {}
    for i in as_list(idx.get("non_btree")):
        m.index(table_key(i), i.get("index_name"), i.get("access_method"))
    for i in as_list(idx.get("expression_indexes")):
        m.index(table_key(i), i.get("index_name"), "btree", expression=True)
    for i in as_list(idx.get("partial_indexes")):
        m.index(table_key(i), i.get("index_name"), "btree", partial=True)
    for r in as_list(idx.get("tables_with_many_indexes")):
        m.t(table_key(r))["many_indexes"] = int(num(pick(r, "indexes", "n", default=0)))
    m.note("postgresql: per-table secondary index inventory is partial (non-btree, expression, partial and temporal-leading only)")

    apply_routines(m, c07.get("routines"), "plpgsql")
    apply_triggers(m, c07.get("triggers"))
    for r in as_list(c07.get("rules")):
        m.t(table_key(r))["rules"] += 1
    m.doc["C07_routines"]["scheduler_jobs"] = 0
    for inh in as_list(c08.get("inheritance")):
        m.t(table_key(inh, "parent"))["has_children"] = True
        for ch in inh.get("child_tables") or []:
            m.t(table_key({"object": ch}))["inherits"] = True
    for u in as_list(c08.get("unlogged_tables")):
        m.t(table_key(u))["unlogged"] = True
    for f in as_list(c08.get("foreign_tables")):
        m.t(table_key(f))["foreign_table"] = True
    m.doc["C08_storage_structures"] = {
        "materialized_views": len(as_list(c08.get("materialized_views"))), "synonyms": 0,
        "dblinks": len(as_list(c08.get("foreign_servers"))), "multi_region_databases": 0,
        "views": int(num(c08.get("views_count"))),
    }

    # workload per table
    tw = c11.get("tables") or {}
    window_h = num(tw.get("window_hours"), 0)
    for r in as_list(tw.get("top_write_tables")) + as_list(tw.get("update_heavy_tables")):
        k = table_key(r)
        if k in partitions or not k:
            continue
        t = m.t(k)
        wph = r.get("writes_per_hour")
        if wph is None and window_h:
            wph = (num(r.get("inserts")) + num(r.get("updates")) + num(r.get("deletes"))) / window_h
        if wph is not None:
            t["write_rate_rps"] = round(num(wph) / 3600, 3)
        if r.get("churn_ratio") is not None and num(r.get("updates")):
            t["update_ratio"] = num(r.get("updates")) / max(1, num(r.get("inserts")) + num(r.get("updates")) + num(r.get("deletes")))
    if not window_h:
        m.note("postgresql: pg_stat_user_tables window unknown (stats never reset); write_rate_rps left absent")
    m.note("postgresql: same_row_update_ratio not derivable from pg_stat_user_tables")

    quotes = c05.get("identifiers_requiring_quotes") or {}
    m.doc["C05_collation_identifiers"] = {
        "default_collation": c05.get("lc_collate") or c05.get("encoding"),
        "mixed_case_identifiers": int(num(quotes.get("relations_count"))) + int(num(quotes.get("columns_count"))) + len(quotes.get("schemas") or []),
        "custom_collations": len(as_list(c05.get("custom_collations"))),
        "reserved_word_columns": len(as_list(c05.get("columns_named_as_crdb_reserved_words"))),
    }
    m.doc["C06_sequences_identity"] = {
        "sequences": [{"name": s.get("object"), "last_value": s.get("last_value"), "owned_by": s.get("owned_by"),
                       "cache_size": s.get("cache_size")} for s in as_list(c06.get("sequences"))],
        "identity_columns": len(as_list(c06.get("identity_columns"))),
    }
    m.note("postgresql: sequence calls_per_sec not collected")
    m.doc["C10_privileges_roles"] = {
        "roles": [r.get("role") for r in as_list(c10.get("roles")) if not r.get("superuser")],
        "column_level_grants": int(num(c10.get("column_privileges_count"))),
    }
    act, dbs, wal, st = c11.get("activity") or {}, c11.get("database") or {}, c11.get("wal") or {}, c11.get("statements") or {}
    dbwin = num(dbs.get("window_hours"), 0)
    wl = {
        "default_isolation": g(c13, "settings.default_transaction_isolation"),
        "peak_connections": int(num(act.get("current_connections"))),
        "max_connections": int(num(act.get("max_connections"))),
        "lock_wait_events_per_min": int(num(act.get("waiting_on_locks"))),
        "change_bytes_per_hour": int(num(wal.get("wal_bytes_per_hour"))),
        "deadlocks": int(num(dbs.get("deadlocks"))), "rollback_ratio": dbs.get("rollback_ratio"),
        "statements_available": truthy(st.get("available")),
        "top_sql": top_sql_from(st, ["top_by_total_time", "top_by_calls", "top_by_mean_time", "long_running", "top_by_total_exec_time", "top_by_rows"]) if st.get("available") else [],
    }
    if dbwin:
        wl["peak_qps"] = round(num(dbs.get("xact_commit")) / (dbwin * 3600), 2)
    m.doc["C11_workload"] = wl
    m.note("postgresql: peak_connections is the value at collection time, not a peak; p99_txn_duration_s not collected")
    m.doc["C12_cdc_prerequisites"] = {
        "wal_level": g(c12, "settings.wal_level"), "free_replication_slots": int(num(c12.get("slots_free"))),
        "max_wal_senders": int(num(g(c12, "settings.max_wal_senders"))), "is_replica": truthy(c12.get("in_recovery")),
        "role_has_replication": truthy(c12.get("current_role_has_replication")),
        "tables_update_delete_not_replicable": c12.get("tables_update_delete_not_replicable") or [],
    }
    m.doc["C13_long_txn_ddl"] = {
        "oldest_open_txn_s": num(c13.get("longest_open_transaction_seconds"), 0),
        "prepared_transactions": int(num(c13.get("prepared_transactions"))),
    }
    m.note("postgresql: ddl_per_day not derivable (no DDL history in PostgreSQL)")
    exts = [e.get("extension") for e in as_list(c14.get("extensions"))]
    m.doc["C14_extensions_features"] = {
        "extensions": exts,
        "features": {
            "advisory_locks": num(c13.get("advisory_locks_held_now")) > 0,
            "prepared_transactions": num(c13.get("prepared_transactions")) > 0 or num(c13.get("max_prepared_transactions")) > 0,
        },
        "user_defined_types": c14.get("user_defined_types"), "enums": len(as_list(c14.get("enums"))),
    }
    if "pg_cron" in exts:
        m.doc["C07_routines"]["scheduler_jobs"] = 1
    m.note("postgresql: listen_notify, temp_tables, cursors, ddl_in_txn, xa usage are not observable from catalogs; ask in intake")
    m.doc["C15_network_target"].update({
        "source_reachable": True, "source_version_num": c15.get("server_version_num"),
        "molt_fetch_supported_version": c15.get("molt_fetch_supported_version"), "ssl_enabled": c15.get("ssl_enabled"),
        "flavor": c15.get("flavor"), "database_bytes": c15.get("database_bytes"),
    })


# ================================================================= CockroachDB (built from executed runs, v26.2 fixture)
def adapt_cockroachdb(raw, m):
    c01, c02, c03, c04 = raw.get("C01_object_inventory") or {}, raw.get("C02_tables_without_pk") or {}, raw.get("C03_pk_types") or {}, raw.get("C04_type_histogram") or {}
    c05, c06, c07, c08 = raw.get("C05_collation") or {}, raw.get("C06_sequences") or {}, raw.get("C07_routines") or {}, raw.get("C08_partitioning_special") or {}
    c09, c10, c11, c12 = raw.get("C09_constraints_indexes") or {}, raw.get("C10_privileges") or {}, raw.get("C11_workload") or {}, raw.get("C12_cdc_prereqs") or {}
    c13, c14, c15 = raw.get("C13_open_txn_ddl") or {}, raw.get("C14_features_extensions") or {}, raw.get("C15_network_target") or {}

    m.c01_complete = True
    for r in as_list(c01.get("tables")):
        m.c01_names.add(table_key(r))
        t = m.t(table_key(r))
        t.update(rows=int(num(r.get("est_rows"))), partitioned=truthy(r.get("is_partitioned")),
                 multi_region=truthy(r.get("is_multi_region")), ttl=str(r.get("kind", "")).endswith("with_ttl"))
    for r in as_list(g(c01, "sizes.tables")):
        k = table_key(r)
        if k in m.tables:
            m.tables[k].update(size_bytes=int(num(r.get("logical_bytes"))), ranges=int(num(r.get("ranges"))),
                               largest_range_bytes=int(num(r.get("largest_range_bytes"))))
    m.doc["C01_object_inventory"]["summary"].update({
        "tables": int(num(g(c01, "summary.tables"))), "total_size_bytes": int(num(g(c01, "sizes.database_logical_bytes"))),
        "range_count": int(num(g(c01, "sizes.range_count"))), "tables_with_ttl": int(num(g(c01, "summary.tables_with_ttl"))),
    })
    for r in as_list(c02.get("tables")):
        t = m.t(table_key(r))
        t["has_pk"] = False
        t["unique_not_null_index"] = num(r.get("unique_indexes")) > 0
    apply_pk_columns(m, c03.get("pk_all_columns"))
    for t in m.tables.values():  # unique_rowid() keys are not flagged as sequential (that is the CRDB default, hotspot-ish but expected)
        for c in t["pk_columns"]:
            if c.get("key_kind") == "unique_rowid":
                c["is_sequential"] = False
    m.note("cockroachdb: unique_rowid() primary keys are reported as key_kind=unique_rowid, not as sequential hotspots")
    apply_flagged_columns(m, c04.get("version_sensitive_columns"))
    m.doc["C04_type_histogram"] = {h["category"]: h.get("columns", 0) for h in as_list(c04.get("histogram")) if isinstance(h, dict) and "category" in h}
    apply_fks(m, g(c09, "foreign_keys.list"))
    apply_checks_per_table(m, g(c09, "check_constraints.per_table"))
    for i in as_list(g(c09, "indexes.special_indexes")):
        itype = "inverted" if i.get("inverted") else ("vector" if i.get("vector") else "btree")
        m.index(table_key(i), i.get("index_name"), itype, partial=truthy(i.get("partial")), sharded=truthy(i.get("sharded")), visible=i.get("visible"))
    for i in as_list(g(c09, "indexes.unused_secondary_indexes")):
        m.index(table_key(i), i.get("index_name"), "btree", unused=True)
    apply_routines(m, g(c07, "functions.functions"), "sql")
    apply_routines(m, g(c07, "procedures.procedures"), "plpgsql")
    for it in m.doc["C07_routines"]["items"]:
        if it["name"] in {p.get("object") for p in as_list(g(c07, "procedures.procedures"))}:
            it["kind"] = "procedure"
    apply_triggers(m, g(c07, "triggers.triggers"))
    m.doc["C07_routines"]["scheduler_jobs"] = 0
    m.doc["C08_storage_structures"] = {
        "materialized_views": len(as_list(c08.get("materialized_views"))), "synonyms": 0, "dblinks": 0,
        "multi_region_databases": 1 if truthy(c08.get("is_multi_region_database")) else 0,
        "zone_configs": int(num(c08.get("zone_config_count"))), "ttl_tables": len(as_list(c08.get("ttl_tables"))),
    }
    quotes = c05.get("identifiers_requiring_quotes") or {}
    m.doc["C05_collation_identifiers"] = {
        "default_collation": "C", "mixed_case_identifiers": int(num(quotes.get("relations_count"))) + int(num(quotes.get("columns_count"))),
        "collated_columns": int(num(c05.get("columns_with_explicit_collation_count"))),
    }
    m.doc["C06_sequences_identity"] = {
        "sequences": [{"name": s.get("object"), "owned_by": s.get("owned_by"), "cache_size": s.get("cache_size"), "per_node_cache": s.get("per_node_cache")}
                      for s in as_list(c06.get("sequences"))],
        "identity_columns": len(as_list(c06.get("identity_columns"))),
    }
    m.doc["C10_privileges_roles"] = {"roles": [u.get("username") for u in as_list(c10.get("users")) if u.get("username") not in ("root", "admin", "public")],
                                     "column_level_grants": 0, "admin_members": c10.get("admin_members")}
    st, ses, con = c11.get("statements") or {}, c11.get("sessions") or {}, c11.get("contention") or {}
    m.doc["C11_workload"] = {
        "default_isolation": g(c13, "session_defaults.default_transaction_isolation") or "serializable",
        "peak_connections": int(num(ses.get("sessions"))),
        "lock_wait_events_per_min": round(num(con.get("recent_events")) / (24 * 60), 3),
        "contended_tables": con.get("contended_tables") or [],
        "top_sql": top_sql_from(st, ["top_by_total_time", "top_by_calls", "top_by_mean_latency", "top_by_rows_read", "full_scan_statements", "top_by_contention", "top_by_retries"]),
        "full_scan_statements": len(as_list(st.get("full_scan_statements"))),
        "feature_usage": st.get("feature_usage") or {}, "statements_available": truthy(st.get("available")),
    }
    m.note("cockroachdb: change_bytes_per_hour and p99_txn_duration_s not collected; sessions = current, not peak")
    m.doc["C12_cdc_prerequisites"] = {
        "rangefeed_enabled": truthy(c12.get("rangefeed_enabled")), "changefeed_count": int(num(c12.get("changefeed_count"))),
        "last_full_backup": c12.get("last_full_backup"), "protected_timestamp_records": int(num(c12.get("protected_timestamp_records"))),
        "paths": c12.get("paths") or {},
    }
    m.doc["C13_long_txn_ddl"] = {
        "oldest_open_txn_s": num(c13.get("longest_open_transaction_seconds"), 0),
        "ddl_per_day": round(num(c13.get("schema_changes_last_7d")) / 7, 2),
        "schema_changes_in_progress": int(num(c13.get("schema_changes_in_progress"))),
    }
    m.doc["C14_extensions_features"] = {
        "extensions": [], "features": {}, "license_type": c14.get("license_type"),
        "tier_checks": c14.get("tier_compatibility_checks") or {},
        "non_default_cluster_settings": int(num(c14.get("non_default_cluster_setting_count"))),
        "user_defined_types": c14.get("user_defined_type_counts"),
    }
    nodes = c15.get("nodes") or {}
    m.doc["C15_network_target"].update({
        "source_reachable": True, "source_version": c15.get("cluster_version_setting"), "flavor": c15.get("flavor"),
        "source_nodes": int(num(nodes.get("node_count"))), "source_localities": nodes.get("localities"),
        "cluster_regions": g(c15, "regions.cluster_regions"),
    })
    m.doc["version"] = c15.get("version") or m.doc["version"]


def crdb_version_gap(m, intake):
    tv, sv = str(intake.get("target_version") or ""), str(m.doc["C15_network_target"].get("source_version") or "")
    try:
        tmaj = tuple(int(x) for x in re.findall(r"\d+", tv)[:2])
        smaj = tuple(int(x) for x in re.findall(r"\d+", sv)[:2])
        if tmaj and smaj:
            # CRDB majors: YY.N ; count releases apart
            gap = (tmaj[0] - smaj[0]) * 2 + (tmaj[1] - smaj[1])
            m.doc["C15_network_target"]["major_version_gap"] = gap
    except Exception:
        pass


# ================================================================= MySQL / Oracle / SQL Server (shape-derived from sql/*.sql, NOT executed)
def _generic_tables(raw, m, size_keys, rows_keys, lob_keys=()):
    c01 = raw.get("C01_object_inventory") or {}
    rows = as_list(c01.get("tables")) or as_list(c01.get("top_tables_by_size")) or as_list(c01.get("top_segments"))
    for r in rows:
        k = table_key(r)
        if not k:
            continue
        t = m.t(k)
        size = 0
        for sk in size_keys:
            if r.get(sk) is not None:
                v = num(r.get(sk))
                size += v * MB if sk.endswith("_mb") else v
        t["size_bytes"] = int(size)
        t["rows"] = int(num(pick(r, *rows_keys)))
        for lk in lob_keys:
            if r.get(lk) is not None:
                t["lob_bytes"] = int(num(r.get(lk)) * (MB if lk.endswith("_mb") else 1))
        if r.get("engine"):
            t["engine"] = r.get("engine")
        if r.get("is_heap") is not None:
            t["heap"] = truthy(r.get("is_heap"))
        for flag in ("partitioned", "temporary", "iot_type", "memory_optimized", "temporal"):
            v = r.get(flag)
            if v and str(v).upper() not in ("NO", "N", "FALSE", "0"):   # Oracle reports 'NO'
                t[flag] = v
    summ = m.doc["C01_object_inventory"]["summary"]
    summ["tables"] = int(num(pick(c01, "table_count", default=len(m.tables))))
    tot = pick(c01, "total_application_bytes", "total_reserved_mb", "total_bytes")
    if tot is not None:
        summ["total_size_bytes"] = int(num(tot) * (MB if "mb" in str([k for k in c01 if c01.get(k) == tot][:1]).lower() else 1))
    if not rows:
        m.note(f"{m.doc['engine']}: C01 has no per-table list; tables discovered from other sections only")


def _generic_common(raw, m, default_lang):
    c02, c03, c04 = raw.get("C02_tables_without_pk") or {}, raw.get("C03_pk_types") or {}, raw.get("C04_type_histogram") or {}
    c07, c08, c09 = raw.get("C07_routines") or {}, raw.get("C08_partitioning_special") or {}, raw.get("C09_constraints_indexes") or {}
    c11, c13 = raw.get("C11_workload") or {}, raw.get("C13_open_txn_ddl") or {}
    for r in as_list(c02.get("tables")):
        k = table_key(r)
        if k:
            t = m.t(k)
            t["has_pk"] = False
            t["unique_not_null_index"] = truthy(pick(r, "has_not_null_unique", "has_candidate_key", "has_unique_notnull", "candidate_unique_index", "candidate_unique", default=False))
    apply_pk_columns(m, as_list(c03.get("pk_all_columns")) or as_list(c03.get("pk_leading_columns")) or as_list(c03.get("composite_pk_columns")))
    apply_temporal_indexes(m, as_list(c03.get("temporal_leading_indexes")) or as_list(c03.get("secondary_indexes_with_sequential_leading_column")))
    apply_flagged_columns(m, as_list(c04.get("flagged_columns")) or as_list(c04.get("flagged_column")))
    for extra in ("udt_columns", "lob_columns", "not_null_lob_columns", "enum_set_columns", "date_columns", "user_defined_types", "alias_type_columns", "computed_columns"):
        rows = as_list(c04.get(extra))
        if rows and isinstance(rows[0], dict) and pick(rows[0], "object", "column"):
            apply_flagged_columns(m, [dict(r, category=r.get("category") or extra.replace("_columns", "")) for r in rows])
    for gc in as_list(c04.get("generated_columns")) + as_list(c08.get("generated_columns")) + as_list(c04.get("computed")):
        if isinstance(gc, dict) and pick(gc, "object", "column"):
            m.column(table_key(gc), col_name(gc), pick(gc, "data_type", "type_name"), generated=True)
    fks = c09.get("foreign_keys")
    apply_fks(m, as_list(fks) if isinstance(fks, list) else (as_list(g(c09, "foreign_keys.list")) or as_list(c09.get("foreign_key_list"))))
    apply_checks_per_table(m, as_list(g(c09, "check_constraints.per_table")) or as_list(g(c09, "check_constraints")))
    for lk, itype_key in (("special_indexes", "index_type"), ("index_types", "index_type"), ("index_list", "index_type"), ("prefix_indexes", None), ("non_btree", "access_method"), ("invisible_indexes", None), ("expression_indexes", None)):
        for i in as_list(g(c09, f"indexes.{lk}")) or as_list(c09.get(lk)):
            if not isinstance(i, dict) or not pick(i, "object", "table"):
                continue
            itype = str(pick(i, itype_key or "index_type", "type", "ityp", default="btree")).lower()
            itype = {"normal": "btree", "nonclustered": "btree", "clustered": "btree", "fulltext": "gin", "spatial": "gist"}.get(itype, itype)
            m.index(table_key(i, "table", "table_name"), pick(i, "index_name", "index", "object", "name", default="idx"), itype,
                    prefix_length=pick(i, "sub_part", "prefix_length"), expression=(lk == "expression_indexes") or truthy(pick(i, "function_based", default=False)) or None,
                    visible=i.get("visible"), filtered=i.get("has_filter"))
    for r in as_list(c09.get("virtual_columns")):
        if pick(r, "object", "column"):
            m.column(table_key(r), col_name(r), None, generated=True)
    apply_routines(m, as_list(c07.get("routines")) or as_list(c07.get("routine")), default_lang)
    # in these collectors a trigger row's 'object' is the trigger itself; 'table' is what it fires on
    apply_triggers(m, as_list(c07.get("triggers")) or as_list(c07.get("dml_triggers")), keys=("table", "table_name", "object"))
    for p in as_list(c08.get("partitioned_tables")) or as_list(c08.get("partitioned_table")):
        if isinstance(p, dict) and pick(p, "object", "table"):
            t = m.t(table_key(p))
            t["partitioned"] = True
            t["partition_type"] = str(pick(p, "partition_method", "partitioning_type", "strategy", default="")).lower()
    for key, flag in (("iot_tables", "iot"), ("clustered_tables", "clustered"), ("temporal_tables", "temporal"), ("memory_optimized_tables", "memory_optimized"), ("external_tables", "foreign_table"), ("temporary_tables", "temporary"), ("filestream_tables", "filestream")):
        for r in as_list(c08.get(key)):
            k = table_key(r) if isinstance(r, dict) else table_key({"object": r})
            if k:
                m.t(k)[flag] = True
    for r in as_list(c08.get("rls_policies")):
        k = table_key(r) if isinstance(r, dict) else None
        if k:
            m.t(k)["rls"] = True
    m.doc["C08_storage_structures"] = {
        "materialized_views": count_of(pick(c08, "materialized_views", "indexed_views", default=[])),
        "synonyms": count_of(pick(c08, "synonyms", default=[])),
        "dblinks": count_of(pick(c08, "db_links", "linked_servers", default=[])) or count_of(pick(raw.get("C14_features_extensions") or {}, "linked_servers", default=[])),
        "multi_region_databases": 0,
    }
    # per-table DML
    tw = c11.get("tables") or c11.get("table_dml") or c11.get("dml_per_table") or c11.get("table_usage") or {}
    window_h = num(pick(c11, "window_hours", "instance_uptime_hours", default=0)) or (num(c11.get("measurement_window_seconds")) / 3600 if c11.get("measurement_window_seconds") else 0)
    for r in as_list(tw):
        k = table_key(r)
        if not k:
            continue
        w = num(pick(r, "writes", default=None), None)
        if w is None:
            w = num(r.get("inserts")) + num(r.get("updates")) + num(r.get("deletes")) + num(r.get("leaf_inserts")) + num(r.get("leaf_updates")) + num(r.get("leaf_deletes")) + num(r.get("user_updates"))
        if window_h:
            m.t(k)["write_rate_rps"] = round(w / (window_h * 3600), 3)
    if not window_h:
        m.note(f"{m.doc['engine']}: DML window unknown; write_rate_rps left absent")
    m.note(f"{m.doc['engine']}: same_row_update_ratio not derivable")


def adapt_mysql(raw, m):
    """Shape-derived from collectors/mysql/sql (not executed)."""
    _generic_tables(raw, m, size_keys=("data_bytes", "index_bytes", "data_length", "index_length"), rows_keys=("est_rows", "table_rows", "rows"))
    _generic_common(raw, m, "sql")
    c05, c06, c10, c11, c12, c13, c14, c15 = (raw.get(k) or {} for k in ("C05_collation", "C06_sequences", "C10_privileges", "C11_workload", "C12_cdc_prereqs", "C13_open_txn_ddl", "C14_features_extensions", "C15_network_target"))
    for r in as_list(c05.get("case_insensitive_columns")) + as_list(c05.get("pk_string_columns_ci")):
        if isinstance(r, dict) and pick(r, "object", "column"):
            m.column(table_key(r), col_name(r), pick(r, "data_type", "column_type", default="varchar"), charset=pick(r, "charset", "character_set"), collation=pick(r, "collation"))
    m.doc["C05_collation_identifiers"] = {"default_collation": c05.get("database_collation"), "mixed_case_identifiers": 0,
                                          "case_insensitive_columns": count_of(c05.get("case_insensitive_columns")), "utf8mb3_columns": count_of(c05.get("utf8mb3_columns"))}
    m.note("mysql: identifier case handled by lower_case_table_names; mixed_case_identifiers set to 0")
    m.doc["C06_sequences_identity"] = {"sequences": [{"name": table_key(s), "last_value": pick(s, "auto_increment", "next_value", "last_value"), "percent_used": s.get("percent_used")}
                                                     for s in as_list(c06.get("tables")) if isinstance(s, dict)]}
    m.doc["C10_privileges_roles"] = {"roles": [pick(u, "user", "grantee") for u in as_list(c10.get("users")) or as_list(c10.get("opt_users")) if isinstance(u, dict)],
                                     "column_level_grants": count_of(c10.get("column_privileges"))}
    m.doc["C11_workload"] = {
        "default_isolation": c14.get("transaction_isolation") or c13.get("isolation_level"),
        "peak_connections": int(num(c11.get("connections_now"))), "lock_wait_events_per_min": int(num(c11.get("innodb_lock_waits_now"))),
        "top_sql": top_sql_from(c11, ["digest_by_time", "digest_by_calls", "digest_long_running"]),
        "statements_available": truthy(c11.get("performance_schema_enabled")),
    }
    m.doc["C12_cdc_prerequisites"] = {k: c12.get(k) for k in ("log_bin", "binlog_format", "binlog_row_image", "gtid_mode", "enforce_gtid_consistency", "server_id", "read_only") if k in c12}
    m.doc["C12_cdc_prerequisites"]["binlog_retention"] = g(c12, "retention")
    m.doc["C12_cdc_prerequisites"]["is_replica"] = truthy(c12.get("super_read_only")) or truthy(c12.get("read_only"))
    m.doc["C13_long_txn_ddl"] = {"oldest_open_txn_s": num(g(c13, "oldest_open_transaction.age_seconds"), 0), "ddl_per_day": round(num(c13.get("tables_changed_last_7d")) / 7, 2)}
    plugins = [pick(p, "plugin_name", "name", "plugin") if isinstance(p, dict) else p for p in as_list(c14.get("plugins_active"))]
    xa = as_list(c14.get("opt_xa_recover"))
    m.doc["C14_extensions_features"] = {"extensions": plugins, "features": {"xa": len(xa) > 0, "temp_tables": False},
                                        "sql_mode": c14.get("sql_mode"), "storage_engines": c14.get("storage_engines_in_use")}
    m.doc["C15_network_target"].update({"source_reachable": True, "tls_version": c15.get("tls_version"), "require_secure_transport": c15.get("require_secure_transport")})


def adapt_oracle(raw, m):
    """Built from collectors/oracle/sql, executed against Oracle 23ai Free (lab/oracle)."""
    _generic_tables(raw, m, size_keys=("bytes", "total_bytes"), rows_keys=("est_rows", "num_rows", "rows"), lob_keys=("lob_bytes",))
    c01 = raw.get("C01_object_inventory") or {}
    # Oracle reports size per segment (table, each partition, LOB); add them up per table.
    seg_bytes = {}
    for sgm in as_list(c01.get("top_segments")):
        if str(sgm.get("segment_type", "")).startswith("TABLE"):
            k = table_key(sgm)
            seg_bytes[k] = seg_bytes.get(k, 0) + int(num(sgm.get("bytes")))
    for lob in as_list(c01.get("lob_segments")):
        k = table_key(lob)
        if k in m.tables:
            m.tables[k]["lob_bytes"] += int(num(lob.get("bytes")))
    mviews = {table_key(v) for v in as_list(g(raw, "C08_partitioning_special.materialized_views")) if isinstance(v, dict)}
    for r in as_list(c01.get("tables")):
        k = table_key(r)
        if k in mviews:
            continue   # rebuilt on the target as a materialized view, not migrated as data
        m.c01_names.add(k)
        if k in seg_bytes and k in m.tables:
            m.tables[k]["size_bytes"] = seg_bytes[k] + m.tables[k]["lob_bytes"]
    m.c01_complete = bool(m.c01_names)
    _generic_common(raw, m, "plsql")
    c05, c06, c07, c10, c11, c12, c13, c14, c15 = (raw.get(k) or {} for k in ("C05_collation", "C06_sequences", "C07_routines", "C10_privileges", "C11_workload", "C12_cdc_prereqs", "C13_open_txn_ddl", "C14_features_extensions", "C15_network_target"))
    m.doc["C05_collation_identifiers"] = {"default_collation": c05.get("nls_sort"), "nls_comp": c05.get("nls_comp"), "charset": c05.get("nls_characterset"),
                                          "mixed_case_identifiers": int(num(c05.get("mixed_case_identifiers"))), "identifiers_over_30": int(num(c05.get("identifiers_over_30"))),
                                          "identifiers_over_63": int(num(c05.get("identifiers_over_63"))), "case_insensitive_default": truthy(c05.get("case_insensitive_default"))}
    m.doc["C06_sequences_identity"] = {"sequences": [{"name": pick(s, "object", "sequence", "name"), "last_value": pick(s, "last_number", "last_value"), "cache_size": s.get("cache_size"), "ordered": s.get("order_flag")}
                                                     for s in as_list(c06.get("sequences")) if isinstance(s, dict)]}
    feats = c07.get("features") or {}
    m.doc["C07_routines"]["scheduler_jobs"] = int(num(pick(feats, "scheduler_jobs", default=0))) + int(num(pick(feats, "legacy_dbms_jobs", default=0)))
    m.doc["C10_privileges_roles"] = {"roles": [pick(u, "username", "user") for u in as_list(c10.get("users")) if isinstance(u, dict)], "column_level_grants": int(num(c10.get("column_privilege_count")))}
    m.doc["C11_workload"] = {
        "default_isolation": "read committed", "peak_connections": int(num(c11.get("user_session_count"))),
        "lock_wait_events_per_min": int(num(c11.get("lock_waiters"))), "change_bytes_per_hour": int(num(c11.get("redo_bytes_per_hour_7d_est"))),
        "top_sql": top_sql_from(c11, ["top_by_elapsed", "top_by_executions", "long_running", "top_by_buffer_gets", "awr.top_by_elapsed_7d", "awr.top_by_executions_7d"]),
        "statements_available": True,
    }
    m.doc["C11_workload"].update(oracle_rates(c11))
    if c01.get("total_application_bytes") is not None:   # every application segment, what sizing reads
        m.doc["C01_object_inventory"]["summary"]["application_bytes"] = int(num(c01.get("total_application_bytes")))
    m.doc["C12_cdc_prerequisites"] = {"archivelog": str(c12.get("log_mode", "")).upper() == "ARCHIVELOG", "log_mode": c12.get("log_mode"),
                                      "supplemental_logging_all": truthy(c12.get("supplemental_log_data_all")), "supplemental_logging_min": truthy(c12.get("supplemental_log_data_min")),
                                      "supplemental_logging_pk": truthy(c12.get("supplemental_log_data_pk")), "force_logging": truthy(c12.get("force_logging")),
                                      "current_scn": c12.get("current_scn"), "identifiers_over_30": int(num(c12.get("identifiers_over_30_count"))),
                                      "goldengate_replication": c12.get("goldengate_replication"), "is_replica": str(c12.get("standby") or "").lower() in ("physical standby", "logical standby")}
    m.doc["C13_long_txn_ddl"] = {"oldest_open_txn_s": num(g(c13, "oldest_open_transaction.age_seconds"), 0), "ddl_per_day": round(num(c13.get("ddl_last_7d_total") or sum(num(pick(x, "count", "n")) for x in as_list(c13.get("ddl_last_7d")))) / 7, 2)}
    features_in_use = [pick(f, "feature", "name") if isinstance(f, dict) else f for f in as_list(c14.get("features_in_use"))]
    m.doc["C14_extensions_features"] = {"extensions": features_in_use, "features": {
        "advanced_queuing": count_of(c14.get("aq_queues")) > 0, "vpd": count_of(g(raw, "C08_partitioning_special.vpd_policies")) > 0,
        "java": count_of(c14.get("java_classes")) > 0, "oracle_text": count_of(c14.get("oracle_text_indexes")) > 0, "spatial": count_of(c14.get("spatial_layers")) > 0,
        "xmltype": count_of(c14.get("xmltype_columns")) > 0, "scheduler": count_of(c14.get("scheduler_jobs")) > 0,
    }, "sys_package_dependencies": c14.get("sys_package_dependencies")}
    m.doc["C15_network_target"].update({"source_reachable": True, "container": c15.get("container"), "instance_count": c15.get("instance_count"), "encryption_hint": c15.get("encryption_hint")})


def oracle_rates(c11):
    """Average statements/transactions per second since instance start, busy CPUs, and the peak:
    AWR's busiest snapshot when licensed, else average x sizing.yaml peak_factor."""
    up, ss, ost, pk = num(c11.get("instance_uptime_hours")), c11.get("sysstat") or {}, c11.get("osstat") or {}, g(c11, "awr.peak_per_sec") or {}
    out = {}
    if up:
        out.update(uptime_hours=up, avg_qps=round(num(ss.get("execute count")) / (up * 3600), 2), avg_tps=round(num(ss.get("user commits")) / (up * 3600), 2))
    busy, idle = num(ost.get("BUSY_TIME")), num(ost.get("IDLE_TIME"))
    if busy + idle:
        out.update(source_cpus=int(num(ost.get("NUM_CPUS"))), source_busy_cpus=round(busy / (busy + idle) * num(ost.get("NUM_CPUS")), 3))
    if num(pk.get("execute count")):
        out.update(peak_qps=round(num(pk.get("execute count")), 2), peak_tps=round(num(pk.get("user commits")), 2), peak_source="awr")
    elif up:
        try:
            from sizing import constants
            pf = constants()["peak_factor"]
        except Exception:
            pf = 3
        out.update(peak_qps=round(out["avg_qps"] * pf, 2), peak_tps=round(out["avg_tps"] * pf, 2), peak_source=f"average x {pf}")
    return out


def adapt_sqlserver(raw, m):
    """Shape-derived from collectors/sqlserver/sql (not executed)."""
    _generic_tables(raw, m, size_keys=("reserved_mb",), rows_keys=("row_count", "rows"), lob_keys=("lob_mb",))
    _generic_common(raw, m, "tsql")
    c05, c06, c07, c08, c10, c11, c12, c13, c14, c15 = (raw.get(k) or {} for k in ("C05_collation", "C06_sequences", "C07_routines", "C08_partitioning_special", "C10_privileges", "C11_workload", "C12_cdc_prereqs", "C13_open_txn_ddl", "C14_features_extensions", "C15_network_target"))
    for r in as_list(c05.get("case_insensitive_columns")) + as_list(c05.get("case_insensitive_column")):
        if isinstance(r, dict) and pick(r, "object", "column"):
            m.column(table_key(r), col_name(r), pick(r, "type_name", "data_type", default="nvarchar"), collation=pick(r, "column_collation", "collation"))
    m.doc["C05_collation_identifiers"] = {"default_collation": c05.get("database_collation"), "server_collation": c05.get("server_collation"),
                                          "mixed_case_identifiers": count_of(pick(c05, "mixed_case_identifiers", "identifiers_needing_quotes", default=[])),
                                          "database_case_sensitive": truthy(c05.get("database_case_sensitive")), "identifiers_over_63": count_of(c05.get("identifiers_over_63"))}
    m.doc["C06_sequences_identity"] = {"sequences": [{"name": pick(s, "object", "sequence", "name"), "last_value": pick(s, "current_value", "last_value"), "cache_size": s.get("cache_size")} for s in as_list(c06.get("sequences")) if isinstance(s, dict)],
                                       "identity_columns": count_of(pick(c06, "identity_columns", "identity_column_count", default=[]))}
    m.doc["C07_routines"]["clr_assemblies"] = count_of(pick(c07, "clr_modules", default=[])) or count_of(pick(c14, "clr_assemblies", default=[]))
    m.doc["C07_routines"]["sql_agent_jobs"] = int(num(g(c13, "msdb.jobs_touching_db")))
    m.doc["C10_privileges_roles"] = {"roles": [pick(u, "name", "user", "principal") for u in as_list(pick(c10, "user_list", "database_users", default=[])) if isinstance(u, dict)],
                                     "column_level_grants": count_of(pick(c10, "column_level_permissions", default=[]))}
    qs, dmv = c11.get("querystore") or {}, c11.get("dmv") or {}
    m.doc["C11_workload"] = {
        "default_isolation": "read committed snapshot" if truthy(c12.get("is_rcsi_on")) else "read committed",
        "peak_connections": int(num(pick(c11, "sessions_in_this_db", "user_sessions", default=0))), "lock_wait_events_per_min": int(num(c11.get("blocked_requests_now"))),
        "top_sql": top_sql_from(qs, ["top_by_total_duration", "top_by_execution", "top_by_executions", "top_by_cpu", "top_by_logical_reads", "long_running_avg_over_5s"]) or top_sql_from(dmv, ["top_by_total_duration", "top_by_execution", "top_by_executions", "top_by_cpu"]),
        "statements_available": bool(qs or dmv), "top_waits": g(c11, "waits.top_waits"),
    }
    lg = c12.get("log") or {}
    m.doc["C12_cdc_prerequisites"] = {"cdc_enabled": truthy(c12.get("is_cdc_enabled")), "recovery_model": c12.get("recovery_model"), "is_published": truthy(c12.get("is_published")),
                                      "is_hadr_enabled": truthy(c12.get("is_hadr_enabled")), "log_reuse_wait": c12.get("log_reuse_wait"), "vlf_count": lg.get("vlf_count"),
                                      "engine_edition": c12.get("engine_edition"), "agent_status": g(c12, "msdb.agent_status"), "is_replica": False}
    m.doc["C13_long_txn_ddl"] = {"oldest_open_txn_s": num(pick(c13, "oldest_transaction_age_s", "oldest_transaction_age_seconds"), 0), "ddl_per_day": round(num(pick(c13, "ddl_last_7d", default=0)) / 7, 2) if not isinstance(c13.get("ddl_last_7d"), list) else round(len(c13.get("ddl_last_7d")) / 7, 2)}
    srv = c14.get("server") or {}
    m.doc["C14_extensions_features"] = {"extensions": [], "features": {
        "linked_servers": count_of(pick(c08, "linked_servers", default=g(c08, "server.linked_servers") or [])) > 0 or count_of(srv.get("linked_servers")) > 0,
        "service_broker": truthy(c08.get("is_broker_enabled")) or count_of(c08.get("broker_queues")) > 0,
        "filestream": count_of(c08.get("filestream_tables")) > 0, "clr": count_of(pick(c14, "clr_modules", default=[])) > 0,
        "cross_database": count_of(pick(c14, "cross_database_references", default=[])) > 0, "xp_cmdshell": any("xp_cmdshell" in str(x) for x in as_list(srv.get("configuration"))),
        "temporal": count_of(c08.get("temporal_tables")) > 0, "in_memory": count_of(c08.get("memory_optimized_tables")) > 0,
    }, "tde": count_of(c14.get("tde_keys")) > 0, "always_encrypted": count_of(pick(c14, "always_encrypted_keys", default=[])) > 0}
    m.doc["C15_network_target"].update({"source_reachable": True, "hosting": c15.get("hosting"), "engine_edition": c15.get("engine_edition"), "encrypt_option": c15.get("encrypt_option")})


ADAPTERS = {"postgresql": adapt_postgresql, "postgres": adapt_postgresql, "aurora-postgresql": adapt_postgresql,
            "cockroachdb": adapt_cockroachdb, "crdb": adapt_cockroachdb,
            "mysql": adapt_mysql, "mariadb": adapt_mysql, "aurora-mysql": adapt_mysql,
            "oracle": adapt_oracle, "sqlserver": adapt_sqlserver, "mssql": adapt_sqlserver}


def is_normalized(doc):
    return isinstance(g(doc, "C01_object_inventory.tables"), list) and "meta" not in doc and "engine" in doc


def normalize(raw, intake=None):
    if is_normalized(raw):
        return raw
    eng = str(g(raw, "meta.engine", "")).lower()
    if eng not in ADAPTERS:
        raise SystemExit(f"normalize: unknown engine '{eng}' (meta.engine); expected one of {sorted(set(ADAPTERS))}")
    m = Model(raw)
    for red in g(raw, "meta.redactions", []) or []:
        m.note(f"collector redaction: {red.get('section')}: {red.get('reason')}")
    ADAPTERS[eng](raw, m)
    if eng in ("cockroachdb", "crdb") and intake:
        crdb_version_gap(m, intake)
    merge_intake(m, intake or {})
    return m.finish()


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Normalize collector-output.json into the assessment model.")
    ap.add_argument("collector")
    ap.add_argument("--intake")
    ap.add_argument("--out", default="-")
    a = ap.parse_args()
    with open(a.collector) as f:
        raw = json.load(f)
    intake = {}
    if a.intake:
        if a.intake.endswith(".json"):
            intake = json.load(open(a.intake))
        else:
            import yaml  # noqa
            intake = yaml.safe_load(open(a.intake)) or {}
    out = normalize(raw, intake)
    out = {k: v for k, v in out.items() if k != "_raw"}
    (sys.stdout if a.out == "-" else open(a.out, "w")).write(json.dumps(out, indent=1, default=str))

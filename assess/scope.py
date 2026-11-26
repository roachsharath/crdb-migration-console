#!/usr/bin/env python3
"""Reduce a whole-database collector-output.json to one schema.

  scope.py <collector-output.json> <SCHEMA>      rewrites the file in place; the original is kept as
                                                 collector-output.full.json next to it

The collector reads the whole database (one run can serve every schema of an estate); a migration task moves one
schema, so its assessment, leftover list and cut-over estimate must count only that schema's objects. Lists of
objects named OWNER.NAME, or carrying an owner, keep the schema's entries; the totals the assessment reads are
recounted. Database-wide facts (version, logging, workload statistics) stay as they are.
"""
import json
import os
import shutil
import sys

OWNER_KEYS = ("owner", "sequence_owner", "table_owner")


def mine(entry, schema):
    for k in ("object", "table", "index_name", "sequence"):
        v = entry.get(k)
        if isinstance(v, str) and "." in v:
            return v.split(".")[0].strip('"').upper() == schema
    for k in OWNER_KEYS:
        if isinstance(entry.get(k), str):
            return entry[k].upper() == schema
    return None   # not about a schema object: keep


def scope(doc, schema):
    schema = schema.upper()
    for name, sec in doc.items():
        if name == "meta" or not isinstance(sec, dict):
            continue
        for k, v in list(sec.items()):
            if k == "_flags" and isinstance(v, list):
                flags = []
                for f in v:
                    objs = f.get("objects")
                    if isinstance(objs, list) and objs:
                        keep = [o for o in objs if not (isinstance(o, str) and "." in o) or o.split(".")[0].strip('"').upper() == schema]
                        if not keep:
                            continue
                        f = dict(f, objects=keep, count=len(keep))
                    flags.append(f)
                sec[k] = flags
            elif isinstance(v, list) and v and isinstance(v[0], dict) and not name.startswith("C11"):
                sec[k] = [e for e in v if mine(e, schema) is not False]
    c01 = doc.get("C01_object_inventory") or {}
    segs = [s for s in c01.get("segment_bytes_by_owner") or [] if s.get("owner", "").upper() == schema]
    if "total_application_bytes" in c01:
        c01["total_application_bytes"] = sum(s.get("bytes") or 0 for s in segs)
    objs = c01.get("objects_by_owner_type") or []
    if "table_count" in c01:
        c01["table_count"] = sum(o["count"] for o in objs if o.get("object_type") == "TABLE")
    c03 = doc.get("C03_pk_types") or {}
    c02 = doc.get("C02_tables_without_pk") or {}
    if "total_est_rows" in c01:
        c01["total_est_rows"] = sum(p.get("est_rows") or 0 for p in c03.get("pk_leading_columns") or []) + \
            sum(t.get("est_rows") or 0 for t in c02.get("tables") or [])
    if c02:
        c02["tables_without_pk"] = len(c02.get("tables") or [])
        c02["est_rows_without_pk"] = sum(t.get("est_rows") or 0 for t in c02.get("tables") or [])
    if c03:
        c03["tables_with_pk"] = len(c03.get("pk_leading_columns") or [])
    c01["application_schema_count"] = 1
    doc.setdefault("meta", {})["scoped_to_schema"] = schema
    return doc


def main():
    path, schema = sys.argv[1], sys.argv[2]
    doc = json.load(open(path))
    full = os.path.join(os.path.dirname(path), "collector-output.full.json")
    if (doc.get("meta") or {}).get("scoped_to_schema"):
        if not os.path.exists(full):
            sys.exit("already scoped and no full copy to start from")
        doc = json.load(open(full))
    else:
        shutil.copy(path, full)
    json.dump(scope(doc, schema), open(path, "w"), indent=1)
    c01 = doc.get("C01_object_inventory") or {}
    print(json.dumps({"schema": schema.upper(), "tables": c01.get("table_count"), "est_rows": c01.get("total_est_rows"),
                      "bytes": c01.get("total_application_bytes")}))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Convert a mysql --batch --raw TSV result (header row first) to JSON.
Two-column Variable_name/Value results become an object; everything else a list of row objects."""
import sys, json, csv
def coerce(v):
    if v in ("NULL", ""): return None
    try:
        return int(v)
    except ValueError:
        try:
            f = float(v); return f
        except ValueError:
            return v
with open(sys.argv[1], newline="") as fh:
    rows = list(csv.reader(fh, delimiter="\t", quoting=csv.QUOTE_NONE, escapechar="\\"))
if not rows:
    print("null"); sys.exit(0)
hdr, body = rows[0], rows[1:]
if [h.lower() for h in hdr] == ["variable_name", "value"]:
    print(json.dumps({r[0]: coerce(r[1]) for r in body if len(r) == 2}))
else:
    print(json.dumps([{hdr[i].lower(): coerce(r[i]) for i in range(min(len(hdr), len(r)))} for r in body]))

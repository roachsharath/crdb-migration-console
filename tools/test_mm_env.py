#!/usr/bin/env python3
"""Checks for mm's .mm.env parsing (bin/mm env_line / load_env). No database needed.

  python3 tools/test_mm_env.py
"""
import importlib.machinery
import importlib.util
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
loader = importlib.machinery.SourceFileLoader("mmcli", os.path.join(HERE, "..", "bin", "mm"))
spec = importlib.util.spec_from_loader("mmcli", loader)
mm = importlib.util.module_from_spec(spec)
loader.exec_module(mm)

failures = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  {detail}"))
    if not cond:
        failures.append(name)


cases = [
    # the lines `mm start` writes into the template: empty values followed by a comment
    ("MM_SOURCE_CDB_URL=''   # multitenant only: oracle://C##MIGRATION_USER:password@db-host:1521/CDB_SERVICE\n", ("MM_SOURCE_CDB_URL", "")),
    ("MM_COLLECT_URL=''      # optional read-only diagnostic user; defaults to MM_SOURCE_URL\n", ("MM_COLLECT_URL", "")),
    ("MM_SOURCE_URL='oracle://MIGRATION_USER:password@db-host:1521/PDB_SERVICE'\n", ("MM_SOURCE_URL", "oracle://MIGRATION_USER:password@db-host:1521/PDB_SERVICE")),
    # passwords with # or the other quote inside a quoted value are kept whole
    ("MM_SOURCE_URL='oracle://u:pa#ss w\"d@h:1521/S'  # note\n", ("MM_SOURCE_URL", 'oracle://u:pa#ss w"d@h:1521/S')),
    ('MM_TARGET_URL="postgresql://u:p\'#x@h:26257/db?sslmode=verify-full"\n', ("MM_TARGET_URL", "postgresql://u:p'#x@h:26257/db?sslmode=verify-full")),
    # unquoted: a # with no space before it is part of the value; " #" starts a comment
    ("MM_SOURCE_URL=oracle://u:pa#ss@h:1521/S\n", ("MM_SOURCE_URL", "oracle://u:pa#ss@h:1521/S")),
    ("MM_SOURCE_URL=oracle://u:p@h:1521/S   # prod\n", ("MM_SOURCE_URL", "oracle://u:p@h:1521/S")),
    ("export MM_TARGET_URL='postgresql://u:p@h:26257/db'\r\n", ("MM_TARGET_URL", "postgresql://u:p@h:26257/db")),
    ("MM_EMPTY=\n", ("MM_EMPTY", "")),
    ("MM_FLAG2=1\n", ("MM_FLAG2", "1")),
]
for line, want in cases:
    got = mm.env_line(line)
    check(f"env_line {line.strip()[:60]!r}", got == want, f"got {got!r}, want {want!r}")

check("comment line ignored", mm.env_line("# Connection strings for this migration.\n") is None)
check("non-MM line ignored", mm.env_line("PATH=/usr/bin\n") is None)

# load_env on a workspace holding the start template: blank optional URLs stay unset
with tempfile.TemporaryDirectory() as ws:
    with open(os.path.join(ws, ".mm.env"), "w") as f:
        f.write("# Connection strings for this migration. Never commit or share this file.\n"
                "MM_SOURCE_URL='oracle://MIGRATION_USER:password@db-host:1521/PDB_SERVICE'\n"
                "MM_SOURCE_CDB_URL=''   # multitenant only: oracle://C##MIGRATION_USER:password@db-host:1521/CDB_SERVICE\n"
                "MM_COLLECT_URL=''      # optional read-only diagnostic user; defaults to MM_SOURCE_URL\n"
                "MM_TARGET_URL='postgresql://user:password@crdb-host:26257/appdb?sslmode=verify-full'\n")
    for k in ("MM_SOURCE_URL", "MM_SOURCE_CDB_URL", "MM_COLLECT_URL", "MM_TARGET_URL"):
        os.environ.pop(k, None)
    mm.load_env(ws)
    check("template: MM_SOURCE_CDB_URL left unset", "MM_SOURCE_CDB_URL" not in os.environ, os.environ.get("MM_SOURCE_CDB_URL"))
    check("template: MM_COLLECT_URL left unset", "MM_COLLECT_URL" not in os.environ, os.environ.get("MM_COLLECT_URL"))
    check("template: MM_SOURCE_URL read", os.environ.get("MM_SOURCE_URL") == "oracle://MIGRATION_USER:password@db-host:1521/PDB_SERVICE")
    check("template: MM_TARGET_URL read", os.environ.get("MM_TARGET_URL", "").startswith("postgresql://user:password@crdb-host"))

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)

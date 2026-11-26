# Assess phase

`assess.py` turns a collector run (any engine) plus the intake answers into per-table verdicts,
migration-level findings, complexity (A/B/C), effort, approach and a sizing heuristic.

```
python3 assess/assess.py --collector <ws>/collector/collector-output.json \
                         --intake <ws>/intake.yaml \
                         --out-dir <ws>/assessment/ [--dump-normalized <ws>/assessment/normalized.json]
```

Files:

| File | Role |
|---|---|
| `rules.yaml` (+ generated `rules.json` for hosts without PyYAML) | the rule set; one rule per incompatibility, hotspot, prerequisite or sizing heuristic |
| `normalize.py` | adapts the raw collector contract (`collectors/README.md`) into the compact model the rules read |
| `assess.py` | evaluates rules, computes verdicts/complexity/effort/approach/sizing, writes `assessment.json` + `assessment.md` |
| `scoring.md` | how verdicts, complexity, effort, approach and sizing are computed |
| `sample/` | a hand-written normalized document and intake; `assess.py` runs on it without any collector |
| `e2e/` | regression fixtures produced by real collector runs (`e2e/run.sh`) |

## Normalization

Collectors emit rich, engine-specific JSON. Rules read a small engine-neutral model: a `tables`
list (`has_pk`, `pk_columns[].is_sequential`, `columns[].type/udt_kind`, `indexes[].type/leading_type`,
`fks`, `checks`, `triggers`, `rules`, `partitioned`, `inherits`, `rls`, `write_rate_rps`, ...) plus doc-level
keys (`C11_workload.default_isolation`, `C12_cdc_prerequisites.wal_level`, `C15_network_target.target_tier`, ...).
`normalize.py` bridges the two. `assess.py` calls it automatically when the input has a `meta.engine`
key; a document that already has `C01_object_inventory.tables` (like `sample/`) is used as is.

Facts a collector cannot provide are left absent, never guessed, and listed under
"Collector coverage notes" in `assessment.md` so the reader knows which rules could not fire.
The PostgreSQL and CockroachDB adapters were built from executed runs; the MySQL, Oracle and
SQL Server adapters were derived from the collectors' SQL and use tolerant field lookups until
those collectors have been executed against a real server.

## End-to-end regression

```
assess/e2e/run.sh
```

Runs PostgreSQL (local Homebrew server, fixture schema) and CockroachDB (throwaway single node
on port 26299, fixture schema) through collector -> normalize -> assess and refreshes
`e2e/<engine>/{collector-output.json,normalized.json,assessment.json,assessment.md}`.
MySQL, Oracle and SQL Server run only when `MYSQL_URL`, `ORACLE_CONN` or `MSSQL_URL` are set.
Diff the `e2e/` files after changing a rule, a collector query or an adapter.

Expected on the PostgreSQL fixture: blockers for RULEs, EXCLUDE, ltree, procedure with COMMIT and
`wal_level`; fixes for composite, domain, hstore, tsvector, citext, range, money, xml, hash index,
inheritance, deferrable FK, RLS, triggers, partitioning and PK-less tables.

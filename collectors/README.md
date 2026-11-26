# Source Collectors

Read-only scripts a customer runs against the source database. They produce one
artifact that the Assess phase consumes. Every engine's collector emits the same
contract so the assessment rules, the Blueprint and the `migrate` skill do not care
which source they came from.

| Engine | Directory | Runner | Client needed | Status |
|---|---|---|---|---|
| PostgreSQL (incl. RDS, Aurora, Cloud SQL, Azure) | `postgres/` | `collect.sh` | `psql`, `python3` | executed against PG 18 |
| CockroachDB (CRDB-to-CRDB) | `cockroachdb/` | `collect.sh` | `psql` or `cockroach`, `python3` | executed against v26.2 |
| MySQL | `mysql/` | see its README | `mysql`, `python3` | |
| Oracle | `oracle/` | see its README | `python3` + `pip install oracledb` (bin/osql; no Oracle client), or `sqlplus` with `MM_SQLPLUS=sqlplus` | executed against 23ai |
| SQL Server | `sqlserver/` | see its README | `sqlcmd`, `python3` | |

## Guarantees

- Read-only. Only `SELECT`s against catalog and statistics views. No temp objects, no writes.
- No row data. Only metadata, counts, sizes, settings and normalized statement text.
- No credentials in output. The connection string is never written anywhere.
- Runs as an ordinary user. Missing privileges or extensions degrade a section to
  `null` and are recorded in `meta.redactions`; the run never aborts.
- One directory of output the customer can review before sharing.

## Output contract

`collect.sh "<connection-url>" [outdir]` produces:

```
<outdir>/
  collector-output.json    machine-readable, consumed by Assess
  collector-report.md      human-readable rendering of the same JSON
  sections/                one raw .json (and .err on failure) per query file
```

`collector-output.json` top level:

```json
{
  "meta": {
    "engine": "postgresql | cockroachdb | mysql | oracle | sqlserver",
    "version": "server version string",
    "version_num": 180004,
    "flavor": "vanilla | rds | aurora | cloudsql | azure | crdb-selfhosted | crdb-cloud | ...",
    "collected_at": "ISO-8601",
    "collector_version": "0.1.0",
    "database": "name of the database collected",
    "collected_by": "role name",
    "is_superuser": false,
    "redactions": [ {"section": "C11_workload", "reason": "..."} ]
  },
  "C01_object_inventory":     { ... },
  "C02_tables_without_pk":    { ... },
  "C03_pk_types":             { ... },
  "C04_type_histogram":       { ... },
  "C05_collation":            { ... },
  "C06_sequences":            { ... },
  "C07_routines":             { ... },
  "C08_partitioning_special": { ... },
  "C09_constraints_indexes":  { ... },
  "C10_privileges":           { ... },
  "C11_workload":             { ... },
  "C12_cdc_prereqs":          { ... },
  "C13_open_txn_ddl":         { ... },
  "C14_features_extensions":  { ... },
  "C15_network_target":       { ... }
}
```

Section rules (all engines):

- A section is a JSON object. Keys are scalars, or arrays of flat objects (one
  object per row, same keys in every row) so the generic renderer can print tables.
- A section that could not be collected is `null` and has a matching entry in
  `meta.redactions`.
- A section may carry `"_flags": [{"severity": "high|medium|low|info", "code": "SNAKE_CODE",
  "message": "...", "count": n, "objects": ["schema.table[.column]", ...]}]`. Flags are
  cheap, obvious findings computed in SQL. Full scoring belongs to the Assess phase.
- Object names are `schema.table` or `schema.table.column`. Sizes are bytes. Times are
  milliseconds. Rates are per hour and carry the measurement window in a sibling key.
- Statement text, when included, must be the engine's normalized form (constants
  replaced). The renderer truncates it; the JSON keeps up to 2000 characters.

What each section holds and which CRDB decision it feeds is in each collector's README.

## Query file layout

`sql/Cnn_section.sql` returns exactly one row, one column: the section JSON.
`sql/Cnn_section__part.sql` returns one JSON value that the assembler stores under
`section["part"]`. Use parts for anything version- or privilege-sensitive so one
failure only blanks that part.

## Renderer

`render_report.py <outdir> <engine>` assembles `sections/*.json` into
`collector-output.json` and writes `collector-report.md`. It is engine-agnostic:
flags first, then scalars, then tables (first 40 rows, full data stays in JSON).
Other engines' collectors should reuse it by copy or symlink rather than writing
their own.

## Normalization for Assess

Assess does not read this contract directly. `assess/normalize.py` converts it into the compact
rules model (see `assess/README.md`). Keep section and field names stable: the adapters key on
them. If you add a field a rule should use, add it to the adapter for every engine that can
provide it, and record it in `_normalize_notes` for engines that cannot.

## Data handling for the customer

Safe to share with Cockroach Labs: everything this collector emits, after review.
Review `C11_workload` statement text if your normalized SQL could embed identifiers you
consider sensitive. Set `COLLECTOR_NO_SQL_TEXT=1` to drop statement text entirely.

# PL/SQL to CockroachDB: what the rule-based converter does, and what we learned

This is the record behind `app/plsql_rules.py` (merged in PR #3). It covers three things. First, what was added to the
PL/SQL step. Second, what CockroachDB v26.2 PL/pgSQL does and doesn't accept. Third, where Oracle and CockroachDB give
different answers for the same-looking code.

Every CockroachDB statement here was run on **CockroachDB v26.2.8**. Expected Oracle results come from documented Oracle
behaviour, not from a live Oracle run. `tools/test_plsql_rules.py` holds each case as a check.

## 1. What changed

| File | Change |
|---|---|
| `app/plsql_rules.py` (new) | Rule-based Oracle PL/SQL → CockroachDB PL/pgSQL translator, no AI involved. It also produces an ora2pg-style cost estimate. |
| `app/plsql.py` | New `translate` step. `all` runs extract → translate → convert (AI, if on) → prove. Each unit gets a cost estimate. Summary and report show the units converted by rules, cost units, person-days and the migration level. The AI prompt's list of CockroachDB limits is corrected. |
| `tools/console/ext/plsql.py`, `plsql.js` | New **Convert with rules** button, which works with AI off. **Convert with AI** runs the rules first. The detail panel shows "built-in rules" or the reason the rules skipped the unit. |
| `tools/test_plsql_rules.py` (new) | 141 checks. Offline, it checks each rewrite and each case that must stay untranslated. With `PLSQL_TEST_CRDB_URL` set, it compiles every translation on a cluster and compares call results with Oracle's. |
| `ORACLE-QUICKSTART.md` | The "PL/SQL is listed, not converted" limit is replaced with what the converter does now. |

How a unit flows through:

```
extract ──► translate (rules) ──► convert (AI) ──► compile ──► prove
              │ every construct has a      │ only units the rules
              │ faithful rewrite → SQL     │ left, or rule SQL that
              │ otherwise → reasons kept   │ failed to compile / differs
```

The rules are deliberately all-or-nothing per unit. If any construct can't be rewritten without changing behaviour, the
unit gets no partial translation. It goes to AI or an engineer with the reasons listed. Rule output then goes through the
same compile-and-prove gate as AI output.

### Relationship to ora2pg

ora2pg (GPLv3) was the model for what to convert. Its code was read only to list *which* rewrites it performs; none of its
code is in this repo. Its output could not be reused even with a compatible licence, for two reasons:

- It emits PostgreSQL features that CockroachDB doesn't have (section 2).
- Several of its rewrites change results (section 4).

From ora2pg, we kept the list of rewrites, its RAISE_APPLICATION_ERROR convention (`-20NNN` → SQLSTATE `45NNN`), and its
cost model: 5 minutes per unit, 7-hour days, migration level A/B/C.

## 2. CockroachDB v26.2 PL/pgSQL: what isn't supported, and what we emit instead

| PostgreSQL / ora2pg construct | On CockroachDB v26.2.8 | What the converter emits |
|---|---|---|
| `FOR rec IN SELECT … LOOP` | syntax error: unimplemented | Explicit cursor with a **sentinel column**: `OPEN c FOR SELECT true, cols …; LOOP m := NULL; FETCH c INTO m, v1, v2; EXIT WHEN m IS NULL; … END LOOP; CLOSE c;` |
| `FOR rec IN cursor LOOP` | unimplemented | same sentinel loop |
| `RECORD` variables | "RECORD type for PL/pgSQL variables is not yet supported" | One scalar variable per selected column (`rec__col`), typed from the target DDL |
| `FOUND` / `NOT FOUND` | `column "found" does not exist` | The sentinel: `c%NOTFOUND` → `(m IS NULL)` |
| `GET DIAGNOSTICS n = ROW_COUNT` | "not yet supported" | `WITH d AS (<dml> RETURNING 1) SELECT count(*) INTO n FROM d` |
| `PERFORM` | syntax error | Not emitted. Procedure calls become `CALL`. |
| `EXECUTE` (dynamic SQL) | "EXECUTE of a dynamic SQL string is not yet supported" | Not translatable: left for AI/engineer |
| `SQLSTATE` / `SQLERRM` in a handler | `column "sqlerrm" does not exist` | Not translatable |
| Bare `RAISE;` (re-raise) | syntax error | Not translatable |
| `GET STACKED DIAGNOSTICS` | syntax error | Not translatable |
| `%TYPE`, `%ROWTYPE` | "unimplemented: %TYPE and %ROWTYPE syntax" | `tbl.col%TYPE` → the column's type from `schema/target.sql`. `tbl%ROWTYPE` → `schema.tbl` (a table-typed row variable, which does work). |
| `CASE … END CASE` statement | "PL/pgSQL CASE statement is not yet supported" | `IF / ELSIF / ELSE`. Without an ELSE, it raises `case_not_found` as Oracle does. |
| Cursor parameters `CURSOR c(p) IS …` | syntax error | `REFCURSOR` plus `OPEN c FOR <query with the argument substituted>` |
| `FOREACH x IN ARRAY` | syntax error | Not emitted (collections aren't translated) |
| `ASSERT`, `GOTO`, nested functions in DECLARE | unimplemented / syntax error | Not translatable |
| Named-notation calls `f(a => 1)` | syntax error | Not translatable |
| Trigger column list `UPDATE OF col` | "column lists are not yet supported for triggers" | Trigger on UPDATE plus a guard in the function. The behaviour difference is noted (section 4). |
| Statement-level triggers, `INSTEAD OF` triggers | "not yet supported" | Not translatable |
| Catching `serialization_failure` / `deadlock_detected` | "catching a Transaction Retry error … is not yet implemented" | Not emitted |
| `trunc(timestamp)` | unknown signature | `date_trunc('day', x)` |
| `age(ts, ts)`, `make_interval(...)` | unknown function | Not used. `n * INTERVAL '1 day'` / `'1 month'` instead. |
| `timestamp - int` | unsupported operator | `ts - n * INTERVAL '1 day'` |

### Supported (verified), and relied on

- `SELECT … INTO STRICT`, with `no_data_found` and `too_many_rows` handlers.
- Named conditions: `unique_violation`, `division_by_zero`, `data_exception`, `invalid_text_representation`, `check_violation`, `foreign_key_violation`, `not_null_violation`, `lock_not_available`, `case_not_found`.
- `RAISE EXCEPTION '%', msg USING ERRCODE = '45001'` and `WHEN SQLSTATE '45001'`.
- Nested `BEGIN … EXCEPTION … END` blocks.
- `REFCURSOR`, `OPEN … FOR SELECT`, `FETCH … INTO`, `CLOSE`, returning a refcursor.
- `RETURN QUERY` with `RETURNS TABLE(...)`, and `RETURN NEXT` with `SETOF`.
- Table-typed row variables: `r schema.tbl`, `SELECT * INTO r`, `r.col := x`.
- Loops: `FOR i IN REVERSE hi..lo`, `WHILE`, `CONTINUE WHEN`, labels with `EXIT label`.
- Arrays, `array_agg`, `array_append`.
- Parameters and calls: `OUT` / `INOUT` parameters, `CALL p(x, out_var)` inside PL/pgSQL, `CALL` from inside a function, `DEFAULT` arguments.
- Declarations: `CONSTANT`, `NOT NULL`, `VARCHAR(n)` (it truncates where Oracle errors; see section 4).
- `COMMIT` inside a procedure.
- Triggers: `WHEN ((NEW).col IS NULL)`, `TG_OP`, `CREATE OR REPLACE TRIGGER`, `DROP TRIGGER IF EXISTS`.
- `UPDATE … LIMIT n`, `DELETE … LIMIT n`, `SELECT … LIMIT n FOR UPDATE`.
- `ORDER BY … NULLS FIRST / NULLS LAST`, including inside `OVER (...)` and `string_agg(... ORDER BY ...)`.
- Window functions in the recursive term of `WITH RECURSIVE` (used for `ORDER SIBLINGS BY`).
- `IS NOT DISTINCT FROM`, `string_agg`, `to_char(ts, 'DD-MON-YYYY HH24:MI:SS')`, `to_timestamp(s, fmt)`, `to_number(s, fmt)`, regex `~` / `~*`, `regexp_replace(..., 'g')`, `strpos`, `lpad`, `6 & 3`.

**The AI prompt was wrong.** It told the model that `FOR rec IN SELECT` works on CockroachDB, and it doesn't. The prompt now lists the real limits and gives the sentinel-loop pattern.

## 3. CockroachDB quirks that cost time

These look like they should work and don't, or behave differently than expected:

1. **`NEW.col` can't be read in an expression.** `IF NEW.v IS NULL` fails with "no data source matches prefix: new". Reads must be `(NEW).v`, while assignments `NEW.v := …` work. The same applies to row variables: `RETURN r.v` fails and `RETURN (r).v` works. The converter emits `(NEW).col` / `(r).col` for reads and leaves assignment targets bare.
2. **`t.*` inside a recursive CTE breaks typing.** `WITH RECURSIVE h AS (SELECT e.*, 1 AS lvl … UNION ALL SELECT e.*, h.lvl + 1 …)` fails with `unsupported binary operator: <int> + <int> (returning <string>)`. Listing the columns explicitly works. That's why the CONNECT BY rewrite reads the column list from `schema/target.sql`.
3. **`RETURNS TABLE` types must match the query exactly.** A `DECIMAL(12,2)` column returned as `NUMERIC` fails with "structure of query does not match function result type". REF CURSOR → `RETURNS TABLE` uses the exact DDL types.
4. **`set_config` inside a function isn't visible to `current_setting` in the same call** (returned NULL). It does persist after a procedure call. ora2pg keeps package variables with `set_config`; on CockroachDB that isn't reliable, so package state stays "left for AI/engineer".
5. **`trunc(1)` is ambiguous** ("ambiguous call: trunc(int)"). Generated code casts first: `trunc((n)::DECIMAL)`.
6. **`7 / 2` is `3.5`**, a decimal, not 3. Oracle agrees (NUMBER division), so no rewrite is needed. It matters if anyone "fixes" it to integer division.
7. **`LIMIT NULL` returns every row.** Oracle's `ROWNUM <= NULL` returns none, so the ROWNUM rewrite wraps the limit in `COALESCE(…, 0)`.
8. **The converter's own output must not be re-rewritten.** The Oracle rules (`||` → `concat`, `GREATEST` → NULL-safe) run late over the whole body, so they also rewrote generated code. Generated array `||` became `concat()`, and generated `greatest()` got wrapped. Generated code now uses forms the Oracle rules don't touch: `array_append`, `COALESCE`/`CASE`.

## 4. Oracle vs CockroachDB: same-looking code, different results

These are the dangerous ones. They compile on both databases and return different answers. The converter fixes each one;
"ora2pg" says what ora2pg emits.

| Construct | Oracle | CockroachDB as written | ora2pg | Converter emits |
|---|---|---|---|---|
| `'a' \|\| NULL` | `'a'` | `NULL` | unchanged | `concat(...)`. When every operand can be NULL, it's wrapped in `NULLIF(…, '')` because `''` is NULL in Oracle. |
| `''` | is NULL | an empty string | unchanged (optional setting) | `NULL` |
| `DECODE(x, NULL, 'a')` | matches when x is NULL | — | `CASE WHEN x = NULL` (never matches) | `CASE WHEN x IS NOT DISTINCT FROM NULL …` |
| NUMBER as text (`credit_limit \|\| ''`) | `1000`, `.5` | `1000.00`, `0.50` (keeps the column scale) | unchanged | Known-NUMERIC operands are formatted Oracle's way (trailing zeros and the leading `0` removed) |
| `SELECT … INTO` with 0 or 2+ rows | raises NO_DATA_FOUND / TOO_MANY_ROWS | silently NULL / the first row | `INTO STRICT` | `INTO STRICT` |
| `ADD_MONTHS(DATE '2024-02-29', 1)` | `2024-03-31` (end of month stays end of month) | `+ INTERVAL '1 month'` gives `2024-03-29` | interval add | end-of-month-aware CASE |
| `TRUNC(x)` | date or number | — | always `date_trunc` (wrong for numbers) | `date_trunc` only when x is known to be a date; numeric `trunc` when numeric; untranslated when unknown |
| `GREATEST(1, NULL)` | `NULL` | `1` (ignores NULLs) | unchanged | NULL-safe CASE |
| `SUBSTR('hello', -3)` | `'llo'` | `'hello'` | unchanged | Oracle start-position rules, and `NULLIF(…, '')` |
| `SUBSTR('hello', 0, 2)` | `'he'` | `'h'` | unchanged | start 0 treated as 1 |
| `ORDER BY x` with NULLs | NULLs **last** ascending, first descending | NULLs **first** ascending, last descending | unchanged | explicit `NULLS LAST` / `NULLS FIRST` |
| `FOR i IN REVERSE 1..3` | 3, 2, 1 | needs `REVERSE 3..1` | bounds swapped | bounds swapped |
| `WHERE ROWNUM <= 3 ORDER BY x` | 3 arbitrary rows, *then* sorted | `LIMIT 3` after sorting = the top 3 | `LIMIT 3` | left for AI/engineer (different rows) |
| `ROWNUM` with GROUP BY / aggregates | counts rows *before* grouping | `LIMIT` applies after | `LIMIT` | left for AI/engineer |
| `CONNECT BY` with a cycle | ORA-01436 error (unless NOCYCLE) | a recursive CTE loops forever | no guard | recursion stops at the repeated row; noted in the translation |
| `UPDATE OF col` trigger | fires when `col` is in the SET list, even if unchanged | no column lists | — | fires only when a listed column's value changes; noted in the translation |
| `CASE` statement, no branch matches | raises CASE_NOT_FOUND | — | — | `ELSE RAISE EXCEPTION … USING ERRCODE = '20000'` |
| `VARCHAR2(3) := 'abcdef'` | raises VALUE_ERROR | `VARCHAR(3)` silently truncates to `'abc'` | — | not rewritten; the prove step would show a difference if it matters |

Differences found while building, which the prove step catches but the rules don't rewrite:
- `TO_CHAR(x)` with no format (NLS-dependent).
- Function results that are `''` at runtime (CockroachDB `''`, Oracle NULL).
- `TIMESTAMP` precision (`localtimestamp` has microseconds; Oracle `SYSDATE` has seconds).

## 5. How the three SQL rewrites work

**`(+)` outer joins → ANSI.** For each query block, every WHERE condition holding `(+)` becomes part of the ON clause of
the table carrying the `(+)`. The FROM list is rebuilt as `a CROSS JOIN b LEFT JOIN x ON (…)`, with each outer-joined
table placed after every table its ON clause references. `CROSS JOIN` and not commas, because a comma binds looser than
`JOIN`, so `FROM a, b LEFT JOIN x ON x.k = a.k` can't see `a`. Conditions without `(+)` stay in WHERE. That keeps Oracle's
meaning for anti-joins such as `o.order_id IS NULL`.

**CONNECT BY → `WITH RECURSIVE`.**
- **Anchor:** the rows matching `START WITH`.
- **Recursive step:** joins the table to the CTE using the CONNECT BY condition, with `PRIOR col` read from the parent row.
- **Extra columns the CTE carries:**
  - `_mm_level` (LEVEL)
  - `_mm_seen`, an array of the PRIOR key: the cycle guard and the default depth-first sort key
  - `_mm_pathN` (SYS_CONNECT_BY_PATH)
  - `_mm_root_col` (CONNECT_BY_ROOT)
  - `_mm_prior_col` (PRIOR in the select list)
  - `_mm_ord`, the `row_number()` per parent for ORDER SIBLINGS BY
- **CONNECT_BY_ISLEAF:** a `NOT EXISTS` on the child condition.
- **WHERE:** applied after the hierarchy is built, as in Oracle.
- **`SELECT … FROM dual CONNECT BY LEVEL <= n`:** becomes `generate_series`.

**ROWNUM → LIMIT.**
- **Where it's used:** only where LIMIT selects the same rows, meaning no ORDER BY, GROUP BY, DISTINCT, aggregate or analytic function at that query level.
- **Conversion:** `ROWNUM <= n`, `< n` and `= 1` become `LIMIT`. A non-literal `n` becomes `COALESCE(CASE WHEN n < 1 THEN 0 ELSE floor(n) END, 0)::INT8`.
- **Top-N:** `SELECT … FROM (SELECT … ORDER BY x) WHERE ROWNUM <= n` repeats the ORDER BY outside, because CockroachDB doesn't promise to keep a subquery's order.
- **`UPDATE`/`DELETE … WHERE ROWNUM <= n`:** becomes `… LIMIT n`.

## 6. Still left for AI or an engineer, and why

| Construct | Why it isn't rule-translated |
|---|---|
| Dynamic SQL (`EXECUTE IMMEDIATE`, `DBMS_SQL`, `OPEN c FOR <string>`) | no `EXECUTE` in CockroachDB PL/pgSQL |
| `PRAGMA AUTONOMOUS_TRANSACTION` | no autonomous transactions (no dblink/pg_background either) |
| Package variables (state between calls) | no package state, and `set_config` is unreliable inside a call (section 3) |
| Collections, `BULK COLLECT`, `FORALL`, `TYPE … IS TABLE/RECORD/VARRAY` | no RECORD, FOREACH or collection methods |
| `SQLCODE`, `SQLERRM`, bare `RAISE;` | no error variables, no re-raise |
| `MERGE` | different statement on CockroachDB (`INSERT … ON CONFLICT` / `UPSERT`); not mechanical |
| `DBMS_*` / `UTL_*` other than `DBMS_OUTPUT` and `DBMS_RANDOM.VALUE` | no equivalents |
| `ROWNUM` next to ORDER BY / GROUP BY | Oracle numbers rows before sorting or grouping |
| `(+)` with OR or mixed with ANSI joins; CONNECT BY over a join; `CONNECT_BY_ISCYCLE` | no faithful single rewrite |
| `MONTHS_BETWEEN`, `NEXT_DAY`, `REGEXP_INSTR`/`REGEXP_COUNT`, `TO_DATE` without a format | Oracle-specific rules or NLS dependence |
| Statement-level / INSTEAD OF / compound triggers, `UPDATING('col')` | not supported by CockroachDB |
| Overloaded routines | calls can't be resolved by name alone |

## 7. Re-verifying on a new CockroachDB version

Several "not supported" rows in section 2 will change as CockroachDB adds PL/pgSQL features. When moving to a new version:

```bash
cockroach start-single-node --insecure --store=type=mem,size=1GiB --listen-addr=localhost:26299 --background
PLSQL_TEST_CRDB_URL='postgresql://root@localhost:26299/defaultdb?sslmode=disable' python3 tools/test_plsql_rules.py
```

If a construct becomes supported (for example `FOR rec IN SELECT`, `FOUND`, or `GET DIAGNOSTICS`), the workaround can be
simplified. Also update the limits list in the `PROMPT` in `app/plsql.py`.

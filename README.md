# Migration Method: one Blueprint, one button per phase

Self-serve, phase-gated migration to CockroachDB from PostgreSQL, MySQL, Oracle, SQL Server, or another CockroachDB cluster, for any target deployment (self-hosted, Cloud Advanced/Dedicated, Standard, Basic).

Start here: `blueprint/BLUEPRINT-TEMPLATE.md` (the Migration Blueprint) and `skill/SKILL.md` (the phases).

| Directory | What it is | Phase |
|---|---|---|
| `intake/` | 15-question intake form; long questionnaire for customers who cannot run scripts | 0, 1 |
| `collectors/<engine>/` | Read-only collector scripts producing `collector-output.json` + report (C01..C15 sections) | 1 |
| `assess/` | `rules.yaml` rule set, `assess.py`, scoring model | 2 |
| `blueprint/` | Migration Blueprint template, YAML schema, filled PostgreSQL example | all |
| `recipes/` | Phase-by-phase command recipes per source path and per target tier; finalize checklist | 4-11 |
| `skill/` | The `migrate` Claude Code skill (installed copy lives at `~/.claude/skills/migrate/`) | all |

Run it: `/migrate intake` in Claude Code, then `/migrate next` until retire. Or follow the recipes by hand; the Blueprint is the same either way.

Rules: source is read-only; no row data or credentials in any artifact; every phase stops at a gate.

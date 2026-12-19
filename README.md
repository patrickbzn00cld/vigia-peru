# Vigía

[![CI](https://github.com/patrickbzn00cld/vigia-peru/actions/workflows/ci.yml/badge.svg)](https://github.com/patrickbzn00cld/vigia-peru/actions/workflows/ci.yml)

**Vigía answers plain-language questions about Peru's public procurement data, with verified
figures and citations to the real contracting processes.**

Peru publishes its public procurement data (OECE / SEACE) in the international
[Open Contracting Data Standard (OCDS)](https://standard.open-contract.org/). The data is open,
but it ships as large nested JSON files: asking *"which municipality awards almost everything to
the same company?"* today requires SQL and a good understanding of the schema. Vigía is aimed at
journalists, citizen watchdogs and small suppliers.

> Findings are always presented as **risk indicators**, never as accusations. Indicators are
> computed deterministically in SQL; the language model (later milestones) only explains and
> prioritises them.

## Status

| Milestone | Scope | Status |
|-----------|-------|--------|
| 1 | OCDS ingestion pipeline, stats, 2 deterministic risk indicators, CI | ✅ done ([criteria](docs/milestone-1.md)) |
| 2 | MCP server `mcp-ocds-peru` (`search_processes`, `get_process`, `supplier_profile`, `red_flag_scan`) | planned |
| 3 | LangGraph agent (router → planner → tools → verification) with LangSmith traces | planned |
| 4 | Eval dataset (60-100 SQL-verified questions), binary evaluators, evals as a CI gate | planned |
| 5 | Deployment, bilingual UI, cost and latency dashboard | planned |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                      # 28 tests, coverage gate 90%

# Try it on the bundled synthetic fixtures
vigia --db data/demo.db ingest tests/fixtures/release_package.json tests/fixtures/record_package.json
vigia --db data/demo.db stats
vigia --db data/demo.db flags
```

Example output of `vigia flags` (excerpt):

```json
[
  {"indicator": "single_bidder", "ocid": "ocds-test-0001", "buyer_id": "PE-RUC-20000000001",
   "detail": "1 tenderer in a 'open' procedure"},
  {"indicator": "award_near_reference", "ocid": "ocds-test-0003", "buyer_id": "PE-RUC-20000000002",
   "detail": "award a1 = 100.00% of reference value"}
]
```

## Using real data

Downloaded data is never committed (`data/` is git-ignored).

1. Go to the Peru publication on the OCP Data Registry:
   <https://data.open-contracting.org/en/publication/135> (source: OECE / SEACE).
2. Download one or more monthly or yearly files (JSON Lines, `.jsonl.gz`) into `data/`.
3. Load them: `vigia ingest data/*.jsonl.gz` (default database: `data/vigia.db`).

Each load is recorded in the `ingest_runs` table with how many releases were read, loaded and
skipped, and why. Re-running a load is safe: processes are replaced by `ocid`.

Data attribution: Organismo Especializado para las Contrataciones Públicas Eficientes (OECE),
via the Open Contracting Partnership Data Registry. Check the publication page for the current
licence terms before redistributing data.

## Design

```
OCDS files (.json / .jsonl / .gz)
        │  ingest.py  (streaming unwrap of release/record packages, idempotent upsert)
        ▼
SQLite: processes · parties · process_parties · awards · award_suppliers · contracts · ingest_runs
        │
        ├── stats.py      descriptive stats + missing-field rates
        └── red_flags.py  single_bidder · award_near_reference   (plain SQL, unit-tested)
```

- **Schema:** [`src/vigia/schema.sql`](src/vigia/schema.sql), portable SQL so it can move to Postgres.
- **Indicators:**
  - `single_bidder`: a competitive procedure (not `direct`/`limited`) awarded with exactly one tenderer.
  - `award_near_reference`: an award at ≥ 98% of the reference value (configurable), same currency only.
- **Tests:** synthetic fixtures in `tests/fixtures/` cover the edge cases seen in OCDS data
  (missing `ocid`, missing values, cancelled awards, currency mismatches, invalid JSON lines,
  the same process appearing in two files). Every expected number is hand-checked.

## Stack

Python 3.12+, SQLite, pytest, ruff, GitHub Actions. Planned: LangGraph, Claude (Haiku by default,
Sonnet for hard analysis and as eval judge), LangSmith, FastAPI, Docker.

## License

MIT

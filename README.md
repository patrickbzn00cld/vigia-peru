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
| 1 | OCDS ingestion pipeline, stats, deterministic risk indicators, CI | ✅ done ([criteria](docs/milestone-1.md)) |
| 2 | MCP server `mcp-ocds-peru` (7 tools), LangGraph agent with a verification node, SQL-verified eval set + CI eval gate | ✅ done, offline-tested ([criteria](docs/milestone-2.md)) |
| 3 | Real OECE data (3-6 months), eval set rebuilt from ~100 real traces, baseline metrics | next |
| 4 | Eval-driven improvements (before/after accuracy, cost, latency) | planned |
| 5 | Deployment (FastAPI + Docker), bilingual UI, cost and latency dashboard, PyPI + MCP Registry | planned |

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest                      # 93 tests, coverage gate 90%, no API key needed

# Build a demo database from the bundled synthetic fixtures
python -c "from vigia.demo import build_fixture_db; build_fixture_db('data/demo.db')"
vigia --db data/demo.db stats
vigia --db data/demo.db flags

# Ask the agent (needs an Anthropic API key)
export ANTHROPIC_API_KEY=...
vigia --db data/demo.db ask "Which processes show apparent contract splitting?"
```

Example output of `vigia flags` (excerpt):

```json
[
  {"indicator": "single_bidder", "ocid": "ocds-test-0001", "buyer_id": "PE-RUC-20000000001",
   "detail": "1 tenderer in a 'open' procedure"},
  {"indicator": "apparent_splitting", "ocid": "ocds-test-0101", "buyer_id": "PE-RUC-20000000001",
   "detail": "supplier PE-RUC-20100000002: 3 awards under 44,000 PEN within 30 days add up to 60,000.00 PEN"}
]
```

## MCP server

`vigia-mcp` serves 7 read-only tools over stdio: `find_parties`, `search_processes`,
`get_process`, `supplier_profile`, `buyer_profile`, `red_flag_scan`, `dataset_summary`.
Inputs are validated, page size is capped at 100 and the database is opened read-only.

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "ocds-peru": {
      "command": "/path/to/.venv/bin/vigia-mcp",
      "env": {"VIGIA_DB": "/path/to/vigia-peru/data/vigia.db"}
    }
  }
}
```

Claude Code: `claude mcp add ocds-peru --env VIGIA_DB=$PWD/data/vigia.db -- vigia-mcp`

## Agent and evals

```
question -> router (Haiku) --out of scope--> polite refusal
               |
               v
            analyst (Haiku) <-> tools        (max 6 tool rounds)
               |
               v
            verification (plain Python): every number and ocid in the draft must
            appear in a tool result; one retry with feedback, else flagged "unverified"
```

`vigia-eval` runs the agent on [`evals/dataset.jsonl`](evals/dataset.jsonl) (24 ES/EN questions;
ground truth computed from the database at run time) and scores four binary checks:
`correct`, `citations_valid`, `verified`, `neutral_language`, plus cost per query and latency.
In CI the `evals` job fails the PR below 80% accuracy once the `ANTHROPIC_API_KEY` secret is set.

| Metric | Baseline (Haiku 5.5) |
|--------|----------------------|
| accuracy | not measured yet (needs API key) |
| cost / query | not measured yet |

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
        ├── red_flags.py  single_bidder · award_near_reference · apparent_splitting
        └── tools.py      typed, validated, paginated query layer
                ├── mcp_server.py   MCP server (stdio) for Claude Desktop / Claude Code
                └── agent.py        LangGraph agent + verification node ── evals.py
```

- **Schema:** [`src/vigia/schema.sql`](src/vigia/schema.sql), portable SQL so it can move to Postgres.
- **Indicators** (deterministic; the LLM explains them but never invents them):
  - `single_bidder`: a competitive procedure (not `direct`/`limited`) awarded with exactly one tenderer.
  - `award_near_reference`: in a competitive procedure, an award at ≥ 98% of the reference value
    (configurable), same currency only.
  - `apparent_splitting`: same buyer and supplier, 3+ awards each under 8 UIT (S/ 44,000 in 2026)
    that add up to more than 8 UIT within 30 days.
- **Tests:** synthetic fixtures in `tests/fixtures/` cover the edge cases seen in OCDS data
  (missing `ocid`, missing values, cancelled awards, currency mismatches, invalid JSON lines,
  the same process appearing in two files). Every expected number is hand-checked.

## Stack

Python 3.12+, SQLite, MCP Python SDK, LangGraph + langchain-anthropic (Claude Haiku 5.5 by
default), pytest, ruff, GitHub Actions. Planned: LangSmith tracing, Sonnet as eval judge,
FastAPI, Docker, Postgres.

## License

MIT

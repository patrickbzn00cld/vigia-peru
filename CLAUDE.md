# Vigía

AI agent that audits Peruvian public procurement (OECE/SEACE, OCDS standard) and answers
questions with verified figures and citations to real OCDS ids.

## Stack
Python 3.12+, SQLite now (Postgres later), pytest, ruff. LangGraph + Anthropic API from week 5.

## Layout
- `src/vigia/ingest.py`: OCDS files -> normalized tables (`schema.sql`). Idempotent by `ocid`.
- `src/vigia/stats.py`: descriptive stats and missing-field rates.
- `src/vigia/red_flags.py`: deterministic risk indicators (plain SQL).
- `tests/fixtures/`: small synthetic OCDS files. Every expected number in tests is hand-checked.

## Rules
- Every change ships with tests; `ruff check . && ruff format --check . && pytest` must pass.
- Coverage gate: 90%.
- Findings are "risk indicators", never accusations. The LLM never invents indicators.
- Never commit `.env`, keys or downloaded data (`data/` is git-ignored).
- Code, README and commits in English.

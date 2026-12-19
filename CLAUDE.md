# Vigía

AI agent that audits Peruvian public procurement (OECE/SEACE, OCDS standard) and answers
questions with verified figures and citations to real OCDS ids.

## Stack
Python 3.12+, SQLite now (Postgres later), pytest, ruff. MCP Python SDK 2.x, LangGraph, langchain-anthropic (Claude Haiku 5.5 by default).

## Layout
- `src/vigia/ingest.py`: OCDS files -> normalized tables (`schema.sql`). Idempotent by `ocid`.
- `src/vigia/stats.py`: descriptive stats and missing-field rates.
- `src/vigia/red_flags.py`: deterministic risk indicators (single_bidder, award_near_reference,
  apparent_splitting).
- `src/vigia/tools.py`: the one query layer, shared by `mcp_server.py` and `agent.py`.
- `src/vigia/agent.py`: LangGraph agent with a deterministic verification node.
- `src/vigia/evals.py` + `evals/dataset.jsonl`: SQL-verified eval set and binary evaluators.
- `tests/fixtures/`: small synthetic OCDS files. Every expected number in tests is hand-checked.

## Rules
- Every change ships with tests; `ruff check . && ruff format --check . && pytest` must pass.
- Coverage gate: 90%. Tests never call the real API: use `tests/scripted_model.py`.
- New tool? Add it to `tools.py`, `mcp_server.py` and `agent.TOOL_SPECS` (a test checks they match).
- Findings are "risk indicators", never accusations. The LLM never invents indicators.
- Never commit `.env`, keys or downloaded data (`data/` is git-ignored).
- Code, README and commits in English.

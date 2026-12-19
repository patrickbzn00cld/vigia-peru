# Milestone 2: MCP server, verifying agent and eval harness

Covers weeks 3-8 of the plan in a first, offline-testable form. Everything below runs in
CI without an API key; the live eval job runs as soon as the `ANTHROPIC_API_KEY` repository
secret exists.

## Acceptance criteria

| # | Criterion | How it is verified |
|---|-----------|--------------------|
| 1 | Third risk indicator `apparent_splitting`: same buyer + supplier, >= 3 awards under 8 UIT (S/ 44,000 in 2026) adding up to more than 8 UIT within 30 days; all parameters configurable | `tests/test_red_flags.py::test_apparent_splitting*` |
| 2 | `award_near_reference` ignores direct awards (their reference value is usually the agreed price) | `test_award_near_reference_default_threshold` |
| 3 | One typed query layer (`tools.py`) with input validation, page size cap (100), pagination and user-safe errors | `tests/test_tools.py` |
| 4 | MCP server `mcp-ocds-peru` exposes 7 read-only tools with JSON schemas, over stdio, on a read-only database connection | `tests/test_mcp_server.py` (in-process MCP client) + stdio smoke test |
| 5 | Invalid MCP calls return MCP errors, not crashes | `test_invalid_calls_return_errors` |
| 6 | LangGraph agent: router -> analyst <-> tools -> verification -> answer, with a bounded number of tool rounds | `tests/test_agent.py` (scripted model, no API key) |
| 7 | Verification node: every number and ocid in the answer must appear in the tool results; one retry with feedback; otherwise the answer is returned **flagged as unverified** | `test_hallucinated_figure_triggers_retry_then_fixes`, `test_unfixable_answer_is_flagged_not_hidden` |
| 8 | Out-of-scope questions (incl. requests to accuse someone) are refused without calling tools | `test_out_of_scope_is_refused_without_tools` |
| 9 | Token usage and cost per query are reported (Haiku 5.5: US$0.10 / US$0.50 per M tokens) | `test_happy_path_verified_with_citations` |
| 10 | Eval dataset of 24 questions (ES/EN) whose answers are computed from the database at run time | `tests/test_evals.py::test_every_ground_truth_is_computable` |
| 11 | Binary evaluators: correct, citations_valid, verified, neutral_language; runner reports pass rate, cost/query, latency | `tests/test_evals.py` |
| 12 | CI eval gate: PR fails if accuracy < 80% (when the API key secret is configured) | `.github/workflows/ci.yml` job `evals` |

## Status at the time of the milestone

- 93 tests, 99.9% coverage, lint clean.
- Not yet measured: real accuracy, cost and latency of the agent. They need an Anthropic API
  key (`ANTHROPIC_API_KEY` secret) and, to be meaningful, real OECE data.

## Known limitations

- The eval dataset runs on synthetic fixtures. It proves the harness, not the agent's quality
  on real data. Next: rebuild it on 3-6 real months, with 60-100 questions taken from error
  analysis of real traces (Hamel Husain / Shreya Shankar method).
- The verification node checks that figures *exist* in tool results, not that they answer
  the question. Semantic correctness is what the eval `correct` check measures.
- The agent calls the query layer in-process; the MCP server exposes the same functions to
  external clients (Claude Desktop, Claude Code).

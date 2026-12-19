# Prior art and how Vigía compares

Checked in December 2026. Sources at the end.

| Project | What it does | What Vigía does differently | What Vigía still lacks |
|---|---|---|---|
| **Cardinal** (Open Contracting Partnership) | Open-source library/CLI for OCDS red flags: data coverage report, data preparation, 10 indicators (8 more planned), used in the Dominican Republic and Ecuador | Natural-language questions, answers with verified figures and ocid citations, MCP server | Only 3 indicators; no coverage/preparation step. Next: align indicator names with Cardinal's codes and add the ones Peru's data supports |
| **FUNES** (Ojo Público, Peru) | Corruption-risk score for companies/entities from 20+ weighted indicators (Fazekas methodology), 245,000+ contracts, cross-checked with campaign donations, supplier registry and the official gazette | Open source, reproducible, evals in CI, no accusatory scoring of people | Scale (real data), cross-referencing other sources, a documented methodology for weighting indicators |
| **OECE dashboard** (official, June 2026) | Interactive dashboards over SEACE: trends, categories, entities, regions | Question answering, process-level risk indicators, citations | A UI at all (planned for milestone 5) |
| **Procurement MCP servers** (Colombia SECOP, USASpending, simap.ch, vergabe-mcp for German OCDS) | Let assistants search tenders/awards | Risk indicators, verification node, eval harness, tests published with the code | Being published (PyPI, MCP Registry), real data behind it |

## Gaps to close, in priority order

1. **Real OECE data.** Everything so far runs on synthetic fixtures. Load 3-6 months, write
   `docs/data-notes.md` (missing fields, odd values, how `numberOfTenderers` and `tenderers`
   are actually filled in Peru's feed) and fix the schema where reality differs.
2. **Baseline metrics.** Add the `ANTHROPIC_API_KEY` secret, run `vigia-eval`, turn on LangSmith
   tracing, and do error analysis on ~100 real traces to rebuild the eval set (60-100 questions).
   Validate an LLM judge against human labels only where binary checks are not enough.
3. **Indicators at scale.** `get_process` and `supplier_profile` recompute all indicators on each
   call; on real volumes, materialize them into a `risk_flags` table at ingest time.
4. **More indicators**, chosen by data coverage (a Cardinal-style coverage report first).
5. **Deployment**: FastAPI + Docker, minimal bilingual UI, usage limit and monthly spend cap.
6. **Publishing**: `mcp-ocds-peru` on PyPI and the MCP Registry.
7. **Portfolio polish**: demo GIF, architecture diagram, results table (before/after), post.

## Sources

- https://www.open-contracting.org/2024/06/12/cardinal-an-open-source-library-to-calculate-public-procurement-red-flags/
- https://www.open-contracting.org/?p=10732 (FUNES)
- https://caretas.pe/economia/estado-abre-sus-compras-al-escrutinio-publico-oece-lanza-plataforma-para-monitorear-las-contrataciones-en-todo-el-pais/
- https://glama.ai/mcp/servers/qune-tech/ocds-mcp
- https://ai.g2.com/marketplace/tools/secop-mcp-server
- https://pypi.org/project/usaspending-gov-mcp/0.2.3/
- https://pypi.org/project/swiss-procurement-mcp
- UIT 2026 = S/ 5,500: https://lpderecho.pe/valor-uit-2026-decreto-supremo-301-2025-ef/

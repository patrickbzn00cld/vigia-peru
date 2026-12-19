# Milestone 1: OCDS ingestion + deterministic risk indicators

Covers weeks 1-2 of the plan (ingestion and exploration) and a head start on the
red-flag indicators that the MCP server will expose in weeks 3-4.

## Acceptance criteria (all verified automatically in CI)

| # | Criterion | How it is verified |
|---|-----------|--------------------|
| 1 | Reads the three OCDS shapes: release package, record package (`compiledRelease`), JSON Lines; plain or `.gz` | `tests/test_ingest.py::test_iter_*` |
| 2 | Normalizes into `processes`, `parties`, `process_parties`, `awards`, `award_suppliers`, `contracts` | `test_normalized_tables`, `test_roles_are_linked` |
| 3 | Re-running the pipeline on the same files gives the same row counts (idempotent) | `test_reingest_is_idempotent` |
| 4 | A newer version of a process replaces the old one with no duplicates | `test_later_file_replaces_process` |
| 5 | Bad input never crashes the load: missing `ocid`, invalid JSON lines and non-numeric amounts are counted and logged in `ingest_runs` | `test_ingest_report_counts_and_skip_reasons`, `test_bad_amounts_are_stored_as_null`, `test_cli_end_to_end` |
| 6 | Stats: processes, buyers, suppliers, awarded amount per currency, breakdowns by method/category, top suppliers, missing-field rates | `tests/test_stats.py` (all numbers hand-checked) |
| 7 | Indicator `single_bidder`: competitive process awarded with 1 tenderer (excludes direct awards and cancelled awards) | `test_single_bidder` |
| 8 | Indicator `award_near_reference`: award >= 98% of the reference value, same currency only, configurable threshold | `test_award_near_reference_*` |
| 9 | Indicator wording is neutral (no "fraud"/"corruption") | `test_flag_wording_is_neutral` |
| 10 | Lint clean, >= 90% coverage, Python 3.12 and 3.13 | `.github/workflows/ci.yml` |

## Result at the time of the milestone

- 28 tests passing, 100% line coverage.
- CLI: `vigia ingest | stats | flags`, JSON output.

## Not done yet (next steps)

1. Run the pipeline on 3-6 real months of OECE data and record the stats in `docs/data-notes.md`
   (data quality, missing fields, odd values). Synthetic fixtures prove the code; only real
   data proves the schema is right.
2. Third indicator: apparent contract splitting (same buyer + supplier, several awards just
   under a threshold within a short window).
3. Move from SQLite to Postgres if the real volume needs it.

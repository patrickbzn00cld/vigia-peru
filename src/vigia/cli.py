"""Command-line interface: ``vigia ingest | stats | flags``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence

from vigia import red_flags
from vigia.db import connect
from vigia.ingest import ingest_files
from vigia.stats import summary

DEFAULT_DB = "data/vigia.db"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="vigia", description=__doc__)
    parser.add_argument("--db", default=DEFAULT_DB, help=f"SQLite path (default: {DEFAULT_DB})")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ingest = sub.add_parser("ingest", help="load OCDS files (.json, .jsonl, .gz)")
    p_ingest.add_argument("files", nargs="+")

    p_stats = sub.add_parser("stats", help="descriptive statistics and missing-field rates")
    p_stats.add_argument("--top", type=int, default=5, help="number of top suppliers")

    p_flags = sub.add_parser("flags", help="deterministic risk indicators")
    p_flags.add_argument(
        "--indicator", action="append", choices=sorted(red_flags.INDICATORS), default=None
    )
    p_ask = sub.add_parser("ask", help="ask the agent a question (needs ANTHROPIC_API_KEY)")
    p_ask.add_argument("question")
    p_ask.add_argument("--model", default=None, help="Claude model id (default: Haiku)")
    return parser


def _ask(db: str, question: str, model_name: str | None) -> dict:  # pragma: no cover
    from vigia.agent import DEFAULT_MODEL, ask, build_default_model
    from vigia.db import connect_readonly

    name = model_name or DEFAULT_MODEL
    conn = connect_readonly(db)
    try:
        return ask(conn, question, build_default_model(name), model_name=name)
    finally:
        conn.close()


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.command == "ask":  # pragma: no cover - calls the Anthropic API
        out = _ask(args.db, args.question, args.model)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0 if out.get("verified") else 2
    conn = connect(args.db)
    try:
        if args.command == "ingest":
            reports = ingest_files(conn, args.files)
            out = [
                {
                    "file": r.source_file,
                    "seen": r.releases_seen,
                    "loaded": r.releases_loaded,
                    "skipped": dict(r.skip_reasons),
                }
                for r in reports
            ]
        elif args.command == "stats":
            out = summary(conn, top_n=args.top)
        else:
            out = [f.to_dict() for f in red_flags.scan(conn, args.indicator)]
    finally:
        conn.close()
    json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

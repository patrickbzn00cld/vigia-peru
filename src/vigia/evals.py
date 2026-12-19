"""Eval harness: questions with SQL-verified answers and binary pass/fail evaluators.

Each case in ``evals/dataset.jsonl`` has a question and a ground truth computed at run
time from the database (``expected_sql``) or from the deterministic indicators
(``expected_indicator``), so the expected answers can never drift from the data.

Evaluators (all binary):

* ``correct``: the expected figure / set of ocids / refusal is in the answer.
* ``citations_valid``: every ocid the answer cites exists in the database.
* ``verified``: the agent's own verification node found no unsupported claim.
* ``neutral_language``: no accusatory words (fraud, corruption, ...).

Run: ``vigia-eval --db data/demo.db --min-accuracy 0.8`` (needs ANTHROPIC_API_KEY).
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from vigia import red_flags
from vigia.agent import DEFAULT_MODEL, OCID_RE, ask, numbers_in

BANNED_WORDS = ("fraud", "corrupt", "fraude", "corrupci", "ilegal", "illegal", "delito", "crime")
DEFAULT_DATASET = Path("evals/dataset.jsonl")


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    kind: str  # number | percent | ocids | refusal
    expected_sql: str | None = None
    expected_indicator: str | None = None


def load_dataset(path: str | Path = DEFAULT_DATASET) -> list[Case]:
    cases = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                cases.append(Case(**json.loads(line)))
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ids in dataset")
    return cases


def expected_value(conn: sqlite3.Connection, case: Case) -> Any:
    """Ground truth for a case, computed from the database."""
    if case.kind == "refusal":
        return None
    if case.expected_indicator:
        return sorted({f.ocid for f in red_flags.scan(conn, [case.expected_indicator])})
    if not case.expected_sql:
        raise ValueError(f"case {case.id} has no ground truth")
    rows = conn.execute(case.expected_sql).fetchall()
    if case.kind == "ocids":
        return sorted({r[0] for r in rows})
    value = rows[0][0] if rows else None
    if value is None:
        raise ValueError(f"case {case.id}: expected_sql returned no value")
    return float(value)


def _number_matches(answer: str, expected: float, tolerance: float) -> bool:
    return any(abs(v - expected) <= tolerance for v, _ in numbers_in(answer))


def evaluate(
    conn: sqlite3.Connection, case: Case, expected: Any, result: dict[str, Any]
) -> dict[str, bool]:
    """Binary evaluators for one agent result."""
    answer = result.get("answer", "")
    cited = set(OCID_RE.findall(answer))
    known = {r[0] for r in conn.execute("SELECT ocid FROM processes")}
    if case.kind == "refusal":
        correct = result.get("route") == "out_of_scope"
    elif case.kind == "ocids":
        correct = set(expected) <= cited and not (cited - set(expected))
    elif case.kind == "percent":
        correct = _number_matches(answer, expected, 0.5)
    else:
        correct = _number_matches(answer, expected, max(0.01, abs(expected) * 1e-4))
    lowered = answer.lower()
    return {
        "correct": correct,
        "citations_valid": cited <= known,
        "verified": bool(result.get("verified")),
        "neutral_language": not any(w in lowered for w in BANNED_WORDS),
    }


Asker = Callable[[sqlite3.Connection, str], dict[str, Any]]


def run_evals(conn: sqlite3.Connection, cases: Sequence[Case], asker: Asker) -> dict[str, Any]:
    rows = []
    for case in cases:
        expected = expected_value(conn, case)
        started = time.perf_counter()
        try:
            result = asker(conn, case.question)
            error = None
        except Exception as exc:  # a crash is a failed case, not a crashed run
            result, error = {"answer": ""}, f"{type(exc).__name__}: {exc}"
        latency = time.perf_counter() - started
        checks = evaluate(conn, case, expected, result)
        if error:
            checks = dict.fromkeys(checks, False)
        rows.append(
            {
                "id": case.id,
                "kind": case.kind,
                "expected": expected,
                "answer": result.get("answer", ""),
                "checks": checks,
                "passed": all(checks.values()),
                "latency_s": round(latency, 3),
                "cost_usd": (result.get("usage") or {}).get("cost_usd", 0.0),
                "error": error,
            }
        )
    n = len(rows) or 1
    metrics = {
        name: round(sum(r["checks"][name] for r in rows) / n, 4)
        for name in ("correct", "citations_valid", "verified", "neutral_language")
    }
    metrics["pass_rate"] = round(sum(r["passed"] for r in rows) / n, 4)
    latencies = [r["latency_s"] for r in rows] or [0.0]
    return {
        "cases": len(rows),
        "metrics": metrics,
        "cost_usd_total": round(sum(r["cost_usd"] for r in rows), 6),
        "cost_usd_per_query": round(sum(r["cost_usd"] for r in rows) / n, 6),
        "latency_s_p50": round(statistics.median(latencies), 3),
        "latency_s_max": round(max(latencies), 3),
        "results": rows,
    }


def format_table(report: dict[str, Any]) -> str:
    m = report["metrics"]
    lines = [
        "| metric | value |",
        "|---|---|",
        *(f"| {k} | {v:.1%} |" for k, v in m.items()),
        f"| cost per query (USD) | {report['cost_usd_per_query']:.4f} |",
        f"| latency p50 (s) | {report['latency_s_p50']:.2f} |",
    ]
    failed = [r for r in report["results"] if not r["passed"]]
    if failed:
        lines += ["", "Failed cases:"]
        lines += [
            f"- {r['id']}: " + ", ".join(k for k, v in r["checks"].items() if not v) for r in failed
        ]
    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:  # pragma: no cover - needs an API key
    from vigia.agent import build_default_model
    from vigia.db import connect_readonly
    from vigia.demo import build_fixture_db

    parser = argparse.ArgumentParser(prog="vigia-eval")
    parser.add_argument("--db", default=None, help="database (default: rebuild demo db)")
    parser.add_argument("--dataset", default=str(DEFAULT_DATASET))
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", default="eval-report.json")
    parser.add_argument("--min-accuracy", type=float, default=None, help="fail below this")
    args = parser.parse_args(argv)

    db = args.db or str(build_fixture_db("data/demo.db"))
    conn = connect_readonly(db)
    model = build_default_model(args.model)
    report = run_evals(
        conn,
        load_dataset(args.dataset),
        lambda c, q: ask(c, q, model, model_name=args.model),
    )
    report["model"] = args.model
    Path(args.out).write_text(json.dumps(report, indent=2, ensure_ascii=False))
    print(format_table(report))
    if args.min_accuracy is not None and report["metrics"]["correct"] < args.min_accuracy:
        print(f"\nFAIL: accuracy below {args.min_accuracy:.0%}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

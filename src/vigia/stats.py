"""Descriptive statistics and data-quality checks over the loaded database."""

from __future__ import annotations

import sqlite3
from typing import Any


def _scalar(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> Any:
    return conn.execute(sql, params).fetchone()[0]


def summary(conn: sqlite3.Connection, top_n: int = 5) -> dict[str, Any]:
    """Return headline numbers, breakdowns and missing-field rates."""
    n_processes = _scalar(conn, "SELECT COUNT(*) FROM processes")

    def missing_rate(column: str) -> float:
        if not n_processes:
            return 0.0
        missing = _scalar(conn, f"SELECT COUNT(*) FROM processes WHERE {column} IS NULL")
        return round(missing / n_processes, 4)

    awarded_by_currency = {
        row["currency"] or "UNKNOWN": round(row["total"], 2)
        for row in conn.execute(
            "SELECT currency, SUM(amount) AS total FROM awards"
            " WHERE amount IS NOT NULL GROUP BY currency ORDER BY currency"
        )
    }
    by_method = {
        row["m"] or "UNKNOWN": row["n"]
        for row in conn.execute(
            "SELECT procurement_method AS m, COUNT(*) AS n FROM processes"
            " GROUP BY m ORDER BY n DESC"
        )
    }
    by_category = {
        row["c"] or "UNKNOWN": row["n"]
        for row in conn.execute(
            "SELECT main_category AS c, COUNT(*) AS n FROM processes GROUP BY c ORDER BY n DESC"
        )
    }
    top_suppliers = [
        {
            "party_id": row["party_id"],
            "name": row["name"],
            "awards": row["n_awards"],
            "total_amount": round(row["total"] or 0, 2),
            "currency": row["currency"],
        }
        for row in conn.execute(
            """
            SELECT s.party_id, p.name, a.currency, COUNT(*) AS n_awards, SUM(a.amount) AS total
            FROM award_suppliers s
            JOIN awards a ON a.ocid = s.ocid AND a.award_id = s.award_id
            JOIN parties p ON p.party_id = s.party_id
            GROUP BY s.party_id, a.currency
            ORDER BY total DESC, n_awards DESC, s.party_id
            LIMIT ?
            """,
            (top_n,),
        )
    ]
    return {
        "processes": n_processes,
        "buyers": _scalar(
            conn, "SELECT COUNT(DISTINCT buyer_id) FROM processes WHERE buyer_id IS NOT NULL"
        ),
        "suppliers": _scalar(conn, "SELECT COUNT(DISTINCT party_id) FROM award_suppliers"),
        "awards": _scalar(conn, "SELECT COUNT(*) FROM awards"),
        "contracts": _scalar(conn, "SELECT COUNT(*) FROM contracts"),
        "awarded_amount_by_currency": awarded_by_currency,
        "processes_by_method": by_method,
        "processes_by_category": by_category,
        "top_suppliers": top_suppliers,
        "missing_rate": {
            "buyer_id": missing_rate("buyer_id"),
            "tender_value": missing_rate("tender_value"),
            "number_of_tenderers": missing_rate("number_of_tenderers"),
            "procurement_method": missing_rate("procurement_method"),
        },
    }

"""Deterministic risk indicators ("red flags") computed with plain SQL.

These are *risk indicators*, not accusations: each one only says that a
process matches a pattern that the procurement-integrity literature associates
with higher risk and deserves a human look. The LLM layer (later milestones)
may explain and prioritise them, but never invents them.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass

# Methods where a single bid is expected and therefore not informative.
NON_COMPETITIVE_METHODS = ("direct", "limited")


@dataclass(frozen=True)
class Flag:
    indicator: str
    ocid: str
    buyer_id: str | None
    detail: str

    def to_dict(self) -> dict[str, str | None]:
        return asdict(self)


def single_bidder(conn: sqlite3.Connection) -> list[Flag]:
    """Competitive processes that were awarded with exactly one tenderer."""
    placeholders = ",".join("?" for _ in NON_COMPETITIVE_METHODS)
    rows = conn.execute(
        f"""
        SELECT p.ocid, p.buyer_id, p.procurement_method
        FROM processes p
        WHERE p.number_of_tenderers = 1
          AND COALESCE(p.procurement_method, '') NOT IN ({placeholders})
          AND EXISTS (SELECT 1 FROM awards a WHERE a.ocid = p.ocid
                      AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful'))
        ORDER BY p.ocid
        """,
        NON_COMPETITIVE_METHODS,
    ).fetchall()
    return [
        Flag(
            "single_bidder",
            r["ocid"],
            r["buyer_id"],
            f"1 tenderer in a '{r['procurement_method'] or 'unknown'}' procedure",
        )
        for r in rows
    ]


def award_near_reference(conn: sqlite3.Connection, threshold: float = 0.98) -> list[Flag]:
    """Awards whose amount is at least ``threshold`` of the reference (tender) value.

    Only same-currency comparisons with a positive reference value are considered,
    and awards above the reference value are excluded (those are a different signal).
    """
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    rows = conn.execute(
        """
        SELECT p.ocid, p.buyer_id, a.award_id, a.amount, p.tender_value,
               a.amount / p.tender_value AS ratio
        FROM awards a
        JOIN processes p ON p.ocid = a.ocid
        WHERE p.tender_value > 0
          AND a.amount IS NOT NULL
          AND COALESCE(a.currency, '') = COALESCE(p.tender_currency, '')
          AND a.amount / p.tender_value >= ?
          AND a.amount <= p.tender_value
          AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful')
        ORDER BY p.ocid, a.award_id
        """,
        (threshold,),
    ).fetchall()
    return [
        Flag(
            "award_near_reference",
            r["ocid"],
            r["buyer_id"],
            f"award {r['award_id']} = {r['ratio']:.2%} of reference value",
        )
        for r in rows
    ]


INDICATORS = {
    "single_bidder": single_bidder,
    "award_near_reference": award_near_reference,
}


def scan(conn: sqlite3.Connection, indicators: list[str] | None = None) -> list[Flag]:
    """Run the selected indicators (all by default)."""
    names = indicators or list(INDICATORS)
    unknown = sorted(set(names) - set(INDICATORS))
    if unknown:
        raise ValueError(f"unknown indicator(s): {', '.join(unknown)}")
    flags: list[Flag] = []
    for name in names:
        flags.extend(INDICATORS[name](conn))
    return flags

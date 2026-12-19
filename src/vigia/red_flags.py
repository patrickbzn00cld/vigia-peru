"""Deterministic risk indicators ("red flags") computed with plain SQL.

These are *risk indicators*, not accusations: each one only says that a
process matches a pattern that the procurement-integrity literature associates
with higher risk and deserves a human look. The LLM layer (later milestones)
may explain and prioritise them, but never invents them.
"""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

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

    Only competitive procedures are considered (in direct awards the reference value is
    usually set to the agreed price, so the ratio carries no signal). Only same-currency
    comparisons with a positive reference value count, and awards above the reference
    value are excluded (those are a different signal).
    """
    if not 0 < threshold <= 1:
        raise ValueError("threshold must be in (0, 1]")
    placeholders = ",".join("?" for _ in NON_COMPETITIVE_METHODS)
    rows = conn.execute(
        f"""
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
          AND COALESCE(p.procurement_method, '') NOT IN ({placeholders})
        ORDER BY p.ocid, a.award_id
        """,
        (threshold, *NON_COMPETITIVE_METHODS),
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


# 8 UIT: ceiling for "contratos menores" (minor purchases outside the competitive procedures).
# UIT 2026 = S/ 5,500 (D.S. 301-2025-EF). Update yearly; always overridable per call.
UIT_2026 = 5500.0
SPLITTING_CEILING_PEN = 8 * UIT_2026


def _parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def apparent_splitting(
    conn: sqlite3.Connection,
    ceiling: float = SPLITTING_CEILING_PEN,
    window_days: int = 30,
    min_awards: int = 3,
    currency: str = "PEN",
) -> list[Flag]:
    """Same buyer + same supplier: several awards, each under ``ceiling``, that together
    exceed it within ``window_days``. A pattern consistent with splitting a purchase to
    stay below the threshold of a competitive procedure."""
    if ceiling <= 0 or window_days <= 0 or min_awards < 2:
        raise ValueError("ceiling and window_days must be > 0 and min_awards >= 2")
    rows = conn.execute(
        """
        SELECT p.buyer_id, s.party_id AS supplier_id, a.ocid, a.award_id, a.amount, a.award_date
        FROM awards a
        JOIN processes p ON p.ocid = a.ocid
        JOIN award_suppliers s ON s.ocid = a.ocid AND s.award_id = a.award_id
        WHERE p.buyer_id IS NOT NULL
          AND a.amount IS NOT NULL AND a.amount > 0 AND a.amount < ?
          AND a.currency = ?
          AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful')
        ORDER BY p.buyer_id, s.party_id, a.award_date, a.ocid
        """,
        (ceiling, currency),
    ).fetchall()

    groups: dict[tuple[str, str], list[tuple[datetime, sqlite3.Row]]] = {}
    for r in rows:
        when = _parse_date(r["award_date"])
        if when is not None:
            groups.setdefault((r["buyer_id"], r["supplier_id"]), []).append((when, r))

    flags: list[Flag] = []
    window = timedelta(days=window_days)
    for (buyer_id, supplier_id), items in sorted(groups.items()):
        flagged: set[str] = set()
        best: tuple[int, float] | None = None
        start = 0
        for end in range(len(items)):
            while items[end][0] - items[start][0] > window:
                start += 1
            chunk = items[start : end + 1]
            total = sum(r["amount"] for _, r in chunk)
            if len(chunk) >= min_awards and total > ceiling:
                flagged.update(r["ocid"] for _, r in chunk)
                best = max(best or (0, 0.0), (len(chunk), total))
        if best:
            n, total = best
            for ocid in sorted(flagged):
                flags.append(
                    Flag(
                        "apparent_splitting",
                        ocid,
                        buyer_id,
                        f"supplier {supplier_id}: {n} awards under {ceiling:,.0f} {currency}"
                        f" within {window_days} days add up to {total:,.2f} {currency}",
                    )
                )
    return sorted(flags, key=lambda f: (f.ocid, f.detail))


INDICATORS = {
    "single_bidder": single_bidder,
    "award_near_reference": award_near_reference,
    "apparent_splitting": apparent_splitting,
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

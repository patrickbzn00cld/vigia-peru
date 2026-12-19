"""Typed, validated query tools over the Vigía database.

This is the single query layer shared by the MCP server (``vigia.mcp_server``) and the
agent (``vigia.agent``). Every function returns plain JSON-serializable dicts, validates
its inputs, and caps result sizes so a caller (human or LLM) cannot pull the whole table.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from vigia import red_flags
from vigia.stats import summary

DEFAULT_LIMIT = 20
MAX_LIMIT = 100
MAX_TEXT_LENGTH = 200


class ToolInputError(ValueError):
    """Raised when a tool receives invalid arguments. The message is safe to show to users."""


def _page(limit: int, offset: int) -> tuple[int, int]:
    if not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        raise ToolInputError(f"limit must be an integer between 1 and {MAX_LIMIT}")
    if not isinstance(offset, int) or offset < 0:
        raise ToolInputError("offset must be a non-negative integer")
    return limit, offset


def _require_id(name: str, value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolInputError(f"{name} is required")
    if len(value) > MAX_TEXT_LENGTH:
        raise ToolInputError(f"{name} is too long")
    return value.strip()


def _process_row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "ocid": row["ocid"],
        "title": row["title"],
        "buyer_id": row["buyer_id"],
        "buyer_name": row["buyer_name"],
        "procurement_method": row["procurement_method"],
        "main_category": row["main_category"],
        "tender_value": row["tender_value"],
        "tender_currency": row["tender_currency"],
        "number_of_tenderers": row["number_of_tenderers"],
        "date_published": row["date_published"],
    }


def search_processes(
    conn: sqlite3.Connection,
    *,
    text: str | None = None,
    buyer_id: str | None = None,
    supplier_id: str | None = None,
    procurement_method: str | None = None,
    main_category: str | None = None,
    min_tender_value: float | None = None,
    max_tender_value: float | None = None,
    single_bidder_only: bool = False,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Filter contracting processes. Returns ``{total, items, next_offset}``."""
    limit, offset = _page(limit, offset)
    where: list[str] = []
    params: list[Any] = []
    if text:
        if len(text) > MAX_TEXT_LENGTH:
            raise ToolInputError("text is too long")
        where.append("p.title LIKE ?")
        params.append(f"%{text}%")
    if buyer_id:
        where.append("p.buyer_id = ?")
        params.append(buyer_id)
    if supplier_id:
        where.append(
            "EXISTS (SELECT 1 FROM award_suppliers s WHERE s.ocid = p.ocid AND s.party_id = ?)"
        )
        params.append(supplier_id)
    if procurement_method:
        where.append("p.procurement_method = ?")
        params.append(procurement_method)
    if main_category:
        where.append("p.main_category = ?")
        params.append(main_category)
    if min_tender_value is not None and max_tender_value is not None:
        if min_tender_value > max_tender_value:
            raise ToolInputError("min_tender_value cannot be greater than max_tender_value")
    if min_tender_value is not None:
        where.append("p.tender_value >= ?")
        params.append(min_tender_value)
    if max_tender_value is not None:
        where.append("p.tender_value <= ?")
        params.append(max_tender_value)
    if single_bidder_only:
        where.append("p.number_of_tenderers = 1")
    clause = f"WHERE {' AND '.join(where)}" if where else ""

    total = conn.execute(f"SELECT COUNT(*) FROM processes p {clause}", params).fetchone()[0]
    rows = conn.execute(
        f"""
        SELECT p.*, b.name AS buyer_name
        FROM processes p LEFT JOIN parties b ON b.party_id = p.buyer_id
        {clause}
        ORDER BY p.date_published DESC, p.ocid
        LIMIT ? OFFSET ?
        """,
        [*params, limit, offset],
    ).fetchall()
    next_offset = offset + limit if offset + limit < total else None
    return {"total": total, "items": [_process_row(r) for r in rows], "next_offset": next_offset}


def find_parties(
    conn: sqlite3.Connection,
    name: str,
    *,
    role: str | None = None,
    limit: int = DEFAULT_LIMIT,
) -> dict[str, Any]:
    """Find buyers or suppliers by (partial, case-insensitive) name or RUC."""
    limit, _ = _page(limit, 0)
    name = _require_id("name", name)
    params: list[Any] = [f"%{name}%", f"%{name}%"]
    role_clause = ""
    if role:
        role_clause = (
            "AND EXISTS (SELECT 1 FROM process_parties pp"
            " WHERE pp.party_id = p.party_id AND pp.role = ?)"
        )
        params.append(role)
    rows = conn.execute(
        f"""
        SELECT p.party_id, p.name, p.identifier_id, p.region,
               (SELECT GROUP_CONCAT(DISTINCT role) FROM process_parties pp
                WHERE pp.party_id = p.party_id) AS roles
        FROM parties p
        WHERE (p.name LIKE ? OR p.identifier_id LIKE ?) {role_clause}
        ORDER BY p.name, p.party_id
        LIMIT ?
        """,
        [*params, limit],
    ).fetchall()
    return {
        "items": [
            {
                "party_id": r["party_id"],
                "name": r["name"],
                "identifier": r["identifier_id"],
                "region": r["region"],
                "roles": sorted((r["roles"] or "").split(",")) if r["roles"] else [],
            }
            for r in rows
        ]
    }


def get_process(conn: sqlite3.Connection, ocid: str) -> dict[str, Any]:
    """Full detail of one process: parties, awards with suppliers, contracts and risk flags."""
    ocid = _require_id("ocid", ocid)
    row = conn.execute(
        """
        SELECT p.*, b.name AS buyer_name
        FROM processes p LEFT JOIN parties b ON b.party_id = p.buyer_id
        WHERE p.ocid = ?
        """,
        (ocid,),
    ).fetchone()
    if row is None:
        raise ToolInputError(f"process not found: {ocid}")
    parties = [
        {"party_id": r["party_id"], "name": r["name"], "role": r["role"]}
        for r in conn.execute(
            """
            SELECT pp.party_id, pa.name, pp.role FROM process_parties pp
            JOIN parties pa ON pa.party_id = pp.party_id
            WHERE pp.ocid = ? ORDER BY pp.role, pp.party_id
            """,
            (ocid,),
        )
    ]
    awards = []
    for a in conn.execute(
        "SELECT * FROM awards WHERE ocid = ? ORDER BY award_id", (ocid,)
    ).fetchall():
        suppliers = [
            {"party_id": s["party_id"], "name": s["name"]}
            for s in conn.execute(
                """
                SELECT s.party_id, pa.name FROM award_suppliers s
                JOIN parties pa ON pa.party_id = s.party_id
                WHERE s.ocid = ? AND s.award_id = ? ORDER BY s.party_id
                """,
                (ocid, a["award_id"]),
            )
        ]
        awards.append(
            {
                "award_id": a["award_id"],
                "status": a["status"],
                "date": a["award_date"],
                "amount": a["amount"],
                "currency": a["currency"],
                "suppliers": suppliers,
            }
        )
    contracts = [
        {
            "contract_id": c["contract_id"],
            "award_id": c["award_id"],
            "status": c["status"],
            "date_signed": c["date_signed"],
            "amount": c["amount"],
            "currency": c["currency"],
        }
        for c in conn.execute(
            "SELECT * FROM contracts WHERE ocid = ? ORDER BY contract_id", (ocid,)
        )
    ]
    flags = [f.to_dict() for f in red_flags.scan(conn) if f.ocid == ocid]
    return {
        **_process_row(row),
        "status": row["status"],
        "parties": parties,
        "awards": awards,
        "contracts": contracts,
        "risk_indicators": flags,
    }


def supplier_profile(conn: sqlite3.Connection, party_id: str) -> dict[str, Any]:
    """Awards won by a supplier, broken down by buyer, plus risk-indicator counts."""
    party_id = _require_id("party_id", party_id)
    party = conn.execute("SELECT * FROM parties WHERE party_id = ?", (party_id,)).fetchone()
    if party is None:
        raise ToolInputError(f"party not found: {party_id}")
    totals = [
        {"currency": r["currency"], "awards": r["n"], "total_amount": round(r["total"] or 0, 2)}
        for r in conn.execute(
            """
            SELECT a.currency, COUNT(*) AS n, SUM(a.amount) AS total
            FROM award_suppliers s JOIN awards a ON a.ocid = s.ocid AND a.award_id = s.award_id
            WHERE s.party_id = ?
              AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful')
            GROUP BY a.currency ORDER BY a.currency
            """,
            (party_id,),
        )
    ]
    buyers = [
        {
            "buyer_id": r["buyer_id"],
            "buyer_name": r["buyer_name"],
            "awards": r["n"],
            "total_amount": round(r["total"] or 0, 2),
            "currency": r["currency"],
        }
        for r in conn.execute(
            """
            SELECT p.buyer_id, b.name AS buyer_name, a.currency, COUNT(*) AS n,
                   SUM(a.amount) AS total
            FROM award_suppliers s
            JOIN awards a ON a.ocid = s.ocid AND a.award_id = s.award_id
            JOIN processes p ON p.ocid = s.ocid
            LEFT JOIN parties b ON b.party_id = p.buyer_id
            WHERE s.party_id = ?
              AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful')
            GROUP BY p.buyer_id, a.currency
            ORDER BY total DESC, p.buyer_id
            """,
            (party_id,),
        )
    ]
    won = {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT ocid FROM award_suppliers WHERE party_id = ?", (party_id,)
        )
    }
    flag_counts: dict[str, int] = {}
    for f in red_flags.scan(conn):
        if f.ocid in won:
            flag_counts[f.indicator] = flag_counts.get(f.indicator, 0) + 1
    return {
        "party_id": party["party_id"],
        "name": party["name"],
        "identifier": party["identifier_id"],
        "region": party["region"],
        "processes_won": len(won),
        "totals_by_currency": totals,
        "buyers": buyers,
        "risk_indicator_counts": dict(sorted(flag_counts.items())),
    }


def buyer_profile(conn: sqlite3.Connection, buyer_id: str) -> dict[str, Any]:
    """How concentrated a buyer's awards are: share of the top supplier per currency."""
    buyer_id = _require_id("buyer_id", buyer_id)
    party = conn.execute("SELECT * FROM parties WHERE party_id = ?", (buyer_id,)).fetchone()
    n_processes = conn.execute(
        "SELECT COUNT(*) FROM processes WHERE buyer_id = ?", (buyer_id,)
    ).fetchone()[0]
    if party is None or n_processes == 0:
        raise ToolInputError(f"buyer not found: {buyer_id}")
    rows = conn.execute(
        """
        SELECT s.party_id, pa.name, a.currency, COUNT(*) AS n, SUM(a.amount) AS total
        FROM processes p
        JOIN awards a ON a.ocid = p.ocid
        JOIN award_suppliers s ON s.ocid = a.ocid AND s.award_id = a.award_id
        JOIN parties pa ON pa.party_id = s.party_id
        WHERE p.buyer_id = ? AND a.amount IS NOT NULL
          AND COALESCE(a.status, 'active') NOT IN ('cancelled', 'unsuccessful')
        GROUP BY s.party_id, a.currency
        ORDER BY a.currency, total DESC, s.party_id
        """,
        (buyer_id,),
    ).fetchall()
    by_currency: dict[str, dict[str, Any]] = {}
    for r in rows:
        cur = by_currency.setdefault(r["currency"], {"total_amount": 0.0, "suppliers": []})
        cur["total_amount"] += r["total"]
        cur["suppliers"].append(
            {"party_id": r["party_id"], "name": r["name"], "awards": r["n"], "amount": r["total"]}
        )
    for cur in by_currency.values():
        total = cur["total_amount"]
        for s in cur["suppliers"]:
            s["share"] = round(s["amount"] / total, 4) if total else 0.0
            s["amount"] = round(s["amount"], 2)
        cur["total_amount"] = round(total, 2)
        cur["top_supplier_share"] = cur["suppliers"][0]["share"] if cur["suppliers"] else 0.0
    return {
        "buyer_id": buyer_id,
        "name": party["name"],
        "processes": n_processes,
        "awards_by_currency": by_currency,
    }


def red_flag_scan(
    conn: sqlite3.Connection,
    *,
    indicators: list[str] | None = None,
    buyer_id: str | None = None,
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict[str, Any]:
    """Run deterministic risk indicators, optionally for one buyer, with pagination."""
    limit, offset = _page(limit, offset)
    try:
        flags = red_flags.scan(conn, indicators)
    except ValueError as exc:
        raise ToolInputError(str(exc)) from exc
    if buyer_id:
        flags = [f for f in flags if f.buyer_id == buyer_id]
    total = len(flags)
    page = flags[offset : offset + limit]
    return {
        "total": total,
        "items": [f.to_dict() for f in page],
        "next_offset": offset + limit if offset + limit < total else None,
        "note": "Risk indicators are signals for human review, not evidence of wrongdoing.",
    }


def dataset_summary(conn: sqlite3.Connection) -> dict[str, Any]:
    """Headline numbers of the loaded dataset (counts, amounts, missing-field rates)."""
    return summary(conn)


TOOLS = {
    "find_parties": find_parties,
    "search_processes": search_processes,
    "get_process": get_process,
    "supplier_profile": supplier_profile,
    "buyer_profile": buyer_profile,
    "red_flag_scan": red_flag_scan,
    "dataset_summary": dataset_summary,
}

"""Load OCDS data (Peru / OECE-SEACE) into the normalized SQLite schema.

Accepted inputs (optionally gzip-compressed, ``.gz``):

* a release package: ``{"releases": [...]}``
* a record package: ``{"records": [{"compiledRelease": {...}}, ...]}``
* JSON Lines where each line is a release, a record or one of the packages above
  (the format of the bulk downloads on data.open-contracting.org).

Loading is idempotent: a process (``ocid``) that is loaded again replaces its
previous rows, so re-running the pipeline on the same files gives the same database.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass
class IngestReport:
    source_file: str
    releases_seen: int = 0
    releases_loaded: int = 0
    skip_reasons: Counter[str] = field(default_factory=Counter)

    @property
    def releases_skipped(self) -> int:
        return sum(self.skip_reasons.values())


def _open_text(path: Path):
    if path.suffix == ".gz":
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open("r", encoding="utf-8")


def _unwrap(obj: Any) -> Iterator[dict[str, Any]]:
    """Yield releases from a release, record, release package or record package."""
    if not isinstance(obj, dict):
        yield {"__invalid__": True}
        return
    if "releases" in obj and isinstance(obj["releases"], list):
        for release in obj["releases"]:
            yield from _unwrap(release)
    elif "records" in obj and isinstance(obj["records"], list):
        for record in obj["records"]:
            yield from _unwrap(record)
    elif "compiledRelease" in obj:
        yield obj["compiledRelease"]
    else:
        yield obj


def iter_releases(path: str | Path) -> Iterator[dict[str, Any]]:
    """Yield every release found in ``path`` (JSON or JSON Lines, plain or gzip)."""
    path = Path(path)
    with _open_text(path) as fh:
        head = fh.read(1)
        while head and head.isspace():
            head = fh.read(1)
        rest = fh.read()
    text = head + rest
    if not text.strip():
        return
    try:
        yield from _unwrap(json.loads(text))
        return
    except json.JSONDecodeError:
        pass
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield from _unwrap(json.loads(line))
        except json.JSONDecodeError:
            yield {"__invalid__": True}


def _amount(value: Any) -> tuple[float | None, str | None]:
    if not isinstance(value, dict):
        return None, None
    amount = value.get("amount")
    try:
        amount = float(amount) if amount is not None else None
    except (TypeError, ValueError):
        amount = None
    return amount, value.get("currency")


def _upsert_party(conn: sqlite3.Connection, party: dict[str, Any]) -> str | None:
    party_id = party.get("id")
    if not party_id:
        return None
    identifier = party.get("identifier") or {}
    address = party.get("address") or {}
    conn.execute(
        """
        INSERT INTO parties (party_id, name, identifier_scheme, identifier_id, region)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(party_id) DO UPDATE SET
            name = COALESCE(excluded.name, parties.name),
            identifier_scheme = COALESCE(excluded.identifier_scheme, parties.identifier_scheme),
            identifier_id = COALESCE(excluded.identifier_id, parties.identifier_id),
            region = COALESCE(excluded.region, parties.region)
        """,
        (
            str(party_id),
            party.get("name"),
            identifier.get("scheme"),
            None if identifier.get("id") is None else str(identifier.get("id")),
            address.get("region"),
        ),
    )
    return str(party_id)


def _link(conn: sqlite3.Connection, ocid: str, party_id: str | None, role: str) -> None:
    if party_id:
        conn.execute(
            "INSERT OR IGNORE INTO process_parties (ocid, party_id, role) VALUES (?, ?, ?)",
            (ocid, party_id, role),
        )


def load_release(conn: sqlite3.Connection, release: dict[str, Any], source_file: str) -> str | None:
    """Load one compiled release. Returns a skip reason, or ``None`` if it was loaded."""
    if release.get("__invalid__"):
        return "invalid_json"
    ocid = release.get("ocid")
    if not ocid:
        return "missing_ocid"

    tender = release.get("tender") or {}
    buyer = release.get("buyer") or {}
    tender_amount, tender_currency = _amount(tender.get("value"))
    tenderers = tender.get("tenderers") or []
    n_tenderers = tender.get("numberOfTenderers")
    if n_tenderers is None and tenderers:
        n_tenderers = len(tenderers)

    # Replace any previous version of this process (idempotent re-load).
    conn.execute("DELETE FROM processes WHERE ocid = ?", (ocid,))
    conn.execute(
        """
        INSERT INTO processes (
            ocid, release_id, release_date, buyer_id, title, status, procurement_method,
            procurement_method_details, main_category, tender_value, tender_currency,
            number_of_tenderers, date_published, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ocid,
            release.get("id"),
            release.get("date"),
            None if buyer.get("id") is None else str(buyer.get("id")),
            tender.get("title"),
            tender.get("status"),
            tender.get("procurementMethod"),
            tender.get("procurementMethodDetails"),
            tender.get("mainProcurementCategory"),
            tender_amount,
            tender_currency,
            n_tenderers,
            tender.get("datePublished"),
            source_file,
        ),
    )

    for party in release.get("parties") or []:
        party_id = _upsert_party(conn, party)
        for role in party.get("roles") or []:
            _link(conn, ocid, party_id, role)

    if buyer.get("id"):
        _link(conn, ocid, _upsert_party(conn, buyer), "buyer")
    for tenderer in tenderers:
        _link(conn, ocid, _upsert_party(conn, tenderer), "tenderer")

    for award in release.get("awards") or []:
        award_id = award.get("id")
        if not award_id:
            continue
        amount, currency = _amount(award.get("value"))
        conn.execute(
            """
            INSERT OR REPLACE INTO awards (ocid, award_id, status, award_date, amount, currency)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (ocid, str(award_id), award.get("status"), award.get("date"), amount, currency),
        )
        for supplier in award.get("suppliers") or []:
            party_id = _upsert_party(conn, supplier)
            if party_id:
                conn.execute(
                    "INSERT OR IGNORE INTO award_suppliers (ocid, award_id, party_id)"
                    " VALUES (?, ?, ?)",
                    (ocid, str(award_id), party_id),
                )
                _link(conn, ocid, party_id, "supplier")

    for contract in release.get("contracts") or []:
        contract_id = contract.get("id")
        if not contract_id:
            continue
        amount, currency = _amount(contract.get("value"))
        conn.execute(
            """
            INSERT OR REPLACE INTO contracts
                (ocid, contract_id, award_id, status, date_signed, amount, currency)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                ocid,
                str(contract_id),
                None if contract.get("awardID") is None else str(contract.get("awardID")),
                contract.get("status"),
                contract.get("dateSigned"),
                amount,
                currency,
            ),
        )
    return None


def ingest_file(conn: sqlite3.Connection, path: str | Path) -> IngestReport:
    """Load every release in ``path`` inside a single transaction."""
    path = Path(path)
    report = IngestReport(source_file=path.name)
    started = datetime.now(UTC).isoformat(timespec="seconds")
    with conn:
        for release in iter_releases(path):
            report.releases_seen += 1
            reason = load_release(conn, release, path.name)
            if reason:
                report.skip_reasons[reason] += 1
            else:
                report.releases_loaded += 1
        conn.execute(
            """
            INSERT INTO ingest_runs (started_at, source_file, releases_seen, releases_loaded,
                                     releases_skipped, skip_reasons)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                started,
                path.name,
                report.releases_seen,
                report.releases_loaded,
                report.releases_skipped,
                json.dumps(dict(report.skip_reasons), sort_keys=True),
            ),
        )
    return report


def ingest_files(conn: sqlite3.Connection, paths: Iterable[str | Path]) -> list[IngestReport]:
    return [ingest_file(conn, p) for p in paths]

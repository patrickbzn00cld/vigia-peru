"""SQLite connection helpers."""

from __future__ import annotations

import sqlite3
from importlib import resources
from pathlib import Path


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open (and create if needed) the Vigía database with the schema applied."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    schema = resources.files("vigia").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    return conn


def connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    """Open an existing database read-only (used by the MCP server and the agent)."""
    path = Path(db_path)
    if not path.exists():
        raise FileNotFoundError(f"database not found: {path}. Run `vigia ingest` first.")
    conn = sqlite3.connect(f"file:{path.resolve()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn

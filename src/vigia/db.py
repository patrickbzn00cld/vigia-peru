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

"""Build the demo database from the synthetic fixtures (used by tests, evals and CI)."""

from __future__ import annotations

import gzip
import shutil
import tempfile
from pathlib import Path

from vigia.db import connect
from vigia.ingest import ingest_files

FIXTURE_FILES = (
    "release_package.json",
    "record_package.json",
    "releases.jsonl",
    "minor_contracts.json",
)


def build_fixture_db(db_path: str | Path, fixtures_dir: str | Path = "tests/fixtures") -> Path:
    """Create (or rebuild) ``db_path`` from the fixture files. The JSON Lines file is
    gzip-compressed on the way in, as in the real bulk downloads."""
    db_path = Path(db_path)
    fixtures_dir = Path(fixtures_dir)
    if db_path.exists():
        db_path.unlink()
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for name in FIXTURE_FILES:
            src = fixtures_dir / name
            if name.endswith(".jsonl"):
                gz = Path(tmp) / f"{name}.gz"
                with src.open("rb") as fin, gzip.open(gz, "wb") as fout:
                    shutil.copyfileobj(fin, fout)
                src = gz
            paths.append(src)
        conn = connect(db_path)
        try:
            ingest_files(conn, paths)
        finally:
            conn.close()
    return db_path

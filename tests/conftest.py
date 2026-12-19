import gzip
import shutil
from pathlib import Path

import pytest

from vigia.db import connect
from vigia.ingest import ingest_files

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture
def jsonl_gz(tmp_path: Path) -> Path:
    """The JSON Lines fixture compressed, as in the bulk downloads."""
    target = tmp_path / "releases.jsonl.gz"
    with (FIXTURES / "releases.jsonl").open("rb") as src, gzip.open(target, "wb") as dst:
        shutil.copyfileobj(src, dst)
    return target


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "vigia.db"


@pytest.fixture
def conn(db_path: Path):
    """An empty database."""
    connection = connect(db_path)
    yield connection
    connection.close()


@pytest.fixture
def loaded(db_path: Path, jsonl_gz: Path):
    """A database with every fixture loaded (release pkg, record pkg, jsonl.gz)."""
    conn = connect(db_path)
    ingest_files(
        conn,
        [FIXTURES / "release_package.json", FIXTURES / "record_package.json", jsonl_gz],
    )
    yield conn
    conn.close()


@pytest.fixture
def loaded_full(loaded):
    """``loaded`` plus a batch of minor contracts used by the splitting indicator."""
    ingest_files(loaded, [FIXTURES / "minor_contracts.json"])
    return loaded

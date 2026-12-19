import json

from vigia.ingest import ingest_file, iter_releases


def count(conn, table):
    return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_iter_release_package(fixtures_dir):
    releases = list(iter_releases(fixtures_dir / "release_package.json"))
    assert len(releases) == 6


def test_iter_record_package_uses_compiled_release(fixtures_dir):
    releases = list(iter_releases(fixtures_dir / "record_package.json"))
    assert [r["ocid"] for r in releases] == ["ocds-test-0006", "ocds-test-0002"]


def test_iter_jsonl_gz_marks_invalid_lines(jsonl_gz):
    releases = list(iter_releases(jsonl_gz))
    assert releases[0]["ocid"] == "ocds-test-0007"
    assert releases[1] == {"__invalid__": True}
    assert len(releases) == 2


def test_iter_empty_file(tmp_path):
    empty = tmp_path / "empty.json"
    empty.write_text("   \n")
    assert list(iter_releases(empty)) == []


def test_iter_non_object_json(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("[1, 2]")
    assert list(iter_releases(path)) == [{"__invalid__": True}]


def test_ingest_report_counts_and_skip_reasons(conn, fixtures_dir):
    report = ingest_file(conn, fixtures_dir / "release_package.json")
    assert (report.releases_seen, report.releases_loaded, report.releases_skipped) == (6, 5, 1)
    assert dict(report.skip_reasons) == {"missing_ocid": 1}
    run = conn.execute("SELECT * FROM ingest_runs").fetchone()
    assert run["releases_loaded"] == 5
    assert json.loads(run["skip_reasons"]) == {"missing_ocid": 1}


def test_normalized_tables(loaded):
    assert count(loaded, "processes") == 7
    assert count(loaded, "awards") == 7
    assert count(loaded, "contracts") == 1
    # 2 buyers + 3 suppliers, deduplicated across processes and files.
    assert count(loaded, "parties") == 5
    p1 = loaded.execute("SELECT * FROM processes WHERE ocid = 'ocds-test-0001'").fetchone()
    assert p1["buyer_id"] == "PE-RUC-20000000001"
    assert p1["tender_value"] == 100000
    assert p1["tender_currency"] == "PEN"
    assert p1["number_of_tenderers"] == 1
    assert p1["procurement_method"] == "open"


def test_number_of_tenderers_falls_back_to_tenderers_list(loaded):
    row = loaded.execute(
        "SELECT number_of_tenderers FROM processes WHERE ocid = 'ocds-test-0004'"
    ).fetchone()
    assert row[0] == 1


def test_later_file_replaces_process(loaded):
    # ocds-test-0002 appears in the release package (80,000) and again in the
    # record package (85,000); the later load wins and leaves no duplicates.
    rows = loaded.execute("SELECT amount FROM awards WHERE ocid = 'ocds-test-0002'").fetchall()
    assert [r[0] for r in rows] == [85000]
    suppliers = loaded.execute(
        "SELECT COUNT(*) FROM award_suppliers WHERE ocid = 'ocds-test-0002'"
    ).fetchone()[0]
    assert suppliers == 1


def test_reingest_is_idempotent(loaded, fixtures_dir, jsonl_gz):
    tables = ["processes", "parties", "process_parties", "awards", "award_suppliers", "contracts"]
    before = {t: count(loaded, t) for t in tables}
    for path in [
        fixtures_dir / "release_package.json",
        fixtures_dir / "record_package.json",
        jsonl_gz,
    ]:
        ingest_file(loaded, path)
    assert {t: count(loaded, t) for t in tables} == before


def test_roles_are_linked(loaded):
    roles = {
        r["role"]
        for r in loaded.execute("SELECT role FROM process_parties WHERE ocid = 'ocds-test-0001'")
    }
    assert {"buyer", "procuringEntity", "tenderer", "supplier"} <= roles


def test_bad_amounts_are_stored_as_null(conn, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text(
        json.dumps(
            {
                "ocid": "ocds-test-bad",
                "tender": {"value": {"amount": "n/a", "currency": "PEN"}},
                "awards": [{"id": "a1", "value": "not-an-object"}, {"value": {"amount": 1}}],
                "contracts": [{"value": {"amount": 1}}],
                "parties": [{"name": "no id"}],
            }
        )
    )
    report = ingest_file(conn, path)
    assert report.releases_loaded == 1
    assert conn.execute("SELECT tender_value FROM processes").fetchone()[0] is None
    # Award without id and contract without id are ignored, not crashed on.
    assert count(conn, "awards") == 1
    assert count(conn, "contracts") == 0
    assert count(conn, "parties") == 0

import json

from vigia.cli import main


def run(capsys, *argv):
    assert main(list(argv)) == 0
    return json.loads(capsys.readouterr().out)


def test_cli_end_to_end(capsys, db_path, fixtures_dir, jsonl_gz):
    db = str(db_path)
    out = run(
        capsys,
        "--db",
        db,
        "ingest",
        str(fixtures_dir / "release_package.json"),
        str(fixtures_dir / "record_package.json"),
        str(jsonl_gz),
    )
    assert [(r["loaded"], r["skipped"]) for r in out] == [
        (5, {"missing_ocid": 1}),
        (2, {}),
        (1, {"invalid_json": 1}),
    ]
    stats = run(capsys, "--db", db, "stats", "--top", "2")
    assert stats["processes"] == 7
    assert len(stats["top_suppliers"]) == 2
    flags = run(capsys, "--db", db, "flags", "--indicator", "single_bidder")
    assert [f["ocid"] for f in flags] == ["ocds-test-0001", "ocds-test-0005"]

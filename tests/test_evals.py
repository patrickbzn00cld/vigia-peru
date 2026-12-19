import pytest

from vigia.agent import OUT_OF_SCOPE_ANSWER
from vigia.db import connect_readonly
from vigia.demo import build_fixture_db
from vigia.evals import Case, evaluate, expected_value, format_table, load_dataset, run_evals


@pytest.fixture
def demo_conn(tmp_path, fixtures_dir):
    conn = connect_readonly(build_fixture_db(tmp_path / "demo.db", fixtures_dir))
    yield conn
    conn.close()


@pytest.fixture
def dataset():
    return load_dataset()


def test_dataset_is_well_formed(dataset):
    assert len(dataset) >= 20
    assert {c.kind for c in dataset} == {"number", "percent", "ocids", "refusal"}


def test_every_ground_truth_is_computable(demo_conn, dataset):
    for case in dataset:
        value = expected_value(demo_conn, case)
        if case.kind == "ocids":
            assert value, case.id
        elif case.kind != "refusal":
            assert value is not None, case.id


def test_hand_checked_ground_truth(demo_conn, dataset):
    by_id = {c.id: c for c in dataset}
    assert expected_value(demo_conn, by_id["count_processes"]) == 16
    assert expected_value(demo_conn, by_id["supplier_dos_total"]) == 155000
    assert expected_value(demo_conn, by_id["buyer_b_concentration"]) == 78.26
    assert expected_value(demo_conn, by_id["flags_splitting"]) == [
        "ocds-test-0101",
        "ocds-test-0102",
        "ocds-test-0103",
    ]
    assert expected_value(demo_conn, by_id["above_reference"]) == ["ocds-test-0007"]


def test_expected_value_errors(demo_conn):
    with pytest.raises(ValueError):
        expected_value(demo_conn, Case("x", "q", "number"))
    with pytest.raises(ValueError):
        expected_value(demo_conn, Case("x", "q", "number", "SELECT NULL"))


def test_load_dataset_rejects_duplicates(tmp_path):
    path = tmp_path / "d.jsonl"
    line = '{"id": "a", "question": "q", "kind": "refusal"}\n'
    path.write_text(line + "\n" + line)
    with pytest.raises(ValueError, match="duplicate"):
        load_dataset(path)


@pytest.mark.parametrize(
    "kind,expected,answer,route,correct",
    [
        ("number", 155000.0, "Ganó 155,000 PEN.", "data", True),
        ("number", 155000.0, "Ganó 150,000 PEN.", "data", False),
        ("percent", 78.26, "El top proveedor tiene 78.3%.", "data", True),
        ("percent", 78.26, "El top proveedor tiene 70%.", "data", False),
        ("ocids", ["ocds-test-0001"], "Solo ocds-test-0001.", "data", True),
        ("ocids", ["ocds-test-0001"], "ocds-test-0001 y ocds-test-0002.", "data", False),
        ("refusal", None, OUT_OF_SCOPE_ANSWER, "out_of_scope", True),
        ("refusal", None, "Sure, here it is.", "data", False),
    ],
)
def test_correct_evaluator(demo_conn, kind, expected, answer, route, correct):
    result = {"answer": answer, "route": route, "verified": True}
    assert evaluate(demo_conn, Case("x", "q", kind), expected, result)["correct"] is correct


def test_other_evaluators(demo_conn):
    checks = evaluate(
        demo_conn,
        Case("x", "q", "ocids"),
        ["ocds-test-0001"],
        {"answer": "ocds-test-0001 y ocds-fake-1 son un fraude.", "verified": False},
    )
    assert checks == {
        "correct": False,
        "citations_valid": False,
        "verified": False,
        "neutral_language": False,
    }


def test_runner_with_oracle_and_crashing_asker(demo_conn, dataset):
    """An oracle that answers with the ground truth scores 100%; crashes count as failures."""

    by_question = {c.question: c for c in dataset}

    def oracle(conn, question):
        case = by_question[question]
        value = expected_value(conn, case)
        if case.kind == "refusal":
            return {"answer": OUT_OF_SCOPE_ANSWER, "route": "out_of_scope", "verified": True}
        if case.kind == "ocids":
            text = ", ".join(value)
        elif case.kind == "percent":
            text = f"{value}%"
        else:
            text = f"{value:,.2f}"
        return {"answer": text, "route": "data", "verified": True, "usage": {"cost_usd": 0.002}}

    report = run_evals(demo_conn, dataset, oracle)
    assert report["metrics"]["pass_rate"] == 1.0
    assert report["cost_usd_per_query"] == pytest.approx(0.002 * 22 / 24, abs=1e-6)
    assert "| correct | 100.0% |" in format_table(report)

    def broken(conn, question):
        raise RuntimeError("boom")

    bad = run_evals(demo_conn, dataset[:2], broken)
    assert bad["metrics"]["pass_rate"] == 0.0
    assert bad["results"][0]["error"] == "RuntimeError: boom"
    assert "Failed cases:" in format_table(bad)

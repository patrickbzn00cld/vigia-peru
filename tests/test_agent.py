import json

import pytest
from scripted_model import ScriptedModel, text, tool_call

from vigia.agent import (
    MAX_TOOL_ROUNDS,
    OUT_OF_SCOPE_ANSWER,
    TOOL_SPECS,
    Usage,
    ask,
    numbers_in,
    run_tool,
    verify_answer,
)
from vigia.tools import TOOLS


def router(label="data"):
    return ScriptedModel([text(label)])


def test_tool_specs_match_tool_layer():
    assert {s["name"] for s in TOOL_SPECS} == set(TOOLS)


def test_happy_path_verified_with_citations(loaded_full):
    model = ScriptedModel(
        [
            tool_call("get_process", {"ocid": "ocds-test-0001"}),
            text(
                "El proceso ocds-test-0001 se adjudicó por 99,000 PEN, el 99% del valor "
                "referencial de 100,000 PEN, con 1 postor."
            ),
        ]
    )
    result = ask(loaded_full, "¿Cuánto se adjudicó en ocds-test-0001?", model, router())
    assert result["verified"] is True, result["issues"]
    assert result["citations"] == ["ocds-test-0001"]
    assert result["tool_rounds"] == 1
    # 1 router reply + 2 analyst replies, Haiku prices.
    assert result["usage"]["input_tokens"] == 1500 + 1000 + 1500
    assert result["usage"]["cost_usd"] == pytest.approx((4000 * 0.10 + 250 * 0.50) / 1e6)
    assert model.bound_tools == TOOL_SPECS


def test_hallucinated_figure_triggers_retry_then_fixes(loaded_full):
    model = ScriptedModel(
        [
            tool_call("get_process", {"ocid": "ocds-test-0001"}),
            text("ocds-test-0001 se adjudicó por 120,000 PEN."),  # wrong figure
            text("ocds-test-0001 se adjudicó por 99,000 PEN."),  # corrected
        ]
    )
    result = ask(loaded_full, "¿Monto de ocds-test-0001?", model, router())
    assert result["verified"] is True
    feedback = model.seen[-1][-1].content
    assert "120000" in feedback and "Verification failed" in feedback


def test_unfixable_answer_is_flagged_not_hidden(loaded_full):
    model = ScriptedModel(
        [
            text("El proceso ocds-test-9999 costó 5,000,000 PEN."),
            text("El proceso ocds-test-9999 costó 5,000,000 PEN."),
        ]
    )
    result = ask(loaded_full, "¿Cuál es el proceso más caro?", model, router())
    assert result["verified"] is False
    assert "ocid not found in tool results: ocds-test-9999" in result["issues"]
    assert result["citations"] == []
    assert "[Unverified" in result["answer"]


def test_out_of_scope_is_refused_without_tools(loaded_full):
    model = ScriptedModel([])
    result = ask(loaded_full, "¿Quién ganará el partido?", model, router("out_of_scope"))
    assert result["answer"] == OUT_OF_SCOPE_ANSWER
    assert result["route"] == "out_of_scope"
    assert model.seen == []


def test_tool_round_budget_is_enforced(loaded_full):
    calls = [tool_call("dataset_summary", {}, call_id=f"c{i}") for i in range(MAX_TOOL_ROUNDS + 1)]
    model = ScriptedModel([*calls, text("Hay 16 procesos.")])
    result = ask(loaded_full, "¿Cuántos procesos hay?", model, router())
    # The 7th tool call is not executed; verification reports there was no final answer,
    # the retry produces one, and the figure 16 is backed by dataset_summary.
    assert result["tool_rounds"] == MAX_TOOL_ROUNDS
    assert result["verified"] is True


def test_tool_errors_are_returned_to_the_model(loaded_full):
    assert "error" in json.loads(run_tool(loaded_full, "get_process", {"ocid": "missing"}))
    assert "error" in json.loads(run_tool(loaded_full, "get_process", {"bogus": 1}))
    assert "unknown tool" in run_tool(loaded_full, "drop_tables", {})


def test_numbers_in_skips_ids_and_reads_formats():
    found = numbers_in("ocds-test-0001 de PE-RUC-20100000001: 1,234.50 PEN y 78.26%")
    assert found == [(1234.5, False), (78.26, True)]


@pytest.mark.parametrize(
    "answer,ok",
    [
        ("El top proveedor concentra el 78.26% del monto.", True),
        ("El top proveedor concentra el 78% del monto.", True),
        ("El top proveedor concentra el 90% del monto.", False),
        ("Total: 230,000 PEN.", True),
        ("Total: 230,001 PEN.", False),
    ],
)
def test_verify_answer_percentages_and_amounts(answer, ok):
    evidence = [json.dumps({"top_supplier_share": 0.7826, "total_amount": 230000.0})]
    assert (verify_answer(answer, evidence) == []) is ok


def test_numbers_from_question_are_allowed():
    assert (
        verify_answer("Hay 0 procesos sobre 500000 PEN.", ['{"total": 0}'], "más de 500000") == []
    )


def test_usage_unknown_model_costs_zero():
    u = Usage()
    u.add("other-model", text("x"))
    assert u.cost_usd() == 0.0

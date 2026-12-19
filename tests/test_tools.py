import json

import pytest

from vigia import tools
from vigia.tools import ToolInputError


def test_search_all_paginates(loaded_full):
    first = tools.search_processes(loaded_full, limit=5)
    assert first["total"] == 16
    assert len(first["items"]) == 5
    assert first["next_offset"] == 5
    last = tools.search_processes(loaded_full, limit=5, offset=15)
    assert len(last["items"]) == 1
    assert last["next_offset"] is None


def test_search_filters(loaded_full):
    r = tools.search_processes(
        loaded_full, buyer_id="PE-RUC-20000000002", procurement_method="open"
    )
    assert sorted(i["ocid"] for i in r["items"]) == ["ocds-test-0006", "ocds-test-0007"]
    r = tools.search_processes(loaded_full, supplier_id="PE-RUC-20100000003")
    assert sorted(i["ocid"] for i in r["items"]) == [
        "ocds-test-0004",
        "ocds-test-0007",
        "ocds-test-0201",
        "ocds-test-0202",
        "ocds-test-0203",
    ]
    r = tools.search_processes(loaded_full, single_bidder_only=True, main_category="works")
    assert [i["ocid"] for i in r["items"]] == ["ocds-test-0005"]
    r = tools.search_processes(loaded_full, min_tender_value=50000, max_tender_value=99999)
    assert [i["ocid"] for i in r["items"]] == ["ocds-test-0003"]
    r = tools.search_processes(loaded_full, text="Contrato menor")
    assert r["total"] == 9
    assert r["items"][0]["buyer_name"]


@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0},
        {"limit": 101},
        {"offset": -1},
        {"text": "x" * 201},
        {"min_tender_value": 10, "max_tender_value": 5},
    ],
)
def test_search_rejects_bad_input(loaded_full, kwargs):
    with pytest.raises(ToolInputError):
        tools.search_processes(loaded_full, **kwargs)


def test_get_process_detail(loaded_full):
    p = tools.get_process(loaded_full, "ocds-test-0001")
    assert p["buyer_name"] == "Municipalidad Distrital Ejemplo A"
    assert p["awards"][0]["amount"] == 99000
    assert p["awards"][0]["suppliers"][0]["party_id"] == "PE-RUC-20100000001"
    assert p["contracts"][0]["contract_id"] == "c1"
    assert {f["indicator"] for f in p["risk_indicators"]} == {
        "single_bidder",
        "award_near_reference",
    }
    json.dumps(p)  # JSON-serializable


@pytest.mark.parametrize("ocid", ["", "   ", "x" * 201, "ocds-does-not-exist"])
def test_get_process_errors(loaded_full, ocid):
    with pytest.raises(ToolInputError):
        tools.get_process(loaded_full, ocid)


def test_supplier_profile(loaded_full):
    s = tools.supplier_profile(loaded_full, "PE-RUC-20100000002")
    assert s["name"] == "Proveedor Ficticio Dos SRL"
    # 0002 (85,000) + 0005 (10,000) + 0101..0103 (60,000); 0104 is cancelled.
    assert s["totals_by_currency"] == [{"currency": "PEN", "awards": 5, "total_amount": 155000.0}]
    assert s["processes_won"] == 6
    assert s["buyers"][0]["buyer_id"] == "PE-RUC-20000000001"
    assert s["risk_indicator_counts"] == {"apparent_splitting": 3, "single_bidder": 1}


def test_supplier_profile_unknown(loaded_full):
    with pytest.raises(ToolInputError):
        tools.supplier_profile(loaded_full, "nope")


def test_buyer_profile_concentration(loaded_full):
    b = tools.buyer_profile(loaded_full, "PE-RUC-20000000002")
    pen = b["awards_by_currency"]["PEN"]
    # 0003 S1 50,000 ; 0007 S3 120,000 ; 0201-0203 S3 60,000 ; (0004 cancelled)
    assert pen["total_amount"] == 230000.0
    assert pen["suppliers"][0]["party_id"] == "PE-RUC-20100000003"
    assert pen["top_supplier_share"] == round(180000 / 230000, 4)
    assert b["awards_by_currency"]["USD"]["top_supplier_share"] == 1.0
    assert b["processes"] == 7


def test_buyer_profile_unknown(loaded_full):
    with pytest.raises(ToolInputError):
        tools.buyer_profile(loaded_full, "PE-RUC-20100000001")  # a supplier, not a buyer


def test_red_flag_scan(loaded_full):
    r = tools.red_flag_scan(loaded_full, limit=2)
    # single_bidder: 0001, 0005 ; award_near_reference: 0001 ; apparent_splitting: 0101-0103
    assert r["total"] == 6
    assert r["next_offset"] == 2
    assert "not evidence" in r["note"]
    only = tools.red_flag_scan(loaded_full, buyer_id="PE-RUC-20000000002")
    assert only["total"] == 0
    last = tools.red_flag_scan(loaded_full, limit=100)
    assert last["next_offset"] is None


def test_red_flag_scan_unknown_indicator(loaded_full):
    with pytest.raises(ToolInputError):
        tools.red_flag_scan(loaded_full, indicators=["nope"])


def test_dataset_summary(loaded_full):
    assert tools.dataset_summary(loaded_full)["processes"] == 16


def test_find_parties(loaded_full):
    r = tools.find_parties(loaded_full, "ficticio")
    assert [i["party_id"] for i in r["items"]] == [
        "PE-RUC-20100000002",
        "PE-RUC-20100000003",
        "PE-RUC-20100000001",
    ]
    buyers = tools.find_parties(loaded_full, "ejemplo b", role="buyer")["items"]
    assert buyers[0]["party_id"] == "PE-RUC-20000000002"
    assert "buyer" in buyers[0]["roles"]
    by_ruc = tools.find_parties(loaded_full, "20100000003")["items"]
    assert by_ruc[0]["name"] == "Proveedor Ficticio Tres EIRL"
    assert tools.find_parties(loaded_full, "ficticio", role="buyer")["items"] == []
    with pytest.raises(ToolInputError):
        tools.find_parties(loaded_full, " ")

from vigia.stats import summary


def test_summary_headline_numbers(loaded):
    s = summary(loaded)
    assert s["processes"] == 7
    assert s["buyers"] == 2
    assert s["suppliers"] == 3
    assert s["awards"] == 7
    assert s["contracts"] == 1


def test_summary_amounts_by_currency(loaded):
    s = summary(loaded)
    # PEN: 99,000 + 85,000 + 50,000 + 29,900 + 10,000 + 120,000 ; USD: 99,500
    assert s["awarded_amount_by_currency"] == {"PEN": 393900.0, "USD": 99500.0}


def test_summary_breakdowns(loaded):
    s = summary(loaded)
    assert s["processes_by_method"] == {"open": 5, "direct": 1, "selective": 1}
    assert s["processes_by_category"]["goods"] == 5


def test_summary_top_suppliers(loaded):
    top = summary(loaded, top_n=1)["top_suppliers"]
    assert top == [
        {
            "party_id": "PE-RUC-20100000003",
            "name": "Proveedor Ficticio Tres EIRL",
            "awards": 2,
            "total_amount": 149900.0,
            "currency": "PEN",
        }
    ]


def test_summary_missing_rates(loaded):
    rates = summary(loaded)["missing_rate"]
    assert rates["tender_value"] == round(1 / 7, 4)
    assert rates["buyer_id"] == 0.0


def test_summary_on_empty_db(conn):
    s = summary(conn)
    assert s["processes"] == 0
    assert s["missing_rate"]["tender_value"] == 0.0

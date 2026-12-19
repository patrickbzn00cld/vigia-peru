import pytest

from vigia import red_flags


def ocids(flags):
    return [f.ocid for f in flags]


def test_single_bidder(loaded):
    # 0001: open, 1 tenderer -> flag. 0003: direct (single bid expected) -> no flag.
    # 0004: 1 tenderer but award cancelled -> no flag. 0005: open, 1 tenderer -> flag.
    assert ocids(red_flags.single_bidder(loaded)) == ["ocds-test-0001", "ocds-test-0005"]


def test_award_near_reference_default_threshold(loaded):
    # 0001: 99% -> flag. 0003: 100% but a direct award -> no signal. 0002: 85%.
    # 0004: cancelled. 0005: no reference value. 0006: currency mismatch (USD vs PEN).
    # 0007: above reference -> not this indicator.
    flags = red_flags.award_near_reference(loaded)
    assert ocids(flags) == ["ocds-test-0001"]
    assert flags[0].detail == "award a1 = 99.00% of reference value"


def test_award_near_reference_custom_threshold(loaded):
    assert ocids(red_flags.award_near_reference(loaded, threshold=0.8)) == [
        "ocds-test-0001",
        "ocds-test-0002",
    ]


@pytest.mark.parametrize("bad", [0, -0.5, 1.01])
def test_award_near_reference_rejects_bad_threshold(loaded, bad):
    with pytest.raises(ValueError):
        red_flags.award_near_reference(loaded, threshold=bad)


def test_scan_all_and_selected(loaded):
    assert len(red_flags.scan(loaded)) == 3
    only = red_flags.scan(loaded, ["single_bidder"])
    assert {f.indicator for f in only} == {"single_bidder"}


def test_scan_unknown_indicator(loaded):
    with pytest.raises(ValueError, match="unknown"):
        red_flags.scan(loaded, ["made_up"])


def test_flag_wording_is_neutral(loaded):
    # Findings are risk indicators, never accusations.
    banned = ("fraud", "corrupt", "fraude", "corrupción", "ilegal")
    for flag in red_flags.scan(loaded):
        assert not any(word in flag.detail.lower() for word in banned)


def test_apparent_splitting(loaded_full):
    flags = red_flags.apparent_splitting(loaded_full)
    # B1+S2: 3 x 20,000 within 20 days = 60,000 > 44,000 -> flagged (the cancelled one is not).
    # B2+S3: same amounts spread over 90 days -> no flag. B1+S1: only 2 awards -> no flag.
    assert ocids(flags) == ["ocds-test-0101", "ocds-test-0102", "ocds-test-0103"]
    assert flags[0].detail == (
        "supplier PE-RUC-20100000002: 3 awards under 44,000 PEN within 30 days"
        " add up to 60,000.00 PEN"
    )


def test_apparent_splitting_wider_window_and_lower_count(loaded_full):
    wide = red_flags.apparent_splitting(loaded_full, window_days=120)
    assert "ocds-test-0201" in ocids(wide)
    pairs = red_flags.apparent_splitting(loaded_full, min_awards=2)
    assert {"ocds-test-0301", "ocds-test-0302"} <= set(ocids(pairs))


def test_apparent_splitting_ignores_undated_awards(loaded_full):
    loaded_full.execute("UPDATE awards SET award_date = NULL WHERE ocid = 'ocds-test-0101'")
    loaded_full.execute("UPDATE awards SET award_date = 'garbage' WHERE ocid = 'ocds-test-0102'")
    assert red_flags.apparent_splitting(loaded_full) == []


@pytest.mark.parametrize("kwargs", [{"ceiling": 0}, {"window_days": 0}, {"min_awards": 1}])
def test_apparent_splitting_rejects_bad_params(loaded_full, kwargs):
    with pytest.raises(ValueError):
        red_flags.apparent_splitting(loaded_full, **kwargs)


def test_apparent_splitting_not_triggered_by_base_fixtures(loaded):
    assert red_flags.apparent_splitting(loaded) == []

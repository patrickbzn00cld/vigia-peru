import pytest

from vigia import red_flags


def ocids(flags):
    return [f.ocid for f in flags]


def test_single_bidder(loaded):
    # 0001: open, 1 tenderer -> flag. 0003: direct (single bid expected) -> no flag.
    # 0004: 1 tenderer but award cancelled -> no flag. 0005: open, 1 tenderer -> flag.
    assert ocids(red_flags.single_bidder(loaded)) == ["ocds-test-0001", "ocds-test-0005"]


def test_award_near_reference_default_threshold(loaded):
    # 0001: 99%, 0003: 100% -> flag. 0002: 85%. 0004: cancelled. 0005: no reference value.
    # 0006: currency mismatch (USD vs PEN). 0007: above reference -> not this indicator.
    flags = red_flags.award_near_reference(loaded)
    assert ocids(flags) == ["ocds-test-0001", "ocds-test-0003"]
    assert flags[0].detail == "award a1 = 99.00% of reference value"


def test_award_near_reference_custom_threshold(loaded):
    assert ocids(red_flags.award_near_reference(loaded, threshold=0.8)) == [
        "ocds-test-0001",
        "ocds-test-0002",
        "ocds-test-0003",
    ]


@pytest.mark.parametrize("bad", [0, -0.5, 1.01])
def test_award_near_reference_rejects_bad_threshold(loaded, bad):
    with pytest.raises(ValueError):
        red_flags.award_near_reference(loaded, threshold=bad)


def test_scan_all_and_selected(loaded):
    assert len(red_flags.scan(loaded)) == 4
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

"""Unit tests for quick incoming inspection (no database required)."""
import pytest

from src.domain import inspection


def test_no_matching_card_sends_to_full_inspection():
    assert inspection.judge({}, 2, [])["action"] == inspection.FULL
    assert inspection.judge({"board_mm": 0}, 1, [])["reason"] == "no_matching_card"


def test_agreeing_cards_settle_the_board():
    decision = inspection.judge({}, 2, [("101010", "retest")] * 2)
    assert decision["action"] == inspection.SETTLE
    assert decision["disposition"] == "retest"
    assert decision["matched_cards"] == 2


def test_disagreement_orders_the_next_item_when_one_test_suffices():
    decision = inspection.judge({}, 2, [("000000", "no_retest"), ("111111", "retest")])
    assert decision["action"] == inspection.MEASURE
    assert decision["required_tests"] == 1
    assert decision["next_item"] == "board_mm"


def test_three_branches_need_and_get_two_tests():
    decision = inspection.judge({}, 2, [("000000", "no_retest"), ("100000", "retest"),
                                        ("010000", "retest")])
    assert decision["action"] == inspection.MEASURE
    assert decision["required_tests"] == 2


def test_full_inspection_when_no_test_remains():
    cards = [("000000", "no_retest"), ("111111", "retest")]
    decision = inspection.judge({}, 0, cards)
    assert decision["action"] == inspection.FULL
    assert decision["required_tests"] == 1


def test_full_inspection_when_remaining_tests_cannot_clear_branches():
    cards = [("000000", "no_retest"), ("100000", "retest"), ("010000", "retest")]
    # Two branches need two tests; one remaining test is not enough.
    decision = inspection.judge({}, 1, cards)
    assert decision["action"] == inspection.FULL
    assert decision["required_tests"] == 2


def test_known_level_can_settle_before_any_new_measurement():
    decision = inspection.judge({"board_mm": 1}, 1,
                                [("000000", "no_retest"), ("100000", "retest")])
    assert decision["action"] == inspection.SETTLE
    assert decision["disposition"] == "retest"


def test_late_card_can_turn_agreement_into_disagreement():
    decision = inspection.judge({}, 2,
                                [("000000", "no_retest"), ("000001", "retest")])
    assert decision["action"] == inspection.MEASURE
    assert decision["next_item"] == "absorb_s"


def test_levels_reach_the_limit():
    assert inspection.level("board_mm", 2.9) == 1
    assert inspection.level("board_mm", 2.899) == 0
    assert inspection.level("moisture_pct", 7.5) == 1
    assert inspection.level("absorb_s", 60.5) == 1


def test_card_round_trip_from_an_approved_record():
    record = {"board_mm": 2.9, "moisture_pct": 8.0, "bend_n": 39.5, "warp_mm": 4.0,
              "grain_delta_n": 20.0, "absorb_s": 60.5, "review": True}
    assert inspection.card_for_record(record) == ("111111", "retest")


def test_two_item_split_needs_two_tests():
    # The two cards differ in board_mm and bend_n. Measuring either item leaves
    # a branch in which both cards still agree, so one test can already settle
    # a board and two tests are only needed when the first branch disagrees.
    decision = inspection.judge({}, 2, [("000000", "no_retest"), ("100100", "retest")])
    assert decision["action"] == inspection.MEASURE
    assert decision["required_tests"] == 1


def test_bad_arguments_are_rejected():
    with pytest.raises(ValueError):
        inspection.judge({}, 3, [])
    with pytest.raises(ValueError):
        inspection.judge({"board_mm": 2}, 1, [])
    with pytest.raises(ValueError):
        inspection.level("board_mm", 6)

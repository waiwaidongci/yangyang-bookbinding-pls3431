"""Quick incoming inspection.

Six measurements are binarised at agreed limits: reaching the limit is "high"
(1), below it is "low" (0).  The six nominal windows lie between the lower and
upper acceptance bound of the observation contract and are the agreed values of
the measuring desk.

A reference card is one coupon record of an approved model run: its six-bit
level pattern plus that model's ruling ("retest" when the record was flagged,
"no_retest" otherwise).  A new board may be measured at most twice.  At every
step the cards whose pattern agrees with all levels known so far are consulted:
none -> full inspection; all agreeing -> settle; otherwise the next item is
ordered only when the tests that remain can settle every carded branch.  A
claimed order stands: it is measured as ordered and occupies one test; the
returned result re-judges the board with the cards known then and the tests that
remain.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

from .algorithm import MEASUREMENTS

MEASURE = "measure"
SETTLE = "settle"
FULL = "full_inspection"
RULINGS = ("retest", "no_retest")
MAX_TESTS = 2

# Windows of the quick check: (lowest accepted value, agreed high limit,
# highest accepted value).  A measurement that reaches the agreed high limit is
# high.  The agreed limit is the midpoint of each documented measurement window.
WINDOWS = {
    "board_mm": (0.8, 2.9, 5.0),
    "moisture_pct": (2.0, 7.5, 13.0),
    "bend_n": (4.0, 39.5, 75.0),
    "warp_mm": (0.0, 4.0, 8.0),
    "grain_delta_n": (0.0, 20.0, 40.0),
    "absorb_s": (1.0, 60.5, 120.0),
}

INDEX = {item: position for position, item in enumerate(MEASUREMENTS)}
_UNREACHABLE = len(MEASUREMENTS) + 1


def level(item: str, value: float) -> int:
    """1 when *value* reaches the agreed high limit of *item*, else 0."""
    try:
        low, limit, high = WINDOWS[item]
    except KeyError:
        raise ValueError(f"Unknown measurement: {item}.") from None
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{item} must be a number.") from None
    if not low <= number <= high:
        raise ValueError(f"{item} must be between {low} and {high}.")
    return 1 if number >= limit else 0


def levels(values: Mapping[str, float]) -> dict[str, int]:
    """Levels of the measured items, in agreed measurement order."""
    unknown = set(values) - set(MEASUREMENTS)
    if unknown:
        raise ValueError(f"Unknown measurements: {', '.join(sorted(unknown))}.")
    return {item: level(item, values[item]) for item in MEASUREMENTS if item in values}


def pattern(values: Mapping[str, float]) -> str:
    """Six-bit level pattern of a reference card."""
    missing = set(MEASUREMENTS) - set(values)
    if missing:
        raise ValueError(f"Reference cards need all six measurements; missing {', '.join(sorted(missing))}.")
    return "".join(str(levels(values)[item]) for item in MEASUREMENTS)


def card_for_record(record: Mapping[str, Any]) -> tuple[str, str]:
    """Turn a coupon record of an approved run into a (pattern, ruling) card."""
    return pattern({item: record[item] for item in MEASUREMENTS}), \
        "retest" if record["review"] else "no_retest"


def normalize_card(card: Any) -> tuple[str, str]:
    """Accept a (pattern, ruling) pair or a mapping with keys pattern and verdict."""
    if isinstance(card, Mapping):
        card_pattern, ruling = card["pattern"], card["verdict"]
    else:
        card_pattern, ruling = card
    if not isinstance(card_pattern, str) or len(card_pattern) != len(MEASUREMENTS) \
            or set(card_pattern) - {"0", "1"}:
        raise ValueError("A reference card pattern must be a six-bit string.")
    if ruling not in RULINGS:
        raise ValueError("A reference card verdict must be retest or no_retest.")
    return card_pattern, ruling


def matches(card: tuple[str, str], measured: Mapping[str, int]) -> bool:
    """True when the card agrees with every level known so far."""
    return all(card[0][INDEX[item]] == str(bit) for item, bit in measured.items())


def matched_cards(measured: Mapping[str, int], cards: Iterable[Any]) -> list[tuple[str, str]]:
    return [card for card in (normalize_card(card) for card in cards) if matches(card, measured)]


def _informative(cards: list[tuple[str, str]], available: tuple[str, ...]) -> list[str]:
    """Unmeasured items whose level actually splits the carded branches."""
    items = []
    for item in available:
        position = INDEX[item]
        low = sum(1 for card in cards if card[0][position] == "0")
        if 0 < low < len(cards):
            items.append(item)
    return items


def _depth(cards: list[tuple[str, str]], available: tuple[str, ...]) -> int:
    """Fewest further measurements needed to settle every carded branch."""
    if len({ruling for _, ruling in cards}) <= 1:
        return 0
    items = _informative(cards, available)
    if not items:
        return _UNREACHABLE
    best = _UNREACHABLE
    for item in items:
        position = INDEX[item]
        rest = tuple(other for other in available if other != item)
        low = [card for card in cards if card[0][position] == "0"]
        high = [card for card in cards if card[0][position] == "1"]
        best = min(best, 1 + max(_depth(low, rest), _depth(high, rest)))
    return best


def _decision(**fields: Any) -> dict[str, Any]:
    counts = dict(fields.pop("verdict_counts", {"retest": 0, "no_retest": 0}))
    return {
        "action": None, "next_item": None, "disposition": None, "reason": None,
        "remaining": 0, "measured_levels": {}, "matched_cards": 0,
        "verdict_counts": counts, "required_tests": 0, **fields,
    }


def judge(measured: Mapping[str, int], remaining: int, cards: Iterable[Any],
          max_tests: int = MAX_TESTS) -> dict[str, Any]:
    """Judge a board from levels already known and the visible reference cards."""
    board_levels = dict(measured)
    unknown = set(board_levels) - set(MEASUREMENTS)
    if unknown:
        raise ValueError(f"Unknown measurements: {', '.join(sorted(unknown))}.")
    if any(isinstance(bit, bool) or bit not in (0, 1) for bit in board_levels.values()):
        raise ValueError("Measured levels must be 0 or 1.")
    if not 0 <= remaining <= max_tests:
        raise ValueError(f"Remaining tests must be between 0 and {max_tests}.")
    matched = matched_cards(board_levels, cards)
    counts = {ruling: 0 for ruling in RULINGS}
    for _, ruling in matched:
        counts[ruling] += 1

    def full(reason: str, required: int | None = 0) -> dict[str, Any]:
        return _decision(action=FULL, disposition=FULL, reason=reason, remaining=remaining,
                         measured_levels=board_levels, matched_cards=len(matched),
                         verdict_counts=counts, required_tests=required)

    if not matched:
        return full("no_matching_card")
    if len({ruling for _, ruling in matched}) == 1:
        return _decision(action=SETTLE, disposition=matched[0][1], reason="cards_agree",
                         remaining=remaining, measured_levels=board_levels,
                         matched_cards=len(matched), verdict_counts=counts)

    available = tuple(item for item in MEASUREMENTS if item not in board_levels)
    if not available:
        return full("items_exhausted")
    whole = _depth(matched, available)
    if remaining < 1:
        return full("insufficient_remaining_tests", None if whole >= _UNREACHABLE else whole)

    options = []
    for position, item in enumerate(available):
        position_bit = INDEX[item]
        low = sum(1 for card in matched if card[0][position_bit] == "0")
        if not 0 < low < len(matched):
            continue
        rest = tuple(other for other in available if other != item)
        low_cards = [card for card in matched if card[0][position_bit] == "0"]
        high_cards = [card for card in matched if card[0][position_bit] == "1"]
        required = 1 + max(_depth(low_cards, rest), _depth(high_cards, rest))
        options.append((required, abs(2 * low - len(matched)), position, item))
    if not options:
        return full("branches_indistinguishable")

    feasible = [option for option in options if option[0] <= remaining]
    if not feasible:
        required = min(option[0] for option in options)
        return full("insufficient_remaining_tests", None if required >= _UNREACHABLE else required)

    required, _, _, item = min(feasible, key=lambda option: (option[0], option[1], option[2]))
    return _decision(action=MEASURE, next_item=item, reason="cards_disagree",
                     remaining=remaining, measured_levels=board_levels,
                     matched_cards=len(matched), verdict_counts=counts,
                     required_tests=required)

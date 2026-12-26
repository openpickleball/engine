"""shown_rating: the rating an app shows for a real one, never below 2.0 (issue #249)."""

from __future__ import annotations

import math
import sys

import pytest

from open_engine import EvaluationError, shown_rating


@pytest.mark.parametrize("rating", [2.5, math.nextafter(2.5, 3.0), 3.0, 4.25, 8.0, 1e300])
def test_a_rating_from_2_5_up_is_shown_as_it_is(rating: float) -> None:
    assert shown_rating(rating) == rating


@pytest.mark.parametrize(
    ("rating", "shown"),
    [
        (2.25, 2.3032653298563167),
        (2.0, 2.1839397205857214),
        (1.0, 2.024893534183932),
        (0.0, 2.0033689734995427),
        (-1.0, 2.0004559409827773),
    ],
)
def test_a_rating_below_2_5_is_compressed(rating: float, shown: float) -> None:
    # Expected values from 2.0 + 0.5 * exp((rating - 2.5) / 0.5), written out.
    assert shown_rating(rating) == pytest.approx(shown, abs=1e-12)


def test_the_two_parts_meet_at_2_5_with_the_same_slope() -> None:
    below = math.nextafter(2.5, 0.0)
    assert 2.5 - 1e-15 < shown_rating(below) <= 2.5
    step = 1e-6
    assert (2.5 - shown_rating(2.5 - step)) / step == pytest.approx(1.0, abs=1e-5)


@pytest.mark.parametrize(
    "rating", [-20.0, -1e6, -1e300, -sys.float_info.max, -(10**308)], ids=lambda r: f"{r:.0e}"
)
def test_a_very_low_rating_is_shown_as_2(rating: float) -> None:
    assert shown_rating(rating) == 2.0


def test_order_is_kept_and_nothing_is_shown_below_2() -> None:
    ratings = [n / 1000 for n in range(-5_000, 9_001)]
    shown = [shown_rating(rating) for rating in ratings]
    assert all(low < high for low, high in zip(shown, shown[1:], strict=False))
    assert min(shown) >= 2.0


@pytest.mark.parametrize("start", [0.0, 0.5, 1.0, 1.5, 2.0, 2.25, 2.5])
def test_order_is_kept_between_neighboring_floats(start: float) -> None:
    ratings = [start]
    for _ in range(2_000):
        ratings.append(math.nextafter(ratings[-1], math.inf))
    ratings[:0] = [math.nextafter(start, -math.inf)]
    shown = [shown_rating(rating) for rating in ratings]
    assert all(low <= high for low, high in zip(shown, shown[1:], strict=False))


@pytest.mark.parametrize("rating", [3, 2, 0, -4, 3.0, 2.0])
def test_the_result_is_a_float(rating: float) -> None:
    shown = shown_rating(rating)
    assert type(shown) is float
    assert shown == shown_rating(float(rating))


class _Float(float):
    pass


class _Int(int):
    pass


@pytest.mark.parametrize(
    "rating",
    [
        True,
        None,
        "3.0",
        b"3",
        [3.0],
        3 + 0j,
        _Float(3.0),
        _Int(3),
        math.nan,
        math.inf,
        -math.inf,
        10**400,
        -(10**400),
    ],
    ids=lambda value: type(value).__name__,
)
def test_anything_but_a_finite_int_or_float_is_rejected(rating: object) -> None:
    with pytest.raises(EvaluationError, match="^rating must be "):
        shown_rating(rating)  # type: ignore[arg-type]

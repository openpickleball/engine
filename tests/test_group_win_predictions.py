"""group_win_predictions: predicted chances to win against results, in ten groups (#206).

All players, matches, scores, and predictions are made up.
"""

from __future__ import annotations

import math
import random
from collections.abc import Callable, Iterator
from dataclasses import FrozenInstanceError
from datetime import date, timedelta
from fractions import Fraction
from typing import Any

import pytest

from open_engine import (
    EvaluationError,
    GameFormat,
    Match,
    RatingFormat,
    ScoringType,
    WinPredictionGroup,
    group_win_predictions,
    prequential_predictions,
    replay_with_updates,
)

D = RatingFormat.DOUBLES
START = date(2026, 1, 1)
AS_OF = date(2026, 6, 1)

EDGES = [k / 10 for k in range(11)]
AROUND_EDGES = [
    value
    for edge in EDGES
    for value in (math.nextafter(edge, -math.inf), edge, math.nextafter(edge, math.inf))
    if 0.0 <= value <= 1.0
]


def _ledger() -> list[Match]:
    """120 made-up doubles matches, every tenth one win by 3, which has no modeled chance."""
    rng = random.Random(206)
    rows = []
    for i in range(120):
        ids = [f"syn-p{n}" for n in rng.sample(range(10), 4)]
        # A lower number is a stronger player, so the chances spread over many groups.
        strong_a = sum(int(p[5:]) for p in ids[:2]) < sum(int(p[5:]) for p in ids[2:])
        a_wins = strong_a if rng.random() < 0.85 else not strong_a
        low = rng.randrange(8)
        rows.append(
            Match(
                f"syn-m{i:03d}",
                (ids[0], ids[1]),
                (ids[2], ids[3]),
                ((11, low),) if a_wins else ((low, 11),),
                START + timedelta(days=i),
                D,
                game_format=GameFormat(ScoringType.SIDE_OUT, 11, 3 if i % 10 == 9 else 2),
            )
        )
    return rows


def _exact_table(pairs: list[tuple[float, bool]]) -> dict[int, tuple[Fraction, Fraction, int]]:
    """Group number to exact mean chance, exact win rate, and count, with no float arithmetic."""
    groups: dict[int, list[tuple[Fraction, bool]]] = {}
    for chance, won in pairs:
        exact = Fraction(chance)
        number = max(k for k in range(10) if Fraction(k / 10) <= exact)
        groups.setdefault(number, []).append((exact, won))
    return {
        number: (
            sum((c for c, _ in members), Fraction(0)) / len(members),
            Fraction(sum(1 for _, won in members if won), len(members)),
            len(members),
        )
        for number, members in groups.items()
    }


def _assert_matches_exact(
    groups: tuple[WinPredictionGroup, ...], pairs: list[tuple[float, bool]]
) -> None:
    exact = _exact_table(pairs)
    assert [g.lower for g in groups] == [n / 10 for n in sorted(exact)]
    assert [g.upper for g in groups] == [(n + 1) / 10 for n in sorted(exact)]
    for group, number in zip(groups, sorted(exact), strict=True):
        mean, rate, count = exact[number]
        assert group.count == count
        assert group.mean_predicted == pytest.approx(float(mean), rel=1e-15, abs=0.0)
        assert group.win_rate == pytest.approx(float(rate), rel=1e-15, abs=0.0)


# -- the table ---------------------------------------------------------------------


def test_a_table_worked_out_by_hand() -> None:
    pairs = [
        (0.75, True),
        (0.125, False),
        (0.9375, True),
        (0.75, False),
        (0.1875, True),
        (1.0, True),
        (0.75, True),
        (0.5, False),
        (0.75, True),
    ]
    assert group_win_predictions(pairs) == (
        WinPredictionGroup(lower=0.1, upper=0.2, mean_predicted=0.15625, win_rate=0.5, count=2),
        WinPredictionGroup(lower=0.5, upper=0.6, mean_predicted=0.5, win_rate=0.0, count=1),
        WinPredictionGroup(lower=0.7, upper=0.8, mean_predicted=0.75, win_rate=0.75, count=4),
        WinPredictionGroup(lower=0.9, upper=1.0, mean_predicted=0.96875, win_rate=1.0, count=2),
    )


def test_prequential_predictions_give_the_exact_table() -> None:
    predictions = prequential_predictions(_ledger(), burn_in_matches=2)
    pairs = [(p.win_probability, p.team_a_won) for p in predictions]
    modeled = [pair for pair in pairs if not math.isnan(pair[0])]
    assert 0 < len(modeled) < len(pairs)
    groups = group_win_predictions(pairs)
    assert len(groups) >= 5
    _assert_matches_exact(groups, modeled)


def test_match_updates_give_the_exact_table() -> None:
    ledger = _ledger()
    won = {m.match_id: m.games[0][0] > m.games[0][1] for m in ledger}
    updates = replay_with_updates(ledger, as_of=AS_OF).updates
    pairs = [(u.win_probability_a, won[u.match_id]) for u in updates]
    modeled = [(chance, result) for chance, result in pairs if chance is not None]
    assert 0 < len(modeled) < len(pairs)
    _assert_matches_exact(group_win_predictions(pairs), modeled)


@pytest.mark.parametrize("chance", AROUND_EDGES)
def test_each_chance_is_in_the_one_group_that_holds_it(chance: float) -> None:
    (group,) = group_win_predictions([(chance, True)])
    assert group.count == 1
    assert (group.lower, group.upper) in list(zip(EDGES, EDGES[1:], strict=False))
    assert group.lower <= chance
    assert chance < group.upper or chance == group.upper == 1.0


def test_counts_add_up_to_the_predictions_with_a_chance() -> None:
    pairs = [(chance, i % 2 == 0) for i, chance in enumerate(AROUND_EDGES)]
    groups = group_win_predictions([*pairs, (None, True), (math.nan, False)])
    assert sum(g.count for g in groups) == len(AROUND_EDGES)
    _assert_matches_exact(groups, pairs)


def test_means_are_not_rounded() -> None:
    chance = 0.123456789012345
    (group,) = group_win_predictions([(chance, True)])
    assert group.mean_predicted == chance
    (thirds,) = group_win_predictions([(0.5, True), (0.5, False), (0.5, False)])
    assert thirds.win_rate == 1 / 3


def test_int_chances_give_float_means() -> None:
    low, high = group_win_predictions([(0, False), (1, True)])
    assert (low.lower, low.mean_predicted, high.upper, high.mean_predicted) == (0.0, 0.0, 1.0, 1.0)
    for group in (low, high):
        assert type(group.mean_predicted) is float
        assert type(group.win_rate) is float
        assert type(group.count) is int


def test_the_order_of_the_predictions_does_not_matter() -> None:
    rng = random.Random(7)
    pairs = [(rng.uniform(0.6, 0.7), rng.random() < 0.6) for _ in range(500)]
    want = group_win_predictions(pairs)
    left_to_right = set()
    for _ in range(20):
        rng.shuffle(pairs)
        assert group_win_predictions(pairs) == want
        total = 0.0
        for chance, _ in pairs:
            total += chance
        left_to_right.add(total)
    assert len(left_to_right) > 1  # adding these one by one does depend on the order


def test_a_group_is_frozen() -> None:
    (group,) = group_win_predictions([(0.5, True)])
    with pytest.raises(FrozenInstanceError):
        group.count = 2  # type: ignore[misc]


# -- no modeled chance -------------------------------------------------------------


def test_no_predictions_give_no_groups() -> None:
    assert group_win_predictions([]) == ()


@pytest.mark.parametrize("missing", [None, math.nan], ids=["None", "NaN"])
def test_a_prediction_with_no_modeled_chance_is_skipped(missing: float | None) -> None:
    assert group_win_predictions([(missing, True), (missing, False)]) == ()
    kept = group_win_predictions([(missing, True), (0.5, False), (missing, True)])
    assert kept == group_win_predictions([(0.5, False)])


# -- input checks ------------------------------------------------------------------


def _ran(*args: object, **kwargs: object) -> Any:
    raise AssertionError("ran the caller's code")


class _LoudMeta(type):
    __eq__ = _ran
    __hash__ = type.__hash__


class _LoudTuple(tuple[object, ...]):
    __len__ = __iter__ = __getitem__ = __eq__ = __repr__ = _ran
    __hash__ = tuple.__hash__


class _LoudFloat(float):
    __eq__ = __lt__ = __le__ = __gt__ = __ge__ = __float__ = __repr__ = __str__ = _ran
    __hash__ = float.__hash__


class _LoudObject(metaclass=_LoudMeta):
    __eq__ = __lt__ = __le__ = __gt__ = __ge__ = __bool__ = __len__ = __repr__ = __str__ = _ran
    __float__ = __index__ = __iter__ = _ran
    __hash__ = object.__hash__

    @property
    def __class__(self) -> Any:
        return _ran()

    @__class__.setter
    def __class__(self, value: object) -> None:
        _ran()


TUPLE = r"predictions\[0\] must be a tuple of a chance and a result"
CHANCE_TYPE = r"the chance in predictions\[0\] must be None, an int, or a float"
CHANCE_RANGE = r"the chance in predictions\[0\] must be from 0 to 1, or NaN"
RESULT = r"the result in predictions\[0\] must be a bool"


@pytest.mark.parametrize(
    ("pair", "message"),
    [
        ([0.5, True], TUPLE + ", not list"),
        (0.5, TUPLE + ", not float"),
        (None, TUPLE + ", not NoneType"),
        ((), TUPLE + ", not a tuple of 0"),
        ((0.5,), TUPLE + ", not a tuple of 1"),
        ((0.5, True, 1), TUPLE + ", not a tuple of 3"),
        (("0.5", True), CHANCE_TYPE + ", not str"),
        ((True, True), CHANCE_TYPE + ", not bool"),
        ((Fraction(1, 2), True), CHANCE_TYPE + ", not Fraction"),
        ((-0.1, True), CHANCE_RANGE),
        ((math.nextafter(0.0, -1.0), True), CHANCE_RANGE),
        ((math.nextafter(1.0, 2.0), True), CHANCE_RANGE),
        ((math.inf, True), CHANCE_RANGE),
        ((-math.inf, True), CHANCE_RANGE),
        ((2, True), CHANCE_RANGE),
        ((10**5000, True), CHANCE_RANGE),
        ((0.5, 1), RESULT + ", not int"),
        ((0.5, None), RESULT + ", not NoneType"),
        # A skipped prediction's result is checked too.
        ((None, 1), RESULT + ", not int"),
        ((math.nan, 1), RESULT + ", not int"),
        # Each of these fails two adjacent checks: the first one is reported.
        (("0.5", True, 1), TUPLE + ", not a tuple of 3"),
        ((2.0, 1), CHANCE_RANGE),
    ],
)
def test_a_bad_pair_is_rejected(pair: Any, message: str) -> None:
    with pytest.raises(EvaluationError, match=f"^{message}$"):
        group_win_predictions([pair])


# Built inside the test: pytest reads a parameter's __class__ to name the case.
@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda: _LoudTuple((0.5, True)), TUPLE + ", not _LoudTuple"),
        (lambda: _LoudObject(), TUPLE + ", not _LoudObject"),
        (lambda: (_LoudFloat(0.5), True), CHANCE_TYPE + ", not _LoudFloat"),
        (lambda: (_LoudFloat(2.0), True), CHANCE_TYPE + ", not _LoudFloat"),
        (lambda: (_LoudObject(), True), CHANCE_TYPE + ", not _LoudObject"),
        (lambda: (0.5, _LoudObject()), RESULT + ", not _LoudObject"),
    ],
)
def test_a_bad_pair_runs_none_of_its_own_code(make: Callable[[], Any], message: str) -> None:
    with pytest.raises(EvaluationError, match=f"^{message}$"):
        group_win_predictions([make()])


def test_the_error_names_the_position_of_the_first_bad_pair() -> None:
    pairs: list[Any] = [(0.5, True), (None, False), (0.5, "won"), "not a pair"]
    with pytest.raises(EvaluationError, match=r"^the result in predictions\[2\] must be a bool"):
        group_win_predictions(pairs)


def test_the_predictions_are_read_once_before_any_is_checked() -> None:
    read = []

    def rows() -> Iterator[Any]:
        for row in ("not a pair", (0.5, True)):
            read.append(row)
            yield row

    with pytest.raises(EvaluationError, match=r"predictions\[0\]"):
        group_win_predictions(rows())
    assert len(read) == 2
    assert group_win_predictions(iter([(0.5, True)])) == group_win_predictions([(0.5, True)])

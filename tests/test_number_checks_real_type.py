"""
Number checks test a value's real type (issue #223).

docs/behavior.md ("Input types") says that an object whose __class__ only
claims a type is rejected. These tests pass such an object as a number at
each entry point that reads one. All ids are synthetic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from datetime import date
from typing import Any

import pytest

from open_engine import (
    Config,
    ConfigError,
    ExternalRatingSnapshot,
    InvalidSeedError,
    Match,
    Player,
    RatingEngine,
    RatingFormat,
    RatingState,
    ScoringType,
    SnapshotError,
    evaluate,
    fit_scale,
    fit_win_calibration,
    prequential_predictions,
    replay,
    replay_with_updates,
)

D = RatingFormat.DOUBLES
AS_OF = date(2026, 11, 1)
CAPTURED = date(2026, 10, 1)
LEDGER = [Match("m1", ("syn-p", "syn-q"), ("syn-r", "syn-s"), ((11, 7),), date(2026, 10, 5), D)]
HONEST_READS = range(13)


class ClaimsNumber:
    """Not a number, but its __class__ claims one. Its operators act as 3.0 or say yes."""

    def __init__(self, kind: type, honest_reads: int) -> None:
        self._kind = kind
        self._honest_reads = honest_reads

    @property  # type: ignore[misc]
    def __class__(self) -> type:
        if self._honest_reads > 0:
            self._honest_reads -= 1
            return ClaimsNumber
        return self._kind

    def __float__(self) -> float:
        return 3.0

    def __int__(self) -> int:
        return 3

    def __hash__(self) -> int:
        return 3

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False

    def _yes(self, other: object) -> bool:
        return True

    __lt__ = __le__ = __gt__ = __ge__ = _yes

    def _three(self, other: object) -> float:
        return 3.0

    __add__ = __radd__ = __sub__ = __rsub__ = _three
    __mul__ = __rmul__ = __truediv__ = __rtruediv__ = _three


class IntSub(int):
    """An honest int subclass."""


class FloatSub(float):
    """An honest float subclass."""


both_kinds = pytest.mark.parametrize("kind", [int, float], ids=["int", "float"])


# ---------------------------------------------------------------------------
# Seeds
# ---------------------------------------------------------------------------


def _external_state() -> RatingState:
    snapshot = ExternalRatingSnapshot("external_standard", 4.0, CAPTURED, 60.0)
    return RatingEngine().seed_external_rating("syn-p", D, snapshot)


def _add_player(seed: Player) -> None:
    engine = RatingEngine()
    try:
        engine.add_player(seed)
    except InvalidSeedError:
        assert not engine.players
        raise


def _resume(seed: Player) -> None:
    snapshot = replay(LEDGER, as_of=AS_OF).to_snapshot()
    replay(LEDGER, [seed], as_of=AS_OF, from_snapshot=snapshot)


SEED_ENTRIES: dict[str, Callable[[Player], object]] = {
    "add_player": _add_player,
    "replay": lambda seed: replay(LEDGER, [seed], as_of=AS_OF),
    "replay_with_updates": lambda seed: replay_with_updates(LEDGER, [seed], as_of=AS_OF),
    "resume": _resume,
    "predictions_live": lambda seed: prequential_predictions(LEDGER, [seed], mode="live"),
    "predictions_scheduled": lambda seed: prequential_predictions(LEDGER, [seed], mode="scheduled"),
    "evaluate": lambda seed: evaluate(LEDGER, [seed]),
    "fit_scale": lambda seed: fit_scale(LEDGER, [seed]),
    "fit_win_calibration": lambda seed: fit_win_calibration(LEDGER, [seed]),
}
SEED_FIELDS = {
    "rating": "a finite number",
    "rd": "a finite number",
    "initial_rating": "a finite number",
    "initial_source_reliability": "a finite number",
    "matches_played": "an int",
    "verified_matches_played": "an int",
    "live_updates_since_replay": "an int",
    "inherited_live_updates": "an int",
}


@both_kinds
@pytest.mark.parametrize("field", SEED_FIELDS)
@pytest.mark.parametrize("entry", SEED_ENTRIES)
def test_seed_number_that_only_claims_to_be_one_is_rejected(
    entry: str, field: str, kind: type
) -> None:
    message = f"^Seed for syn-a in doubles: {field} must be {SEED_FIELDS[field]}$"
    for reads in HONEST_READS:
        state = replace(_external_state(), **{field: ClaimsNumber(kind, reads)})
        with pytest.raises(InvalidSeedError, match=message):
            SEED_ENTRIES[entry](Player("syn-a", {D: state}))


@both_kinds
@pytest.mark.parametrize("field", ["rating", "reliability"])
def test_external_number_that_only_claims_to_be_one_is_rejected(field: str, kind: type) -> None:
    for reads in HONEST_READS:
        numbers: dict[str, Any] = {"rating": 4.0, "reliability": 60.0}
        numbers[field] = ClaimsNumber(kind, reads)
        snapshot = ExternalRatingSnapshot("external_standard", captured_on=CAPTURED, **numbers)
        engine = RatingEngine()
        with pytest.raises(InvalidSeedError, match=f"^External {field} must be a finite number$"):
            engine.seed_external_rating("syn-p", D, snapshot)
        assert not engine.players


def test_seed_number_subclasses_are_stored_as_plain_numbers() -> None:
    state = replace(
        _external_state(),
        rating=FloatSub(4.0),
        initial_rating=IntSub(4),
        initial_source_reliability=FloatSub(60.0),
        matches_played=IntSub(0),
    )
    engine = RatingEngine()
    engine.add_player(Player("syn-p", {D: state}))
    stored = engine.state("syn-p", D)
    assert (type(stored.rating), stored.rating) == (float, 4.0)
    assert (type(stored.initial_rating), stored.initial_rating) == (int, 4)
    assert type(stored.initial_source_reliability) is float
    assert stored.initial_source_reliability == 60.0
    assert (type(stored.matches_played), stored.matches_played) == (int, 0)


def test_external_number_subclasses_are_stored_as_plain_numbers() -> None:
    snapshot = ExternalRatingSnapshot("external_standard", IntSub(4), CAPTURED, FloatSub(60.0))
    stored = RatingEngine().seed_external_rating("syn-p", D, snapshot)
    assert (type(stored.rating), stored.rating) == (int, 4)
    assert type(stored.initial_source_reliability) is float
    assert stored.initial_source_reliability == 60.0


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def _with_value(name: str) -> Callable[[object], dict[str, Any]]:
    given = dict(getattr(Config(), name))
    first = next(iter(given))
    return lambda number: {name: {**given, first: number}}


CONFIG_NUMBERS: dict[str, tuple[Callable[[object], dict[str, Any]], str]] = {
    "number": (lambda n: {"win_weight": n}, "win_weight must be a finite number"),
    "whole": (lambda n: {"diversity_target": n}, "diversity_target must be a whole number"),
    "optional": (
        lambda n: {"max_singles_rating_gap": n},
        "max_singles_rating_gap must be None or a finite number",
    ),
    **{
        name: (_with_value(name), f"{name} values must be finite numbers")
        for name in (
            "scale_by_scoring",
            "win_calibration_by_scoring",
            "match_weights",
            "game_length_weights",
        )
    },
    "game_length": (
        lambda n: {"game_length_weights": {n: 1.0}},
        "game_length_weights keys must be whole numbers",
    ),
    "format_points": (
        lambda n: {"allowed_game_formats": {(ScoringType.RALLY, n)}},
        r"allowed_game_formats entries must be \(scoring type, whole number\) pairs",
    ),
}


@both_kinds
@pytest.mark.parametrize("case", CONFIG_NUMBERS)
def test_config_number_that_only_claims_to_be_one_is_rejected(case: str, kind: type) -> None:
    arguments, message = CONFIG_NUMBERS[case]
    for reads in HONEST_READS:
        with pytest.raises(ConfigError, match=f"^{message}$"):
            Config(**arguments(ClaimsNumber(kind, reads)))


def test_config_number_subclasses_are_stored_as_plain_numbers() -> None:
    config = Config(
        win_weight=FloatSub(0.5),
        diversity_target=IntSub(7),
        game_length_weights={**Config().game_length_weights, IntSub(12): FloatSub(1.0)},
    )
    assert (type(config.win_weight), config.win_weight) == (float, 0.5)
    assert (type(config.diversity_target), config.diversity_target) == (int, 7)
    length, weight = list(config.game_length_weights.items())[-1]
    assert (type(length), length) == (int, 12)
    assert (type(weight), weight) == (float, 1.0)


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------


def _snapshot() -> dict[str, Any]:
    seed = Player("syn-p", {D: _external_state()})
    return replay(LEDGER, [seed], as_of=AS_OF).to_snapshot()


def _state_of(snapshot: dict[str, Any]) -> dict[str, Any]:
    player = next(p for p in snapshot["players"] if p["id"] == "syn-p")
    state: dict[str, Any] = player["ratings"][D.value]
    return state


SNAPSHOT_ENTRIES: dict[str, Callable[[dict[str, Any]], object]] = {
    "from_snapshot": RatingEngine.from_snapshot,
    "resume": lambda snapshot: replay(LEDGER, as_of=AS_OF, from_snapshot=snapshot),
}
COUNT = r"a nonnegative int no larger than 2\*\*63 - 1"
SNAPSHOT_NUMBERS: dict[str, tuple[Callable[[dict[str, Any]], dict[str, Any]], str]] = {
    "rating": (_state_of, "a finite number"),
    "rd": (_state_of, "a finite number"),
    "initial_rating": (_state_of, "a finite number"),
    "initial_source_reliability": (_state_of, "a finite number or null"),
    "matches_played": (_state_of, COUNT),
    "verified_matches_played": (_state_of, COUNT),
    "live_updates_since_replay": (_state_of, COUNT),
    "inherited_live_updates": (_state_of, COUNT),
    "matches_considered": (lambda snapshot: snapshot["replay_info"], COUNT),
    "matches_counted": (lambda snapshot: snapshot["replay_info"], COUNT),
}


@both_kinds
@pytest.mark.parametrize("field", SNAPSHOT_NUMBERS)
@pytest.mark.parametrize("entry", SNAPSHOT_ENTRIES)
def test_snapshot_number_that_only_claims_to_be_one_is_rejected(
    entry: str, field: str, kind: type
) -> None:
    holder, expected = SNAPSHOT_NUMBERS[field]
    for reads in HONEST_READS:
        snapshot = _snapshot()
        holder(snapshot)[field] = ClaimsNumber(kind, reads)
        with pytest.raises(SnapshotError, match=rf"\.{field} must be {expected}"):
            SNAPSHOT_ENTRIES[entry](snapshot)


def test_snapshot_number_subclasses_are_stored_as_plain_numbers() -> None:
    snapshot = _snapshot()
    state = _state_of(snapshot)
    rating = state["rating"]
    state["rating"] = FloatSub(rating)
    state["matches_played"] = IntSub(1)
    stored = RatingEngine.from_snapshot(snapshot).state("syn-p", D)
    assert (type(stored.rating), stored.rating) == (float, rating)
    assert (type(stored.matches_played), stored.matches_played) == (int, 1)

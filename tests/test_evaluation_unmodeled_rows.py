"""A row with no win probability does not abort evaluation or the calibration fits
(issue #221).

A row that record rejects costs no win probability work, and a counted match
whose win probability is too large to compute keeps its point share. All ids
are synthetic.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import pytest

from open_engine import (
    Config,
    EvaluationError,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchType,
    Player,
    RatingEngine,
    RatingFormat,
    RejectionReason,
    ScoringType,
    evaluate,
    fit_scale,
    fit_win_calibration,
    match_win_probability,
    prequential_predictions,
)

Mode = Literal["live", "scheduled"]

START = date(2026, 1, 5)
FUNCTIONS = (prequential_predictions, evaluate, fit_scale, fit_win_calibration)

both_modes = pytest.mark.parametrize("mode", ["live", "scheduled"])
every_function = pytest.mark.parametrize("function", FUNCTIONS, ids=lambda f: f.__name__)


def _match(
    match_id: str,
    day: int,
    games: tuple[tuple[int, int], ...] = ((11, 5),),
    *,
    team_a: tuple[str, ...] = ("a", "b"),
    game_format: GameFormat | None = None,
    best_of: int = 1,
    match_type: MatchType = MatchType.LEAGUE,
    confirmed_by: frozenset[str] = frozenset(),
) -> Match:
    return Match(
        match_id,
        team_a,
        ("c", "d"),
        games,
        START + timedelta(days=day),
        RatingFormat.DOUBLES,
        game_format=game_format or GameFormat(ScoringType.SIDE_OUT, 11),
        best_of=best_of,
        match_type=match_type,
        confirmed_by=confirmed_by,
    )


# The default burn-in is 5 matches, so the last 5 of these are predicted.
BASE = [_match(f"m{i}", i) for i in range(10)]

UNCAPPED_5001 = GameFormat(ScoringType.SIDE_OUT, 5001)
TOO_LONG_GAME = _match("long-game", 20, ((5001, 4990),), game_format=UNCAPPED_5001)
TOO_MANY_GAMES = _match("many-games", 20, ((11, 5),) * 1501, best_of=3001)


def _seed(player_id: str, rating: float) -> Player:
    engine = RatingEngine()
    snapshot = ExternalRatingSnapshot("synthetic", rating, date(2025, 12, 1), 60.0)
    engine.seed_external_rating(player_id, RatingFormat.DOUBLES, snapshot)
    return engine.player(player_id)


@dataclass(frozen=True)
class RejectedRow:
    """A ledger, and a row dated last in it that record rejects for reason."""

    reason: RejectionReason
    row: Match
    ledger: tuple[Match, ...] = tuple(BASE)
    cfg: Config = Config()
    seeds: tuple[Player, ...] = ()


def _self_reported(match_id: str, day: int, confirmed_by: frozenset[str]) -> Match:
    return _match(match_id, day, match_type=MatchType.SELF_REPORTED, confirmed_by=confirmed_by)


REJECTED_ROWS = [
    RejectedRow(
        RejectionReason.GAME_FORMAT_NOT_ACCEPTED,
        _match(
            "x", 20, ((3000, 100),), game_format=GameFormat(ScoringType.SIDE_OUT, 3000, cap=3001)
        ),
    ),
    RejectedRow(
        RejectionReason.POSSIBLE_DUPLICATE,
        _match("x", 9),
        cfg=Config(reject_content_duplicates=True),
    ),
    RejectedRow(
        RejectionReason.SELF_REPORTED_UNCONFIRMED, _self_reported("x", 20, frozenset({"a"}))
    ),
    RejectedRow(
        RejectionReason.SELF_REPORTED_REPEAT_LIMIT,
        _self_reported("x", 20, frozenset({"a", "c"})),
        ledger=(*BASE, *(_self_reported(f"s{i}", 10 + i, frozenset({"a", "c"})) for i in range(4))),
    ),
    RejectedRow(
        RejectionReason.DOUBLES_PARTNER_GAP,
        _match("x", 20, team_a=("high", "low")),
        cfg=Config(max_doubles_partner_gap=1.0),
        seeds=(_seed("high", 6.0), _seed("low", 3.0)),
    ),
]


@both_modes
def test_base_ledger_gives_five_predictions(mode: Mode) -> None:
    assert len(prequential_predictions(BASE, mode=mode)) == 5
    assert evaluate(BASE, mode=mode).matches_scored == 5
    assert fit_scale(BASE, mode=mode).fitted.matches_scored == 5
    assert fit_win_calibration(BASE, mode=mode).n == 5


def test_record_rejects_the_uncapped_format_to_5001() -> None:
    result = RatingEngine().record(TOO_LONG_GAME)
    assert not result.counted
    assert result.reason is RejectionReason.GAME_FORMAT_NOT_ACCEPTED


@both_modes
@every_function
def test_rejected_row_with_no_computable_chance_changes_nothing(
    function: Callable[..., object], mode: Mode
) -> None:
    assert function([*BASE, TOO_LONG_GAME], mode=mode) == function(BASE, mode=mode)


@pytest.mark.parametrize("case", REJECTED_ROWS, ids=lambda case: case.reason.name)
def test_rejected_rows_are_eligible_and_rejected_for_their_reason(case: RejectedRow) -> None:
    engine = RatingEngine(case.cfg)
    for seed in case.seeds:
        engine.add_player(seed)
    assert all(engine.record(match).counted for match in case.ledger)
    for player_id in case.row.team_a + case.row.team_b:
        state = engine.state(player_id, RatingFormat.DOUBLES)
        assert state.initial_source_date is not None or state.matches_played >= 5
    assert engine.record(case.row).reason is case.reason


@both_modes
@every_function
@pytest.mark.parametrize("case", REJECTED_ROWS, ids=lambda case: case.reason.name)
def test_rejected_row_costs_no_win_probability_work(
    case: RejectedRow,
    function: Callable[..., object],
    mode: Mode,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[float, GameFormat, int]] = []

    def spy(p: float, game_format: GameFormat, best_of: int) -> float:
        calls.append((p, game_format, best_of))
        # The game to 3000 takes seconds to compute. A call for it already
        # fails this test, so do not also wait for its value.
        return (
            0.5 if game_format.points_to == 3000 else match_win_probability(p, game_format, best_of)
        )

    monkeypatch.setattr("open_engine._math.match_win_probability", spy)
    base_result = function(case.ledger, case.seeds, cfg=case.cfg, mode=mode)
    base_calls = calls.copy()
    calls.clear()

    assert function([*case.ledger, case.row], case.seeds, cfg=case.cfg, mode=mode) == base_result
    assert calls == base_calls
    if function is prequential_predictions:
        assert isinstance(base_result, list)
        assert len(calls) == len(base_result) >= 5


ACCEPTS_5001 = Config(
    allowed_game_formats=Config().allowed_game_formats | {(ScoringType.SIDE_OUT, 5001)},
    game_length_weights={**Config().game_length_weights, 5001: 1.0},
)
UNMODELED = [
    pytest.param(TOO_MANY_GAMES, Config(), id="best_of-3001"),
    pytest.param(TOO_LONG_GAME, ACCEPTS_5001, id="game-to-5001"),
]


@both_modes
@pytest.mark.parametrize(("row", "cfg"), UNMODELED)
def test_counted_match_with_no_computable_chance_is_predicted_without_one(
    row: Match, cfg: Config, mode: Mode
) -> None:
    predictions = prequential_predictions([*BASE, row], cfg=cfg, mode=mode)
    assert len(predictions) == 6
    assert predictions[:5] == prequential_predictions(BASE, cfg=cfg, mode=mode)
    last = predictions[-1]
    assert last.match_id == row.match_id
    assert math.isnan(last.win_probability_raw)
    assert math.isnan(last.win_probability)
    assert 0.0 < last.expected < 1.0


@both_modes
@pytest.mark.parametrize(("row", "cfg"), UNMODELED)
def test_counted_match_with_no_computable_chance_is_scored_on_point_share(
    row: Match, cfg: Config, mode: Mode
) -> None:
    ledger = [*BASE, row]
    assert evaluate(ledger, cfg=cfg, mode=mode).matches_scored == 6
    assert fit_scale(ledger, cfg=cfg, mode=mode).fitted.matches_scored == 6


@both_modes
@pytest.mark.parametrize(("row", "cfg"), UNMODELED)
def test_win_calibration_fit_skips_a_match_with_no_computable_chance(
    row: Match, cfg: Config, mode: Mode
) -> None:
    fit = fit_win_calibration([*BASE, row], cfg=cfg, mode=mode)
    assert fit.n == 5
    assert fit == fit_win_calibration(BASE, cfg=cfg, mode=mode)


@both_modes
def test_ledger_whose_only_eligible_row_has_no_computable_chance(mode: Mode) -> None:
    ledger = [*BASE[:5], TOO_MANY_GAMES]
    assert evaluate(ledger, mode=mode).matches_scored == 1
    with pytest.raises(EvaluationError, match="no predictions with a modeled win probability"):
        fit_win_calibration(ledger, mode=mode)

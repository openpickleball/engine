"""Scheduled predictions equal ones built from a real replay for each window (issue #222).

The reference here follows the rule in docs/behavior.md ("Prequential
predictions") with the public replay. A match on day d is predicted from a
replay of the matches on or before the last replay date before d, then the
matches after that date are recorded live. prequential_predictions must give
the same predictions, to the last bit, in both modes. All ids are synthetic.
"""

from __future__ import annotations

import copy
import dataclasses
import itertools
import math
import random
from collections import Counter
from datetime import date, timedelta

import pytest

from open_engine import (
    Config,
    EvaluationError,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchResult,
    MatchStatus,
    MatchType,
    Player,
    PrequentialPrediction,
    RatingEngine,
    RatingFormat,
    RejectionReason,
    ledger_order,
    match_win_probability,
    prequential_predictions,
    replay,
)
from open_engine._evaluation import _is_established

D = RatingFormat.DOUBLES
S = RatingFormat.SINGLES
MX = RatingFormat.MIXED_DOUBLES
START = date(2025, 3, 3)
BURN_IN = 2
WIN_BY_3 = GameFormat(win_by=3)


def _day(days: int) -> date:
    return START + timedelta(days=days)


SEED_DAY = _day(24)
CONFIGS = {
    "default": Config(),
    "v1": Config.published("v1"),
    "filters": Config(
        reject_content_duplicates=True, max_singles_rating_gap=0.5, max_doubles_partner_gap=0.8
    ),
}
ANCHORS = {"unset": None, "year early": _day(-365), "after first match": _day(10)}
INTERVALS = (1, 7, 30)
SCORE_FROM = {"unset": None, "mid-window": _day(34), "after last match": _day(400)}


def _doubles(match_id: str, day: int, teams: str, **changes: object) -> Match:
    """A doubles match between single-letter players: "ab cd" is a and b against c and d."""
    team_a, team_b = teams.split()
    row = Match(match_id, tuple(team_a), tuple(team_b), ((11, 6),), _day(day), D)
    return dataclasses.replace(row, **changes)  # type: ignore[arg-type]


def _build_ledger() -> list[Match]:
    rng = random.Random(222)
    rows = [_doubles("start", 0, "ab de")]
    for i in range(24):
        ids = "".join(rng.sample("abcdefg", 4))
        loser = rng.randint(0, 9)
        games = ((11, loser),) if rng.random() < 0.5 else ((loser, 11),)
        rows.append(
            _doubles(
                f"r{i:02d}",
                rng.randint(1, 60),
                f"{ids[:2]} {ids[2:]}",
                games=games,
                rating_format=(D, D, MX)[i % 3],
                match_type=(MatchType.TOURNAMENT, MatchType.REC_VERIFIED)[i % 2],
            )
        )
    # y and z have imported baselines dated on SEED_DAY, day 24.
    rows += [
        _doubles("seed-before-1", 8, "ay bc"),
        _doubles("seed-before-2", 20, "de yf"),
        _doubles("seed-same-day", 24, "ay de"),
        _doubles("seed-after", 27, "by cd"),
        Match("singles-before", ("y",), ("z",), ((11, 3),), _day(12), S),
        Match("singles-after", ("y",), ("z",), ((11, 3),), _day(29), S),
    ]
    rows += [
        _doubles(
            f"repeat-{i}",
            day,
            "ab cd",
            games=((11, i),),
            match_type=MatchType.SELF_REPORTED,
            confirmed_by=frozenset("ac"),
        )
        for i, day in enumerate((6, 9, 18, 33, 41, 58))
    ]
    rows += [
        _doubles("unconfirmed", 15, "ab ef", match_type=MatchType.SELF_REPORTED),
        _doubles("content-1", 36, "ae bf", games=((11, 2),)),
        _doubles("content-2", 36, "bf ae", games=((2, 11),)),
        _doubles("no-chance", 38, "ac bd", games=((11, 5),), game_format=WIN_BY_3),
        _doubles("short-format", 39, "ac bd", games=((9, 5),), game_format=GameFormat(points_to=9)),
        _doubles("forfeit", 21, "ac bd", games=(), status=MatchStatus.FORFEIT),
        _doubles("retired", 34, "ac bd", games=(), status=MatchStatus.RETIRED),
    ]
    # Two matches on days that are replay dates under each anchor and interval.
    rows += [
        _doubles(f"day-{day}-{i}", day, teams)
        for day in (10, 25, 30, 55)
        for i, teams in enumerate(("ad be", "cf ag"))
    ]
    rng.shuffle(rows)
    return rows


def _seed(player_id: str, doubles: float, singles: float) -> Player:
    engine = RatingEngine()
    for fmt, rating in ((D, doubles), (S, singles)):
        engine.seed_external_rating(
            player_id, fmt, ExternalRatingSnapshot("synthetic", rating, SEED_DAY)
        )
    return copy.deepcopy(engine.players[player_id])


LEDGER = _build_ledger()
ORDERED = sorted(LEDGER, key=ledger_order)
SEEDS = [_seed("y", 4.1, 4.6), _seed("z", 3.6, 3.4)]


def _replay_date(played_on: date, anchor: date | None, interval: int) -> date:
    """The last replay date strictly before played_on."""
    step = timedelta(days=interval)
    day = anchor or min(m.played_on for m in LEDGER if m.status is MatchStatus.COMPLETED)
    while day >= played_on:
        day -= step
    while day + step < played_on:
        day += step
    return day


def _config(name: str, interval: int) -> Config:
    return dataclasses.replace(CONFIGS[name], replay_interval_days=interval)


def _reference_prediction(engine: RatingEngine, match: Match) -> PrequentialPrediction:
    """The prediction for a match that the engine has not recorded yet."""
    teams = (match.team_a, match.team_b, match.rating_format)
    expected = engine.predict_point_share(*teams, match.game_format.scoring)
    try:
        raw = match_win_probability(expected, match.game_format, match.best_of)
        calibrated = engine.predict_win_probability(*teams, match.game_format, match.best_of)
    except EvaluationError:
        raw = calibrated = math.nan
    points_a = sum(a for a, _ in match.games)
    return PrequentialPrediction(
        match_id=match.match_id,
        played_on=match.played_on,
        players=match.team_a + match.team_b,
        expected=expected,
        actual=points_a / sum(a + b for a, b in match.games),
        team_a_won=sum(1 if a > b else -1 for a, b in match.games) > 0,
        win_probability_raw=raw,
        win_probability=calibrated,
    )


def _reference(name: str, anchor: date | None, interval: int) -> list[PrequentialPrediction]:
    """Every scheduled prediction with no score_from, each window from its own replay."""
    cfg = _config(name, interval)
    predictions = []
    for replay_date, window in itertools.groupby(
        ORDERED, key=lambda m: _replay_date(m.played_on, anchor, interval)
    ):
        # replay refuses a seed dated after as_of, so as_of can be later than
        # the replay date. The rows are still only those up to that date.
        engine = replay(
            [m for m in LEDGER if m.played_on <= replay_date],
            SEEDS,
            cfg=cfg,
            as_of=max(replay_date, SEED_DAY),
        )
        for match in window:
            eligible = match.status is MatchStatus.COMPLETED and _is_established(
                engine, match, BURN_IN
            )
            prediction = _reference_prediction(engine, match) if eligible else None
            if engine.record(match).counted and prediction is not None:
                predictions.append(prediction)
    return predictions


def _exact(prediction: PrequentialPrediction) -> dict[str, object]:
    """Every field, floats as float.hex(), so NaN equals NaN and nothing else is rounded."""
    values = {f.name: getattr(prediction, f.name) for f in dataclasses.fields(prediction)}
    return {k: v.hex() if type(v) is float else v for k, v in values.items()}


@pytest.mark.parametrize("name", CONFIGS)
@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("anchor", ANCHORS)
def test_both_modes_equal_a_replay_for_each_window(name: str, interval: int, anchor: str) -> None:
    reference = _reference(name, ANCHORS[anchor], interval)
    for label, first in SCORE_FROM.items():
        # score_from changes no rating. It only leaves out the matches before it.
        expected = [_exact(p) for p in reference if first is None or p.played_on >= first]
        assert bool(expected) == (label != "after last match")
        for mode in ("live", "scheduled"):
            predictions = prequential_predictions(
                LEDGER,
                SEEDS,
                cfg=_config(name, interval),
                burn_in_matches=BURN_IN,
                mode=mode,  # type: ignore[arg-type]
                score_from=first,
                anchor=ANCHORS[anchor],
            )
            assert [_exact(p) for p in predictions] == expected, (label, mode)


# ---------------------------------------------------------------------------
# The ledger has every case the comparison is meant to cover
# ---------------------------------------------------------------------------


def _results(name: str) -> dict[str, MatchResult]:
    engine = RatingEngine(CONFIGS[name])
    for seed in SEEDS:
        engine.add_player(copy.deepcopy(seed))
    return {m.match_id: engine.record(m) for m in ORDERED}


@pytest.mark.parametrize("name", CONFIGS)
def test_ledger_has_each_kind_of_match(name: str) -> None:
    results = _results(name)
    reasons = {match_id: r.reason for match_id, r in results.items() if not r.counted}

    # A seed dated mid-ledger, with counted matches of that player on both sides.
    assert ORDERED[0].played_on < SEED_DAY < ORDERED[-1].played_on
    for match_id in ("seed-before-1", "seed-before-2", "seed-same-day"):
        assert results[match_id].counted and results[match_id].frozen == ("y",)
    assert results["seed-after"].counted and not results["seed-after"].frozen
    assert reasons["singles-before"] is RejectionReason.BEFORE_IMPORTED_BASELINE

    # Self-reported repeats reach the limit.
    repeats = [f"repeat-{i}" for i in range(6)]
    assert [results[r].counted for r in repeats] == [True] * 4 + [False] * 2
    assert reasons["repeat-4"] is RejectionReason.SELF_REPORTED_REPEAT_LIMIT

    # Repeated content, and the rejections that only the filters turn on.
    if name == "filters":
        assert reasons["content-2"] is RejectionReason.POSSIBLE_DUPLICATE
        assert reasons["singles-after"] is RejectionReason.SINGLES_RATING_GAP
    else:
        assert results["content-2"].counted
        assert results["content-2"].possible_duplicate_of == "content-1"
        assert results["singles-after"].counted

    assert reasons["unconfirmed"] is RejectionReason.SELF_REPORTED_UNCONFIRMED
    assert reasons["short-format"] is RejectionReason.GAME_FORMAT_NOT_ACCEPTED
    for match_id in ("forfeit", "retired"):
        assert reasons[match_id] is RejectionReason.MATCH_NOT_COMPLETED

    # Category matches that also update overall doubles.
    parents = [r.parent for r in results.values() if r.counted and r.rating_format is MX]
    assert any(p is not None and p.counted for p in parents)

    # A counted match with no modeled chance to win is predicted, with NaN.
    predicted = {p.match_id: p for p in _reference(name, None, 7)}
    assert math.isnan(predicted["no-chance"].win_probability_raw)
    assert math.isnan(predicted["no-chance"].win_probability)


@pytest.mark.parametrize("interval", INTERVALS)
@pytest.mark.parametrize("anchor", ANCHORS)
def test_ledger_has_matches_on_window_edges(interval: int, anchor: str) -> None:
    def window(day: date) -> date:
        return _replay_date(day, ANCHORS[anchor], interval)

    days = Counter(m.played_on for m in ORDERED)
    # A replay date is the start of the window of the day after it.
    on_replay_dates = [d for d in days if window(d + timedelta(days=1)) == d and d != START]
    assert any(days[d] > 1 for d in on_replay_dates)
    # A seed later than a replay date that a window with matches starts from.
    assert any(window(d) < SEED_DAY for d in days)
    # Counted self-reported repeats fall in more than one window.
    repeats = [m.played_on for m in ORDERED if m.match_id in {f"repeat-{i}" for i in range(4)}]
    assert len({window(d) for d in repeats}) > 1
    # score_from falls inside a window: matches of that window are on both sides.
    if interval > 1:
        first = SCORE_FROM["mid-window"]
        assert first is not None
        same = [d for d in days if window(d) == window(first)]
        assert min(same) < first <= max(same)

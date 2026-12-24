"""The self-reported repeat limit when matches arrive out of play order.

A live engine applies matches in arrival order. The repeat count for a
self-reported match includes the counted matches of the same two teams on
both sides of its date, so sending the newest match first does not avoid the
limit. All player and match ids are synthetic.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta

import pytest

from open_engine import (
    Config,
    ExternalRatingSnapshot,
    Match,
    MatchType,
    RatingEngine,
    RatingFormat,
    RejectionReason,
    ledger_order,
    replay,
)

D = RatingFormat.DOUBLES
MX = RatingFormat.MIXED_DOUBLES
DM = RatingFormat.DOUBLES_MEN
DW = RatingFormat.DOUBLES_WOMEN
DOUBLES_FORMATS = (D, MX, DM, DW)

START = date(2026, 1, 5)
AS_OF = date(2026, 12, 1)
ROWS = 40
LIMIT = 4
PLAYERS = ("p1", "p2", "p3", "p4", "p5")

CONFIGS = [
    pytest.param(Config(), id="default"),
    pytest.param(Config.published("v1"), id="v1"),
]


def _match(
    played_on: date,
    rating_format: RatingFormat = D,
    team_a: tuple[str, ...] = ("a1", "a2"),
    team_b: tuple[str, ...] = ("b1", "b2"),
    score: tuple[int, int] = (11, 0),
    match_id: str | None = None,
) -> Match:
    """A confirmed self-reported match, an 11-0 win for team_a by default."""
    return Match(
        match_id or f"{rating_format.value}-{played_on.isoformat()}",
        team_a,
        team_b,
        (score,),
        played_on,
        rating_format,
        MatchType.SELF_REPORTED,
        confirmed_by=frozenset({team_a[0], team_b[0]}),
    )


def _day(day: int) -> date:
    return START + timedelta(days=day)


def _counted(engine: RatingEngine, rows: Iterable[Match]) -> int:
    """Record rows in the given order and return how many counted."""
    return sum(engine.record(match).counted for match in rows)


def _random_ledger(seed: int) -> list[Match]:
    """Forty matches in arrival order, most of them between the same two teams."""
    rng = random.Random(seed)
    rows = []
    for i in range(ROWS):
        four = rng.sample(PLAYERS, 4) if rng.random() < 0.4 else list(PLAYERS[:4])
        rows.append(
            _match(
                _day(rng.randrange(250)),
                rng.choice(DOUBLES_FORMATS),
                (four[0], four[1]),
                (four[2], four[3]),
                (11, rng.randrange(10)),
                f"r{seed}-{i}",
            )
        )
    return rows


@pytest.mark.parametrize("cfg", CONFIGS)
def test_newest_first_gains_no_more_than_oldest_first(cfg: Config) -> None:
    rows = [_match(_day(day)) for day in range(ROWS)]
    oldest_first = RatingEngine(cfg)
    newest_first = RatingEngine(cfg)
    assert _counted(oldest_first, rows) == LIMIT
    assert _counted(newest_first, reversed(rows)) == LIMIT
    for player_id in ("a1", "a2", "b1", "b2"):
        # Not exactly equal: the four that count fall on other dates.
        assert newest_first.state(player_id, D).rating == pytest.approx(
            oldest_first.state(player_id, D).rating, abs=5e-4
        )


def test_newest_first_shares_the_limit_across_doubles_formats() -> None:
    rows = [_match(_day(day), DOUBLES_FORMATS[day % 4]) for day in range(ROWS)]
    engine = RatingEngine()
    assert _counted(engine, reversed(rows)) == LIMIT
    assert engine.state("a1", D).matches_played == LIMIT


@pytest.mark.parametrize("cfg", CONFIGS)
def test_replay_can_count_a_match_the_live_limit_rejected(cfg: Config) -> None:
    around = [_match(_day(day)) for day in (0, 1, 160, 161)]
    between = _match(_day(80))
    engine = RatingEngine(cfg)
    assert _counted(engine, around) == len(around)

    result = engine.record(between)
    assert not result.counted
    assert result.reason is RejectionReason.SELF_REPORTED_REPEAT_LIMIT
    # late is for counted matches, so the reason is the only signal.
    assert result.late is False

    replayed = replay([*around, between], cfg=cfg, as_of=AS_OF)
    assert between.match_id in replayed.processed_match_ids


@pytest.mark.parametrize("days_before_max", [0, 1, 80])
def test_limit_holds_near_the_last_date(days_before_max: int) -> None:
    last = date.max - timedelta(days=days_before_max)
    rows = [_match(last - timedelta(days=day)) for day in range(6)]
    assert _counted(RatingEngine(), rows) == LIMIT
    assert _counted(RatingEngine(), reversed(rows)) == LIMIT


def test_window_after_the_match_includes_its_last_day() -> None:
    cfg = Config()
    window = cfg.self_reported_repeat_window_days
    full = RatingEngine(cfg).record(_match(_day(0))).effective_weight

    inside = RatingEngine(cfg)
    inside.record(_match(_day(window)))
    result = inside.record(_match(_day(0)))
    assert result.effective_weight == full * cfg.self_reported_repeat_factor

    outside = RatingEngine(cfg)
    outside.record(_match(_day(window + 1)))
    assert outside.record(_match(_day(0))).effective_weight == full


@pytest.mark.parametrize("cfg", CONFIGS)
def test_no_window_holds_more_than_the_limit_in_any_arrival_order(cfg: Config) -> None:
    window = timedelta(days=cfg.self_reported_repeat_window_days)
    limited = 0
    for seed in range(20):
        engine = RatingEngine(cfg)
        counted: dict[frozenset[frozenset[str]], list[date]] = defaultdict(list)
        for match in _random_ledger(seed):
            result = engine.record(match)
            limited += result.reason is RejectionReason.SELF_REPORTED_REPEAT_LIMIT
            if result.counted:
                teams = frozenset({frozenset(match.team_a), frozenset(match.team_b)})
                counted[teams].append(match.played_on)
        for dates in counted.values():
            for first in dates:
                assert sum(first <= day <= first + window for day in dates) <= LIMIT
    assert limited > 0


@pytest.mark.parametrize("cfg", CONFIGS)
def test_live_in_ledger_order_gives_the_replay_ratings(cfg: Config) -> None:
    limited = 0
    for seed in range(20):
        rows = _random_ledger(seed)
        live = RatingEngine(cfg)
        for match in sorted(rows, key=ledger_order):
            result = live.record(match)
            limited += result.reason is RejectionReason.SELF_REPORTED_REPEAT_LIMIT
        replayed = replay(rows, cfg=cfg, as_of=AS_OF)
        assert live.processed_match_ids == replayed.processed_match_ids
        for player_id in PLAYERS:
            for rating_format in DOUBLES_FORMATS:
                one = live.state(player_id, rating_format)
                two = replayed.state(player_id, rating_format)
                assert (one.rating, one.rd, one.matches_played) == (
                    two.rating,
                    two.rd,
                    two.matches_played,
                )
    assert limited > 0


def test_a_later_match_can_lower_the_weight_with_no_late_flag() -> None:
    cfg = Config(max_doubles_partner_gap=0.5)
    mixed = _match(_day(60), MX)
    mens = _match(_day(20), DM)

    def record(rows: list[Match]) -> dict[str, float]:
        engine = RatingEngine(cfg)
        for player_id, overall in (("a1", 5.0), ("a2", 3.0), ("b1", 4.0), ("b2", 4.0)):
            for fmt, rating in ((D, overall), (MX, 4.0), (DM, 4.0)):
                engine.seed_external_rating(
                    player_id,
                    fmt,
                    ExternalRatingSnapshot("external_standard", rating, date(2025, 1, 1)),
                )
        weights = {}
        for match in rows:
            result = engine.record(match)
            assert result.counted
            assert result.late is False
            assert result.parent is not None
            assert result.parent.reason is RejectionReason.DOUBLES_PARTNER_GAP
            assert result.parent.late is False
            weights[match.match_id] = result.effective_weight
        return weights

    play_order = record([mens, mixed])
    arrival = record([mixed, mens])
    full = play_order[mens.match_id]
    assert full == pytest.approx(0.4)
    assert arrival[mens.match_id] == full * cfg.self_reported_repeat_factor

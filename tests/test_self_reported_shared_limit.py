"""The self-reported repeat limit across formats that feed one overall rating.

Under Config.category_feeds_parent, a mixed, men's, or women's doubles match
also updates overall doubles, so the four doubles formats share one repeat
count for the same two teams. All player and match ids are synthetic.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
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
    replay,
)

S = RatingFormat.SINGLES
D = RatingFormat.DOUBLES
MX = RatingFormat.MIXED_DOUBLES
DM = RatingFormat.DOUBLES_MEN
DW = RatingFormat.DOUBLES_WOMEN
DOUBLES_FORMATS = (D, MX, DM, DW)

START = date(2026, 1, 5)
AS_OF = date(2026, 3, 6)
ROWS = 40
LIMIT = 4

CONFIGS = [
    pytest.param(Config(), id="default"),
    pytest.param(Config.published("v1"), id="v1"),
]


def _match(
    day: int,
    rating_format: RatingFormat,
    team_a: tuple[str, ...] = ("a1", "a2"),
    team_b: tuple[str, ...] = ("b1", "b2"),
) -> Match:
    """A confirmed self-reported 11-0 win for team_a, on START plus day days."""
    return Match(
        f"{rating_format.value}-{day}-{team_a[0]}",
        team_a,
        team_b,
        ((11, 0),),
        START + timedelta(days=day),
        rating_format,
        MatchType.SELF_REPORTED,
        confirmed_by=frozenset({team_a[0], team_b[0]}),
    )


def _rows(formats: Sequence[RatingFormat], count: int = ROWS) -> list[Match]:
    """One match a day between the same two teams, taking the formats in turn."""
    return [_match(day, formats[day % len(formats)]) for day in range(count)]


@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize(
    "formats",
    [
        pytest.param(DOUBLES_FORMATS, id="four-formats"),
        pytest.param((D, MX), id="doubles-mixed"),
        pytest.param((D, DM), id="doubles-men"),
        pytest.param((D, DW), id="doubles-women"),
        pytest.param((MX, DM), id="mixed-men"),
    ],
)
def test_spreading_repeats_over_formats_gains_nothing(
    cfg: Config, formats: tuple[RatingFormat, ...]
) -> None:
    one = replay(_rows((D,)), cfg=cfg, as_of=AS_OF)
    spread = replay(_rows(formats), cfg=cfg, as_of=AS_OF)
    for player_id in ("a1", "a2", "b1", "b2"):
        expected = one.state(player_id, D)
        state = spread.state(player_id, D)
        assert expected.matches_played == LIMIT
        assert (state.matches_played, state.rating, state.rd) == (
            LIMIT,
            expected.rating,
            expected.rd,
        )


@pytest.mark.parametrize(
    ("first", "second"),
    [(D, MX), (MX, D), (MX, DM), (DM, DW)],
    ids=lambda fmt: fmt.value,
)
def test_repeat_factor_counts_a_match_in_another_format(
    first: RatingFormat, second: RatingFormat
) -> None:
    engine = RatingEngine()
    one = engine.record(_match(0, first))
    # The other team is team A here: the matchup is the same.
    two = engine.record(_match(1, second, ("b1", "b2"), ("a1", "a2")))
    assert one.counted and two.counted
    assert two.effective_weight == one.effective_weight * Config().self_reported_repeat_factor
    if two.parent is not None:
        assert two.parent.effective_weight == two.effective_weight


def test_live_limit_and_window_span_formats() -> None:
    cfg = Config()
    engine = RatingEngine(cfg)
    results = [engine.record(_match(day, fmt)) for day, fmt in enumerate(DOUBLES_FORMATS)]
    assert all(result.counted for result in results)

    fifth = engine.record(_match(4, MX))
    assert not fifth.counted
    assert fifth.reason is RejectionReason.SELF_REPORTED_REPEAT_LIMIT

    # The window includes its first day, so the match on day 3 still counts here.
    window = cfg.self_reported_repeat_window_days
    inside = engine.record(_match(3 + window, MX))
    assert inside.counted
    assert inside.effective_weight == (
        results[0].effective_weight * cfg.self_reported_repeat_factor
    )


def test_match_past_the_window_counts_at_full_weight() -> None:
    cfg = Config()
    engine = RatingEngine(cfg)
    results = [engine.record(_match(day, fmt)) for day, fmt in enumerate(DOUBLES_FORMATS)]
    past = engine.record(_match(4 + cfg.self_reported_repeat_window_days, MX))
    assert past.counted
    assert past.effective_weight == results[0].effective_weight


def test_category_match_uses_the_limit_when_its_doubles_update_is_rejected() -> None:
    cfg = Config(max_doubles_partner_gap=1.0)
    engine = RatingEngine(cfg)
    before = START - timedelta(days=1)
    for player_id, overall in (("a1", 4.5), ("a2", 3.0)):
        for fmt, rating in ((D, overall), (MX, 3.5)):
            engine.seed_external_rating(
                player_id, fmt, ExternalRatingSnapshot("external_standard", rating, before)
            )
    mixed = engine.record(_match(0, MX))
    assert mixed.counted
    assert mixed.parent is not None
    assert mixed.parent.reason is RejectionReason.DOUBLES_PARTNER_GAP

    more = [engine.record(_match(day, MX)) for day in range(1, LIMIT)]
    assert all(result.counted for result in more)
    assert engine.record(_match(LIMIT, D)).reason is RejectionReason.SELF_REPORTED_REPEAT_LIMIT


@pytest.mark.parametrize("first_part", [1, 2, 3])
def test_resume_counts_repeats_before_the_checkpoint_in_other_formats(first_part: int) -> None:
    rows = _rows(DOUBLES_FORMATS)
    checkpoint = replay(rows, as_of=START + timedelta(days=first_part - 1))
    snapshot = json.loads(json.dumps(checkpoint.to_snapshot()))
    full = replay(rows, as_of=AS_OF)
    resumed = replay(rows, as_of=AS_OF, from_snapshot=snapshot, whole_ledger=True)
    assert resumed.state("a1", D).matches_played == LIMIT
    assert resumed.to_snapshot() == full.to_snapshot()


@pytest.mark.parametrize("fmt", DOUBLES_FORMATS, ids=lambda fmt: fmt.value)
def test_formats_keep_their_own_limit_without_the_parent_feed(fmt: RatingFormat) -> None:
    cfg = Config(category_feeds_parent=False)
    rows = _rows(DOUBLES_FORMATS)
    together = replay(rows, cfg=cfg, as_of=AS_OF)
    alone = replay([m for m in rows if m.rating_format is fmt], cfg=cfg, as_of=AS_OF)
    assert together.state("a1", fmt).matches_played == LIMIT
    assert together.state("a1", fmt) == alone.state("a1", fmt)


def test_singles_limit_ignores_doubles_matches() -> None:
    singles = [_match(day, S, ("a1",), ("b1",)) for day in range(ROWS)]
    alone = replay(singles, as_of=AS_OF)
    mixed_in = replay(singles + _rows(DOUBLES_FORMATS), as_of=AS_OF)
    assert mixed_in.state("a1", S).matches_played == LIMIT
    assert mixed_in.state("a1", S) == alone.state("a1", S)


def test_different_matchups_in_different_formats_keep_full_weight() -> None:
    engine = RatingEngine()
    pairings = [
        (("a1", "a2"), ("b1", "b2")),
        (("a1", "b1"), ("a2", "b2")),
        (("a1", "b2"), ("a2", "b1")),
        (("a1", "a2"), ("b1", "c1")),
    ]
    weights = [
        engine.record(_match(day, fmt, *teams)).effective_weight
        for day, (fmt, teams) in enumerate(zip(DOUBLES_FORMATS, pairings, strict=True))
    ]
    fresh = RatingEngine().record(_match(0, D)).effective_weight
    assert weights == [fresh] * len(DOUBLES_FORMATS)

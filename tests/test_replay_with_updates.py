"""replay_with_updates: a replay that also reports what each counted match did (#191).

The oracle records the same ledger one match at a time on a live engine and
reads player_summary and predict_win_probability just before and just after
each match. All players, matches, and scores are made up.
"""

from __future__ import annotations

import random
from collections.abc import Callable, Iterable, Iterator
from dataclasses import FrozenInstanceError, replace
from datetime import date, timedelta
from typing import Any

import pytest

from helpers import derived_seed
from open_engine import (
    Config,
    ConfigError,
    EvaluationError,
    ExternalRatingSnapshot,
    GameFormat,
    InvalidMatchError,
    InvalidSeedError,
    LedgerConflictError,
    Match,
    MatchResult,
    MatchStatus,
    MatchType,
    MatchUpdate,
    Player,
    PlayerError,
    PlayerUpdate,
    RatingEngine,
    RatingFormat,
    ReferenceDateError,
    ReplayWithUpdates,
    ScoringType,
    UnknownPlayerError,
    ledger_order,
    prequential_predictions,
    replay,
    replay_with_updates,
)

S = RatingFormat.SINGLES
D = RatingFormat.DOUBLES
MX = RatingFormat.MIXED_DOUBLES
MEN = RatingFormat.DOUBLES_MEN
START = date(2026, 1, 1)
AS_OF = date(2026, 6, 1)
MID = START + timedelta(days=40)

CONFIGS: dict[str, Callable[[], Config]] = {
    "default": Config,
    "v1": lambda: Config.published("v1"),
    "connectivity cap": lambda: replace(
        Config.published("v1"),
        connectivity_reliability_cap=12.34,
        established_min_verified_matches=0,
    ),
    "both caps": lambda: Config(
        connectivity_reliability_cap=15.0, established_reliability_threshold=14.0
    ),
    "partner gap": lambda: Config(max_doubles_partner_gap=0.3),
    "own pools": lambda: Config(category_feeds_parent=False),
    "narrow range": lambda: Config(min_rating=3.45, max_rating=3.55),
}


def _snapshot(rating: float, on: date) -> ExternalRatingSnapshot:
    return ExternalRatingSnapshot("ext", rating, on, 80.0)


def _seeds(cfg: Config) -> list[Player]:
    """Imported seeds dated before, during, and after most matches, one with a category state."""
    seeder = RatingEngine(cfg)
    middle = (cfg.min_rating + cfg.max_rating) / 2
    seeder.seed_external_rating("syn-p0", D, _snapshot(middle, START - timedelta(days=200)))
    seeder.seed_external_rating("syn-p1", D, _snapshot(middle + 0.05, MID))
    seeder.seed_external_rating("syn-p2", S, _snapshot(middle - 0.05, MID))
    seeder.seed_provisional_rating("syn-p3", D)
    seeds = [seeder.players[pid] for pid in ("syn-p0", "syn-p1", "syn-p2", "syn-p3")]
    if cfg.category_feeds_parent:
        seeds.append(derived_seed("syn-p4", _snapshot(middle, MID), MX, cfg))
    return seeds


def _ledger(seed: int, count: int = 90) -> list[Match]:
    """A made-up ledger, in no order, with every kind of row replay can meet."""
    rng = random.Random(seed)
    formats = [
        GameFormat(),
        GameFormat(ScoringType.RALLY, 21, 2, cap=25),
        GameFormat(ScoringType.SIDE_OUT, 15, 1),
        GameFormat(ScoringType.SIDE_OUT, 11, 3),
    ]
    rows = []
    for i in range(count):
        rating_format = rng.choice([S, D, D, MX, MX, MEN])
        size = rating_format.team_size
        ids = [f"syn-p{n}" for n in rng.sample(range(12), 2 * size)]
        game_format = rng.choice(formats)
        top = game_format.points_to
        best_of = rng.choice([1, 1, 3])
        a_wins = rng.random() < 0.5
        games = []
        for _ in range(best_of // 2 + 1):
            low = rng.randrange(0, top - 3)
            games.append((top, low) if a_wins else (low, top))
        rows.append(
            Match(
                f"syn-m{i:03d}",
                tuple(ids[:size]),
                tuple(ids[size:]),
                tuple(games),
                START + timedelta(days=rng.randrange(100)),
                rating_format,
                match_type=rng.choice(list(MatchType)),
                best_of=best_of,
                game_format=game_format,
                sequence=rng.randrange(3),
                confirmed_by=frozenset(ids) if rng.random() < 0.7 else frozenset(),
            )
        )
    rows.append(replace(rows[0], match_id="syn-retired", games=(), status=MatchStatus.FORFEIT))
    rows.append(replace(rows[1], match_id="syn-later", played_on=AS_OF + timedelta(days=1)))
    return rows


def _shown(engine: RatingEngine, pid: str, fmt: RatingFormat, on: date) -> tuple[float, float]:
    """The rating and reliability player_summary shows, for a player with no record too."""
    try:
        summary = engine.player_summary(pid, fmt, as_of=on)
    except UnknownPlayerError:
        return round(engine.cfg.default_rating, 3), 0.0
    return summary.rating, summary.reliability


def _chance(engine: RatingEngine, match: Match, fmt: RatingFormat) -> float | None:
    if match.game_format.win_by not in (1, 2):
        return None
    return engine.predict_win_probability(
        match.team_a, match.team_b, fmt, match.game_format, match.best_of
    )


def _player(
    engine: RatingEngine, match: Match, update: MatchResult, pid: str, before: float
) -> PlayerUpdate:
    rating, reliability = _shown(engine, pid, update.rating_format, match.played_on)
    return PlayerUpdate(
        player_id=pid,
        rating_before=before,
        rating_after=rating,
        delta=update.deltas[pid],
        reliability_after=reliability,
        frozen=pid in update.frozen,
    )


def _expected(rows: Iterable[Match], seeds: Iterable[Player], cfg: Config) -> list[MatchUpdate]:
    """What replay_with_updates must report, from public calls on a live engine."""
    engine = RatingEngine(cfg)
    for player in seeds:
        engine.add_player(player)
    out = []
    for match in sorted(rows, key=ledger_order):
        if match.played_on > AS_OF:
            continue
        ids = match.team_a + match.team_b
        formats = [match.rating_format]
        if match.rating_format.parent is not None:
            formats.append(match.rating_format.parent)
        before = {
            (fmt, pid): _shown(engine, pid, fmt, match.played_on)[0]
            for fmt in formats
            for pid in ids
        }
        chances = {fmt: _chance(engine, match, fmt) for fmt in formats}
        result = engine.record(match)
        for update in (result, result.parent):
            if update is None or not update.counted:
                continue
            fmt = update.rating_format
            team_a, team_b = (
                tuple(_player(engine, match, update, pid, before[(fmt, pid)]) for pid in team)
                for team in (match.team_a, match.team_b)
            )
            out.append(
                MatchUpdate(
                    match_id=match.match_id,
                    played_on=match.played_on,
                    rating_format=fmt,
                    expected_a=update.expected_a,
                    actual_a=update.actual_a,
                    win_probability_a=chances[fmt],
                    team_a=team_a,
                    team_b=team_b,
                )
            )
    return out


def _doubles(match_id: str, day: int, score: tuple[int, int] = (11, 5), **changes: Any) -> Match:
    match = Match(
        match_id,
        ("syn-a", "syn-b"),
        ("syn-c", "syn-d"),
        (score,),
        START + timedelta(days=day),
        D,
    )
    return replace(match, **changes)


# -- the whole ledger, against live recording ----------------------------------


@pytest.mark.parametrize("name", CONFIGS)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_updates_equal_what_live_recording_shows(name: str, seed: int) -> None:
    cfg = CONFIGS[name]()
    rows = _ledger(seed)
    seeds = _seeds(cfg)
    result = replay_with_updates(rows, seeds, cfg=cfg, as_of=AS_OF)
    assert list(result.updates) == _expected(rows, _seeds(cfg), cfg)


@pytest.mark.parametrize("name", CONFIGS)
def test_engine_equals_a_plain_replay(name: str) -> None:
    cfg = CONFIGS[name]()
    rows = _ledger(4)
    result = replay_with_updates(rows, _seeds(cfg), cfg=cfg, as_of=AS_OF)
    plain = replay(rows, _seeds(cfg), cfg=cfg, as_of=AS_OF)
    assert result.engine.to_snapshot() == plain.to_snapshot()
    assert result.engine.replay_info == plain.replay_info


def test_the_ledgers_reach_the_cases_the_oracle_must_cover() -> None:
    """The random ledgers hold frozen players, None chances, and rejected parent updates."""
    cfg = CONFIGS["partner gap"]()
    formats: dict[tuple[int, str], list[RatingFormat]] = {}
    frozen = chances = 0
    for seed in (1, 2, 3):
        result = replay_with_updates(_ledger(seed), _seeds(cfg), cfg=cfg, as_of=AS_OF)
        for update in result.updates:
            formats.setdefault((seed, update.match_id), []).append(update.rating_format)
            frozen += sum(player.frozen for player in update.team_a + update.team_b)
            chances += update.win_probability_a is None
    assert frozen and chances
    entries = {tuple(found) for found in formats.values()}
    assert entries >= {(S,), (D,), (MX,), (MX, D), (MEN, D)}


def test_the_connectivity_cap_changes_what_is_reported() -> None:
    """Without this, a collector that ignored the cap could still match the oracle."""
    cfg = CONFIGS["connectivity cap"]()
    result = replay_with_updates(_ledger(1), cfg=cfg, as_of=AS_OF)
    values = {
        player.reliability_after
        for update in result.updates
        for player in update.team_a + update.team_b
    }
    assert 12.3 in values
    assert max(values) > 12.3


def test_row_order_does_not_matter() -> None:
    rows = _ledger(5)
    first = replay_with_updates(rows, as_of=AS_OF)
    shuffled = list(rows)
    random.Random(9).shuffle(shuffled)
    second = replay_with_updates(iter(shuffled), as_of=AS_OF)
    assert second.updates == first.updates
    assert second.engine.to_snapshot() == first.engine.to_snapshot()
    order = {m.match_id: i for i, m in enumerate(sorted(rows, key=ledger_order))}
    positions = [order[update.match_id] for update in first.updates]
    assert positions == sorted(positions)


def test_no_matches_gives_no_updates() -> None:
    result = replay_with_updates([], as_of=AS_OF)
    assert isinstance(result, ReplayWithUpdates)
    assert result.updates == ()
    assert result.engine.calculated_as_of == AS_OF


# -- which entries a match gives -----------------------------------------------


def test_a_category_match_gives_its_own_entry_then_overall_doubles() -> None:
    row = _doubles("syn-1", 0, rating_format=MX)
    updates = replay_with_updates([row], as_of=AS_OF).updates
    assert [(u.match_id, u.rating_format) for u in updates] == [("syn-1", MX), ("syn-1", D)]


def test_a_rejected_overall_doubles_update_gives_no_entry() -> None:
    # The partners are equal in mixed doubles, where each starts from 4.5, but
    # 1.0 apart in overall doubles, where syn-b has no rating yet.
    cfg = Config(max_doubles_partner_gap=0.5)
    seeder = RatingEngine(cfg)
    seeder.seed_external_rating("syn-a", D, _snapshot(4.5, START - timedelta(days=1)))
    seeder.seed_external_rating("syn-b", MX, _snapshot(4.5, START - timedelta(days=1)))
    seeds = [seeder.players["syn-a"], seeder.players["syn-b"]]
    row = _doubles("syn-1", 0, rating_format=MX)
    result = replay_with_updates([row], seeds, cfg=cfg, as_of=AS_OF)
    assert [u.rating_format for u in result.updates] == [MX]


@pytest.mark.parametrize(
    "changes",
    [
        {"status": MatchStatus.FORFEIT, "games": ()},
        {"match_type": MatchType.SELF_REPORTED},
        {"played_on": AS_OF + timedelta(days=1)},
    ],
    ids=["forfeit", "unconfirmed", "after as_of"],
)
def test_a_match_that_does_not_count_gives_no_entry(changes: dict[str, Any]) -> None:
    rows = [_doubles("syn-1", 0), _doubles("syn-2", 1, (5, 11), **changes)]
    updates = replay_with_updates(rows, as_of=AS_OF).updates
    assert [u.match_id for u in updates] == ["syn-1"]


def test_a_frozen_player_does_not_move() -> None:
    seeder = RatingEngine()
    seeder.seed_external_rating("syn-a", D, _snapshot(4.0, MID))
    row = _doubles("syn-1", 0, (3, 11))
    update = replay_with_updates([row], [seeder.players["syn-a"]], as_of=AS_OF).updates[0]
    frozen, partner = update.team_a
    assert (frozen.player_id, frozen.frozen, frozen.delta) == ("syn-a", True, 0.0)
    assert frozen.rating_before == frozen.rating_after == 4.0
    assert not partner.frozen
    assert partner.rating_after < partner.rating_before


# -- the chance to win ---------------------------------------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"game_format": GameFormat(win_by=3)},
        {"best_of": 3001, "games": ((11, 5),) * 1501},
    ],
    ids=["win_by 3", "best_of 3001"],
)
def test_a_chance_the_engine_cannot_give_is_none(changes: dict[str, Any]) -> None:
    rows = [_doubles("syn-1", 0), _doubles("syn-2", 1, **changes), _doubles("syn-3", 2)]
    with pytest.raises(EvaluationError):
        RatingEngine().predict_win_probability(
            rows[1].team_a, rows[1].team_b, D, rows[1].game_format, rows[1].best_of
        )
    updates = replay_with_updates(rows, as_of=AS_OF).updates
    assert [u.match_id for u in updates] == ["syn-1", "syn-2", "syn-3"]
    assert [u.win_probability_a is None for u in updates] == [False, True, False]


def test_a_very_large_cap_has_a_chance() -> None:
    fmt = GameFormat(cap=10**6)
    update = replay_with_updates([_doubles("syn-1", 0, game_format=fmt)], as_of=AS_OF).updates[0]
    assert update.win_probability_a == pytest.approx(0.5)


CHANCE_CALLERS: dict[str, Callable[[], object]] = {
    "engine": lambda: RatingEngine().predict_win_probability(
        ("syn-a", "syn-b"), ("syn-c", "syn-d"), D, GameFormat()
    ),
    "replay": lambda: replay_with_updates([_doubles("syn-1", 0)], as_of=AS_OF),
    "evaluation": lambda: prequential_predictions([_doubles("syn-1", 0)], burn_in_matches=0),
}


@pytest.mark.parametrize("caller", CHANCE_CALLERS)
def test_another_error_from_the_chance_is_not_hidden(
    caller: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each caller gets as far as a chance.
    assert CHANCE_CALLERS[caller]()

    def broken(p: float, a: float) -> float:
        raise EvaluationError("broken calibration")

    monkeypatch.setattr("open_engine._math.calibrate_win_probability", broken)
    with pytest.raises(EvaluationError, match="broken calibration"):
        CHANCE_CALLERS[caller]()


# -- a voided match ------------------------------------------------------------


def _peak(result: ReplayWithUpdates, player_id: str) -> tuple[float, str]:
    return max(
        (player.rating_after, update.match_id)
        for update in result.updates
        for player in update.team_a + update.team_b
        if player.player_id == player_id
    )


def test_voiding_the_peak_match_lowers_the_peak() -> None:
    rows = [
        _doubles("syn-1", 0, (11, 9)),
        _doubles("syn-2", 1, (11, 0)),
        _doubles("syn-3", 2, (2, 11)),
    ]
    peak, match_id = _peak(replay_with_updates(rows, as_of=AS_OF), "syn-a")
    assert match_id == "syn-2"
    kept = [row for row in rows if row.match_id != match_id]
    lower, _ = _peak(replay_with_updates(kept, as_of=AS_OF), "syn-a")
    assert lower < peak


# -- arguments, checked as replay checks them ----------------------------------


def _bad_seed() -> Player:
    seeder = RatingEngine()
    seeder.seed_external_rating("syn-z", D, _snapshot(4.0, AS_OF + timedelta(days=1)))
    return seeder.players["syn-z"]


def _twins() -> list[Player]:
    return [Player("syn-y"), Player("syn-y")]


BAD_CONFIG: Any = "v1"
BAD_DATE: Any = "2026-06-01"
BAD_ROW: Any = "not a match"


@pytest.mark.parametrize(
    ("rows", "seeds", "cfg", "as_of", "error"),
    [
        ([BAD_ROW], [_bad_seed()], BAD_CONFIG, BAD_DATE, ReferenceDateError),
        ([BAD_ROW], [_bad_seed()], BAD_CONFIG, AS_OF, ConfigError),
        ([BAD_ROW], [_bad_seed()], None, AS_OF, InvalidSeedError),
        ([BAD_ROW], _twins(), None, AS_OF, PlayerError),
        ([BAD_ROW], [], None, AS_OF, InvalidMatchError),
        ([_doubles("syn-1", 0), _doubles("syn-1", 1)], [], None, AS_OF, LedgerConflictError),
        ([_doubles("syn-1", 200, best_of=2)], [], None, AS_OF, InvalidMatchError),
    ],
    ids=["as_of", "cfg", "seed", "twin seeds", "row type", "conflict", "row after as_of"],
)
def test_errors_match_replay(
    rows: list[Match],
    seeds: list[Player],
    cfg: Config | None,
    as_of: date,
    error: type[Exception],
) -> None:
    with pytest.raises(error) as plain:
        replay(rows, seeds, cfg=cfg, as_of=as_of)
    with pytest.raises(error) as detailed:
        replay_with_updates(rows, seeds, cfg=cfg, as_of=as_of)
    assert type(detailed.value) is type(plain.value)
    assert str(detailed.value) == str(plain.value)


@pytest.mark.parametrize("function", [replay, replay_with_updates])
def test_arguments_are_read_in_replays_order(function: Callable[..., object]) -> None:
    """Rows then seeds are read once each, after the cfg type and before its values."""
    seen: list[str] = []

    def reading(name: str, cfg: Config | None = None) -> Iterator[Any]:
        seen.append(name)
        if cfg is not None:
            object.__setattr__(cfg, "k_min", -1.0)
        yield from ()

    with pytest.raises(ConfigError):
        function(reading("rows"), reading("seeds"), cfg=BAD_CONFIG, as_of=AS_OF)
    assert seen == []
    cfg = Config()
    with pytest.raises(ConfigError, match="K-factor bounds"):
        function(reading("rows"), reading("seeds", cfg), cfg=cfg, as_of=AS_OF)
    assert seen == ["rows", "seeds"]


# -- the records ---------------------------------------------------------------


def test_the_records_are_read_only() -> None:
    result = replay_with_updates([_doubles("syn-1", 0)], as_of=AS_OF)
    update = result.updates[0]
    for record, name in (
        (result, "updates"),
        (update, "expected_a"),
        (update.team_a[0], "rating_after"),
    ):
        with pytest.raises(FrozenInstanceError):
            setattr(record, name, None)


def test_the_engine_can_be_resumed_from() -> None:
    """Measuring reliability during the replay leaves the engine a resumable checkpoint."""
    cfg = Config(connectivity_reliability_cap=20.0)
    rows = [_doubles("syn-1", 0), _doubles("syn-2", 5, (4, 11))]
    first = replay_with_updates(rows[:1], cfg=cfg, as_of=rows[0].played_on)
    resumed = replay(
        rows, cfg=cfg, as_of=AS_OF, from_snapshot=first.engine.to_snapshot(), whole_ledger=True
    )
    assert resumed.to_snapshot() == replay(rows, cfg=cfg, as_of=AS_OF).to_snapshot()

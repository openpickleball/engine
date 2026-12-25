"""RatingEngine.reliability_path: what would raise a player's reliability (issue #197).

Every count is checked against replays of that many assumed matches: the
target is reached after the count and not after one fewer. All ids are
synthetic.
"""

from __future__ import annotations

import dataclasses
import json
import random
from datetime import date, datetime, timedelta
from itertools import permutations
from typing import Any

import pytest

from helpers import derived_seed
from open_engine import (
    AssumedMatch,
    Config,
    EvaluationError,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchType,
    Player,
    PlayerError,
    RatingEngine,
    RatingFormat,
    RatingState,
    ReferenceDateError,
    ReliabilityPath,
    ScoringType,
    UnknownPlayerError,
    replay,
)

D = RatingFormat.DOUBLES
MX = RatingFormat.MIXED_DOUBLES
S = RatingFormat.SINGLES
ON = date(2026, 6, 1)
V1 = Config.published("v1")
CONFIGS = [pytest.param(Config(), id="defaults"), pytest.param(V1, id="v1")]
FORMATS = [pytest.param(D, id="doubles"), pytest.param(S, id="singles")]
# Well past the count at which RD reaches rd_min under the default shrink.
MANY = 60


def league(
    match_id: str,
    lineup: tuple[str, ...],
    on: date,
    fmt: RatingFormat = D,
    match_type: MatchType = MatchType.LEAGUE,
) -> Match:
    """One game to 11. lineup is team A then team B."""
    size = fmt.team_size
    return Match(
        match_id,
        lineup[:size],
        lineup[size:],
        ((11, 8),),
        on,
        fmt,
        match_type=match_type,
        confirmed_by=frozenset(lineup if match_type is MatchType.SELF_REPORTED else ()),
    )


def assumed(
    path: ReliabilityPath, lineups: list[tuple[str, ...]], fmt: RatingFormat
) -> list[Match]:
    """One match per lineup, as path.assumed_match describes it."""
    shape = path.assumed_match
    points = shape.points_to
    size = fmt.team_size
    return [
        Match(
            f"zz{i:04d}",
            lineup[:size],
            lineup[size:],
            ((points, 5), (5, points), (points, 5)),
            shape.played_on,
            fmt,
            game_format=GameFormat(points_to=points),
            match_type=shape.match_type,
            best_of=shape.best_of,
        )
        for i, lineup in enumerate(lineups)
    ]


def new_lineups(pid: str, fmt: RatingFormat, count: int) -> list[tuple[str, ...]]:
    """Lineups that bring only people the player has never met."""
    others = 2 * fmt.team_size - 1
    return [(pid, *(f"new{i:04d}-{k}" for k in range(others))) for i in range(count)]


def same_lineup(state: RatingState, pid: str, fmt: RatingFormat, cfg: Config) -> tuple[str, ...]:
    """The lineup that adds the fewest contacts, found by trying every one."""
    cutoff = ON - timedelta(days=cfg.diversity_window_days)
    partners = {p for p, seen in state.partners.items() if seen >= cutoff}
    opponents = {p for p, seen in state.opponents.items() if seen >= cutoff}
    others = 2 * fmt.team_size - 1
    people = sorted(partners | opponents) + [f"fill{k}" for k in range(others)]
    mates = fmt.team_size - 1
    best = min(
        permutations(people, others),
        key=lambda row: (
            sum(p not in partners for p in row[:mates])
            + sum(p not in opponents for p in row[mates:])
        ),
    )
    return (pid, *best)


def check_counts(
    rows: list[Match],
    pid: str,
    fmt: RatingFormat,
    cfg: Config | None = None,
    *,
    seeds: list[Player] | None = None,
    target: float | None = None,
    on: date = ON,
) -> ReliabilityPath:
    """Ask for the path at `on`, and check both counts against replays."""
    cfg = cfg or Config()
    engine = replay(rows, seeds or [], cfg=cfg, as_of=on)
    path = engine.reliability_path(pid, fmt, as_of=on, target=target)
    same = same_lineup(engine.state(pid, fmt), pid, fmt, cfg)

    def shown(lineups: list[tuple[str, ...]]) -> float:
        after = replay([*rows, *assumed(path, lineups, fmt)], seeds or [], cfg=cfg, as_of=on)
        return after.player_summary(pid, fmt, as_of=on).reliability

    for count, lineups in (
        (path.matches_needed_new_contacts, lambda n: new_lineups(pid, fmt, n)),
        (path.matches_needed_same_contacts, lambda n: [same] * n),
    ):
        if count is None:
            assert shown(lineups(MANY)) < path.target
            continue
        assert shown(lineups(count)) >= path.target
        if count:
            assert shown(lineups(count - 1)) < path.target
    return path


def counts(path: ReliabilityPath) -> tuple[int | None, int | None]:
    return path.matches_needed_new_contacts, path.matches_needed_same_contacts


def known(pid: str = "p") -> list[Player]:
    """A seed for a player with a record and no rating."""
    return [Player(pid)]


def varied(count: int, last: date = ON, fmt: RatingFormat = D) -> list[Match]:
    """Weekly league matches for p, the last on `last`, each with new people."""
    others = 2 * fmt.team_size - 1
    return [
        league(
            f"v{i}", ("p", *(f"q{i}-{k}" for k in range(others))), last - timedelta(weeks=i), fmt
        )
        for i in range(count)
    ]


# -- new players ---------------------------------------------------------------


@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize(
    ("fmt", "expected"), [(D, (8, 15)), (S, (10, 19))], ids=["doubles", "singles"]
)
def test_new_player(cfg: Config, fmt: RatingFormat, expected: tuple[int, int]) -> None:
    path = check_counts([], "p", fmt, cfg, seeds=known())
    assert path == ReliabilityPath(
        target=60.0,
        verified_matches_needed=3,
        matches_needed_new_contacts=expected[0],
        matches_needed_same_contacts=expected[1],
        contacts_for_full_variety=12,
        connectivity_capped=False,
        assumed_match=AssumedMatch(
            match_type=MatchType.LEAGUE,
            best_of=3,
            games_played=3,
            points_to=11,
            effective_weight=1.116,
            played_on=ON,
        ),
    )


def test_the_default_target_is_where_established_becomes_true() -> None:
    path = replay([], known(), as_of=ON).reliability_path("p", D)
    needed = path.matches_needed_new_contacts
    assert needed is not None
    for count, expected in ((needed - 1, False), (needed, True)):
        rows = assumed(path, new_lineups("p", D, count), D)
        summary = replay(rows, known(), as_of=ON).player_summary("p", D)
        assert summary.established is expected


def test_assumed_weight_is_the_weight_a_match_reports() -> None:
    engine = replay([], known(), as_of=ON)
    path = engine.reliability_path("p", D)
    result = engine.record(assumed(path, new_lineups("p", D, 1), D)[0])
    assert result.effective_weight == path.assumed_match.effective_weight


# -- players with history ------------------------------------------------------


def test_blocked_only_by_the_verified_minimum() -> None:
    rows = [
        league(row.match_id, row.team_a + row.team_b, row.played_on, D, MatchType.SELF_REPORTED)
        for row in varied(30)
    ]
    path = check_counts(rows, "p", D)
    assert path.verified_matches_needed == 3
    assert path.contacts_for_full_variety == 0
    assert counts(path) == (3, 3)


def test_blocked_only_by_certainty() -> None:
    path = check_counts(varied(11, ON - timedelta(days=200)), "p", D)
    assert path.verified_matches_needed == 0
    assert path.contacts_for_full_variety == 0
    new, same = counts(path)
    assert new == same
    assert new is not None and new > 0


def test_already_at_the_target() -> None:
    path = check_counts(varied(12), "p", D)
    assert path.verified_matches_needed == 0
    assert counts(path) == (0, 0)
    assert path.contacts_for_full_variety == 0


def test_same_contacts_cannot_reach_a_high_target() -> None:
    path = check_counts([], "p", D, seeds=known(), target=75)
    assert path.matches_needed_same_contacts is None
    assert path.matches_needed_new_contacts is not None


# Each history leaves a different set of known people to build a match from.
# The number is how many of the 12 contacts are left.
GAPS: dict[str, tuple[RatingFormat, list[tuple[str, ...]], int]] = {
    "a full foursome": (D, [("p", "a", "b", "c")], 9),
    "partner is one of two opponents": (D, [("p", "a", "b", "c"), ("p", "b", "a", "c")], 7),
    "every role known": (D, [("p", "a", "b", "c"), ("p", "b", "c", "a"), ("p", "c", "a", "b")], 6),
    "a singles opponent": (S, [("p", "a")], 11),
}


@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize(("fmt", "lineups", "left"), list(GAPS.values()), ids=list(GAPS))
def test_known_people_fill_the_match(
    fmt: RatingFormat, lineups: list[tuple[str, ...]], left: int, cfg: Config
) -> None:
    rows = [league(f"h{i}", lineup, ON, fmt) for i, lineup in enumerate(lineups)]
    path = check_counts(rows, "p", fmt, cfg)
    assert path.contacts_for_full_variety == left


# Past lineups, each with the days since it was played, and how many of the 12
# contacts are left. A contact counts for 365 days.
WINDOW_GAPS: dict[str, tuple[list[tuple[tuple[str, ...], int]], int]] = {
    "everyone left the window": ([(("p", "a", "b", "c"), 400)], 12),
    "on the edge of the window": ([(("p", "a", "b", "c"), 365)], 9),
    "one day past the edge": ([(("p", "a", "b", "c"), 366)], 12),
    "one match left, one stayed": (
        [(("p", "a", "b", "c"), 400), (("p", "b", "a", "d"), 30)],
        9,
    ),
}


@pytest.mark.parametrize(("history", "left"), list(WINDOW_GAPS.values()), ids=list(WINDOW_GAPS))
def test_contacts_outside_the_window_do_not_count(
    history: list[tuple[tuple[str, ...], int]], left: int
) -> None:
    rows = [
        league(f"h{i}", lineup, ON - timedelta(days=days))
        for i, (lineup, days) in enumerate(history)
    ]
    path = check_counts(rows, "p", D)
    assert path.contacts_for_full_variety == left


# Sets of known partners and opponents that one replayed history cannot leave,
# each with the fewest new contacts a doubles match then needs.
@pytest.mark.parametrize(
    ("partners", "opponents", "missing"),
    [
        ("", "", 3),
        ("a", "", 2),
        ("", "a", 2),
        ("a", "a", 2),
        ("a", "b", 1),
        ("a", "ab", 1),
        ("ab", "ab", 1),
        ("", "abc", 1),
        ("abc", "", 2),
        ("a", "bc", 0),
        ("abc", "abc", 0),
    ],
)
def test_same_contacts_adds_only_the_missing_people(
    partners: str, opponents: str, missing: int
) -> None:
    # Full RD certainty after one match, so the count is 1 or None by variety alone.
    cfg = Config(rd_shrink_per_match=10.0, established_min_verified_matches=0)
    engine = replay([], known(), cfg=cfg, as_of=ON)
    state = engine.seed_provisional_rating("p", D)
    state.partners.update(dict.fromkeys(partners, ON))
    state.opponents.update(dict.fromkeys(opponents, ON))
    contacts = len(partners) + len(opponents) + missing
    reached = round(100 * (0.6 + 0.4 * contacts / 12), 1)
    at = engine.reliability_path("p", D, target=reached)
    above = engine.reliability_path("p", D, target=reached + 0.1)
    assert at.matches_needed_same_contacts == 1
    assert above.matches_needed_same_contacts is None
    lineup = same_lineup(state, "p", D, cfg)
    engine.record(assumed(at, [lineup], D)[0])
    assert engine.player_summary("p", D).reliability == reached


@pytest.mark.parametrize("days", [0, 30, 120, 300, 900])
def test_rd_grown_by_inactivity(days: int) -> None:
    check_counts(varied(6, ON - timedelta(days=days)), "p", D)


def test_a_category_state_derived_from_doubles() -> None:
    path = check_counts(varied(9), "p", MX)
    # The derived state copies the doubles RD but none of its contacts.
    assert path.contacts_for_full_variety == 12
    assert path.verified_matches_needed == 3


def random_rows(rng: random.Random, fmt: RatingFormat) -> list[Match]:
    ids = ["p", *"abcdefgh"][: rng.choice([5, 7, 9])]
    kinds = [
        MatchType.LEAGUE,
        MatchType.TOURNAMENT,
        MatchType.REC_VERIFIED,
        MatchType.SELF_REPORTED,
    ]
    return [
        league(
            f"r{i}",
            ("p", *rng.sample(ids[1:], 2 * fmt.team_size - 1)),
            ON - timedelta(days=rng.choice([0, 3, 40, 200, 360, 370, 600])),
            fmt,
            rng.choice(kinds),
        )
        for i in range(rng.randint(1, 9))
    ]


@pytest.mark.parametrize("seed", range(40))
def test_random_histories(seed: int) -> None:
    rng = random.Random(seed)
    fmt = rng.choice([D, S, MX])
    cfg = rng.choice([Config(), V1, Config(diversity_window_days=100, diversity_target=5)])
    target = rng.choice([None, 0, 20, 45.5, 59.95, 70, 82.3, 100])
    check_counts(random_rows(rng, fmt), "p", fmt, cfg, target=target)


# -- targets -------------------------------------------------------------------


@pytest.mark.parametrize("target", [0, 0.0, 30, 59.9, 60, 60.1, 69.94, 100])
@pytest.mark.parametrize("fmt", FORMATS)
def test_a_given_target(target: float, fmt: RatingFormat) -> None:
    path = check_counts([], "p", fmt, seeds=known(), target=target)
    assert path.target == target
    assert type(path.target) is float
    # It is for established, so it does not follow the target.
    assert path.verified_matches_needed == 3


def test_the_default_target_is_the_config_threshold() -> None:
    path = check_counts([], "p", D, Config(established_reliability_threshold=45), seeds=known())
    assert path.target == 45.0
    assert type(path.target) is float


def test_a_zero_threshold_is_met_before_the_verified_minimum() -> None:
    path = check_counts([], "p", D, Config(established_reliability_threshold=0.0), seeds=known())
    assert counts(path) == (0, 0)
    assert path.verified_matches_needed == 3


class FloatSub(float):
    pass


@pytest.mark.parametrize(
    ("target", "message"),
    [
        (True, "target must be an int or float, not bool"),
        ("60", "target must be an int or float, not str"),
        (FloatSub(60.0), "target must be an int or float, not FloatSub"),
        (float("nan"), "target must be finite as a float"),
        (float("inf"), "target must be finite as a float"),
        (10**400, "target must be finite as a float"),
        (-0.1, "target must be from 0 to 100"),
        (100.1, "target must be from 0 to 100"),
        (101, "target must be from 0 to 100"),
    ],
)
def test_a_bad_target_raises(target: Any, message: str) -> None:
    engine = replay([], known(), as_of=ON)
    with pytest.raises(EvaluationError, match=f"^{message}$"):
        engine.reliability_path("p", D, target=target)


# -- configs -------------------------------------------------------------------


def test_no_shrink_leaves_only_variety() -> None:
    cfg = Config(rd_shrink_per_match=0.0, established_min_verified_matches=0)
    seed = replay([], cfg=cfg, as_of=ON)
    seed.seed_external_rating("p", D, ExternalRatingSnapshot("ext", 4.0, ON - timedelta(days=1)))
    seeds = [seed.player("p")]
    assert counts(check_counts([], "p", D, cfg, seeds=seeds)) == (None, None)
    new, same = counts(check_counts([], "p", D, cfg, seeds=seeds, target=40))
    assert new is not None and new > 1
    assert same is None


def test_a_count_past_the_limit_is_none() -> None:
    slow = Config(rd_shrink_per_match=0.0008)
    needed = replay([], known(), cfg=slow, as_of=ON).reliability_path("p", D)
    assert needed.matches_needed_new_contacts is not None
    assert 500 < needed.matches_needed_new_contacts <= 1000
    slower = Config(rd_shrink_per_match=0.0004)
    past = replay([], known(), cfg=slower, as_of=ON).reliability_path("p", D)
    assert counts(past) == (None, None)


@pytest.mark.parametrize(("minimum", "expected"), [(1000, 1000), (1001, None)])
def test_the_limit_is_1000_matches(minimum: int, expected: int | None) -> None:
    # Here the verified minimum alone decides the count.
    cfg = Config(established_min_verified_matches=minimum)
    engine = replay([], cfg=cfg, as_of=ON)
    engine.seed_external_rating("p", D, ExternalRatingSnapshot("ext", 4.0, ON, 95.0))
    path = engine.reliability_path("p", D)
    assert path.verified_matches_needed == minimum
    assert counts(path) == (expected, expected)


def test_a_minimum_of_zero_needs_no_verified_match() -> None:
    path = check_counts([], "p", D, Config(established_min_verified_matches=0), seeds=known())
    assert path.verified_matches_needed == 0


def test_the_verified_minimum_can_be_the_longest_wait() -> None:
    cfg = Config(established_min_verified_matches=20)
    path = check_counts([], "p", D, cfg, seeds=known())
    assert path.verified_matches_needed == 20
    assert counts(path) == (20, 20)


def test_a_config_without_games_to_11_assumes_its_shortest_game() -> None:
    cfg = Config(
        allowed_game_formats=frozenset({(ScoringType.SIDE_OUT, 21), (ScoringType.SIDE_OUT, 15)})
    )
    path = check_counts([], "p", D, cfg, seeds=known())
    assert path.assumed_match.points_to == 15
    assert path.assumed_match.effective_weight == 1.17


def test_games_to_11_in_one_scoring_type_are_enough() -> None:
    cfg = Config(
        allowed_game_formats=frozenset({(ScoringType.RALLY, 11), (ScoringType.SIDE_OUT, 7)}),
        game_length_weights={7: 0.5, 11: 1.0},
    )
    path = replay([], known(), cfg=cfg, as_of=ON).reliability_path("p", D)
    assert path.assumed_match.points_to == 11


def test_a_config_that_accepts_no_game_format_counts_no_match() -> None:
    cfg = Config(allowed_game_formats=frozenset(), game_length_weights={15: 1.0})
    engine = replay([], known(), cfg=cfg, as_of=ON)
    path = engine.reliability_path("p", D)
    assert path.assumed_match.points_to == 11
    assert path.assumed_match.effective_weight == 0.0
    assert counts(path) == (None, None)
    assert counts(engine.reliability_path("p", D, target=0)) == (0, 0)


def test_an_import_under_a_config_that_accepts_no_game_format_counts_no_match() -> None:
    cfg = Config(allowed_game_formats=frozenset(), game_length_weights={15: 1.0})
    engine = replay([], cfg=cfg, as_of=ON)
    engine.seed_external_rating("p", D, ExternalRatingSnapshot("ext", 4.0, ON, 95.0))
    # Above the player's reliability, and low enough that counted matches would reach it.
    assert engine.player_summary("p", D).reliability < 40
    assert counts(engine.reliability_path("p", D, target=40)) == (None, None)


def test_a_target_one_match_away_is_none_when_no_game_format_is_accepted() -> None:
    cfg = Config(
        allowed_game_formats=frozenset(),
        game_length_weights={15: 1.0},
        established_min_verified_matches=0,
    )
    engine = replay([], cfg=cfg, as_of=ON)
    engine.seed_external_rating("p", D, ExternalRatingSnapshot("ext", 4.0, ON, 95.0))
    assert engine.player_summary("p", D).reliability == 32.6
    # One counted match would reach it.
    assert counts(engine.reliability_path("p", D, target=33.6)) == (None, None)


# -- imports -------------------------------------------------------------------


@pytest.mark.parametrize("fmt", [D, MX], ids=["doubles", "derived category"])
def test_an_import_is_counted_on_its_capture_date(fmt: RatingFormat) -> None:
    snapshot = ExternalRatingSnapshot("ext", 4.0, ON, 95.0)
    seeds = [derived_seed("p", snapshot, MX)]
    engine = replay([], seeds, as_of=ON)
    path = engine.reliability_path("p", fmt)
    new, same = counts(path)
    assert new and same
    # The player is frozen in a match on the capture date.
    rows = assumed(path, new_lineups("p", fmt, new), fmt)
    frozen = replay(rows, seeds, as_of=ON).player_summary("p", fmt)
    assert frozen.reliability == engine.player_summary("p", fmt).reliability
    # From the next day on, the counts equal a replay.
    check_counts([], "p", fmt, seeds=seeds, on=ON + timedelta(days=1))


# -- connectivity --------------------------------------------------------------


@pytest.mark.parametrize(
    ("cap", "target", "capped"),
    [
        (50.0, None, True),
        (50.0, 50.1, True),
        (50.0, 50.0, False),
        (59.95, 59.95, True),
        (59.95, 59.9, False),
        (60.0, None, False),
        (None, None, False),
    ],
)
def test_connectivity_cap_as_displayed(
    cap: float | None, target: float | None, capped: bool
) -> None:
    cfg = Config(connectivity_reliability_cap=cap)
    path = replay([], known(), cfg=cfg, as_of=ON).reliability_path("p", D, target=target)
    assert path.connectivity_capped is capped
    assert (path.matches_needed_new_contacts is None) is capped
    assert (path.matches_needed_same_contacts is None) is capped
    # What the player lacks is still reported.
    assert path.verified_matches_needed == 3
    assert path.contacts_for_full_variety == 12


def test_a_connected_player_is_not_capped() -> None:
    rng = random.Random(1)
    ids = [f"club{i}" for i in range(10)]
    rows = [
        league(f"c{i}", tuple(rng.sample(ids, 4)), ON - timedelta(days=100 + i % 20))
        for i in range(60)
    ]
    capped = replay(rows, cfg=Config(connectivity_reliability_cap=50.0), as_of=ON)
    assert capped.player_summary("club0", D).connectivity.connected is True
    path = capped.reliability_path("club0", D, target=99)
    assert path.connectivity_capped is False
    assert path.matches_needed_new_contacts
    assert path == replay(rows, as_of=ON).reliability_path("club0", D, target=99)


# -- reference date ------------------------------------------------------------


def test_the_reference_date_is_that_of_player_summary() -> None:
    engine = replay(varied(3, ON - timedelta(days=60)), as_of=ON)
    assert engine.reliability_path("p", D).assumed_match.played_on == ON
    live = ON + timedelta(days=9)
    engine.record(league("live", ("p", "x", "y", "z"), live))
    assert engine.reliability_path("p", D).assumed_match.played_on == live
    assert engine.reliability_path("q0-0", D).assumed_match.played_on == ON
    assert engine.reliability_path("p", D, ON).assumed_match.played_on == ON


def test_a_date_before_the_last_match_equals_late_live_matches() -> None:
    def engine() -> RatingEngine:
        return replay(varied(4), as_of=ON)

    early = ON - timedelta(days=50)
    path = engine().reliability_path("p", D, early)
    needed = path.matches_needed_new_contacts
    assert needed
    for count, reached in ((needed - 1, False), (needed, True)):
        late = engine()
        for match in assumed(path, new_lineups("p", D, count), D):
            assert late.record(match).late is True
        assert (late.player_summary("p", D, early).reliability >= 60.0) is reached


# -- errors, in the order they are checked --------------------------------------


@pytest.mark.parametrize(
    ("args", "error", "message"),
    [
        (
            (" ", "doubles", datetime(2026, 6, 1), "x"),
            ReferenceDateError,
            "reliability_path as_of must be exactly a date, not datetime",
        ),
        (
            (" ", "doubles", None, "x"),
            ReferenceDateError,
            "reliability_path needs as_of when the engine has not been replayed",
        ),
        ((" ", "doubles", ON, "x"), PlayerError, "player_id is required"),
        (("ghost", "doubles", ON, "x"), UnknownPlayerError, "Unknown player: ghost"),
        (("p", "doubles", ON, "x"), PlayerError, "rating_format must be a RatingFormat, not str"),
        (("p", D, ON, "x"), EvaluationError, "target must be an int or float, not str"),
    ],
    ids=["as_of", "no date", "blank id", "unknown", "format", "target"],
)
def test_errors_in_order(args: tuple[Any, ...], error: type[Exception], message: str) -> None:
    engine = RatingEngine()
    engine.add_player(Player("p"))
    with pytest.raises(error, match=f"^{message}") as info:
        engine.reliability_path(*args)
    assert type(info.value) is error


# -- no state changes ----------------------------------------------------------


def test_the_call_changes_nothing() -> None:
    cfg = Config(connectivity_reliability_cap=50.0)
    rows = varied(5)
    engine = replay(rows, cfg=cfg, as_of=ON)
    before = json.dumps(engine.to_snapshot(), sort_keys=True)
    states = {(pid, f): s for pid, p in engine.players.items() for f, s in p.ratings.items()}
    for fmt in RatingFormat:
        engine.reliability_path("p", fmt, target=70)
    assert json.dumps(engine.to_snapshot(), sort_keys=True) == before
    after = {(pid, f): s for pid, p in engine.players.items() for f, s in p.ratings.items()}
    assert after.keys() == states.keys()
    assert all(after[key] is state for key, state in states.items())
    more = [*rows, league("next", ("p", "x", "y", "z"), ON + timedelta(days=3))]
    later = ON + timedelta(days=7)
    resumed = replay(more, cfg=cfg, as_of=later, from_snapshot=engine.to_snapshot())
    assert resumed.to_snapshot() == replay(more, cfg=cfg, as_of=later).to_snapshot()


@pytest.mark.parametrize("cls", [AssumedMatch, ReliabilityPath])
def test_the_results_are_frozen(cls: type) -> None:
    path = replay([], known(), as_of=ON).reliability_path("p", D)
    value = path if cls is ReliabilityPath else path.assumed_match
    name = dataclasses.fields(cls)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(value, name, None)

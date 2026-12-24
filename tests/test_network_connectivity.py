"""Reliability sees whether a player's pool connects to the main network (issue #58)."""

from __future__ import annotations

import json
import random
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import pytest

from open_engine import (
    Config,
    ConfigError,
    Match,
    MatchType,
    NetworkConnectivity,
    Player,
    PlayerSummary,
    RatingEngine,
    RatingFormat,
    RatingState,
    _math,
    reliability,
    replay,
)
from open_engine._connectivity import _network_connectivity

DOUBLES = RatingFormat.DOUBLES
START = date(2026, 1, 5)
WEEKS = 26
END = START + timedelta(weeks=WEEKS - 1)
CLUB = [f"club{i:02d}" for i in range(14)]
WIDE = [f"wide{i:03d}" for i in range(120)]
SCORES = [(11, 9), (9, 11), (11, 7), (7, 11)]
# The cap is off by default; these tests turn it on at 50.0.
CAPPED = Config(connectivity_reliability_cap=50.0)


def doubles(match_id: str, players: list[str], on: date, rng: random.Random) -> Match:
    a, b, c, d = players
    return Match(
        match_id=match_id,
        team_a=(a, b),
        team_b=(c, d),
        games=(rng.choice(SCORES),),
        played_on=on,
        rating_format=DOUBLES,
        match_type=MatchType.LEAGUE,
    )


def pool_rows(prefix: str, ids: list[str], per_week: int, seed: int) -> list[Match]:
    """Weekly league doubles among ids only, with random partners and opponents."""
    rng = random.Random(seed)
    return [
        doubles(f"{prefix}{w}-{k}", rng.sample(ids, 4), START + timedelta(weeks=w), rng)
        for w in range(WEEKS)
        for k in range(per_week)
    ]


def club_rows() -> list[Match]:
    return pool_rows("c", CLUB, 4, 1)


def wide_rows() -> list[Match]:
    return pool_rows("w", WIDE, 15, 2)


def bridge_rows(count: int, *, weekly: bool) -> list[Match]:
    """Matches of two club players against two wide players."""
    rng = random.Random(3)
    rows = []
    for i in range(count):
        on = START + timedelta(weeks=i) if weekly else START + timedelta(weeks=10)
        players = rng.sample(CLUB, 2) + rng.sample(WIDE, 2)
        rows.append(doubles(f"b{i}", players, on, rng))
    return rows


def capped_replay(rows: list[Match], **kwargs: Any) -> RatingEngine:
    """replay under CAPPED."""
    return replay(rows, cfg=CAPPED, **kwargs)


def summaries(engine: RatingEngine, ids: list[str]) -> dict[str, PlayerSummary]:
    return {pid: engine.player_summary(pid, DOUBLES) for pid in ids}


# Criterion 1: a closed pool is capped, a matched connected pool is not.


def test_closed_pool_is_capped_below_established() -> None:
    cfg = CAPPED
    engine = capped_replay(club_rows() + wide_rows(), as_of=END)
    for pid, summary in summaries(engine, CLUB).items():
        connectivity = summary.connectivity
        assert connectivity.connected is False, pid
        assert connectivity.in_main_network is False, pid
        assert connectivity.pool_size == 14, pid
        assert connectivity.outside_players == 0, pid
        assert connectivity.group_size == 14, pid
        assert cfg.connectivity_reliability_cap is not None
        assert summary.reliability <= cfg.connectivity_reliability_cap
        assert summary.reliability < cfg.established_reliability_threshold
        assert summary.established is False, pid
        # The cap binds: the earned value from RD and variety alone is higher.
        state = engine.state(pid, DOUBLES)
        assert reliability(state, cfg, END) > cfg.established_reliability_threshold
    for summary in summaries(engine, WIDE[:10]).values():
        assert summary.connectivity.connected is True
        assert summary.connectivity.in_main_network is True


def test_matched_pool_that_plays_the_wider_network_is_established() -> None:
    engine = capped_replay(club_rows() + wide_rows() + bridge_rows(WEEKS, weekly=True), as_of=END)
    for pid, summary in summaries(engine, CLUB).items():
        assert summary.connectivity.connected is True, pid
        assert summary.connectivity.in_main_network is True, pid
        assert summary.established is True, pid


# Criterion 2: one cross-pool match, or one day of them, does not lift the cap.


@pytest.mark.parametrize("count", [1, 4])
def test_one_day_of_cross_pool_matches_does_not_lift_the_cap(count: int) -> None:
    cfg = CAPPED
    engine = capped_replay(club_rows() + wide_rows() + bridge_rows(count, weekly=False), as_of=END)
    for pid, summary in summaries(engine, CLUB).items():
        connectivity = summary.connectivity
        assert connectivity.in_main_network is True, pid
        assert connectivity.group_size == 134, pid
        assert connectivity.pool_size == 14, pid
        assert connectivity.outside_days == 1, pid
        assert connectivity.connected is False, pid
        assert summary.established is False, pid
        assert cfg.connectivity_reliability_cap is not None
        assert summary.reliability <= cfg.connectivity_reliability_cap
    assert summaries(engine, CLUB)["club00"].connectivity.outside_players <= 2 * count


# Criterion 3: replay order, shuffles, and resume give the same values.


def test_shuffled_ledger_gives_the_same_connectivity() -> None:
    rows = club_rows() + wide_rows() + bridge_rows(1, weekly=False)
    shuffled = list(rows)
    random.Random(9).shuffle(shuffled)
    first = summaries(capped_replay(rows, as_of=END), CLUB + WIDE)
    second = summaries(capped_replay(shuffled, as_of=END), CLUB + WIDE)
    assert first == second


def test_resume_gives_the_same_connectivity_as_a_full_replay() -> None:
    rows = club_rows() + wide_rows() + bridge_rows(3, weekly=True)
    checkpoint = START + timedelta(weeks=12)
    first = capped_replay(rows, as_of=checkpoint)
    snapshot = json.loads(json.dumps(first.to_snapshot()))
    resumed = capped_replay(rows, as_of=END, from_snapshot=snapshot, whole_ledger=True)
    full = capped_replay(rows, as_of=END)
    assert summaries(resumed, CLUB + WIDE) == summaries(full, CLUB + WIDE)


def test_live_recording_matches_replay_connectivity() -> None:
    rows = club_rows() + wide_rows() + bridge_rows(1, weekly=False)
    live = RatingEngine(CAPPED)
    for match in sorted(rows, key=lambda m: (m.played_on, m.match_id)):
        live.record(match)
    full = capped_replay(rows, as_of=END)
    for pid in CLUB + WIDE[:5]:
        assert (
            live.player_summary(pid, DOUBLES, as_of=END).connectivity
            == full.player_summary(pid, DOUBLES).connectivity
        )


def test_summary_after_a_new_match_is_measured_again() -> None:
    engine = capped_replay(club_rows() + wide_rows(), as_of=END)
    before = engine.player_summary("club00", DOUBLES, as_of=END).connectivity
    assert before.in_main_network is False
    rng = random.Random(4)
    engine.record(doubles("late", ["club00", "club01", "wide000", "wide001"], END, rng))
    after = engine.player_summary("club00", DOUBLES, as_of=END).connectivity
    assert after.in_main_network is True
    assert after.outside_players == 2


# Criterion 4: the connectivity cap set to None leaves reliability as the
# verified-match rule gives it (issue #164), and established as before.


def self_reported_rows() -> list[Match]:
    """Weekly self-reported doubles for solo0 and solo1 against new wide players."""
    rng = random.Random(5)
    rows = []
    for w in range(WEEKS):
        for k, solo in enumerate(("solo0", "solo1")):
            a, b, c = rng.sample(WIDE, 3)
            rows.append(
                Match(
                    match_id=f"sr{w}-{k}",
                    team_a=(solo, a),
                    team_b=(b, c),
                    games=(rng.choice(SCORES),),
                    played_on=START + timedelta(weeks=w),
                    rating_format=DOUBLES,
                    match_type=MatchType.SELF_REPORTED,
                    confirmed_by=frozenset({solo, b}),
                )
            )
    return rows


def test_the_default_applies_no_connectivity_cap() -> None:
    cfg = Config()
    rows = club_rows() + wide_rows() + self_reported_rows()
    engine = replay(rows, cfg=cfg, as_of=END)
    verified_cap = _math._shown_below(cfg.established_reliability_threshold)
    below_minimum = []
    for pid in CLUB + WIDE + ["solo0", "solo1"]:
        summary = engine.player_summary(pid, DOUBLES)
        state = engine.state(pid, DOUBLES)
        earned = reliability(state, cfg, END)
        if state.verified_matches_played < cfg.established_min_verified_matches:
            assert summary.reliability == min(earned, verified_cap)
            below_minimum.append(pid)
        else:
            assert summary.reliability == earned
        assert summary.established is (
            earned >= cfg.established_reliability_threshold
            and state.verified_matches_played >= cfg.established_min_verified_matches
        )
    assert engine.player_summary("club00", DOUBLES).connectivity.connected is False
    # The solo players have only self-reported matches, so the branch runs.
    assert below_minimum == ["solo0", "solo1"]
    solo = engine.state("solo0", DOUBLES)
    assert engine.player_summary("solo0", DOUBLES).reliability < reliability(solo, cfg, END)


def test_the_cap_changes_no_rating() -> None:
    rows = club_rows() + wide_rows() + bridge_rows(2, weekly=False)
    capped = capped_replay(rows, as_of=END)
    uncapped = replay(rows, as_of=END)
    for pid in CLUB + WIDE:
        assert capped.state(pid, DOUBLES) == uncapped.state(pid, DOUBLES)


# The rule's cases.


def test_one_match_on_its_own_is_its_own_network() -> None:
    # Each player's contacts play no one else, so they are the pool's
    # fringe, and the pool with its fringe is the whole group.
    rng = random.Random(5)
    engine = capped_replay([doubles("m1", ["a", "b", "c", "d"], START, rng)], as_of=START)
    assert engine.player_summary("a", DOUBLES).connectivity == NetworkConnectivity(
        pool_size=1,
        fringe_players=3,
        outside_players=0,
        outside_days=0,
        group_size=4,
        in_main_network=True,
        connected=True,
    )


def test_a_hub_of_new_players_is_connected() -> None:
    # One player meets new partners and opponents each week, who play no one
    # else: the hub's whole group is the hub and its fringe.
    rng = random.Random(8)
    rows = [
        doubles(f"h{i}", ["hub", f"q{i}", f"r{i}", f"s{i}"], START + timedelta(weeks=i), rng)
        for i in range(12)
    ]
    summary = capped_replay(rows, as_of=START + timedelta(weeks=11)).player_summary("hub", DOUBLES)
    assert summary.connectivity.connected is True
    assert summary.established is True


def test_a_pool_that_is_the_whole_ledger_is_connected() -> None:
    engine = capped_replay(club_rows(), as_of=END)
    for summary in summaries(engine, CLUB).values():
        assert summary.connectivity.pool_size == 14
        assert summary.connectivity.group_size == 14
        assert summary.connectivity.connected is True
        assert summary.established is True


def test_two_equal_separate_networks_are_each_their_own_scale() -> None:
    other = [f"other{i:02d}" for i in range(14)]
    engine = capped_replay(club_rows() + pool_rows("o", other, 4, 1), as_of=END)
    for summary in summaries(engine, CLUB + other).values():
        assert summary.connectivity.group_size == 14
        assert summary.connectivity.in_main_network is True
        assert summary.connectivity.connected is True


def test_a_few_new_accounts_do_not_change_which_networks_are_main() -> None:
    # Two separate networks of 120. Two new accounts that play one of them
    # once leave both main networks, so no player elsewhere loses the label.
    other = [f"town{i:03d}" for i in range(120)]
    rng = random.Random(10)
    extra = [doubles("x", ["town000", "town001", "new0", "new1"], END, rng)]
    engine = capped_replay(wide_rows() + pool_rows("t", other, 15, 5) + extra, as_of=END)
    for pid in WIDE[:5] + other[:5]:
        assert engine.player_summary(pid, DOUBLES).connectivity.connected is True, pid


def test_a_group_under_half_the_largest_is_not_a_main_network() -> None:
    # The closed club of 14 next to 120 players: 14 is under half of 120.
    engine = capped_replay(club_rows() + wide_rows(), as_of=END)
    connectivity = engine.player_summary("club00", DOUBLES).connectivity
    assert connectivity.in_main_network is False


def singles(match_id: str, a: str, b: str, on: date) -> Match:
    return Match(
        match_id=match_id,
        team_a=(a,),
        team_b=(b,),
        games=((11, 9),),
        played_on=on,
        rating_format=RatingFormat.SINGLES,
        match_type=MatchType.LEAGUE,
    )


def test_a_player_with_no_state_is_measured_as_if_the_state_were_stored() -> None:
    # A summary for a missing format reports the state a seed would store,
    # so the connectivity is what storing that unplayed state would give.
    engine = capped_replay(wide_rows() + [singles("s", "solo", "wide000", END)], as_of=END)
    summary = engine.player_summary("solo", DOUBLES)
    assert summary.connectivity == NetworkConnectivity(
        pool_size=1,
        fringe_players=0,
        outside_players=0,
        outside_days=0,
        group_size=1,
        in_main_network=False,
        connected=False,
    )
    engine.seed_provisional_rating("solo", DOUBLES)
    assert engine.player_summary("solo", DOUBLES) == summary


def test_a_lone_state_in_an_empty_format_has_no_contact() -> None:
    engine = capped_replay(club_rows(), as_of=END)
    summary = engine.player_summary("club00", RatingFormat.SINGLES)
    assert summary.connectivity == NetworkConnectivity(
        pool_size=1,
        fringe_players=0,
        outside_players=0,
        outside_days=0,
        group_size=1,
        in_main_network=True,
        connected=False,
    )
    engine.seed_provisional_rating("club00", RatingFormat.SINGLES)
    assert engine.player_summary("club00", RatingFormat.SINGLES) == summary


def test_contacts_outside_the_window_do_not_count() -> None:
    engine = capped_replay(club_rows() + wide_rows(), as_of=END)
    later = END + timedelta(days=Config().diversity_window_days + 1)
    connectivity = engine.player_summary("club00", DOUBLES, as_of=later).connectivity
    assert connectivity.pool_size == 1
    assert connectivity.group_size == 1
    assert connectivity.connected is False


# Closed groups that one bridge match must not lift (review of issue #58).


def closed_group_rows(ids: list[str], seed: int) -> list[Match]:
    return pool_rows(f"g{len(ids)}-", ids, 4, seed)


@pytest.mark.parametrize("size", [4, 5, 6, 7])
def test_a_small_closed_group_is_not_lifted_by_one_bridge(size: int) -> None:
    # In a group of 5 or fewer no pair can share 4 contacts, so no one ties:
    # each player is a pool of one whose contacts are the group.
    group = [f"s{i}" for i in range(size)]
    rng = random.Random(11)
    bridge = [doubles("sb", ["s0", "s1", "wide000", "wide001"], START + timedelta(weeks=10), rng)]
    engine = capped_replay(closed_group_rows(group, 7) + wide_rows() + bridge, as_of=END)
    for pid in group:
        summary = engine.player_summary(pid, DOUBLES)
        assert summary.connectivity.connected is False, pid
        assert summary.established is False, pid


def test_a_same_day_round_robin_does_not_dissolve_the_pool_cap() -> None:
    # Every club pair plays on END, so each contact keeps one last date and no
    # pair ties. The club is still closed apart from one bridge date.
    rng = random.Random(12)
    pairs = [(a, b) for i, a in enumerate(CLUB) for b in CLUB[i + 1 :]]
    rows = []
    for n in range(0, len(pairs), 2):
        (a, b), (c, d) = pairs[n], pairs[(n + 1) % len(pairs)]
        if len({a, b, c, d}) == 4:
            rows.append(doubles(f"rr{n}", [a, b, c, d], END, rng))
    engine = capped_replay(
        club_rows() + wide_rows() + bridge_rows(1, weekly=False) + rows, as_of=END
    )
    for pid, summary in summaries(engine, CLUB).items():
        assert summary.connectivity.connected is False, pid
        assert summary.established is False, pid


def test_drop_in_accounts_do_not_count_as_outside_contact() -> None:
    # Eight accounts that each play one match with club members, on eight
    # dates, and no one else, are the club's fringe, not the wider network.
    rng = random.Random(13)
    drops = [
        doubles(
            f"d{i}", [f"drop{i}", *rng.sample(CLUB, 3)], START + timedelta(weeks=3 + 2 * i), rng
        )
        for i in range(8)
    ]
    engine = capped_replay(
        club_rows() + wide_rows() + bridge_rows(1, weekly=False) + drops, as_of=END
    )
    for pid, summary in summaries(engine, CLUB).items():
        assert summary.connectivity.fringe_players >= 8, pid
        assert summary.connectivity.connected is False, pid
        assert summary.established is False, pid


def test_a_straggler_who_plays_only_the_club_is_capped() -> None:
    # A player who meets only club members, on two dates, never ties into the
    # club pool. Their contacts are the club, which is not the wider network.
    rng = random.Random(14)
    strag = [
        doubles(f"st{i}", ["strag", *rng.sample(CLUB, 3)], START + timedelta(weeks=i % 2), rng)
        for i in range(12)
    ]
    engine = capped_replay(
        club_rows() + wide_rows() + bridge_rows(1, weekly=False) + strag, as_of=END
    )
    summary = engine.player_summary("strag", DOUBLES)
    assert summary.connectivity.connected is False
    assert summary.established is False


@pytest.mark.parametrize("cap", [49.96, 59.95, 59.96, 0.04])
def test_reliability_never_exceeds_a_cap_with_more_places(cap: float) -> None:
    cfg = Config(connectivity_reliability_cap=cap, established_reliability_threshold=59.96)
    engine = replay(club_rows() + wide_rows(), cfg=cfg, as_of=END)
    for summary in summaries(engine, CLUB).values():
        assert summary.connectivity.connected is False
        assert summary.reliability <= cap
        assert summary.reliability == round(summary.reliability, 1)
        assert summary.established is False


def test_the_cache_stays_bounded() -> None:
    engine = capped_replay(club_rows(), as_of=END)
    for day in range(100):
        engine.player_summary("club00", DOUBLES, as_of=END + timedelta(days=day))
    assert len(engine._connectivity) <= 16


# Criterion 5: Config fields.


def test_defaults() -> None:
    cfg = Config()
    assert cfg.connectivity_reliability_cap is None
    assert cfg.connectivity_min_shared_contacts == 4
    assert cfg.connectivity_min_contact_days == 3
    assert cfg.connectivity_min_outside_players == 8


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("connectivity_reliability_cap", 50.0),
        ("connectivity_reliability_cap", 0.0),
        ("connectivity_reliability_cap", 59.9),
        ("connectivity_min_shared_contacts", 2),
        ("connectivity_min_contact_days", 1),
        ("connectivity_min_outside_players", 20),
    ],
)
def test_fields_are_in_the_fingerprint_and_round_trip(name: str, value: object) -> None:
    cfg = Config(**{name: value})
    assert cfg.fingerprint() != Config().fingerprint()
    assert Config.from_dict(json.loads(json.dumps(cfg.to_dict()))) == cfg


@pytest.mark.parametrize("value", [-0.1, 100.1, float("nan"), "50", True])
def test_cap_out_of_range_raises(value: object) -> None:
    with pytest.raises(
        ConfigError, match="connectivity_reliability_cap must be None or a number from 0 to 100"
    ):
        Config(connectivity_reliability_cap=value)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "name",
    [
        "connectivity_min_shared_contacts",
        "connectivity_min_contact_days",
        "connectivity_min_outside_players",
    ],
)
@pytest.mark.parametrize("value", [0, -1, True, 2.0, "3", None])
def test_counts_must_be_positive_ints(name: str, value: object) -> None:
    with pytest.raises(ConfigError, match=f"{name} must be a positive int"):
        Config(**{name: value})


def test_a_visitor_for_one_day_does_not_tie_into_the_pool() -> None:
    # A wide player plays four matches at the club on one day. The club
    # members reach the shared contacts on many dates, the visitor on one,
    # so the visitor is not tied in and brings no outside contacts.
    rng = random.Random(6)
    day = START + timedelta(weeks=12)
    visits = [doubles(f"v{i}", ["wide000", *rng.sample(CLUB, 3)], day, rng) for i in range(4)]
    engine = capped_replay(club_rows() + wide_rows() + visits, as_of=END)
    for pid, summary in summaries(engine, CLUB).items():
        assert summary.connectivity.pool_size == 14, pid
        assert summary.connectivity.outside_players == 1, pid
        assert summary.connectivity.connected is False, pid
    assert engine.player_summary("wide000", DOUBLES).connectivity.connected is True


def test_a_full_cache_drops_only_its_oldest_entry() -> None:
    # Summaries at more reference dates than the cache holds keep the most
    # recent ones, so a pass over players with many distinct default dates
    # does not rebuild every date again.
    engine = capped_replay(club_rows(), as_of=END)
    days = [END + timedelta(days=day) for day in range(20)]
    for day in days:
        engine.player_summary("club00", DOUBLES, as_of=day)
    assert [key[1] for key in engine._connectivity] == days[-16:]


# The order of players and contacts never matters (issue #225).


def random_players(seed: int) -> tuple[dict[str, Player], Config]:
    """Clubs with some contacts between them, in shuffled order, and a config."""
    rng = random.Random(seed)
    ids = [f"p{i:02d}" for i in range(rng.choice([1, 2, 12, 24]))]
    rng.shuffle(ids)
    clubs = {pid: rng.randrange(max(1, len(ids) // 6)) for pid in ids}
    inside, across = rng.choice([0.2, 0.5]), rng.choice([0.0, 0.02, 0.06])
    players = {}
    for pid in ids:
        player = players[pid] = Player(pid)
        if rng.random() < 0.05:
            continue  # no state in the format, though others can list them
        state = player.ratings[DOUBLES] = RatingState(rating=3.5, rd=1.0)
        for contacts in (state.partners, state.opponents):
            for other in rng.sample(ids, len(ids)):  # pid itself included
                if rng.random() < (inside if clubs[other] == clubs[pid] else across):
                    # The window is 30 days, so 31 and 200 are stale.
                    contacts[other] = END - timedelta(days=rng.choice([0, 1, 7, 30, 31, 200]))
    cfg = Config(
        diversity_window_days=30,
        connectivity_min_shared_contacts=rng.choice([1, 2, 3]),
        connectivity_min_contact_days=rng.choice([1, 2, 3]),
        connectivity_min_outside_players=rng.choice([1, 3]),
    )
    return players, cfg


def shuffled(players: dict[str, Player], rng: random.Random) -> dict[str, Player]:
    """The same states, with the players and each contact dict in another order."""

    def reorder(contacts: dict[str, date]) -> dict[str, date]:
        return dict(rng.sample(list(contacts.items()), len(contacts)))

    out = {}
    for pid in rng.sample(list(players), len(players)):
        out[pid] = Player(pid)
        for rating_format, state in players[pid].ratings.items():
            out[pid].ratings[rating_format] = replace(
                state, partners=reorder(state.partners), opponents=reorder(state.opponents)
            )
    return out


def reached(start: str, links: dict[str, set[str]]) -> set[str]:
    """Everyone linked to start, directly or through others."""
    found = {start}
    while more := {b for a in found for b in links[a]} - found:
        found |= more
    return found


def by_definition(players: dict[str, Player], cfg: Config) -> dict[str, NetworkConnectivity]:
    """docs/behavior.md, "Network connectivity", read literally from the finished contacts."""
    states = {pid: p.ratings[DOUBLES] for pid, p in players.items() if DOUBLES in p.ratings}
    cutoff = END - timedelta(days=cfg.diversity_window_days)
    met: dict[str, dict[str, date]] = {pid: {} for pid in states}
    for a in states:
        for b in states:
            listed = [
                contacts[y]
                for x, y in ((a, b), (b, a))
                for contacts in (states[x].partners, states[x].opponents)
                if y in contacts and contacts[y] >= cutoff
            ]
            if a != b and listed:
                met[a][b] = max(listed)

    def tied(a: str, b: str) -> bool:
        shared = set(met[a]) & set(met[b])
        return len(shared) >= cfg.connectivity_min_shared_contacts and all(
            len({met[x][w] for w in shared}) >= cfg.connectivity_min_contact_days for x in (a, b)
        )

    contacts = {a: set(met[a]) for a in met}
    ties = {a: {b for b in met[a] if tied(a, b)} for a in met}
    largest = max((len(reached(pid, contacts)) for pid in met), default=0)
    out = {}
    for pid in met:
        pool, group = reached(pid, ties), reached(pid, contacts)
        around = {w for u in pool for w in met[u]} - pool
        fringe = {w for w in around if contacts[w] <= pool | around}
        outside = around - fringe
        days = {met[u][w] for u in pool for w in outside if w in met[u]}
        main = 2 * len(group) >= largest
        holds_most = 2 * len(pool | fringe) > len(group)
        reaches_out = (
            len(outside) >= cfg.connectivity_min_outside_players
            and len(days) >= cfg.connectivity_min_contact_days
        )
        out[pid] = NetworkConnectivity(
            pool_size=len(pool),
            fringe_players=len(fringe),
            outside_players=len(outside),
            outside_days=len(days),
            group_size=len(group),
            in_main_network=main,
            connected=bool(met[pid]) and main and (holds_most or reaches_out),
        )
    return out


def test_contact_order_does_not_change_connectivity() -> None:
    for seed in range(100):
        players, cfg = random_players(seed)
        found, largest = _network_connectivity(players, DOUBLES, END, cfg)
        other = shuffled(players, random.Random(seed))
        again, largest_again = _network_connectivity(other, DOUBLES, END, cfg)
        assert list(again.items()) == list(found.items()), seed
        assert largest_again == largest, seed


def test_connectivity_matches_its_definition() -> None:
    results = []
    for seed in range(100):
        players, cfg = random_players(seed)
        found, largest = _network_connectivity(players, DOUBLES, END, cfg)
        assert found == by_definition(players, cfg), seed
        assert largest == max((c.group_size for c in found.values()), default=0), seed
        results += found.values()
    # The cases reach every part of the rule.
    assert {c.connected for c in results} == {True, False}
    assert {c.in_main_network for c in results} == {True, False}
    assert any(c.pool_size > 1 and c.fringe_players and c.outside_players for c in results)

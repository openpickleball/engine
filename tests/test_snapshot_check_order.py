"""
The order of from_snapshot's resumable, seed-sensitive rejection, and key checks.

Issue #143 split _check_resumable and _snap_seed_sensitive_rejections into
helpers with no behavior change, and these tests keep their checks in the same
order. A Break edits a good snapshot so that one check fails, and holds a part
of that check's message. Each break is tested alone under every config where it
fails that check, so a pair cannot pass because an edit did nothing.

Neighbors in CHAINS are the pairs: with both breaks, the first one must be
reported. The rule: pair each check with every check that can come next. That is
both checks when the next value can fail in two ways, and, at the end of a loop
body, the first check of the next state, player, or rejection entry. PLACES
puts one fault at the first, a middle, or the last item of a loop. The plan of
issue #226 names the few neighbors left out. These cannot have a pair:

- A value of the wrong type or shape ends the read of that value, so nothing
  fails that check and a check of what the value holds. An entry that is not an
  object has no keys, and players that are not a list have no blank id.
- A self-reported log date after calculated_as_of needs a named player whose own
  state has a date at least as late, and that state fails first. A test of its
  own shows that the state is reported.
- A key is processed, reserved, or neither, so the checks of one kind of key
  never meet those of another.

All ids are synthetic. The messages do not depend on the rating math, the
release version, or the hash seed.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import itertools
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import pytest

from open_engine import (
    Config,
    ExternalRatingSnapshot,
    Match,
    MatchType,
    RatingEngine,
    RatingFormat,
    SnapshotError,
    replay,
)

DOUBLES, SINGLES = RatingFormat.DOUBLES, RatingFormat.SINGLES
MIXED = RatingFormat.MIXED_DOUBLES
Snap = dict[str, Any]
Edit = Callable[[Snap], object]


def day(number: int) -> date:
    return date(2025, 1, 1) + timedelta(days=number)


SEEDED, AS_OF = day(20), day(60)
ON_SEED, AFTER = SEEDED.isoformat(), day(61).isoformat()
# In snapshot order. Only a seeded state, or a mixed state derived from one, has a date.
# dee plays only her first state of three, and hal only his last.
PLAYERS = ("ann", "bob", "cal", "dee", "dot", "eve", "fay", "gus", "hal", "ivy", "jon")
SEEDS = {DOUBLES: "ann bob cal dot gus hal jon", MIXED: "dee hal", SINGLES: "ann dee eve ivy jon"}
# The partner gap is too wide to reject a match here, but it turns off the baseline check.
STRICT = Config(reject_content_duplicates=True, max_doubles_partner_gap=5.0)
CONFIGS = {
    "default": Config(),
    "reject copies": Config(reject_content_duplicates=True),
    "strict": STRICT,
    "no feed": Config(category_feeds_parent=False),
    "strict, no feed": dataclasses.replace(STRICT, category_feeds_parent=False),
}
FEED, NO_FEED = ("default", "reject copies", "strict"), ("no feed", "strict, no feed")
REJECT = ("reject copies", "strict", "strict, no feed")
NO_GAP = ("default", "reject copies", "no feed")


def _match(match_id: str, on: int, team_a: str, team_b: str, fmt: RatingFormat) -> Match:
    return Match(match_id, tuple(team_a.split()), tuple(team_b.split()), ((11, 6),), day(on), fmt)


LEDGER = [
    # Before the seeds of all their players: rejected, reserved, and seed-sensitive.
    _match("frozen-1", 5, "ann bob", "cal dot", DOUBLES),
    _match("frozen-2", 6, "ann bob", "cal jon", DOUBLES),
    _match("frozen-3", 7, "ann bob", "cal gus", DOUBLES),
    _match("doubles-1", 30, "ann bob", "cal dot", DOUBLES),
    _match("doubles-1-copy", 30, "ann bob", "cal dot", DOUBLES),
    _match("doubles-2", 32, "eve ivy", "dee gus", DOUBLES),
    _match("mixed-1", 34, "ann bob", "eve fay", MIXED),
    _match("mixed-2", 35, "ann bob", "dot fay", MIXED),
    _match("singles-1", 40, "ivy", "jon", SINGLES),
    _match("singles-2", 42, "ann", "ivy", SINGLES),
    dataclasses.replace(
        _match("self-reported", 41, "gus", "hal", SINGLES),
        match_type=MatchType.SELF_REPORTED,
        confirmed_by=frozenset({"gus", "hal"}),
    ),
]


@functools.cache
def _replayed(cfg_name: str) -> Snap:
    cfg = CONFIGS[cfg_name]
    scratch = RatingEngine(cfg)
    for fmt, names in SEEDS.items():
        for name in names.split():
            seed = ExternalRatingSnapshot(fmt.value, 4.0, SEEDED, None, name, None)
            scratch.seed_external_rating(name, fmt, seed)
    return replay(LEDGER, scratch.players.values(), cfg=cfg, as_of=AS_OF).to_snapshot()


def good_snapshot(cfg_name: str = "default") -> Snap:
    """A copy of the resumable snapshot of LEDGER's replay under the named config."""
    return copy.deepcopy(_replayed(cfg_name))


def check_error(snap: Snap, message: str, cfg_name: str = "default", *absent: str) -> None:
    """from_snapshot and resume both raise SnapshotError with message, and none of absent, in it."""
    cfg, later = CONFIGS[cfg_name], AS_OF + timedelta(days=5)
    for read in (
        lambda: RatingEngine.from_snapshot(snap, cfg),
        lambda: replay(LEDGER, cfg=cfg, as_of=later, from_snapshot=snap),
    ):
        with pytest.raises(SnapshotError) as raised:
            read()
        assert message in str(raised.value)
        assert not any(text in str(raised.value) for text in absent)


def path_of(state: str) -> str:
    """The path in a snapshot of a state such as "ann mixed"."""
    player, fmt = state.replace("mixed", "mixed_doubles").split()
    return f"snapshot.players[{PLAYERS.index(player)}].ratings.{fmt}"


def state_of(snap: Snap, state: str) -> dict[str, Any]:
    player, fmt = state.replace("mixed", "mixed_doubles").split()
    found: dict[str, Any] = snap["players"][PLAYERS.index(player)]["ratings"][fmt]
    return found


def set_state(state: str, **values: object) -> Edit:
    return lambda snap: state_of(snap, state).update(values)


def unlist(player: str) -> Edit:
    """Take the player out of ledger_player_ids."""
    return lambda snap: snap["ledger_player_ids"].remove(player)


def add_to_info(field: str, change: int) -> Edit:
    return lambda snap: snap["replay_info"].update({field: snap["replay_info"][field] + change})


def undigest(snap: Snap) -> None:
    """Drop a counted match's digest, with matches_considered lowered to match."""
    del snap["ledger_digests"]["doubles-2"]
    snap["replay_info"]["matches_considered"] -= 1


def rekey(place: int, new_key: str) -> Edit:
    """Give the rejection entry at this place another key, and keep its place."""

    def edit(snap: Snap) -> None:
        entries = list(snap["seed_sensitive_rejections"].items())
        entries[place] = (new_key, entries[place][1])
        snap["seed_sensitive_rejections"] = dict(entries)

    return edit


def in_entry(place: int, change: Callable[[dict[str, Any]], object]) -> Edit:
    return lambda snap: change(list(snap["seed_sensitive_rejections"].values())[place])


def in_turn(*edits: Edit) -> Edit:
    return lambda snap: [edit(snap) for edit in edits]


@dataclasses.dataclass(frozen=True)
class Break:
    """An edit that fails one check, a part of that check's message, and the configs it fails in."""

    name: str
    edit: Edit
    message: str
    cfg_names: tuple[str, ...] = tuple(CONFIGS)


def dated(state: str, field: str, other: str | None, on: str, rule: str) -> Break:
    """Move a date the state already has: a field, or with other, one partner or opponent."""

    def edit(snap: Snap) -> None:
        found = state_of(snap, state)
        dates, key = (found, field) if other is None else (found[field], other)
        assert dates[key] is not None and dates[key] != on
        dates[key] = on

    # Without the feed a mixed state has no date, and ann meets fay in no doubles match.
    seed_date = on == ON_SEED or field == "initial_source_date"
    needs_feed = ("mixed" in state and seed_date) or (state, other) == ("ann doubles", "fay")
    where = field if other is None else f"{field}[{other!r}]"
    name = f"{state} {where} {'late' if on == AFTER else 'on seed'}"
    message = f"{path_of(state)}.{where} {rule}"
    return Break(name, edit, message, FEED if needs_feed else tuple(CONFIGS))


def late(state: str, field: str, other: str | None = None) -> Break:
    return dated(state, field, other, AFTER, "is after calculated_as_of")


def on_seed(state: str, field: str = "last_played", other: str | None = None) -> Break:
    return dated(state, field, other, ON_SEED, "must be after initial_source_date")


def live(state: str) -> Break:
    """A live update since the replay."""
    message = f"{path_of(state)}.live_updates_since_replay must be 0 in a resumable"
    return Break(f"{state} live", set_state(state, live_updates_since_replay=1), message)


def inherits(player: str) -> Break:
    """The mixed state inherits a live update, which the doubles state must then have."""
    mixed, doubles = f"{player} mixed", f"{player} doubles"
    edit = in_turn(
        set_state(mixed, inherited_live_updates=1), set_state(doubles, live_updates_since_replay=1)
    )
    message = f"{path_of(mixed)}.inherited_live_updates must be 0 in a resumable"
    return Break(f"{mixed} inherits", edit, message, FEED)


def unlisted(player: str) -> Break:
    """A player with a played state, and in no rejection entry, not in ledger_player_ids."""
    message = f"players[{PLAYERS.index(player)}].id {player!r} has played matches but is not in"
    return Break(f"{player} unlisted", unlist(player), message)


def entry_breaks(place: int) -> dict[str, Break]:
    """
    The breaks of the rejection entry at this place, for frozen-1, frozen-2, or frozen-3.

    Each names ann, bob, cal, and a player of its own: dot, jon, or gus.
    """
    rejections, only_here = "seed_sensitive_rejections", ("dot", "jon", "gus")[place]
    own, copied = f"{rejections}['frozen-{place + 1}']", f"{rejections}['doubles-1-copy']"
    counted, to_counted = f"{rejections}['doubles-2']", rekey(place, "doubles-2")
    mixed, to_mixed = f"{rejections}['mixed-1']", rekey(place, "mixed-1")
    no_date = "players names 'eve', which has no dated doubles"
    change = functools.partial(in_entry, place)

    def put(**values: object) -> Edit:
        return change(lambda entry: entry.update(values))

    def players(names: str) -> Edit:
        return put(players=names.split())

    def name(position: int, player: str) -> Edit:
        return change(lambda entry: entry["players"].__setitem__(position, player))

    singles = put(rating_format="singles", players=["ann", "bob"])
    mixed_without_ann = in_turn(to_mixed, players("bob dot eve fay"))
    everywhere: list[tuple[str, Edit, str]] = [
        ("blank key", rekey(place, " "), f"{rejections} has a key that is not a non-blank str"),
        (
            "not an object",
            lambda snap: snap[rejections].update({list(snap[rejections])[place]: []}),
            f"{own} must be an object",
        ),
        ("key not a str", change(lambda e: e.update({5: 1})), f"{own} has a key that is not a str"),
        ("missing key", change(lambda e: e.pop("players")), f"{own}: missing key 'players'"),
        ("unknown key", put(zz=1), f"{own}: unknown key 'zz'"),
        ("rating_format", put(rating_format="x"), f"{own}.rating_format must be a RatingFormat"),
        # A list cannot be hashed, so a lookup alone would raise TypeError.
        ("format is a list", put(rating_format=["x"]), f"{own}.rating_format must be a Rating"),
        ("players not a list", put(players="ann"), f"{own}.players must be a list"),
        ("blank player", name(0, " "), f"{own}.players[0] must be a non-blank str"),
        ("3 players", change(lambda e: e["players"].pop()), f"{own}.players must name 4 players"),
        ("player order", in_turn(name(0, "bob"), name(1, "ann")), ".players must be sorted with"),
        ("repeated player", name(1, "ann"), f"{own}.players must be sorted with no repeats"),
        ("counted singles", in_turn(to_counted, singles), f"{counted} is a processed match id, so"),
        # No config here has a singles gap rule, so the partner gap rule changes nothing.
        ("no singles baseline", singles, f"{own}.players names 'bob', which has no dated singles"),
        ("key in neither", rekey(place, "nowhere"), f"{rejections} has key 'nowhere', which is in"),
        (
            "player unlisted",
            unlist(only_here),
            f"players names {only_here!r}, which is not in ledger_player_ids",
        ),
    ]
    with_feed: list[tuple[str, Edit, str]] = [
        ("abe unknown", in_turn(to_counted, name(0, "abe")), f"{counted}.players names 'abe'"),
        ("zed unknown", in_turn(to_counted, name(3, "zed")), f"{counted}.players names 'zed'"),
        # ann and bob were mixed partners, but not against the other two.
        ("no category match", to_counted, f"{counted} names no player with a played category"),
        # Only ann's state shows a match of these four, and the entry does not name her.
        ("match of ann, not named", mixed_without_ann, f"{mixed} names no player with a played"),
    ]
    without_gap: list[tuple[str, Edit, str]] = [
        ("no baseline", name(3, "eve"), no_date),
        ("no baseline, third", players("ann bob eve jon"), f"{own}.{no_date}"),
        ("no baseline, second", players("ann eve hal jon"), f"{own}.{no_date}"),
        ("no baseline, first", players("eve gus hal jon"), f"{own}.{no_date}"),
    ]
    needs_feed = f"{counted} is a processed match id, which needs category_feeds_parent"
    counted_mixed = in_turn(to_mixed, players("ann bob eve fay"))
    prefix = ("first entry", "later entry", "last entry")[place]
    breaks = [
        *(Break(*parts) for parts in everywhere),
        *(Break(*parts, FEED) for parts in with_feed),
        *(Break(*parts, NO_GAP) for parts in without_gap),
        Break("no feed", to_counted, needs_feed, NO_FEED),
        Break("key of a copy", rekey(place, "doubles-1-copy"), f"{copied} is a possible", REJECT),
        Break("counted, no baseline", counted_mixed, f"{mixed}.{no_date}", FEED[:2]),
    ]
    return {b.name: dataclasses.replace(b, name=f"{prefix} {b.name}") for b in breaks}


FIRST, LATER = entry_breaks(0), entry_breaks(1)
UNLISTED_ANN = Break(
    "ann unlisted", unlist("ann"), "'].players names 'ann', which is not in ledger_player_ids"
)
STRAY_RESERVED = Break(
    "reserved id has no digest",
    lambda snap: snap["reserved_match_ids"].append("stray"),
    "snapshot.reserved_match_ids names 'stray', which is not in ledger_digests",
)
REJECTIONS_NOT_AN_OBJECT = Break(
    "rejections not an object",
    lambda snap: snap.update(seed_sensitive_rejections=[]),
    "snapshot.seed_sensitive_rejections must be an object",
)
NO_AS_OF = Break(
    "no calculated_as_of",
    lambda snap: snap.update(calculated_as_of=None, replay_info=None),
    "snapshot.resumable must be false when calculated_as_of is null",
)
CONSIDERED = Break("considered", add_to_info("matches_considered", 1), "considered must equal")
COUNTED = Break("counted", add_to_info("matches_counted", -1), "matches_counted must equal")
UNDIGESTED = Break("undigested", undigest, "processed_match_ids names 'doubles-2', which is not in")

# Each chain is in the order of the code, and each two neighbors are a pair.
CHAINS: list[tuple[Break, ...]] = [
    # _read_snapshot, and into _check_resumable
    (STRAY_RESERVED, FIRST["missing key"], late("ivy singles", "initial_source_date")),
    (STRAY_RESERVED, REJECTIONS_NOT_AN_OBJECT, NO_AS_OF, unlisted("ivy")),
    (UNLISTED_ANN, NO_AS_OF),
    # _check_resumable_dates: one state, then the next state and player
    (unlisted("ivy"), late("ivy singles", "initial_source_date")),
    (late("ivy singles", "initial_source_date"), late("ivy singles", "last_played")),
    (late("ivy singles", "last_played"), late("ivy singles", "rd_as_of")),
    (late("eve mixed", "rd_as_of"), inherits("eve"), late("eve mixed", "partners", "fay")),
    (late("eve mixed", "partners", "fay"), late("eve mixed", "opponents", "ann"), unlisted("hal")),
    (late("gus singles", "opponents", "hal"), unlisted("hal")),
    (late("eve doubles", "opponents", "gus"), late("eve mixed", "last_played"), unlisted("hal")),
    (late("ann doubles", "opponents", "cal"), late("ann mixed", "initial_source_date")),
    # _check_resumable: a later player's fault in one pass, an earlier player's in the next
    (late("ivy singles", "rd_as_of"), on_seed("ann doubles")),
    (late("jon singles", "opponents", "ivy"), on_seed("ann doubles")),
    (on_seed("ann doubles"), on_seed("ann doubles", "partners", "bob")),
    (on_seed("ann doubles", "partners", "bob"), on_seed("ann doubles", "opponents", "cal")),
    (on_seed("ann doubles", "opponents", "cal"), on_seed("ann mixed")),
    (on_seed("ann doubles", "opponents", "cal"), on_seed("ivy singles"), live("ann doubles")),
    (on_seed("ann singles", "opponents", "ivy"), on_seed("bob doubles")),
    (on_seed("jon singles", "opponents", "ivy"), live("ann doubles")),
    (live("ann doubles"), CONSIDERED, COUNTED, UNDIGESTED),
    (live("ann mixed"), live("eve doubles"), CONSIDERED),
    # _snap_seed_sensitive_rejections and _check_rejection_key
    (FIRST["blank key"], FIRST["not an object"], LATER["blank key"]),
    (FIRST["blank key"], FIRST["key not a str"], FIRST["missing key"], FIRST["unknown key"]),
    (FIRST["unknown key"], FIRST["rating_format"], FIRST["players not a list"]),
    (FIRST["rating_format"], FIRST["blank player"], FIRST["3 players"], FIRST["player order"]),
    (FIRST["player order"], FIRST["key in neither"], FIRST["no baseline"]),
    (FIRST["counted singles"], FIRST["no feed"], FIRST["zed unknown"]),
    (FIRST["zed unknown"], FIRST["no category match"], FIRST["no baseline"]),
    (FIRST["key of a copy"], FIRST["no baseline"], UNLISTED_ANN, LATER["blank key"]),
    (FIRST["key of a copy"], UNLISTED_ANN, LATER["rating_format"]),
]
PAIRS = [pair for chain in CHAINS for pair in itertools.pairwise(chain)]

# One fault at the first, a middle, or the last item of the loops over players,
# one player's states, contacts, entries, and named players.
STATES = ("ann doubles", "ann mixed", "ann singles", "bob mixed", "jon singles")
DATES = ("initial_source_date", "last_played", "rd_as_of")
PLACES = [
    *(late(state, field) for state in STATES for field in DATES),
    *(break_of(state) for state in STATES for break_of in (on_seed, live)),
    *(late("ann doubles", "opponents", other) for other in ("cal", "dot", "fay")),
    *(on_seed("ann doubles", "opponents", other) for other in ("cal", "dot", "fay")),
    *(unlisted(player) for player in ("dee", "eve", "hal")),
    *(inherits(player) for player in ("ann", "bob")),
    *(one for place in range(3) for one in entry_breaks(place).values()),
]
BREAKS = {one.name: one for one in itertools.chain(*CHAINS, PLACES)}


@pytest.mark.parametrize("cfg_name", CONFIGS)
def test_the_good_snapshot_loads_and_resumes(cfg_name: str) -> None:
    snap, cfg = good_snapshot(cfg_name), CONFIGS[cfg_name]
    assert tuple(player["id"] for player in snap["players"]) == PLAYERS
    assert list(snap["seed_sensitive_rejections"]) == ["frozen-1", "frozen-2", "frozen-3"]
    # The passes over states must go on after a state that is not played or has no date.
    for state in ("dee mixed", "dee singles", "hal doubles", "hal mixed", "jon doubles"):
        assert state_of(snap, state)["matches_played"] == 0
    assert state_of(snap, "ivy doubles")["initial_source_date"] is None
    assert RatingEngine.from_snapshot(snap, cfg).to_snapshot() == snap
    assert replay(LEDGER, cfg=cfg, as_of=AS_OF, from_snapshot=snap).to_snapshot() == snap


@pytest.mark.parametrize(
    ("name", "cfg_name"), [(name, cfg) for name in BREAKS for cfg in BREAKS[name].cfg_names]
)
def test_a_break_alone_gives_its_own_error(name: str, cfg_name: str) -> None:
    snap = good_snapshot(cfg_name)
    BREAKS[name].edit(snap)
    check_error(snap, BREAKS[name].message, cfg_name)


@pytest.mark.parametrize(
    ("winner", "loser"), PAIRS, ids=[f"{a.name} before {b.name}" for a, b in PAIRS]
)
def test_the_earlier_check_is_reported(winner: Break, loser: Break) -> None:
    # Only a no feed break shares no config with the break after it, which needs the feed
    # to be reported at all.
    shared = [name for name in winner.cfg_names if name in loser.cfg_names]
    cfg_name = (shared or winner.cfg_names)[0]
    snap, swapped = good_snapshot(cfg_name), good_snapshot(cfg_name)
    in_turn(winner.edit, loser.edit)(snap)
    in_turn(loser.edit, winner.edit)(swapped)
    assert snap == swapped  # neither edit undoes the other
    for broken in (snap, swapped):
        check_error(broken, winner.message, cfg_name, loser.message)


def test_a_late_log_date_is_reported_at_the_state_it_needs() -> None:
    """The log entry loads only when gus or hal played that late, and gus's state is read first."""
    snap = good_snapshot()
    assert snap["self_reported_log"][0]["teams"] == [["gus"], ["hal"]]
    snap["self_reported_log"][0]["dates"] = [AFTER]
    for player, other in (("gus", "hal"), ("hal", "gus")):
        late(f"{player} singles", "last_played").edit(snap)
        late(f"{player} singles", "opponents", other).edit(snap)
    check_error(snap, late("gus singles", "last_played").message)


# With several faults of one kind, the first in sorted order is reported.


@pytest.mark.parametrize("break_of", [on_seed, live])
def test_the_first_format_is_reported(break_of: Callable[[str], Break]) -> None:
    snap = good_snapshot()
    ann = snap["players"][PLAYERS.index("ann")]
    ann["ratings"] = dict(reversed(ann["ratings"].items()))
    assert list(ann["ratings"]) == ["singles", "mixed_doubles", "doubles"]
    for state in ("ann doubles", "ann mixed", "ann singles"):
        break_of(state).edit(snap)
    check_error(snap, break_of("ann doubles").message)


def test_the_first_contact_is_reported() -> None:
    snap = good_snapshot()
    set_state("ann doubles", opponents={"dot": ON_SEED, "cal": ON_SEED})(snap)
    check_error(snap, on_seed("ann doubles", "opponents", "cal").message)


def test_the_first_undigested_match_is_reported() -> None:
    # An unsorted set of many ids rarely gives the first. The rejected ones, which have a
    # digest, keep both counts of replay_info right.
    snap = good_snapshot()
    for number in reversed(range(100)):
        snap["processed_match_ids"].append(f"counted-{number:02d}")
        snap["reserved_match_ids"].append(f"rejected-{number:02d}")
        snap["ledger_digests"][f"rejected-{number:02d}"] = "0" * 64
    add_to_info("matches_counted", 100)(snap)
    add_to_info("matches_considered", 100)(snap)
    check_error(snap, "processed_match_ids names 'counted-00', which is not in ledger_digests")


@pytest.mark.parametrize("player", ["ann", "bob", "eve", "fay"])
def test_a_counted_category_match_is_found(player: str) -> None:
    """
    An entry of a counted mixed match loads when any one named player's state shows the match.

    That player has also partnered the other two, so the real partner is found among three.
    """
    snap, named = good_snapshot("strict"), ["ann", "bob", "eve", "fay"]
    for other in set(named) - {player}:
        del snap["players"][PLAYERS.index(other)]["ratings"]["mixed_doubles"]
        state_of(snap, f"{player} mixed")["partners"][other] = AS_OF.isoformat()
    snap["seed_sensitive_rejections"] = {"mixed-1": {"players": named, "rating_format": "doubles"}}
    RatingEngine.from_snapshot(snap, CONFIGS["strict"])

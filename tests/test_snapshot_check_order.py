"""
The order of from_snapshot's resumable, seed-sensitive rejection, and key checks.

Issue #143 split _check_resumable and _snap_seed_sensitive_rejections into
helpers with no behavior change, and these tests keep their checks in the same
order. Each entry of BREAKS edits a good snapshot so that one check fails, and
holds a part of that check's message. Each break is also tested alone, so a
pair cannot pass because one of its edits did nothing.

Each entry of PAIRS names two breaks, the one that must be reported first. The
rule for the list: pair each check with every check that can come next. That is
both checks when the next value can fail in two ways, and, at the end of a loop
body, the first check of the next state, player, or rejection entry. The plan of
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
# In snapshot order. ann, bob, cal, and dot have a doubles seed, ivy a singles
# seed, and jon both. The others have none, so their states have no date.
PLAYERS = ("ann", "bob", "cal", "dot", "eve", "fay", "gus", "hal", "ivy", "jon")
SEEDS = {DOUBLES: ("ann", "bob", "cal", "dot", "jon"), SINGLES: ("ivy", "jon")}
CONFIGS = {
    "default": Config(),
    "no feed": Config(category_feeds_parent=False),
    "reject copies": Config(reject_content_duplicates=True),
}


def _match(match_id: str, on: int, team_a: str, team_b: str, fmt: RatingFormat) -> Match:
    return Match(match_id, tuple(team_a.split()), tuple(team_b.split()), ((11, 6),), day(on), fmt)


LEDGER = [
    # Before all four seeds: rejected, reserved, and seed-sensitive.
    _match("frozen-1", 5, "ann bob", "cal dot", DOUBLES),
    _match("frozen-2", 6, "ann cal", "bob dot", DOUBLES),
    _match("doubles-1", 30, "ann bob", "cal dot", DOUBLES),
    _match("doubles-1-copy", 30, "ann bob", "cal dot", DOUBLES),
    _match("doubles-2", 32, "eve ivy", "gus hal", DOUBLES),
    _match("mixed-1", 34, "ann bob", "eve fay", MIXED),
    _match("singles-1", 40, "ivy", "jon", SINGLES),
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
        for name in names:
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


def state_of(snap: Snap, player: str, fmt: str) -> dict[str, Any]:
    state: dict[str, Any] = snap["players"][PLAYERS.index(player)]["ratings"][fmt]
    return state


def path_of(player: str, fmt: str) -> str:
    return f"snapshot.players[{PLAYERS.index(player)}].ratings.{fmt}"


# --- Edits -------------------------------------------------------------------


def set_state(player: str, fmt: str, **values: object) -> Edit:
    return lambda snap: state_of(snap, player, fmt).update(values)


def unlist(player: str) -> Edit:
    """Take the player out of ledger_player_ids."""
    return lambda snap: snap["ledger_player_ids"].remove(player)


def add_to_info(field: str, change: int) -> Edit:
    return lambda snap: snap["replay_info"].update({field: snap["replay_info"][field] + change})


def inherit_a_live_update(snap: Snap) -> None:
    """eve's mixed state inherits a live update, which her doubles state must then have."""
    state_of(snap, "eve", "mixed_doubles")["inherited_live_updates"] = 1
    state_of(snap, "eve", "doubles")["live_updates_since_replay"] = 1


def undigest(snap: Snap) -> None:
    """Drop a counted match's digest, with matches_considered lowered to match."""
    del snap["ledger_digests"]["doubles-2"]
    snap["replay_info"]["matches_considered"] -= 1


def replace_entry(key: str | None = None, value: object = None, position: int = 0) -> Edit:
    """Give a rejection entry, the first one by default, another key or value in its place."""

    def edit(snap: Snap) -> None:
        entries = list(snap["seed_sensitive_rejections"].items())
        old_key, old_value = entries[position]
        entries[position] = (key or old_key, old_value if value is None else value)
        snap["seed_sensitive_rejections"] = dict(entries)

    return edit


def in_entry(change: Callable[[dict[str, Any]], object], position: int = 0) -> Edit:
    """Change a rejection entry in place, the first one (ann bob cal dot) by default."""
    return lambda snap: change(list(snap["seed_sensitive_rejections"].values())[position])


def set_entry(position: int = 0, **values: object) -> Edit:
    return in_entry(lambda entry: entry.update(values), position)


def name_player(position: int, player: str) -> Edit:
    """Name another player at this position of the first rejection entry."""
    return in_entry(lambda entry: entry["players"].__setitem__(position, player))


def both(one: Edit, other: Edit) -> Edit:
    return lambda snap: (one(snap), other(snap))


# --- Breaks ------------------------------------------------------------------


@dataclasses.dataclass(frozen=True)
class Break:
    """An edit that fails one check, a part of that check's message, and the config it needs."""

    edit: Edit
    message: str
    cfg_name: str = "default"


def dated(player: str, fmt: str, field: str, other: str | None, on: str, message: str) -> Break:
    """Move a date the state already has: a field, or with other, one partner or opponent."""

    def edit(snap: Snap) -> None:
        state = state_of(snap, player, fmt)
        dates, key = (state, field) if other is None else (state[field], other)
        assert dates[key] is not None and dates[key] != on
        dates[key] = on

    where = field if other is None else f"{field}[{other!r}]"
    return Break(edit, f"{path_of(player, fmt)}.{where} {message}")


def late(player: str, fmt: str, field: str, other: str | None = None) -> Break:
    return dated(player, fmt, field, other, AFTER, "is after calculated_as_of")


def on_seed(player: str, fmt: str, field: str = "last_played", other: str | None = None) -> Break:
    return dated(player, fmt, field, other, ON_SEED, "must be after initial_source_date")


def live(player: str, fmt: str) -> Break:
    """A live update since the replay."""
    message = f"{path_of(player, fmt)}.live_updates_since_replay must be 0 in a resumable"
    return Break(set_state(player, fmt, live_updates_since_replay=1), message)


def unlisted_player(player: str) -> Break:
    """A player with a played state, and in no rejection entry, not in ledger_player_ids."""
    message = f"players[{PLAYERS.index(player)}].id {player!r} has played matches but is not in"
    return Break(unlist(player), message)


FIRST = "snapshot.seed_sensitive_rejections['frozen-1']"
BLANK_KEY = "seed_sensitive_rejections has a key that is not a non-blank str"
COUNTED = "snapshot.seed_sensitive_rejections['doubles-2']"

BREAKS: dict[str, Break] = {
    # _read_snapshot: the reserved ids, read before the rejections
    "reserved id has no digest": Break(
        lambda snap: snap["reserved_match_ids"].append("stray"),
        "snapshot.reserved_match_ids names 'stray', which is not in ledger_digests",
    ),
    # _check_resumable, before its passes
    "no calculated_as_of": Break(
        lambda snap: snap.update(calculated_as_of=None, replay_info=None),
        "snapshot.resumable must be false when calculated_as_of is null",
    ),
    # _check_resumable_dates
    "ivy unlisted": unlisted_player("ivy"),
    "hal unlisted": unlisted_player("hal"),
    "ivy source date late": late("ivy", "singles", "initial_source_date"),
    "ivy last_played late": late("ivy", "singles", "last_played"),
    "ivy rd_as_of late": late("ivy", "singles", "rd_as_of"),
    "ann doubles opponent late": late("ann", "doubles", "opponents", "cal"),
    "ann mixed source date late": late("ann", "mixed_doubles", "initial_source_date"),
    "jon opponent late": late("jon", "singles", "opponents", "ivy"),
    "eve doubles opponent late": late("eve", "doubles", "opponents", "gus"),
    "eve mixed last_played late": late("eve", "mixed_doubles", "last_played"),
    "eve mixed rd_as_of late": late("eve", "mixed_doubles", "rd_as_of"),
    "eve mixed inherits": Break(
        inherit_a_live_update,
        f"{path_of('eve', 'mixed_doubles')}.inherited_live_updates must be 0 in a resumable",
    ),
    "eve mixed partner late": late("eve", "mixed_doubles", "partners", "fay"),
    "eve mixed opponent late": late("eve", "mixed_doubles", "opponents", "ann"),
    # _check_resumable
    "ann last_played on seed": on_seed("ann", "doubles"),
    "ann partner on seed": on_seed("ann", "doubles", "partners", "bob"),
    "ann opponent on seed": on_seed("ann", "doubles", "opponents", "cal"),
    "ivy last_played on seed": on_seed("ivy", "singles"),
    "ann mixed last_played on seed": on_seed("ann", "mixed_doubles"),
    "ann mixed opponent on seed": on_seed("ann", "mixed_doubles", "opponents", "eve"),
    "bob last_played on seed": on_seed("bob", "doubles"),
    "jon opponent on seed": on_seed("jon", "singles", "opponents", "ivy"),
    "ann live": live("ann", "doubles"),
    "ann mixed live": live("ann", "mixed_doubles"),
    "eve live": live("eve", "doubles"),
    "considered": Break(add_to_info("matches_considered", 1), "matches_considered must equal"),
    "counted": Break(add_to_info("matches_counted", -1), "matches_counted must equal"),
    "undigested": Break(undigest, "processed_match_ids names 'doubles-2', which is not in"),
    # _snap_seed_sensitive_rejections, on the first entry
    "blank key": Break(replace_entry(" "), BLANK_KEY),
    "entry not an object": Break(replace_entry(value=[]), f"{FIRST} must be an object"),
    "key not a str": Break(
        in_entry(lambda entry: entry.update({5: 1})), f"{FIRST} has a key that is not a str: int"
    ),
    "missing key": Break(
        in_entry(lambda entry: entry.pop("players")), "'frozen-1']: missing key 'players'"
    ),
    "unknown key": Break(set_entry(zz=1), f"{FIRST}: unknown key 'zz'"),
    "rating_format": Break(set_entry(rating_format="triples"), f"{FIRST}.rating_format must be"),
    "players not a list": Break(set_entry(players="ann"), f"{FIRST}.players must be a list"),
    "blank player": Break(name_player(0, " "), f"{FIRST}.players[0] must be a non-blank str"),
    "player count": Break(
        in_entry(lambda entry: entry["players"].pop()), "'frozen-1'].players must name 4"
    ),
    "player order": Break(
        both(name_player(0, "bob"), name_player(1, "ann")), ".players must be sorted"
    ),
    # _check_rejection_key
    "key in neither set": Break(replace_entry("nowhere"), "has key 'nowhere', which is in neither"),
    "processed key of a singles entry": Break(
        both(
            replace_entry("doubles-2"), set_entry(rating_format="singles", players=["ann", "bob"])
        ),
        f"{COUNTED} is a processed match id, so its rating_format must be doubles",
    ),
    "processed key without the feed": Break(
        replace_entry("doubles-2"),
        f"{COUNTED} is a processed match id, which needs category_feeds_parent",
        "no feed",
    ),
    "processed key with an unknown player": Break(
        both(replace_entry("doubles-2"), name_player(3, "zed")),
        f"{COUNTED}.players names 'zed', which is not in players",
    ),
    # ann and bob were mixed partners, but not against cal and dot.
    "processed key with no category match": Break(
        replace_entry("doubles-2"), f"{COUNTED} names no player with a played category state"
    ),
    "reserved key of a copy": Break(
        replace_entry("doubles-1-copy"),
        "seed_sensitive_rejections['doubles-1-copy'] is a possible_duplicates key",
        "reject copies",
    ),
    # _snap_seed_sensitive_rejections, after the key
    "player with no baseline": Break(
        name_player(3, "eve"), "names 'eve', which has no dated doubles"
    ),
    "named player unlisted": Break(
        unlist("ann"), ".players names 'ann', which is not in ledger_player"
    ),
    "later entry blank key": Break(replace_entry(" ", position=1), BLANK_KEY),
    "later entry rating_format": Break(
        set_entry(1, rating_format="triples"),
        "seed_sensitive_rejections['frozen-2'].rating_format must be a RatingFormat value",
    ),
}

# (reported, not reported), in the order of the code.
PAIRS: list[tuple[str, str]] = [
    # _read_snapshot
    ("reserved id has no digest", "missing key"),
    ("missing key", "ivy source date late"),
    # _check_resumable_dates: one state, then the next state, player, and pass
    ("no calculated_as_of", "ivy unlisted"),
    ("ivy unlisted", "ivy source date late"),
    ("ivy source date late", "ivy last_played late"),
    ("ivy last_played late", "ivy rd_as_of late"),
    ("eve mixed rd_as_of late", "eve mixed inherits"),
    ("eve mixed inherits", "eve mixed partner late"),
    ("eve mixed partner late", "eve mixed opponent late"),
    ("eve mixed last_played late", "hal unlisted"),
    ("eve mixed opponent late", "hal unlisted"),
    ("ann doubles opponent late", "ann mixed source date late"),
    ("eve doubles opponent late", "eve mixed last_played late"),
    # _check_resumable: a later player's fault in one pass, an earlier player's in the next
    ("ivy rd_as_of late", "ann last_played on seed"),
    ("jon opponent late", "ann last_played on seed"),
    ("ann last_played on seed", "ann partner on seed"),
    ("ann partner on seed", "ann opponent on seed"),
    ("ann opponent on seed", "ann mixed last_played on seed"),
    ("ann opponent on seed", "ivy last_played on seed"),
    ("ann mixed opponent on seed", "bob last_played on seed"),
    ("ivy last_played on seed", "ann live"),
    ("jon opponent on seed", "ann live"),
    ("ann mixed live", "eve live"),
    ("ann live", "considered"),
    ("considered", "counted"),
    ("counted", "undigested"),
    # _snap_seed_sensitive_rejections and _check_rejection_key
    ("blank key", "entry not an object"),
    ("blank key", "key not a str"),
    ("entry not an object", "later entry blank key"),
    ("key not a str", "missing key"),
    ("missing key", "unknown key"),
    ("unknown key", "rating_format"),
    ("rating_format", "players not a list"),
    ("rating_format", "blank player"),
    ("blank player", "player count"),
    ("player count", "player order"),
    ("player order", "key in neither set"),
    ("processed key of a singles entry", "processed key without the feed"),
    ("processed key without the feed", "processed key with an unknown player"),
    ("processed key with an unknown player", "processed key with no category match"),
    ("key in neither set", "player with no baseline"),
    ("processed key with no category match", "player with no baseline"),
    ("reserved key of a copy", "player with no baseline"),
    ("reserved key of a copy", "named player unlisted"),
    ("player with no baseline", "named player unlisted"),
    ("named player unlisted", "later entry blank key"),
    ("named player unlisted", "later entry rating_format"),
]


@pytest.mark.parametrize("cfg_name", CONFIGS)
def test_the_good_snapshot_loads_and_resumes(cfg_name: str) -> None:
    snap, cfg = good_snapshot(cfg_name), CONFIGS[cfg_name]
    assert tuple(player["id"] for player in snap["players"]) == PLAYERS
    assert list(snap["seed_sensitive_rejections"]) == ["frozen-1", "frozen-2"]
    assert RatingEngine.from_snapshot(snap, cfg).to_snapshot() == snap
    assert replay(LEDGER, cfg=cfg, as_of=AS_OF, from_snapshot=snap).to_snapshot() == snap


def test_every_break_is_in_a_pair() -> None:
    assert {name for pair in PAIRS for name in pair} == set(BREAKS)


@pytest.mark.parametrize("name", BREAKS)
def test_a_break_alone_gives_its_own_error(name: str) -> None:
    one = BREAKS[name]
    snap = good_snapshot(one.cfg_name)
    one.edit(snap)
    check_error(snap, one.message, one.cfg_name)


@pytest.mark.parametrize(("first", "second"), PAIRS, ids=[f"{a} before {b}" for a, b in PAIRS])
def test_the_earlier_check_is_reported(first: str, second: str) -> None:
    winner, loser = BREAKS[first], BREAKS[second]
    # The no feed and reject copies breaks need their config. The other break of
    # such a pair is shown to fail alone under the default one.
    cfg_name = winner.cfg_name if winner.cfg_name != "default" else loser.cfg_name
    snap, swapped = good_snapshot(cfg_name), good_snapshot(cfg_name)
    both(winner.edit, loser.edit)(snap)
    both(loser.edit, winner.edit)(swapped)
    assert snap == swapped  # neither edit undoes the other
    for broken in (snap, swapped):
        check_error(broken, winner.message, cfg_name, loser.message)


def test_a_late_log_date_is_reported_at_the_state_it_needs() -> None:
    """The log entry loads only when gus or hal played that late, and gus's state is read first."""
    snap = good_snapshot()
    assert snap["self_reported_log"][0]["teams"] == [["gus"], ["hal"]]
    snap["self_reported_log"][0]["dates"] = [AFTER]
    for player, other in (("gus", "hal"), ("hal", "gus")):
        late(player, "singles", "last_played").edit(snap)
        late(player, "singles", "opponents", other).edit(snap)
    check_error(snap, late("gus", "singles", "last_played").message)


# With several faults of one kind, the first in sorted order is reported.


@pytest.mark.parametrize("break_of", [on_seed, live])
def test_the_first_format_is_reported(break_of: Callable[[str, str], Break]) -> None:
    snap = good_snapshot()
    ann = snap["players"][PLAYERS.index("ann")]
    ann["ratings"] = dict(reversed(ann["ratings"].items()))
    assert list(ann["ratings"]) == ["mixed_doubles", "doubles"]
    for fmt in ann["ratings"]:
        break_of("ann", fmt).edit(snap)
    check_error(snap, break_of("ann", "doubles").message)


def test_the_first_contact_is_reported() -> None:
    snap = good_snapshot()
    set_state("ann", "doubles", opponents={"dot": ON_SEED, "cal": ON_SEED})(snap)
    check_error(snap, on_seed("ann", "doubles", "opponents", "cal").message)


def test_the_first_undigested_match_is_reported() -> None:
    """
    Many counted matches have no digest, so an unsorted set rarely gives the first.

    As many rejected matches with a digest keep both counts of replay_info right.
    """
    snap = good_snapshot()
    for number in reversed(range(100)):
        snap["processed_match_ids"].append(f"counted-{number:02d}")
        snap["reserved_match_ids"].append(f"rejected-{number:02d}")
        snap["ledger_digests"][f"rejected-{number:02d}"] = "0" * 64
    add_to_info("matches_counted", 100)(snap)
    add_to_info("matches_considered", 100)(snap)
    check_error(snap, "processed_match_ids names 'counted-00', which is not in ledger_digests")


@pytest.mark.parametrize(("player", "played", "seeded"), [("ivy", 1, None), ("jon", 0, ON_SEED)])
def test_a_dated_state_is_checked_after_a_skipped_one(
    player: str, played: int, seeded: str | None
) -> None:
    """The pass skips a doubles state that has no date (ivy) or is not played (jon)."""
    snap = good_snapshot()
    doubles = state_of(snap, player, "doubles")
    assert (doubles["matches_played"], doubles["initial_source_date"]) == (played, seeded)
    on_seed(player, "singles").edit(snap)
    check_error(snap, on_seed(player, "singles").message)


def test_a_rating_format_that_cannot_be_hashed_is_an_ordinary_error() -> None:
    snap = good_snapshot()
    set_entry(rating_format=["doubles"])(snap)
    check_error(snap, BREAKS["rating_format"].message)

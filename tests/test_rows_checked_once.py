"""Each ledger row is checked once, and no entry point skips the check (issues #223, #224).

replay, replay_with_updates, a resume, and the evaluation functions check rows
in _ledger, and record checks its row. Both check and use their own copy of
each row. The code after those checks does not repeat them, so these tests pin
the checks, their order, and the callers of the private functions that rely on
them. Each trial of a fit_scale call uses the rows and seeds that were checked
once for the whole call. All ids are synthetic.
"""

from __future__ import annotations

import ast
import itertools
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, fields, is_dataclass
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

import open_engine
import open_engine._evaluation as evaluation_module
import open_engine._ledger as ledger_module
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
    MatchStatus,
    MatchType,
    Player,
    PrequentialPrediction,
    RatingEngine,
    RatingFormat,
    RatingState,
    ScoringType,
    evaluate,
    fit_scale,
    fit_win_calibration,
    ledger_order,
    prequential_predictions,
    replay,
    replay_with_updates,
)
from open_engine._math import _clone_state

D = RatingFormat.DOUBLES
DAY = date(2026, 3, 2)
BEFORE = date(2026, 3, 1)
LATER = date(2026, 6, 1)


class _Str(str):
    pass


class _Int(int):
    pass


class _Tuple(tuple):
    pass


class _List(list):
    pass


class _FrozenSet(frozenset):
    pass


class _Day(date):
    pass


class _Moment(datetime):
    pass


class _Zone(tzinfo):
    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(0)


@dataclass(frozen=True)
class _Format(GameFormat):
    pass


class _Match(Match):
    pass


def _claims(kind: type) -> object:
    """An object whose __class__ claims kind, so isinstance accepts it."""

    class Claims:
        @property  # type: ignore[misc]
        def __class__(self) -> type:
            return kind

        def __hash__(self) -> int:
            return 1

    return Claims()


def _lookalike(kind: type, value: str) -> object:
    """An object of the enum's own type that is not one of its members."""
    fake = str.__new__(kind, value)
    fake._value_ = value  # type: ignore[attr-defined]
    fake._name_ = value.upper()  # type: ignore[attr-defined]
    return fake


def _match(match_id: str = "syn-m1", **changes: object) -> Match:
    values: dict[str, object] = {
        "match_id": match_id,
        "team_a": ("syn-a", "syn-b"),
        "team_b": ("syn-c", "syn-d"),
        "games": ((11, 7),),
        "played_on": DAY,
        "rating_format": D,
    }
    values.update(changes)
    return Match(**values)  # type: ignore[arg-type]


def _rewritten(name: str, value: object) -> Match:
    """A valid row whose frozen field was replaced after it was built."""
    match = _match()
    Match.validate(match)
    object.__setattr__(match, name, value)
    return match


def _with_extra_attribute() -> Match:
    match = _match()
    object.__setattr__(match, "validate", lambda: None)
    return match


def _format_with_extra_attribute() -> GameFormat:
    game_format = GameFormat()
    object.__setattr__(game_format, "validate", lambda: None)
    return game_format


# Rows with a wrong type somewhere ledger_order checks too.
WRONG_TYPE: dict[str, Match] = {
    "Match subclass": _Match("syn-m1", ("syn-a",), ("syn-b",), ((11, 7),), DAY, D),
    "extra attribute": _with_extra_attribute(),
    "team_a subclass": _match(team_a=_Tuple(("syn-a", "syn-b"))),
    "team_b claims": _match(team_b=_claims(tuple)),
    "played_on subclass": _match(played_on=_Day(2026, 3, 2)),
    "played_on claims": _match(played_on=_claims(date)),
    "rating_format str": _match(rating_format="doubles"),
    "rating_format claims": _match(rating_format=_claims(RatingFormat)),
    "rating_format lookalike": _match(rating_format=_lookalike(RatingFormat, "doubles")),
    "match_type claims": _match(match_type=_claims(MatchType)),
    "match_type lookalike": _match(match_type=_lookalike(MatchType, "league")),
    "best_of subclass": _match(best_of=_Int(1)),
    "best_of claims": _match(best_of=_claims(int)),
    "game_format subclass": _match(game_format=_Format()),
    "game_format claims": _match(game_format=_claims(GameFormat)),
    "game_format extra attribute": _match(game_format=_format_with_extra_attribute()),
    "scoring lookalike": _match(
        game_format=GameFormat(scoring=_lookalike(ScoringType, "rally"))  # type: ignore[arg-type]
    ),
    "played_at subclass": _match(played_at=_Moment(2026, 3, 2, 10, tzinfo=UTC)),
    "played_at claims": _match(played_at=_claims(datetime)),
    "played_at own zone": _match(played_at=datetime(2026, 3, 2, 10, tzinfo=_Zone())),
    "sequence subclass": _match(sequence=_Int(1)),
    "sequence claims": _match(sequence=_claims(int)),
    "confirmed_by subclass": _match(confirmed_by=_FrozenSet({"syn-a"})),
    "confirmed_by claims": _match(confirmed_by=_claims(frozenset)),
    "status claims": _match(status=_claims(MatchStatus)),
    "status lookalike": _match(status=_lookalike(MatchStatus, "completed")),
    "rewritten team_a": _rewritten("team_a", ["syn-a", "syn-b"]),
    "rewritten rating_format": _rewritten("rating_format", "doubles"),
    "rewritten played_on": _rewritten("played_on", "2026-03-02"),
}

# match_id has its own message in Match.validate, before the other types.
WRONG_ID_TYPE: dict[str, Match] = {
    "match_id subclass": _match(match_id=_Str("syn-m1")),
    "match_id claims": _match(match_id=_claims(str)),  # type: ignore[arg-type]
}

# Rows broken in a value, or in the type of something inside a field.
WRONG_VALUE: dict[str, Match] = {
    "blank match_id": _match(match_id=" "),
    "team size": _match(team_a=("syn-a",)),
    "player id subclass": _match(team_a=(_Str("syn-a"), "syn-b")),
    "repeated player": _match(team_b=("syn-a", "syn-d")),
    "confirmed_by member claims": _match(confirmed_by=frozenset({_claims(str)})),
    "confirmed_by stranger": _match(confirmed_by=frozenset({"syn-z"})),
    "played_at other day": _match(played_at=datetime(2026, 3, 3, 10, tzinfo=UTC)),
    "negative sequence": _match(sequence=-1),
    "games subclass": _match(games=_List([(11, 7)])),
    "games claims": _match(games=_claims(tuple)),
    "score subclass": _match(games=((_Int(11), 7),)),
    "tied game": _match(games=((11, 11),)),
    "even best_of": _match(best_of=2),
    "undecided": _match(best_of=3),
    "game subclass": _match(games=(_List([11, 7]),)),
    "game claims": _match(games=[_claims(list)]),
    "short game": _match(games=[[11]]),
    "confirmed_by set member subclass": _match(confirmed_by={_Str("syn-a")}),
    "forfeit with games": _match(status=MatchStatus.FORFEIT),
    "rewritten games": _rewritten("games", ()),
    "rewritten match_id": _rewritten("match_id", ""),
}

BAD_ROWS = WRONG_TYPE | WRONG_ID_TYPE | WRONG_VALUE

GOOD = [_match("syn-m0", played_on=BEFORE)]


def _resume(rows: list[Match], as_of: date) -> object:
    snapshot = replay(GOOD, as_of=BEFORE).to_snapshot()
    return replay(rows, as_of=as_of, from_snapshot=snapshot)


# Every call that takes a ledger. Some replays end before the bad row's date:
# a row after as_of is checked too.
LEDGER_CALLS: dict[str, Callable[[list[Match]], object]] = {
    "replay": lambda rows: replay(rows, as_of=LATER),
    "replay, row after as_of": lambda rows: replay(rows, as_of=BEFORE),
    "replay_with_updates": lambda rows: replay_with_updates(rows, as_of=LATER),
    "resume": lambda rows: _resume(rows, LATER),
    "resume, row after as_of": lambda rows: _resume(rows, BEFORE),
    "prequential_predictions": lambda rows: prequential_predictions(rows),
    "evaluate": lambda rows: evaluate(rows),
    "fit_scale": lambda rows: fit_scale(rows),
    "fit_win_calibration": lambda rows: fit_win_calibration(rows),
}


def _validate_error(match: Match) -> str:
    """The message Match.validate gives a bad row."""
    with pytest.raises(InvalidMatchError) as caught:
        Match.validate(match)
    return str(caught.value)


# -- no check is lost ----------------------------------------------------------


@pytest.mark.parametrize("call", LEDGER_CALLS.values(), ids=LEDGER_CALLS.keys())
@pytest.mark.parametrize("bad", BAD_ROWS.values(), ids=BAD_ROWS.keys())
def test_every_ledger_call_gives_a_bad_row_the_error_of_validate(
    bad: Match, call: Callable[[list[Match]], object]
) -> None:
    with pytest.raises(InvalidMatchError) as caught:
        call([*GOOD, bad])
    assert str(caught.value) == _validate_error(bad)


@pytest.mark.parametrize("bad", BAD_ROWS.values(), ids=BAD_ROWS.keys())
def test_record_gives_a_bad_row_the_error_of_validate_and_changes_nothing(bad: Match) -> None:
    engine = replay(GOOD, as_of=BEFORE)
    before = engine.to_snapshot()
    with pytest.raises(InvalidMatchError) as caught:
        engine.record(bad)
    assert str(caught.value) == _validate_error(bad)
    assert engine.to_snapshot() == before


@pytest.mark.parametrize("bad", WRONG_TYPE.values(), ids=WRONG_TYPE.keys())
def test_ledger_order_still_checks_types(bad: Match) -> None:
    with pytest.raises(InvalidMatchError) as caught:
        ledger_order(bad)
    assert str(caught.value) == _validate_error(bad)


@pytest.mark.parametrize("bad", WRONG_ID_TYPE.values(), ids=WRONG_ID_TYPE.keys())
def test_ledger_order_still_checks_the_match_id_type(bad: Match) -> None:
    with pytest.raises(InvalidMatchError, match="match_id must be a str, not"):
        ledger_order(bad)


BAD_AS_OF = {
    "datetime": datetime(2026, 6, 1, tzinfo=UTC),
    "date subclass": _Day(2026, 6, 1),
    "claims": _claims(date),
    "before the match": BEFORE,
}


@pytest.mark.parametrize("as_of", BAD_AS_OF.values(), ids=BAD_AS_OF.keys())
def test_record_checks_the_row_before_as_of(as_of: date) -> None:
    bad = _match(team_a=("syn-a",))
    with pytest.raises(InvalidMatchError) as caught:
        RatingEngine().record(bad, as_of=as_of)
    assert str(caught.value) == _validate_error(bad)


@pytest.mark.parametrize("as_of", BAD_AS_OF.values(), ids=BAD_AS_OF.keys())
@pytest.mark.parametrize("match_id", ["syn-m0", "syn-m1"], ids=["recorded id", "new id"])
def test_record_checks_as_of_before_the_match_id_and_changes_nothing(
    as_of: date, match_id: str
) -> None:
    engine = replay(GOOD, as_of=BEFORE)
    before = engine.to_snapshot()
    with pytest.raises(InvalidMatchError, match="as_of"):
        engine.record(_match(match_id), as_of=as_of)
    assert engine.to_snapshot() == before


def test_the_first_bad_row_in_input_order_raises_before_a_conflict() -> None:
    conflict = [_match("syn-m0"), _match("syn-m0", games=((11, 5),))]
    first = _match("syn-m9", sequence=-1)
    second = _match("syn-m1", best_of=2)
    with pytest.raises(InvalidMatchError, match="sequence must be nonnegative"):
        replay([*conflict, first, second], as_of=LATER)


# -- each row is checked once ----------------------------------------------------


@pytest.fixture
def checks(monkeypatch: pytest.MonkeyPatch) -> dict[str, Counter[str]]:
    """Counts by match_id of the row checks and of the duplicate check's forms."""
    canonical = ledger_module._canonical
    seen: dict[str, Counter[str]] = {
        name: Counter() for name in ("validate", "_validate_field_types", "_canonical")
    }

    def counted(name: str, original: Callable[[Match], object]) -> Callable[[Match], object]:
        def wrapper(match: Match) -> object:
            seen[name][match.match_id] += 1
            return original(match)

        return wrapper

    for name in ("validate", "_validate_field_types"):
        monkeypatch.setattr(Match, name, counted(name, getattr(Match, name)))
    monkeypatch.setattr(ledger_module, "_canonical", counted("_canonical", canonical))
    return seen


ROWS = [
    _match("syn-m0", played_on=BEFORE),
    _match("syn-m1", games=((7, 11),)),
    _match("syn-m2", played_at=datetime(2026, 3, 2, 10, tzinfo=UTC), games=((11, 3),)),
    _match("syn-m3", rating_format=RatingFormat.MIXED_DOUBLES, games=((11, 9),)),
    _match("syn-m4", status=MatchStatus.FORFEIT, games=()),
]


@pytest.mark.parametrize(
    "call",
    [LEDGER_CALLS[name] for name in ("replay", "replay_with_updates", "prequential_predictions")],
    ids=["replay", "replay_with_updates", "prequential_predictions"],
)
def test_a_ledger_call_checks_each_row_once(
    checks: dict[str, Counter[str]], call: Callable[[list[Match]], object]
) -> None:
    call(ROWS)
    once = {row.match_id: 1 for row in ROWS}
    assert checks == {"validate": once, "_validate_field_types": once, "_canonical": {}}


@pytest.mark.parametrize("call", [evaluate, fit_win_calibration])
def test_an_evaluation_checks_each_row_once(
    checks: dict[str, Counter[str]], call: Callable[..., object]
) -> None:
    call(ROWS, burn_in_matches=0)
    once = {row.match_id: 1 for row in ROWS}
    assert checks == {"validate": once, "_validate_field_types": once, "_canonical": {}}


def test_fit_scale_checks_each_row_once_for_all_its_trials(
    checks: dict[str, Counter[str]],
) -> None:
    fit = fit_scale(ROWS, burn_in_matches=0, tolerance=0.5)
    assert len(fit.profile) > 1
    once = {row.match_id: 1 for row in ROWS}
    assert checks == {"validate": once, "_validate_field_types": once, "_canonical": {}}


def test_a_resume_checks_each_row_once(checks: dict[str, Counter[str]]) -> None:
    snapshot = replay(ROWS[:1], as_of=BEFORE).to_snapshot()
    for counts in checks.values():
        counts.clear()
    replay(ROWS, as_of=LATER, from_snapshot=snapshot)
    once = {row.match_id: 1 for row in ROWS}
    assert checks == {"validate": once, "_validate_field_types": once, "_canonical": {}}


def test_record_checks_its_row_once(checks: dict[str, Counter[str]]) -> None:
    engine = RatingEngine()
    for row in ROWS:
        engine.record(row)
    once = {row.match_id: 1 for row in ROWS}
    assert checks == {"validate": once, "_validate_field_types": once, "_canonical": {}}


def test_only_a_repeated_id_is_compared(checks: dict[str, Counter[str]]) -> None:
    repeats = [_match("syn-m1", games=((7, 11),)) for _ in range(3)]
    replay([*ROWS, *repeats], as_of=LATER)
    # The kept row's form once, and one for each of the three repeats.
    assert checks["_canonical"] == {"syn-m1": 4}


# -- repeated ids ----------------------------------------------------------------

NOON = datetime(2026, 3, 2, 12, tzinfo=UTC)

# Pairs that differ. The last two are equal under Match equality.
CONFLICTS = {
    "score": (_match(), _match(games=((11, 6),))),
    "games container": (_match(), _match(games=[(11, 7)])),
    "confirmed_by container": (
        _match(confirmed_by=frozenset({"syn-a"})),
        _match(confirmed_by={"syn-a"}),
    ),
    "played_at offset": (
        _match(played_at=NOON),
        _match(played_at=NOON.astimezone(timezone(timedelta(hours=-5)))),
    ),
}


@pytest.mark.parametrize(("kept", "other"), CONFLICTS.values(), ids=CONFLICTS.keys())
def test_a_conflict_is_found_wherever_the_differing_row_sits(kept: Match, other: Match) -> None:
    copy = _match(**{f.name: getattr(kept, f.name) for f in fields(Match)})
    for rows in itertools.permutations([kept, copy, other]):
        with pytest.raises(LedgerConflictError) as caught:
            replay([*GOOD, *rows], as_of=LATER)
        assert caught.value.match_ids == ("syn-m1",)


def test_a_conflict_error_names_every_conflicting_id() -> None:
    rows = [
        _match(match_id, games=games)
        for games in (((11, 7),), ((11, 7),), ((11, 6),))
        for match_id in ("syn-m3", "syn-m1", "syn-m2")
    ]
    with pytest.raises(LedgerConflictError) as caught:
        replay(rows, as_of=LATER)
    assert caught.value.match_ids == ("syn-m1", "syn-m2", "syn-m3")


def test_interchangeable_repeats_change_nothing() -> None:
    once = replay(ROWS, as_of=LATER).to_snapshot()
    copies = [_match(**{f.name: getattr(row, f.name) for f in fields(Match)}) for row in ROWS]
    assert replay([*reversed(copies), *ROWS, *copies], as_of=LATER).to_snapshot() == once


# -- _ledger returns its own copies ------------------------------------------------


def _parts(match: Match) -> list[object]:
    """The row itself and every object in it that can change in place."""
    inside = [match.games, *match.games, match.confirmed_by]
    return [match, match.game_format, *(x for x in inside if type(x) in (list, set))]


OWN_ROWS: dict[str, Match] = {
    "tuples": _match(),
    "list of lists": _match(games=[[11, 7]]),
    "list of tuples": _match(games=[(11, 7)]),
    "tuple of lists": _match(games=([11, 7],)),
    "mixed games": _match(games=([11, 7], (11, 9)), best_of=3),
    "set": _match(confirmed_by={"syn-a", "syn-c"}),
    "frozenset": _match(confirmed_by=frozenset({"syn-a", "syn-c"})),
    "played_at": _match(played_at=NOON, sequence=2),
    "game format": _match(
        games=[[15, 12]], game_format=GameFormat(ScoringType.RALLY, 15, 1, 17), confirmed_by=set()
    ),
}


@pytest.mark.parametrize("row", OWN_ROWS.values(), ids=OWN_ROWS.keys())
def test_ledger_returns_an_interchangeable_copy_of_a_row(row: Match) -> None:
    [own] = ledger_module._ledger([row])
    assert type(own) is Match
    assert type(own.game_format) is GameFormat
    # Both forms tag each container with its exact type.
    assert ledger_module._canonical(own) == ledger_module._canonical(row)
    assert ledger_module._match_digest(own) == ledger_module._match_digest(row)
    assert not {id(part) for part in _parts(own)} & {id(part) for part in _parts(row)}


def test_the_returned_rows_are_the_rows_that_were_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    checked: list[Match] = []
    original = Match.validate

    def noted(match: Match) -> None:
        checked.append(match)
        original(match)

    monkeypatch.setattr(Match, "validate", noted)
    returned = ledger_module._ledger(ROWS)
    assert sorted(map(id, returned)) == sorted(map(id, checked))


@pytest.mark.parametrize("row", OWN_ROWS.values(), ids=OWN_ROWS.keys())
def test_record_uses_its_own_checked_copy_of_the_row(
    monkeypatch: pytest.MonkeyPatch, row: Match
) -> None:
    expected_engine = RatingEngine()
    expected, _ = expected_engine._record(row)
    checked: list[Match] = []
    used: list[Match] = []
    validate, record = Match.validate, RatingEngine._record

    def noted_validate(match: Match) -> None:
        checked.append(match)
        validate(match)

    def noted_record(engine: RatingEngine, match: Match, **options: date | None) -> object:
        used.append(match)
        return record(engine, match, **options)

    monkeypatch.setattr(Match, "validate", noted_validate)
    monkeypatch.setattr(RatingEngine, "_record", noted_record)
    engine = RatingEngine()
    result = engine.record(row)

    [own] = used
    assert [id(match) for match in checked] == [id(own)]
    assert not {id(part) for part in _parts(own)} & {id(part) for part in _parts(row)}
    assert ledger_module._canonical(own) == ledger_module._canonical(row)
    assert ledger_module._match_digest(own) == ledger_module._match_digest(row)
    assert result.counted
    assert result == expected
    assert engine.to_snapshot() == expected_engine.to_snapshot()


def test_a_returned_row_does_not_follow_later_changes_to_the_input() -> None:
    games = [[11, 7]]
    confirmed_by = {"syn-a"}
    game_format = GameFormat()
    row = _match(games=games, confirmed_by=confirmed_by, game_format=game_format)
    [own] = ledger_module._ledger([row])
    digest = ledger_module._match_digest(own)
    games[0][1] = 9
    games.append([11, 8])
    confirmed_by.add("syn-c")
    object.__setattr__(game_format, "points_to", 15)
    object.__setattr__(row, "sequence", 5)
    assert ledger_module._match_digest(own) == digest
    assert own == _match(games=[[11, 7]], confirmed_by={"syn-a"})


@pytest.mark.parametrize("bad", BAD_ROWS.values(), ids=BAD_ROWS.keys())
def test_ledger_gives_a_bad_row_the_error_of_validate(bad: Match) -> None:
    with pytest.raises(InvalidMatchError) as caught:
        ledger_module._ledger([bad])
    assert str(caught.value) == _validate_error(bad)


@pytest.mark.parametrize(
    ("game_format", "message"),
    [
        (_format_with_extra_attribute(), "game_format has attributes that are not GameFormat"),
        (_Format(), "game_format must be a GameFormat, not _Format"),
        (_claims(GameFormat), "game_format must be a GameFormat, not Claims"),
    ],
    ids=["extra attribute", "subclass", "claims"],
)
def test_ledger_never_accepts_a_game_format_it_did_not_copy(
    monkeypatch: pytest.MonkeyPatch, game_format: object, message: str
) -> None:
    monkeypatch.setattr(Match, "validate", lambda match: None)
    good = _match()
    assert ledger_module._ledger([good]) == [good]
    with pytest.raises(InvalidMatchError, match=message):
        ledger_module._ledger([_match(game_format=game_format)])


def test_ledger_rejects_a_row_that_is_not_a_match() -> None:
    for row in (None, {"match_id": "syn-m1"}, _claims(Match)):
        with pytest.raises(InvalidMatchError, match="match must be a Match, not"):
            ledger_module._ledger([row])  # type: ignore[list-item]


def test_the_same_row_given_twice_collapses() -> None:
    row = _match(games=[[11, 7]], confirmed_by={"syn-a"})
    assert ledger_module._ledger([row, row]) == [row]


# -- the short path in _json_form ------------------------------------------------


@pytest.mark.parametrize(
    ("value", "form"),
    [
        ("syn-a", ["builtins.str", "syn-a"]),
        (26, ["builtins.int", "0x1a"]),
        ((1, "x"), ["builtins.tuple", [["builtins.int", "0x1"], ["builtins.str", "x"]]]),
        (True, ["builtins.bool", True]),
        (D, ["open_engine.engine.RatingFormat", ["builtins.str", "doubles"]]),
        ([1], ["builtins.list", [["builtins.int", "0x1"]]]),
    ],
    ids=["str", "int", "tuple", "bool", "str enum", "list"],
)
def test_json_form_tags_the_exact_type(value: object, form: object) -> None:
    # Compared as text, since True == 1 in Python.
    assert repr(ledger_module._json_form(value)) == repr(form)


# -- a category match still updates its parent -------------------------------------


@pytest.mark.parametrize(
    "category",
    [RatingFormat.MIXED_DOUBLES, RatingFormat.DOUBLES_MEN, RatingFormat.DOUBLES_WOMEN],
)
def test_a_category_match_updates_the_parent_like_an_overall_doubles_match(
    category: RatingFormat,
) -> None:
    by_category = RatingEngine(Config(category_feeds_parent=True))
    by_parent = RatingEngine(Config(category_feeds_parent=True))
    for number, games in enumerate((((11, 7),), ((4, 11),), ((11, 9),))):
        row = {"games": games, "played_on": DAY + timedelta(days=number)}
        in_category = by_category.record(_match(f"syn-m{number}", rating_format=category, **row))
        in_parent = by_parent.record(_match(f"syn-m{number}", **row))
        assert in_category.counted
        assert in_category.parent == in_parent
    for player_id, player in by_parent.players.items():
        assert by_category.players[player_id].ratings[D] == player.ratings[D]


# -- _clone_state -------------------------------------------------------------------


def test_clone_state_copies_every_field() -> None:
    values: dict[str, object] = {f.name: object() for f in fields(RatingState)}
    values["partners"] = {"syn-p": object()}
    values["opponents"] = {"syn-o": object()}
    state = RatingState(**values)  # type: ignore[arg-type]
    clone = _clone_state(state)
    assert type(clone) is RatingState
    assert clone is not state
    assert vars(clone) == values
    assert clone.partners is not state.partners
    assert clone.opponents is not state.opponents


# -- the trials of one fit_scale call ----------------------------------------------

MIXED = RatingFormat.MIXED_DOUBLES


def _import(rating: float, **details: object) -> ExternalRatingSnapshot:
    return ExternalRatingSnapshot("syn-source", rating, date(2026, 2, 1), **details)  # type: ignore[arg-type]


def _seeds() -> dict[str, Player]:
    """New seeds, one for each kind of valid seed."""
    engine = RatingEngine()
    engine.seed_provisional_rating("syn-a", D)
    engine.seed_external_rating(
        "syn-b", D, _import(4.25, reliability=72.5, evidence_reference="syn-ref")
    )
    engine.seed_external_rating("syn-c", MIXED, _import(3.75))
    engine.seed_external_rating("syn-c", D, _import(4.5))
    engine.link_account("syn-d", "syn-account-d")
    engine.attach_external_id("syn-e", "syn-source-2", "syn-x1")
    engine.attach_external_id("syn-e", "syn-source-1", "syn-x2")
    engine.attach_external_id("syn-f", "syn-source-2", "syn-x3")
    engine.link_account("syn-f", "syn-account-f")
    engine.seed_provisional_rating("syn-f", RatingFormat.SINGLES)
    engine.seed_external_rating(
        "syn-f", MIXED, _import(4, reliability=60, external_player_id="syn-x4")
    )
    engine.seed_external_rating("syn-f", D, _import(3.9, reliability=0.0))
    return {
        "provisional": engine.player("syn-a"),
        "external import": engine.player("syn-b"),
        "category states": engine.player("syn-c"),
        "account id": engine.player("syn-d"),
        "external ids": engine.player("syn-e"),
        "all combined": engine.player("syn-f"),
        "derived category state": derived_seed("syn-g", _import(4.1), MIXED),
    }


def _fit_rows() -> list[Match]:
    """New rows that rate every seed of _seeds, not in ledger order."""
    return [
        _match(
            "syn-m3",
            team_a=("syn-e", "syn-f"),
            team_b=("syn-g", "syn-h"),
            rating_format=MIXED,
            games=[(11, 9)],
        ),
        _match("syn-m2", rating_format=MIXED, games=([4, 11],)),
        _match(
            "syn-m1",
            games=[[11, 3]],
            match_type=MatchType.SELF_REPORTED,
            confirmed_by={"syn-a", "syn-c"},
        ),
        _match("syn-m0", played_on=BEFORE, games=[[7, 11]]),
    ]


def _exact(value: object) -> object:
    """value with every type, dict order, and float.hex(), so equal forms are identical."""
    if is_dataclass(value):
        inside: object = [(f.name, _exact(getattr(value, f.name))) for f in fields(value)]
    elif type(value) is dict:
        inside = [(_exact(key), _exact(item)) for key, item in value.items()]
    elif type(value) in (list, tuple):
        inside = [_exact(item) for item in value]  # type: ignore[attr-defined]
    else:
        inside = value.hex() if type(value) is float else value
    return type(value), inside


def _inputs(rows: list[Match], seeds: list[Player]) -> object:
    return [ledger_module._canonical(row) for row in rows], _exact(seeds)


BAD_ROW = _match(sequence=-1)
BAD_SEED = Player(" ")


@pytest.mark.parametrize(
    ("low", "rows", "seeds", "error", "message"),
    [
        (0, [BAD_ROW], [], ConfigError, "scale"),
        (0, [], [BAD_SEED], ConfigError, "scale"),
        (1, [BAD_ROW], [], InvalidMatchError, "sequence must be nonnegative"),
        (1, [], [BAD_SEED], InvalidSeedError, "Seed player id must not be blank"),
        (1, [BAD_ROW], [BAD_SEED], InvalidMatchError, "sequence must be nonnegative"),
    ],
    ids=["low, row", "low, seed", "row", "seed", "row, seed"],
)
def test_fit_scale_checks_the_first_trial_config_then_rows_then_seeds(
    low: float, rows: list[Match], seeds: list[Player], error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        fit_scale(rows, seeds, low=low)


@pytest.mark.parametrize("fit", [fit_scale, fit_win_calibration])
@pytest.mark.parametrize(
    ("search", "message"),
    [
        ({"low": 3.0, "high": 0.5}, "low must be less than high"),
        ({"tolerance": 0}, "tolerance must be finite and greater than 0"),
    ],
    ids=["low above high", "tolerance 0"],
)
def test_a_fit_checks_its_search_arguments_before_rows_and_seeds(
    fit: Callable[..., object], search: dict[str, float], message: str
) -> None:
    with pytest.raises(EvaluationError, match=message):
        fit([BAD_ROW], [BAD_SEED], **search)


def test_no_trial_changes_the_next_one(monkeypatch: pytest.MonkeyPatch) -> None:
    original = evaluation_module._prequential
    trials: list[tuple[Config, object, list[PrequentialPrediction]]] = []

    def noted(
        rows: list[Match], seeds: list[Player], *, cfg: Config, **options: object
    ) -> list[PrequentialPrediction]:
        before = _inputs(rows, seeds)
        predictions = original(rows, seeds, cfg=cfg, **options)  # type: ignore[arg-type]
        assert _inputs(rows, seeds) == before
        trials.append((cfg, before, predictions))
        return predictions

    with monkeypatch.context() as patch:
        patch.setattr(evaluation_module, "_prequential", noted)
        fit_scale(_fit_rows(), _seeds().values(), burn_in_matches=0, tolerance=0.5)

    assert len(trials) > 1
    for cfg, inputs, predictions in trials:
        assert inputs == trials[0][1]
        alone = prequential_predictions(
            _fit_rows(),
            _seeds().values(),
            cfg=cfg,
            scoring=ScoringType.SIDE_OUT,
            burn_in_matches=0,
        )
        assert len(alone) == len(_fit_rows())
        assert _exact(predictions) == _exact(alone)
    # The ledger moves every seed, so a trial that shared a state would show it.
    engine = replay(_fit_rows(), _seeds().values(), as_of=LATER)
    for seed in _seeds().values():
        assert _exact(engine.player(seed.id)) != _exact(seed)


def _change_games(rows: list[Match], seeds: dict[str, Player]) -> None:
    rows[-1].games[0].reverse()  # type: ignore[attr-defined]


def _change_confirmed_by(rows: list[Match], seeds: dict[str, Player]) -> None:
    [row] = [row for row in rows if row.confirmed_by]
    row.confirmed_by.clear()  # type: ignore[attr-defined]


def _change_rating(rows: list[Match], seeds: dict[str, Player]) -> None:
    seeds["external import"].ratings[D].rating = 6.0


def _change_ratings_dict(rows: list[Match], seeds: dict[str, Player]) -> None:
    seeds["external import"].ratings.clear()


@pytest.mark.parametrize(
    "change", [_change_games, _change_confirmed_by, _change_rating, _change_ratings_dict]
)
def test_every_trial_uses_the_rows_and_seeds_that_were_checked(
    monkeypatch: pytest.MonkeyPatch, change: Callable[[list[Match], dict[str, Player]], None]
) -> None:
    def fit(rows: list[Match], seeds: dict[str, Player]) -> object:
        return fit_scale(rows, seeds.values(), burn_in_matches=0, tolerance=0.5)

    expected = fit(_fit_rows(), _seeds())
    rows, seeds = _fit_rows(), _seeds()
    original = evaluation_module._prequential
    trials = 0

    def changed_after_the_first(*args: object, **options: object) -> object:
        nonlocal trials
        predictions = original(*args, **options)  # type: ignore[arg-type]
        trials += 1
        if trials == 1:
            change(rows, seeds)
        return predictions

    monkeypatch.setattr(evaluation_module, "_prequential", changed_after_the_first)
    assert _exact(fit(rows, seeds)) == _exact(expected)
    assert trials > 1
    # The change matters: a fit of the changed inputs differs.
    assert _exact(fit(rows, seeds)) != _exact(expected)


SEED_KINDS = [*([kind] for kind in _seeds()), list(_seeds())]


@pytest.mark.parametrize("kinds", SEED_KINDS, ids=[*_seeds(), "every kind, in order"])
def test_a_checked_seed_is_stored_like_the_original(kinds: list[str]) -> None:
    seeds = [_seeds()[kind] for kind in kinds]
    _, copies = evaluation_module._checked_inputs(_fit_rows(), seeds, Config())
    assert _exact(copies) == _exact(seeds)

    def stored(players: list[Player]) -> dict[str, Player]:
        engine = RatingEngine()
        held = engine._held_identities()
        for player in players:
            engine._add_seed(player, held)
        return engine.players

    assert _exact(stored(copies)) == _exact(stored(seeds))
    for copy, seed in zip(copies, seeds, strict=True):
        assert copy is not seed
        assert copy.ratings is not seed.ratings
        assert copy.external_ids is not seed.external_ids
        for rating_format, state in seed.ratings.items():
            assert copy.ratings[rating_format] is not state


# -- the unchecked private functions stay private ------------------------------------

SOURCE = Path(open_engine.__file__).parent

# Every function that names a private function which checks nothing itself.
# record copies and checks its row, then checks as_of. The rest use rows from
# _ledger, and _replay's as_of is checked by _checked_replay. The callers of
# _prequential give it the rows and seeds that _checked_inputs returns. A new
# caller must do the same. _checked_copy is here to pin that both get their rows from it;
# _engine and _ledger alone are the imports.
CALLERS = {
    "_record": {
        "_engine.RatingEngine.record",
        "_replay._replay",
        "_replay._record_with_updates",
        "_evaluation._prequential",
    },
    "_record_with_updates": {"_replay._replay"},
    "_prequential": {
        "_evaluation.prequential_predictions",
        "_evaluation.evaluate",
        "_evaluation.fit_scale.run",
        "_evaluation.fit_win_calibration",
    },
    "_checked_inputs": {
        "_evaluation.prequential_predictions",
        "_evaluation.evaluate",
        "_evaluation.fit_scale",
        "_evaluation.fit_win_calibration",
    },
    "_consider": {"_engine.RatingEngine._record"},
    "_compute": {"_engine.RatingEngine._consider"},
    "_order_key": {"_ledger.ledger_order", "_ledger._ledger"},
    "_checked_copy": {
        "_engine",
        "_engine.RatingEngine.record",
        "_ledger",
        "_ledger._ledger",
    },
}


def _named_in(node: ast.AST) -> str | None:
    """The name a node uses: a variable, attribute, import, or string such as getattr's."""
    match node:
        case ast.Name(id=name) | ast.Attribute(attr=name) | ast.alias(name=name):
            return name
        case ast.Constant(value=str(name)):
            return name
    return None


def _uses(node: ast.AST, where: str) -> list[tuple[str, str]]:
    """(name, qualified place) for each use of a CALLERS name under node."""
    found = []
    for child in ast.iter_child_nodes(node):
        inner = where
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inner = f"{where}.{child.name}"
        name = _named_in(child)
        if name in CALLERS:
            found.append((name, where))
        found += _uses(child, inner)
    return found


def test_only_checked_callers_reach_the_unchecked_functions() -> None:
    found: dict[str, set[str]] = {name: set() for name in CALLERS}
    for path in sorted(SOURCE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for name, where in _uses(tree, path.stem):
            found[name].add(where)
    assert found == CALLERS

"""
The order of the checks in Match.validate, pinned from main before issue #143.

Issue #143 split Match.validate and Match._validate_field_types into helpers
with no behavior change. Most cases break two adjacent checks at once, so a
helper that runs its checks in another order fails here. Each expected value
holds the outcome of match.validate() and then of ledger_order(match). All ids
are synthetic. The pins do not depend on Config or the rating math.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, date, datetime, timedelta, timezone, tzinfo

import pytest

from open_engine import GameFormat, Match, MatchStatus, ledger_order
from pinned_ledger import D0, DBL, RA, SO, outcome_of

BASE_MATCH = Match(
    "v1",
    ("q0", "q1"),
    ("q2", "q3"),
    ((11, 5), (5, 11), (11, 7)),
    D0,
    DBL,
    best_of=3,
    played_at=datetime(2025, 1, 1, 12, tzinfo=UTC),
    confirmed_by=frozenset({"q0", "q2"}),
)
CHI = timezone(timedelta(hours=-6))


class _OwnZone(tzinfo):
    """A tzinfo the engine must reject without calling it."""

    def utcoffset(self, dt: datetime | None) -> timedelta:
        return timedelta(0)

    def dst(self, dt: datetime | None) -> timedelta:
        return timedelta(0)


VALIDATE_CASES: dict[str, dict[str, object]] = {
    "valid": {},
    "match_id blank then type": {"match_id": " ", "status": "completed"},
    "match_id type then status": {"match_id": 5, "status": "completed"},
    "status then rating_format": {"status": None, "rating_format": "doubles"},
    "rating_format then match_type": {"rating_format": None, "match_type": "league"},
    "match_type then game_format": {"match_type": None, "game_format": "x"},
    "game_format then team_a": {"game_format": GameFormat(points_to=True), "team_a": ["q0", "q1"]},
    "team_a then team_b": {"team_a": "q0", "team_b": None},
    "team_b then confirmed_by": {"team_b": ["q2", "q3"], "confirmed_by": ["q0"]},
    "confirmed_by then played_on": {"confirmed_by": None, "played_on": "2025-01-01"},
    "played_on then played_at": {"played_on": datetime(2025, 1, 1), "played_at": "x"},
    "played_at type then sequence": {"played_at": date(2025, 1, 1), "sequence": 1.0},
    "played_at zone then sequence": {
        "played_at": datetime(2025, 1, 1, 12, tzinfo=_OwnZone()),
        "sequence": True,
    },
    "sequence then best_of type": {"sequence": None, "best_of": 3.0},
    "best_of type then team size": {"best_of": True, "team_a": ("q0",)},
    "team size then player ids": {"team_a": ("q0",), "team_b": ("", "q3")},
    "player ids then repeats": {"team_b": ("", "q0")},
    "repeats then confirmed ids": {"team_b": ("q0", "q3"), "confirmed_by": frozenset({""})},
    "confirmed ids then subset": {"confirmed_by": frozenset({"", "zz"})},
    "subset then aware": {"confirmed_by": frozenset({"zz"}), "played_at": datetime(2025, 1, 1, 12)},
    "aware then on played_on": {"played_at": datetime(2025, 1, 2, 12)},
    "on played_on then sequence": {
        "played_at": datetime(2025, 1, 2, 12, tzinfo=UTC),
        "sequence": -1,
    },
    "local date is played_on": {"played_at": datetime(2025, 1, 1, 23, tzinfo=CHI)},
    "sequence then games type": {"sequence": -1, "games": None},
    "games type then no games": {"games": None, "best_of": 0},
    "no games then forfeit": {"games": ()},
    "forfeit with games then shape": {"status": MatchStatus.FORFEIT, "games": ((11, 5, 1),)},
    "shape then best_of odd": {"games": ((11, 5, 1),), "best_of": 2},
    "best_of odd then too many": {"best_of": 2, "games": ((11, 5),) * 4},
    "too many then game format": {"best_of": 1, "game_format": GameFormat(win_by=0)},
    "game format then score types": {
        "game_format": GameFormat(cap=10),
        "games": ((11.0, 5), (5, 11), (11, 7)),
    },
    "score types then tied": {"games": ((11, 11), (True, 11), (11, 7))},
    "tied then negative": {"games": ((-1, 11), (11, 11), (11, 7))},
    "negative then game rule": {"games": ((11, 10), (-1, 11), (11, 7))},
    "game rule then after decided": {"games": ((11, 10), (11, 5), (11, 7))},
    "after decided then not decided": {"games": ((11, 5), (11, 5), (11, 7))},
    "not decided": {"games": ((11, 5), (5, 11))},
    "retired decided": {"status": MatchStatus.RETIRED},
    "retired undecided": {"status": MatchStatus.RETIRED, "games": ((11, 5),)},
    "incomplete decided": {"status": MatchStatus.INCOMPLETE, "games": ((11, 5), (11, 3))},
    "forfeit no games": {"status": MatchStatus.FORFEIT, "games": ()},
    "rally 21": {"game_format": GameFormat(RA, 21), "games": ((21, 19), (19, 21), (23, 21))},
    "capped": {"game_format": GameFormat(SO, 11, 2, 13), "games": ((13, 12), (5, 11), (11, 7))},
    "past cap": {"game_format": GameFormat(SO, 11, 2, 13), "games": ((14, 12), (5, 11), (11, 7))},
}


VALIDATE_EXPECTED: dict[str, str] = {
    "after decided then not decided": "InvalidMatchError: No games may be recorded after "
    "the match is decided | ok 7325f1e70b061994",
    "aware then on played_on": "InvalidMatchError: played_at must be timezone-aware | "
    "InvalidMatchError: played_at must be timezone-aware",
    "best_of odd then too many": "InvalidMatchError: best_of must be a positive odd "
    "number | ok 7325f1e70b061994",
    "best_of type then team size": "InvalidMatchError: best_of must be an int, not bool | "
    "InvalidMatchError: best_of must be an int, not bool",
    "capped": "ok f2953d2931e36d0c | ok 7325f1e70b061994",
    "confirmed ids then subset": "InvalidMatchError: confirmed_by player ids must be "
    "non-empty strings | ok 7325f1e70b061994",
    "confirmed_by then played_on": "InvalidMatchError: confirmed_by must be a set or "
    "frozenset, not NoneType | InvalidMatchError: "
    "confirmed_by must be a set or frozenset, not NoneType",
    "forfeit no games": "ok f2953d2931e36d0c | ok 7325f1e70b061994",
    "forfeit with games then shape": "InvalidMatchError: A forfeit cannot have game "
    "scores | ok 7325f1e70b061994",
    "game format then score types": "InvalidMatchError: cap must be greater than "
    "points_to | ok 7325f1e70b061994",
    "game rule then after decided": "InvalidMatchError: Game was not won by the required "
    "margin | ok 7325f1e70b061994",
    "game_format then team_a": "InvalidMatchError: points_to must be an int, not bool | "
    "InvalidMatchError: points_to must be an int, not bool",
    "games type then no games": "InvalidMatchError: games must be a tuple or list, not "
    "NoneType | ok 7325f1e70b061994",
    "incomplete decided": "InvalidMatchError: A incomplete match cannot have a decided "
    "winner | ok 7325f1e70b061994",
    "local date is played_on": "ok f2953d2931e36d0c | ok 1e9d879ec0574558",
    "match_id blank then type": "InvalidMatchError: match_id is required for duplicate "
    "protection | InvalidMatchError: status must be a "
    "MatchStatus, not str",
    "match_id type then status": "InvalidMatchError: match_id is required for duplicate "
    "protection | InvalidMatchError: match_id must be a str, "
    "not int",
    "match_type then game_format": "InvalidMatchError: match_type must be a MatchType, "
    "not NoneType | InvalidMatchError: match_type must be "
    "a MatchType, not NoneType",
    "negative then game rule": "InvalidMatchError: Game was not won by the required "
    "margin | ok 7325f1e70b061994",
    "no games then forfeit": "InvalidMatchError: At least one game score is required | ok "
    "7325f1e70b061994",
    "not decided": "InvalidMatchError: Match score does not contain a completed winner | "
    "ok 7325f1e70b061994",
    "on played_on then sequence": "InvalidMatchError: played_at must fall on played_on | "
    "ok 33dad5b9d65e2750",
    "past cap": "InvalidMatchError: Game score exceeds the cap | ok 7325f1e70b061994",
    "played_at type then sequence": "InvalidMatchError: played_at must be a datetime or "
    "None, not date | InvalidMatchError: played_at must "
    "be a datetime or None, not date",
    "played_at zone then sequence": "InvalidMatchError: played_at tzinfo must be exactly "
    "datetime.timezone or zoneinfo.ZoneInfo, not "
    "_OwnZone; convert with "
    "played_at.astimezone(timezone(timedelta(seconds=played_at.utcoffset().total_seconds()))) "
    "| InvalidMatchError: played_at tzinfo must be "
    "exactly datetime.timezone or zoneinfo.ZoneInfo, not "
    "_OwnZone; convert with "
    "played_at.astimezone(timezone(timedelta(seconds=played_at.utcoffset().total_seconds())))",
    "played_on then played_at": "InvalidMatchError: played_on must be a plain date (not a "
    "datetime), not datetime | InvalidMatchError: played_on "
    "must be a plain date (not a datetime), not datetime",
    "player ids then repeats": "InvalidMatchError: Player ids must be non-empty strings | "
    "ok 7325f1e70b061994",
    "rally 21": "ok f2953d2931e36d0c | ok 7325f1e70b061994",
    "rating_format then match_type": "InvalidMatchError: rating_format must be a "
    "RatingFormat, not NoneType | InvalidMatchError: "
    "rating_format must be a RatingFormat, not NoneType",
    "repeats then confirmed ids": "InvalidMatchError: A player cannot appear more than "
    "once in a match | ok 7325f1e70b061994",
    "retired decided": "InvalidMatchError: A retired match cannot have a decided winner | "
    "ok 7325f1e70b061994",
    "retired undecided": "ok f2953d2931e36d0c | ok 7325f1e70b061994",
    "score types then tied": "InvalidMatchError: Game scores must be nonnegative and "
    "cannot be tied | ok 7325f1e70b061994",
    "sequence then best_of type": "InvalidMatchError: sequence must be an int, not "
    "NoneType | InvalidMatchError: sequence must be an int, "
    "not NoneType",
    "sequence then games type": "InvalidMatchError: sequence must be nonnegative | ok "
    "b5d0d75f6cb16704",
    "shape then best_of odd": "InvalidMatchError: Each game must be a pair of scores | ok "
    "7325f1e70b061994",
    "status then rating_format": "InvalidMatchError: status must be a MatchStatus, not "
    "NoneType | InvalidMatchError: status must be a "
    "MatchStatus, not NoneType",
    "subset then aware": "InvalidMatchError: confirmed_by may only contain match "
    "participants | InvalidMatchError: played_at must be "
    "timezone-aware",
    "team size then player ids": "InvalidMatchError: doubles requires 2 player(s) per "
    "team | ok 7325f1e70b061994",
    "team_a then team_b": "InvalidMatchError: team_a must be a tuple, not str | "
    "InvalidMatchError: team_a must be a tuple, not str",
    "team_b then confirmed_by": "InvalidMatchError: team_b must be a tuple, not list | "
    "InvalidMatchError: team_b must be a tuple, not list",
    "tied then negative": "InvalidMatchError: Game scores must be nonnegative and cannot "
    "be tied | ok 7325f1e70b061994",
    "too many then game format": "InvalidMatchError: Games played cannot exceed best_of | "
    "ok 7325f1e70b061994",
    "valid": "ok f2953d2931e36d0c | ok 7325f1e70b061994",
}


@pytest.mark.parametrize("name", sorted(VALIDATE_CASES))
def test_match_checks_keep_their_order(name: str) -> None:
    match = dataclasses.replace(BASE_MATCH, **VALIDATE_CASES[name])  # type: ignore[arg-type]
    outcome = " | ".join((outcome_of(match.validate), outcome_of(lambda: ledger_order(match))))
    assert outcome == VALIDATE_EXPECTED[name]

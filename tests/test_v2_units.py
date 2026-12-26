"""Parameter set v2 is v1 in other units, with a 3.0 start (issue #249).

v2 multiplies v1's scales and K by 2.28, moves the start from 3.5 to 3.0,
and moves the minimum from 2.0 to 0.0. Under the conditions in docs/model.md
("Scale and K together"), both sets give the same predictions, and a v2
rating is 3.0 + 2.28 * (v1 rating - 3.5). All ids are synthetic.
"""

from __future__ import annotations

import dataclasses
import json
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import pytest

from open_engine import (
    Config,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchType,
    RatingEngine,
    RatingFormat,
    ScoringType,
    expected_point_share,
)

PARAMS_DIR = Path(__file__).resolve().parents[1] / "src" / "open_engine" / "params"
V2_FINGERPRINT = "90cd033631e6dc04"
FACTOR = 2.28
V2_VALUES: dict[str, object] = {
    "scale_by_scoring": {"side_out": 2.28, "rally": 2.28},
    "k_min": 0.24604316546762586,
    "k_max": 1.2302158273381294,
    "default_rating": 3.0,
    "min_rating": 0.0,
}
LABELS = ("version", "params_version")
PLAYERS = tuple(f"unit-p{n}" for n in range(24))
FORMATS = (RatingFormat.DOUBLES, RatingFormat.MIXED_DOUBLES, RatingFormat.SINGLES)
START = date(2026, 1, 5)
TOLERANCE = 1e-9


def _values(label: str) -> dict[str, object]:
    values = Config.published(label).to_dict()
    return {name: value for name, value in values.items() if name not in LABELS}


def test_v2_loads_with_its_fingerprint() -> None:
    cfg = Config.published("v2")
    assert cfg.params_version == "v2"
    assert cfg.parameter_fingerprint() == V2_FINGERPRINT


def test_v2_is_v1_but_for_the_change_of_units() -> None:
    assert _values("v2") == {**_values("v1"), **V2_VALUES}


def test_v2_multiplies_the_scale_and_k_by_one_factor() -> None:
    v1, v2 = Config.published("v1"), Config.published("v2")
    assert v2.k_min == pytest.approx(FACTOR * v1.k_min, rel=1e-15)
    assert v2.k_max == pytest.approx(FACTOR * v1.k_max, rel=1e-15)
    for scoring in ScoringType:
        assert v2.scale_by_scoring[scoring] == FACTOR * v1.scale_by_scoring[scoring]


def test_the_v2_file_claims_no_data_or_fit_of_its_own() -> None:
    data = json.loads((PARAMS_DIR / "v2.json").read_text(encoding="utf-8"))
    assert set(data) == {
        "params_version",
        "parameter_fingerprint",
        "parameters",
        "derived_from",
        "evidence",
    }
    assert data["derived_from"]["params_version"] == "v1"
    assert "https://github.com/openpickleball/engine/issues/249" in data["evidence"]


@pytest.mark.parametrize(("gap", "share"), [(0.5, 0.624), (1.0, 0.733), (2.0, 0.883)])
def test_what_a_gap_means_under_v2(gap: float, share: float) -> None:
    # The figures docs/model.md, README.md, and PARAMETERS.md state.
    scale = Config.published("v2").scale_by_scoring[ScoringType.SIDE_OUT]
    assert round(expected_point_share(3.0 + gap, 3.0, scale), 3) == share


def test_a_one_point_gap_is_about_11_to_4() -> None:
    scale = Config.published("v2").scale_by_scoring[ScoringType.SIDE_OUT]
    assert expected_point_share(4.0, 3.0, scale) == pytest.approx(11 / 15, abs=0.001)


def _ledger(seed: int, scoring: ScoringType) -> list[Match]:
    """Synthetic matches where the more skilled team tends to win."""
    rng = random.Random(seed)
    skill = {pid: rng.gauss(0.0, 0.25) for pid in PLAYERS}
    matches = []
    for index in range(300):
        rating_format = FORMATS[index % len(FORMATS)]
        size = rating_format.team_size
        ids = rng.sample(PLAYERS, 2 * size)
        team_a, team_b = tuple(ids[:size]), tuple(ids[size:])
        gap = sum(skill[pid] for pid in team_a) - sum(skill[pid] for pid in team_b)
        a_wins = gap / size + rng.gauss(0.0, 0.2) > 0
        loser = rng.randint(3, 9)
        matches.append(
            Match(
                f"unit-m{index}",
                team_a,
                team_b,
                ((11, loser) if a_wins else (loser, 11),),
                START + timedelta(days=index // 3),
                rating_format,
                match_type=(MatchType.LEAGUE, MatchType.TOURNAMENT)[index % 2],
                game_format=GameFormat(scoring, 11),
            )
        )
    return matches


@dataclass(frozen=True)
class Run:
    """An engine after a ledger, the predictions before each match, and any clamp."""

    engine: RatingEngine
    shares: list[float]
    win_chances: list[float]
    clamped: bool


def _run(label: str, matches: list[Match]) -> Run:
    engine = RatingEngine(Config.published(label))
    shares, win_chances, clamped = [], [], False
    for match in matches:
        teams = (match.team_a, match.team_b, match.rating_format)
        shares.append(engine.predict_point_share(*teams, match.game_format.scoring))
        win_chances.append(engine.predict_win_probability(*teams, match.game_format, 1))
        result = engine.record(match)
        assert result.reason is None
        clamped = clamped or bool(result.clamped)
        clamped = clamped or bool(result.parent and result.parent.clamped)
    return Run(engine, shares, win_chances, clamped)


@pytest.mark.parametrize("scoring", ScoringType)
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_v2_gives_the_predictions_of_v1(seed: int, scoring: ScoringType) -> None:
    matches = _ledger(seed, scoring)
    v1, v2 = _run("v1", matches), _run("v2", matches)
    assert not v1.clamped and not v2.clamped
    # Not a trivial match: the ratings moved the predictions off even.
    assert max(v1.shares) - min(v1.shares) > 0.2
    assert v2.shares == pytest.approx(v1.shares, abs=TOLERANCE)
    assert v2.win_chances == pytest.approx(v1.win_chances, abs=TOLERANCE)


@pytest.mark.parametrize("scoring", ScoringType)
def test_v2_maps_each_rating_and_keeps_rd_and_reliability(scoring: ScoringType) -> None:
    matches = _ledger(1, scoring)
    v1, v2 = _run("v1", matches), _run("v2", matches)
    as_of = matches[-1].played_on
    compared = 0
    for pid in PLAYERS:
        assert set(v1.engine.players[pid].ratings) == set(v2.engine.players[pid].ratings)
        for rating_format in v1.engine.players[pid].ratings:
            before, after = (run.engine.state(pid, rating_format) for run in (v1, v2))
            mapped = 3.0 + FACTOR * (before.rating - 3.5)
            assert after.rating == pytest.approx(mapped, abs=TOLERANCE)
            assert after.rd == pytest.approx(before.rd, abs=TOLERANCE)
            shown = [
                run.engine.player_summary(pid, rating_format, as_of=as_of).reliability
                for run in (v1, v2)
            ]
            assert shown[0] == shown[1]
            compared += 1
    assert compared > len(PLAYERS)


def test_a_rating_that_reaches_the_minimum_breaks_the_match() -> None:
    # The condition is needed, and v2's minimum is the nearer one: 0.0 is
    # 3.0 / 2.28, about 1.32, below the start in v1's units, and v1's is 1.5.
    matches = [
        Match(
            f"unit-low{index}",
            ("unit-low",),
            (f"unit-other{index}",),
            ((0, 11),),
            START + timedelta(days=index),
            RatingFormat.SINGLES,
            match_type=MatchType.TOURNAMENT,
        )
        for index in range(60)
    ]
    v1, v2 = _run("v1", matches), _run("v2", matches)
    assert v2.clamped
    assert v2.engine.state("unit-low", RatingFormat.SINGLES).rating == 0.0
    assert max(abs(a - b) for a, b in zip(v1.shares, v2.shares, strict=True)) > 1e-3


@pytest.mark.parametrize(("factor", "counted"), [(FACTOR, 6), (1.0, 1)])
def test_a_gap_filter_moves_with_the_units(factor: float, counted: int) -> None:
    # v1 counts all six under a filter of 0.5. v2 does only when it is multiplied too.
    matches = [
        Match(
            f"unit-gap{index}",
            ("unit-a",),
            ("unit-b",),
            ((11, 4),),
            START + timedelta(days=index),
            RatingFormat.SINGLES,
            match_type=MatchType.TOURNAMENT,
        )
        for index in range(6)
    ]
    v1 = RatingEngine(dataclasses.replace(Config.published("v1"), max_singles_rating_gap=0.5))
    v2 = RatingEngine(
        dataclasses.replace(Config.published("v2"), max_singles_rating_gap=0.5 * factor)
    )
    assert sum(v1.record(match).counted for match in matches) == 6
    assert sum(v2.record(match).counted for match in matches) == counted


def _seeded_shares(label: str, ratings: tuple[float, float]) -> list[float]:
    """Team A's share before each of ten matches, with one seeded player on each team."""
    engine = RatingEngine(Config.published(label))
    for pid, rating in zip(("unit-a", "unit-b"), ratings, strict=True):
        snapshot = ExternalRatingSnapshot("syn-source", rating, START - timedelta(days=30), 80.0)
        engine.seed_external_rating(pid, RatingFormat.DOUBLES, snapshot)
    teams = (("unit-a", "unit-c"), ("unit-b", "unit-d"))
    shares = []
    for index in range(10):
        match = Match(
            f"unit-seed{index}",
            *teams,
            ((11, 4 + index % 5),),
            START + timedelta(days=index),
            RatingFormat.DOUBLES,
            match_type=MatchType.LEAGUE,
        )
        for pid in ("unit-c", "unit-d"):
            engine.seed_provisional_rating(pid, RatingFormat.DOUBLES)
        shares.append(
            engine.predict_point_share(*teams, RatingFormat.DOUBLES, ScoringType.SIDE_OUT)
        )
        result = engine.record(match)
        assert result.counted and not result.clamped
    return shares


def test_a_seed_rating_is_re_expressed_in_the_new_units() -> None:
    v1 = _seeded_shares("v1", (4.25, 4.05))
    as_it_is = _seeded_shares("v2", (4.25, 4.05))
    moved = _seeded_shares("v2", (3.0 + FACTOR * 0.75, 3.0 + FACTOR * 0.55))
    assert moved == pytest.approx(v1, abs=TOLERANCE)
    assert (round(v1[0], 3), round(as_it_is[0], 3)) == (0.557, 0.525)

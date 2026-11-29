"""Reliability stays below the established threshold until verified matches (issue #164).

All player and match ids are synthetic.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from open_engine import (
    Config,
    ExternalRatingSnapshot,
    Match,
    MatchType,
    RatingEngine,
    RatingFormat,
    _math,
    evaluate,
    prequential_predictions,
    reliability,
    replay,
)
from open_engine._snapshot import SNAPSHOT_VERSION

D = RatingFormat.DOUBLES
START = date(2026, 1, 5)
CONFIGS = [pytest.param(Config(), id="default"), pytest.param(Config.published("v1"), id="v1")]


def self_reported_wins(count: int) -> list[Match]:
    """Weekly self-reported doubles wins 11-9 for p, each with a new partner and opponents."""
    return [
        Match(
            match_id=f"sr{i}",
            team_a=("p", f"q{i}"),
            team_b=(f"r{i}", f"s{i}"),
            games=((11, 9),),
            played_on=START + timedelta(weeks=i),
            rating_format=D,
            match_type=MatchType.SELF_REPORTED,
            confirmed_by=frozenset({"p", f"r{i}"}),
        )
        for i in range(count)
    ]


def verified_wins(count: int, after: date) -> list[Match]:
    """Weekly recreational verified doubles wins 11-9 for p, after the given date."""
    return [
        Match(
            match_id=f"v{i}",
            team_a=("p", f"vq{i}"),
            team_b=(f"vr{i}", f"vs{i}"),
            games=((11, 9),),
            played_on=after + timedelta(weeks=i + 1),
            rating_format=D,
            match_type=MatchType.REC_VERIFIED,
        )
        for i in range(count)
    ]


def recorded(matches: list[Match], cfg: Config) -> RatingEngine:
    engine = RatingEngine(cfg)
    for match in matches:
        assert engine.record(match).counted
    return engine


def uncapped(engine: RatingEngine, on: date) -> float:
    return reliability(engine.players["p"].ratings[D], engine.cfg, on)


# -- criterion 1 and 3: capped below the minimum -------------------------------


@pytest.mark.parametrize("cfg", CONFIGS)
def test_self_reported_only_is_capped(cfg: Config) -> None:
    matches = self_reported_wins(30)
    on = matches[-1].played_on
    engine = recorded(matches, cfg)
    assert uncapped(engine, on) >= cfg.established_reliability_threshold
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.reliability == 59.9
    assert summary.established is False


@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize("verified", [1, 2])
def test_below_minimum_verified_is_capped(cfg: Config, verified: int) -> None:
    sr = self_reported_wins(30)
    extra = verified_wins(verified, sr[-1].played_on)
    on = extra[-1].played_on
    engine = recorded(sr + extra, cfg)
    assert engine.players["p"].ratings[D].verified_matches_played == verified
    assert uncapped(engine, on) >= cfg.established_reliability_threshold
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.reliability == 59.9
    assert summary.established is False


# -- criterion 2 and 4: not capped ---------------------------------------------


@pytest.mark.parametrize("cfg", CONFIGS)
def test_minimum_verified_lifts_the_cap(cfg: Config) -> None:
    sr = self_reported_wins(30)
    extra = verified_wins(cfg.established_min_verified_matches, sr[-1].played_on)
    on = extra[-1].played_on
    engine = recorded(sr + extra, cfg)
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.reliability == uncapped(engine, on)
    assert summary.reliability >= cfg.established_reliability_threshold
    assert summary.established is True


@pytest.mark.parametrize("count", [1, 10, 25, 30])
def test_zero_minimum_never_caps(count: int) -> None:
    matches = self_reported_wins(count)
    on = matches[-1].played_on
    engine = recorded(matches, Config(established_min_verified_matches=0))
    assert engine.player_summary("p", D, as_of=on).reliability == uncapped(engine, on)


# -- criterion 5: the cap value ------------------------------------------------


@pytest.mark.parametrize(
    ("threshold", "cap"),
    [(60.0, 59.9), (59.95, 59.9), (59.94, 59.9), (0.05, 0.0), (100.0, 99.9), (0.0, 0.0)],
)
def test_cap_is_largest_shown_value_below_threshold(threshold: float, cap: float) -> None:
    assert _math._shown_below(threshold) == cap


@pytest.mark.parametrize("threshold", [60.0, 59.95, 59.94, 0.05, 100.0])
def test_cap_follows_configured_threshold(threshold: float) -> None:
    cfg = Config(established_reliability_threshold=threshold)
    matches = self_reported_wins(30)
    on = matches[-1].played_on
    engine = recorded(matches, cfg)
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.reliability == min(uncapped(engine, on), _math._shown_below(threshold))
    assert summary.reliability < threshold


# -- criterion 6: both caps ----------------------------------------------------


def larger_network(count: int) -> list[Match]:
    """Self-reported doubles wins for z, who shares no player with p, every other day."""
    return [
        Match(
            match_id=f"z{i}",
            team_a=("z", f"zq{i}"),
            team_b=(f"zr{i}", f"zs{i}"),
            games=((11, 9),),
            played_on=START + timedelta(days=2 * i),
            rating_format=D,
            match_type=MatchType.SELF_REPORTED,
            confirmed_by=frozenset({"z", f"zr{i}"}),
        )
        for i in range(count)
    ]


@pytest.mark.parametrize(("connectivity_cap", "shown"), [(50.0, 50.0), (65.0, 59.9)])
def test_lower_of_both_caps_applies(connectivity_cap: float, shown: float) -> None:
    # z's network is more than twice the size of p's, so p is outside the main network.
    cfg = Config(connectivity_reliability_cap=connectivity_cap)
    matches = self_reported_wins(30)
    ledger = sorted(matches + larger_network(70), key=lambda m: (m.played_on, m.match_id))
    on = matches[-1].played_on
    engine = recorded(ledger, cfg)
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.connectivity.connected is False
    assert uncapped(engine, on) > connectivity_cap
    assert summary.reliability == shown


# -- criterion 7: imported reliability -----------------------------------------


@pytest.mark.parametrize(("count", "imported"), [(6, 65.0), (7, None), (8, None)])
def test_imported_reliability_uses_value_before_cap(count: int, imported: float | None) -> None:
    engine = RatingEngine()
    engine.seed_external_rating(
        "p", D, ExternalRatingSnapshot("ext", 3.5, START - timedelta(days=1), 65.0)
    )
    matches = self_reported_wins(count)
    for match in matches:
        assert engine.record(match).counted
    summary = engine.player_summary("p", D, as_of=matches[-1].played_on)
    assert summary.imported_reliability == imported
    assert summary.reliability < 60.0


# -- criterion 8: established --------------------------------------------------


@pytest.mark.parametrize("verified", [0, 1, 2, 3, 4])
@pytest.mark.parametrize(
    "cfg", [*CONFIGS, pytest.param(Config(established_min_verified_matches=0), id="zero")]
)
def test_established_keeps_its_formula(cfg: Config, verified: int) -> None:
    sr = self_reported_wins(30)
    extra = verified_wins(verified, sr[-1].played_on)
    matches = sr + extra
    on = matches[-1].played_on
    engine = recorded(matches, cfg)
    summary = engine.player_summary("p", D, as_of=on)
    assert summary.established is (
        uncapped(engine, on) >= cfg.established_reliability_threshold
        and verified >= cfg.established_min_verified_matches
    )


# -- criterion 9 and 10: label only --------------------------------------------


def test_cap_changes_no_rating_or_rd() -> None:
    sr = self_reported_wins(30)
    matches = sr + verified_wins(2, sr[-1].played_on)
    on = matches[-1].played_on
    capped = replay(matches, cfg=Config(), as_of=on)
    free = replay(matches, cfg=Config(established_min_verified_matches=0), as_of=on)
    for pid, player in capped.players.items():
        for rating_format, state in player.ratings.items():
            other = free.players[pid].ratings[rating_format]
            assert (state.rating, state.rd) == (other.rating, other.rd)
    a = capped.player_summary("p", D, as_of=on)
    b = free.player_summary("p", D, as_of=on)
    assert (a.rating, a.rd) == (b.rating, b.rd)
    assert a.reliability < b.reliability


def test_cap_changes_no_match_result_prediction_or_evaluation() -> None:
    # The same mixed ledger with the cap on (Config()) and off (a minimum of 0).
    sr = self_reported_wins(30)
    matches = sr + verified_wins(4, sr[-1].played_on)
    capped_cfg = Config()
    free_cfg = Config(established_min_verified_matches=0)
    capped, free = RatingEngine(capped_cfg), RatingEngine(free_cfg)
    for match in matches:
        result = capped.record(match)
        assert result.counted
        assert result == free.record(match)
        if match is sr[-1]:
            # The cap is in effect here: the shown reliability differs.
            on = match.played_on
            assert capped.player_summary("p", D, as_of=on).reliability == 59.9
            assert free.player_summary("p", D, as_of=on).reliability > 59.9
    predictions = prequential_predictions(matches, cfg=capped_cfg, burn_in_matches=0)
    assert predictions
    assert predictions == prequential_predictions(matches, cfg=free_cfg, burn_in_matches=0)
    assert evaluate(matches, cfg=capped_cfg, burn_in_matches=0) == evaluate(
        matches, cfg=free_cfg, burn_in_matches=0
    )


def test_fingerprints_and_snapshot_version_unchanged() -> None:
    assert Config().parameter_fingerprint() == "1058623faf5d9367"
    assert Config.published("v1").parameter_fingerprint() == "f9149f3c38a01efc"
    assert SNAPSHOT_VERSION == 9

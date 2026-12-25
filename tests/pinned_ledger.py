"""
The synthetic ledger, seeds, and configs the pinned results were computed from.

test_match_check_order.py, test_live_record_results.py,
test_evaluation_results.py, test_player_summary_results.py, and
test_snapshot_check_order.py import from here. Changing the ledger, a seed, or
a config changes the results they pin. All ids are synthetic.

An outcome is an error's class and message, or a digest of the result. A
snapshot digest leaves out every version and fingerprint key, so a release
does not change it. It does depend on snapshot_version, on Config's defaults,
and on the rating math.

Issue #155 re-pinned the snapshot digests when snapshot_version became 9.
The old pins were confirmed equal to the same state with snapshot_version 8;
the new params_version and parameter_fingerprint keys are left out like the
other version and fingerprint keys.
"""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import random
from collections.abc import Callable
from datetime import date, timedelta

from open_engine import (
    Config,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchStatus,
    MatchType,
    Player,
    RatingEngine,
    RatingFormat,
    ScoringType,
    replay,
)

D0 = date(2025, 1, 1)
SO, RA = ScoringType.SIDE_OUT, ScoringType.RALLY
DBL, SGL, MIX = RatingFormat.DOUBLES, RatingFormat.SINGLES, RatingFormat.MIXED_DOUBLES
PIDS = [f"q{i}" for i in range(10)]
# Keys that change with a release, left out of the digests.
_VERSIONED = ("engine_version", "config_version", "config_fingerprint")

Snap = dict[str, object]


def digest_of(value: object) -> str:
    """The first 16 hex digits of the SHA-256 of value's JSON."""
    text = json.dumps(value, sort_keys=True, default=repr)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def snapshot_digest(engine: RatingEngine) -> str:
    """The digest of the engine's snapshot without its version and fingerprint keys."""
    snap = engine.to_snapshot()
    for key in _VERSIONED:
        snap.pop(key)
    info = snap.get("replay_info")
    if isinstance(info, dict):
        info.pop("config_version")
        info.pop("config_fingerprint")
        info.pop("params_version")
        info.pop("parameter_fingerprint")
    return digest_of(snap)


def outcome_of(call: Callable[[], object]) -> str:
    """The class and message of the error call raises, or a digest of its result."""
    try:
        result = call()
    except Exception as exc:  # noqa: BLE001  any error class is an outcome here
        return f"{type(exc).__name__}: {exc}"
    if isinstance(result, RatingEngine):
        return "engine " + snapshot_digest(result)
    if dataclasses.is_dataclass(result) and not isinstance(result, Config):
        return "ok " + digest_of(dataclasses.asdict(result))  # type: ignore[arg-type]
    return "ok " + digest_of(repr(result))


def _game(rng: random.Random, to: int, a_wins: bool) -> tuple[int, int]:
    if rng.random() < 0.2:
        high = to + rng.randint(1, 3)
        low = high - 2
    else:
        high, low = to, rng.randint(0, to - 2)
    return (high, low) if a_wins else (low, high)


def _ledger(count: int, seed: int, prefix: str = "m") -> list[Match]:
    """A synthetic ledger: every format, both scorings, all match types, some non-completed."""
    rng = random.Random(seed)
    rows: list[Match] = []
    while len(rows) < count:
        fmt = rng.choice([DBL, DBL, SGL, MIX, RatingFormat.DOUBLES_MEN])
        size = fmt.team_size
        players = rng.sample(PIDS, 2 * size)
        team_a, team_b = tuple(players[:size]), tuple(players[size:])
        scoring = rng.choice([SO, RA])
        to = rng.choice([11, 15, 21])
        a_wins = rng.random() < 0.5
        best_of = rng.choice([1, 1, 3])
        if best_of == 1:
            games: tuple[tuple[int, int], ...] = (_game(rng, to, a_wins),)
        elif rng.random() < 0.5:
            games = (_game(rng, to, a_wins), _game(rng, to, a_wins))
        else:
            games = (_game(rng, to, a_wins), _game(rng, to, not a_wins), _game(rng, to, a_wins))
        match_type = rng.choice(list(MatchType))
        confirmed: frozenset[str] = frozenset()
        if match_type is MatchType.SELF_REPORTED and rng.random() < 0.8:
            confirmed = frozenset({team_a[0], team_b[0]})
        status = MatchStatus.COMPLETED
        if best_of == 3 and rng.random() < 0.08:
            status, games = MatchStatus.RETIRED, games[:1]
        match = Match(
            match_id=f"{prefix}{len(rows):03d}",
            team_a=team_a,
            team_b=team_b,
            games=games,
            played_on=D0 + timedelta(days=rng.randint(0, 120)),
            rating_format=fmt,
            match_type=match_type,
            best_of=best_of,
            game_format=GameFormat(scoring=scoring, points_to=to),
            sequence=rng.randint(0, 2),
            confirmed_by=confirmed,
            status=status,
        )
        if rows and rng.random() < 0.05:
            match = dataclasses.replace(rng.choice(rows), match_id=match.match_id)
        rows.append(match)
    return rows


def seeds_for(cfg: Config) -> list[Player]:
    """Four external seeds dated inside the ledger, so some matches are before a baseline."""
    scratch = RatingEngine(cfg)
    for i, (pid, fmt, rating, day, rel) in enumerate(
        [
            ("q0", DBL, 4.4, 30, 80.0),
            ("q1", SGL, 3.2, 10, 40.0),
            ("q2", DBL, 3.9, 60, None),
            ("q3", SGL, 3.6, 50, 60.0),
        ]
    ):
        snap = ExternalRatingSnapshot("ext", rating, D0 + timedelta(days=day), rel, f"x{i}", "doc")
        scratch.seed_external_rating(pid, fmt, snap)
    return [copy.deepcopy(scratch.players[pid]) for pid in ("q0", "q1", "q2", "q3")]


# The last row is before both players' baselines, so every config records a
# seed-sensitive rejection for it.
ROWS = [
    *_ledger(70, 143),
    Match("frozen", ("q1",), ("q3",), ((11, 4),), D0 + timedelta(days=5), SGL),
]
AS_OF = D0 + timedelta(days=130)

CONFIGS: dict[str, Config] = {
    "default": Config(),
    "strict": Config(
        reject_content_duplicates=True,
        max_singles_rating_gap=0.3,
        max_doubles_partner_gap=0.4,
        self_reported_max_repeats=1,
    ),
    "nofeed": Config(category_feeds_parent=False, allowed_game_formats=frozenset({(SO, 11)})),
    "cap": Config(
        connectivity_reliability_cap=45.05,
        connectivity_min_shared_contacts=1,
        connectivity_min_contact_days=2,
        connectivity_min_outside_players=2,
    ),
}


def replay_pinned(cfg_name: str) -> RatingEngine:
    """A new replay of ROWS and the seeds under the named config."""
    cfg = CONFIGS[cfg_name]
    return replay(ROWS, seeds_for(cfg), cfg=cfg, as_of=AS_OF)

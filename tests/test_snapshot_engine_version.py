"""from_snapshot refuses a snapshot another engine version wrote.

A rating rule can change between engine versions while the Config and its
fingerprints stay the same, so a resume from such a snapshot could differ from
a full replay. All player and match ids are synthetic.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

import pytest

import open_engine
from open_engine import (
    Config,
    Match,
    MatchType,
    RatingEngine,
    RatingFormat,
    SnapshotError,
    replay,
)

CURRENT = open_engine.__version__
START = date(2026, 1, 5)
CHECKPOINT = START + timedelta(days=2)
AS_OF = START + timedelta(days=9)

OTHER_VERSIONS = [
    pytest.param("0.0.1", id="older"),
    pytest.param("9999.0.0", id="newer"),
    pytest.param(f"{CURRENT}.dev1", id="dev"),
    pytest.param("1.0", id="short-form"),
    pytest.param(f"{CURRENT}.0", id="longer-form"),
    pytest.param(f" {CURRENT}", id="space"),
    pytest.param("", id="empty"),
]

OWN_VERSION = Config(version="club-1")
CONFIGS = [
    pytest.param(Config(), id="default"),
    pytest.param(OWN_VERSION, id="own-version"),
    pytest.param(Config.from_dict(OWN_VERSION.to_dict()), id="rebuilt"),
    pytest.param(Config.published("v1"), id="v1"),
]


def _rows() -> list[Match]:
    return [
        Match(
            f"syn-{day}",
            ("a1", "a2"),
            ("b1", "b2"),
            ((11, 7),),
            START + timedelta(days=day),
            RatingFormat.DOUBLES,
            MatchType.LEAGUE,
        )
        for day in range(6)
    ]


def _snapshot(cfg: Config, **changes: object) -> dict[str, object]:
    """A checkpoint of the first rows, as stored JSON, with some top-level values changed."""
    text = json.dumps(replay(_rows(), cfg=cfg, as_of=CHECKPOINT).to_snapshot())
    snapshot: dict[str, object] = json.loads(text)
    assert snapshot["engine_version"] == CURRENT
    snapshot.update(changes)
    return snapshot


def _mismatch(version: str) -> str:
    """A pattern for the message: both versions, then what to do."""
    shown = f"snapshot.engine_version {version!r} does not match this engine ({CURRENT!r})"
    return re.escape(shown) + ".*full replay"


@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize("version", OTHER_VERSIONS)
def test_from_snapshot_refuses_another_engine_version(version: str, cfg: Config) -> None:
    snapshot = _snapshot(cfg, engine_version=version)
    with pytest.raises(SnapshotError, match=_mismatch(version)):
        RatingEngine.from_snapshot(snapshot, cfg)


@pytest.mark.parametrize("whole_ledger", [False, True])
@pytest.mark.parametrize("cfg", CONFIGS)
@pytest.mark.parametrize("version", OTHER_VERSIONS)
def test_resume_refuses_another_engine_version(
    version: str, cfg: Config, whole_ledger: bool
) -> None:
    snapshot = _snapshot(cfg, engine_version=version)
    with pytest.raises(SnapshotError, match=_mismatch(version)):
        replay(_rows(), cfg=cfg, as_of=AS_OF, from_snapshot=snapshot, whole_ledger=whole_ledger)


@pytest.mark.parametrize(
    "changes",
    [{"config_version": "other"}, {"config_version": 5}, {"config_fingerprint": "0" * 16}],
    ids=["config-version", "config-version-type", "fingerprint"],
)
def test_engine_version_mismatch_is_reported_before_the_config(changes: dict[str, object]) -> None:
    snapshot = _snapshot(Config(), engine_version="0.0.1", **changes)
    with pytest.raises(SnapshotError, match=_mismatch("0.0.1")):
        RatingEngine.from_snapshot(snapshot)


def test_snapshot_version_is_reported_before_the_engine_version() -> None:
    snapshot = _snapshot(Config(), engine_version="0.0.1", snapshot_version=1)
    with pytest.raises(SnapshotError, match="snapshot_version must be"):
        RatingEngine.from_snapshot(snapshot)


def test_engine_version_of_another_type_keeps_its_own_message() -> None:
    snapshot = _snapshot(Config(), engine_version=5, config_version="other")
    with pytest.raises(SnapshotError, match="snapshot.engine_version must be a str"):
        RatingEngine.from_snapshot(snapshot)


@pytest.mark.parametrize("cfg", CONFIGS)
def test_current_version_round_trips_and_resumes(cfg: Config) -> None:
    snapshot = _snapshot(cfg)
    assert RatingEngine.from_snapshot(snapshot, cfg).to_snapshot() == snapshot
    full = replay(_rows(), cfg=cfg, as_of=AS_OF)
    resumed = replay(_rows(), cfg=cfg, as_of=AS_OF, from_snapshot=snapshot, whole_ledger=True)
    assert resumed.to_snapshot() == full.to_snapshot()

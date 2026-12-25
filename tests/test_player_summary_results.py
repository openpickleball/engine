"""
The results of RatingEngine.player_summary, pinned from main before issue #143.

Issue #143 split RatingEngine.player_summary and _network_connectivity into
helpers with no behavior change. Each case compares the summaries of the
pinned replay, which must leave the engine's snapshot unchanged, or the outcome
of a call with bad arguments. The digests leave out the version and
fingerprint fields. All ids are synthetic.

The digests depend on Config's defaults and the rating math, so a change to
either, which changes published ratings anyway, needs them pinned again.
"""

from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta

import pytest

from open_engine import Player, RatingEngine, RatingFormat
from pinned_ledger import (
    CONFIGS,
    D0,
    DBL,
    PIDS,
    digest_of,
    outcome_of,
    replay_pinned,
    snapshot_digest,
)

SUMMARY_DATES: tuple[date | None, ...] = (None, D0 + timedelta(days=50), D0 + timedelta(days=900))
SUMMARY_EXPECTED: dict[str, str] = {
    "cap q0": "15 03afafee42d6d482",
    "cap q1": "15 ddce747daa6462dd",
    "cap q2": "15 ed8b2439b7870ea0",
    "cap q3": "15 53314871b9674fdb",
    "cap q4": "15 417e9906e47b0842",
    "cap q5": "15 0d3613bb987a0c18",
    "cap q6": "15 f11c0865b9a610a5",
    "cap q7": "15 0b0bfd67de1910a7",
    "cap q8": "15 0edef55c84f17ee6",
    "cap q9": "15 f3282729eb77b252",
    "cap zz": "15 31a63d8510f7421c",
    "default q0": "15 db5bc3c20b184057",
    "default q1": "15 855ba3c0e22aca11",
    "default q2": "15 bec65fc6fe8f8359",
    "default q3": "15 75ef8a2fb87119f6",
    "default q4": "15 76c5e409d9a1a115",
    "default q5": "15 cb84d2fa80f33126",
    "default q6": "15 590d35eef0fd4edf",
    "default q7": "15 f5c25ba2ff59304a",
    "default q8": "15 e4febc40f7044fd1",
    "default q9": "15 4dd18b637416949c",
    "default zz": "15 31a63d8510f7421c",
    "nofeed q0": "15 8686fd4906d63aad",
    "nofeed q1": "15 105210d9a40535f6",
    "nofeed q2": "15 b5f1748f7c4594de",
    "nofeed q3": "15 99a0bcd418962923",
    "nofeed q4": "15 c7147a65e4fc2af9",
    "nofeed q5": "15 0a546e3f37363dc4",
    "nofeed q6": "15 d3dd449f660fac25",
    "nofeed q7": "15 e2750ab8129c0360",
    "nofeed q8": "15 efff371c359b9bdc",
    "nofeed q9": "15 6ee0c2e63c98a6ee",
    "nofeed zz": "15 31a63d8510f7421c",
    "strict q0": "15 853427ec5d4c0cb9",
    "strict q1": "15 e106daa1e5b9917d",
    "strict q2": "15 94ffd957b09342b3",
    "strict q3": "15 fd6a8a8595d06615",
    "strict q4": "15 1552d4bdda0baa92",
    "strict q5": "15 62789a11892a8314",
    "strict q6": "15 ce6bf44748b540d8",
    "strict q7": "15 922a42dccbf02004",
    "strict q8": "15 37c1c736109102d3",
    "strict q9": "15 b6915486028ce8d9",
    "strict zz": "15 31a63d8510f7421c",
}


def _summary(engine: RatingEngine, pid: object, fmt: object, as_of: object) -> object:
    """
    player_summary's fields but the config labels.

    config_version changes with a release. params_version and
    parameter_fingerprint (issue #48) were added after these digests were
    recorded, and name the config rather than a rating value.
    """
    fields = dataclasses.asdict(engine.player_summary(pid, fmt, as_of))  # type: ignore[arg-type]
    for name in ("config_version", "params_version", "parameter_fingerprint"):
        fields.pop(name)
    return fields


def _summaries(cfg_name: str) -> dict[str, str]:
    """Per player: a digest of every format's summary at every date, the engine unchanged."""
    engine = replay_pinned(cfg_name)
    before = snapshot_digest(engine)
    out = {}
    for pid in [*PIDS, "zz"]:
        outcomes = [
            outcome_of(lambda p=pid, f=fmt, a=as_of: _summary(engine, p, f, a))  # type: ignore[misc]
            for fmt in RatingFormat
            for as_of in SUMMARY_DATES
        ]
        out[f"{cfg_name} {pid}"] = f"{len(outcomes)} {digest_of(outcomes)}"
    assert snapshot_digest(engine) == before
    return out


@pytest.mark.parametrize("cfg_name", sorted(CONFIGS))
def test_player_summaries_keep_their_values(cfg_name: str) -> None:
    expected = {k: v for k, v in SUMMARY_EXPECTED.items() if k.split(" ")[0] == cfg_name}
    assert _summaries(cfg_name) == expected


SUMMARY_ARGUMENTS: dict[str, tuple[object, object, object]] = {
    "as_of then player": (datetime(2025, 1, 1), "", DBL),
    "as_of subclass": (type("DateSub", (date,), {})(2025, 1, 1), "q0", DBL),
    "player then unknown": (None, 5, DBL),
    "unknown then format": (None, "zz", "doubles"),
    "format": (None, "q0", "doubles"),
    "valid": (None, "q0", DBL),
}
SUMMARY_ARGUMENTS_EXPECTED: dict[str, str] = {
    "as_of subclass": "ReferenceDateError: player_summary as_of must be exactly a date, "
    "not DateSub | ReferenceDateError: player_summary as_of must be "
    "exactly a date, not DateSub",
    "as_of then player": "ReferenceDateError: player_summary as_of must be exactly a "
    "date, not datetime | ReferenceDateError: player_summary as_of "
    "must be exactly a date, not datetime",
    "format": "PlayerError: rating_format must be a RatingFormat, not str | "
    "ReferenceDateError: player_summary needs as_of when the engine has not "
    "been replayed: pass as_of or replay first",
    "player then unknown": "PlayerError: player_id is required | ReferenceDateError: "
    "player_summary needs as_of when the engine has not been "
    "replayed: pass as_of or replay first",
    "unknown then format": "UnknownPlayerError: Unknown player: zz | ReferenceDateError: "
    "player_summary needs as_of when the engine has not been "
    "replayed: pass as_of or replay first",
    "valid": "ok 9e0e7f61675bc239 | ReferenceDateError: player_summary needs as_of when "
    "the engine has not been replayed: pass as_of or replay first",
}


@pytest.mark.parametrize("name", sorted(SUMMARY_ARGUMENTS))
def test_player_summary_checks_keep_their_order(name: str) -> None:
    as_of, pid, fmt = SUMMARY_ARGUMENTS[name]
    replayed = replay_pinned("cap")
    never = RatingEngine(CONFIGS["cap"])
    never.add_player(Player(id="q0"))
    outcomes = [
        outcome_of(lambda e=engine: _summary(e, pid, fmt, as_of))  # type: ignore[misc]
        for engine in (replayed, never)
    ]
    assert " | ".join(outcomes) == SUMMARY_ARGUMENTS_EXPECTED[name]

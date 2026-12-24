"""
Deterministic historical replay and resume from a snapshot.

Reference implementation: outputs are not OPEN ratings, and ratings are
provisional (see "Status" in docs/behavior.md).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date

from ._config import Config, _config_or_default, _config_shape
from ._engine import RatingEngine, _load_snapshot
from ._errors import EvaluationError, LedgerConflictError, ReferenceDateError, SnapshotError
from ._ledger import _ledger, _match_digest
from ._math import _SUMMARY_RATING_PLACES, expected_point_share
from ._model import (
    Match,
    MatchResult,
    MatchUpdate,
    Player,
    PlayerUpdate,
    ReplayInfo,
    _zero_by_format,
)
from ._seeds import _check_seed_date
from ._types import RatingFormat
from ._validation import _is_plain_date, _type_name
from .winprob import calibrate_win_probability, match_win_probability

# ---------------------------------------------------------------------------
# Deterministic historical replay
# ---------------------------------------------------------------------------


def _engine_under(cfg: Config) -> RatingEngine:
    """An empty engine under cfg, already checked and rebuilt: no second rebuild."""
    engine = RatingEngine.__new__(RatingEngine)
    engine._start(cfg)
    return engine


def replay(
    matches: Iterable[Match],
    seed_players: Iterable[Player] = (),
    *,
    cfg: Config | None = None,
    as_of: date,
    from_snapshot: Mapping[str, object] | None = None,
    whole_ledger: bool = False,
) -> RatingEngine:
    """
    Rebuild authoritative ratings from seeds plus the immutable match ledger.

    Same ledger, seeds, config, as_of and engine version always give the same result.

    Args:
        matches: The ledger rows, any iterable, read once into a list.
        seed_players: Seeds that follow the seed rules, dated on or before
            as_of; any iterable, read once.
        cfg: None or exactly a Config with only its fields.
        as_of: The replay date, a plain date.
        from_snapshot: An earlier replay's to_snapshot() output, from this engine version.
        whole_ledger: Exactly a bool. True, with from_snapshot, promises the whole ledger.

    Returns:
        The rebuilt RatingEngine.

    Raises:
        ReferenceDateError: as_of is not a plain date. It is checked first.
        SnapshotError: whole_ledger is not exactly a bool, then is True without
            from_snapshot (both before cfg); later, a malformed snapshot, one
            from another engine version or Config, or a resume the checks refuse.
        ConfigError: cfg is not valid: its type before matches, seed_players,
            and from_snapshot are read; its values after matches and
            seed_players are read and before from_snapshot is.
        InvalidMatchError, InvalidSeedError, PlayerError: a bad row or seed, a
            seed after as_of, or a shared identity, also with a checkpoint player.
        LedgerConflictError: rows with one match_id differ, including, on
            resume, an edited checkpoint row or a later row reusing its id.

    See docs/behavior.md, "Replay and resume".
    """
    return _checked_replay(
        matches,
        seed_players,
        cfg=cfg,
        as_of=as_of,
        from_snapshot=from_snapshot,
        whole_ledger=whole_ledger,
        updates=None,
    )


@dataclass(frozen=True)
class ReplayWithUpdates:
    """
    What replay_with_updates returns: the engine and what each counted match did.

    engine is the RatingEngine replay() rebuilds from the same arguments.
    updates holds a MatchUpdate for each counted update, in ledger order. A
    category match's own update comes before its overall doubles update.

    See docs/behavior.md, "Per-match updates".
    """

    engine: RatingEngine
    updates: tuple[MatchUpdate, ...]


def replay_with_updates(
    matches: Iterable[Match],
    seed_players: Iterable[Player] = (),
    *,
    cfg: Config | None = None,
    as_of: date,
) -> ReplayWithUpdates:
    """
    replay(), also reporting what each counted match did to each player.

    It is always a full replay, never a resume. It can take more time and
    memory than replay(), so use replay() when the updates are not needed.

    Args:
        matches: The ledger rows, as for replay.
        seed_players: The seeds, as for replay.
        cfg: None or exactly a Config with only its fields.
        as_of: The replay date, a plain date.

    Returns:
        A ReplayWithUpdates: the rebuilt RatingEngine and its MatchUpdates.

    Raises:
        ReferenceDateError: as_of is not a plain date. It is checked first.
        ConfigError: cfg is not valid: its type before matches and
            seed_players are read; its values after both are read.
        InvalidMatchError, InvalidSeedError, PlayerError: a bad row or seed, a
            seed after as_of, or a shared identity.
        LedgerConflictError: rows with one match_id differ.

    See docs/behavior.md, "Per-match updates" and "Replay and resume".
    """
    updates: list[MatchUpdate] = []
    engine = _checked_replay(
        matches,
        seed_players,
        cfg=cfg,
        as_of=as_of,
        from_snapshot=None,
        whole_ledger=False,
        updates=updates,
    )
    return ReplayWithUpdates(engine, tuple(updates))


def _checked_replay(
    matches: Iterable[Match],
    seed_players: Iterable[Player],
    *,
    cfg: Config | None,
    as_of: date,
    from_snapshot: Mapping[str, object] | None,
    whole_ledger: bool,
    updates: list[MatchUpdate] | None,
) -> RatingEngine:
    """replay's checks, in the order its docstring gives, then the replay itself."""
    if not _is_plain_date(as_of):
        raise ReferenceDateError(f"replay as_of must be exactly a date, not {_type_name(as_of)}")
    if type(whole_ledger) is not bool:
        raise SnapshotError(f"whole_ledger must be a bool, not {_type_name(whole_ledger)}")
    if whole_ledger and from_snapshot is None:
        raise SnapshotError("whole_ledger needs from_snapshot: it only applies to a resume")
    shape = _config_shape(cfg)
    # Read each caller iterable once, before any row or seed is checked, so
    # a generator cannot change a row between its check and its use.
    rows = list(matches)
    seeds = list(seed_players)
    # The copy is built only now, after matches and seed_players are read:
    # a generator above could rewrite any Config it reaches (issue #122).
    checked = _config_or_default(shape)
    start = None
    if from_snapshot is not None:
        start = _resume_start(from_snapshot, checked, as_of)
    return _replay(
        rows,
        seeds,
        cfg=checked,
        as_of=as_of,
        check_seed_dates=True,
        track=True,
        start=start,
        whole_ledger=whole_ledger,
        updates=updates,
    )


def _resume_start(snapshot: Mapping[str, object], cfg: Config, as_of: date) -> RatingEngine:
    """
    The engine a resumed replay starts from. SnapshotError when it cannot resume.

    cfg is the copy replay already rebuilt, so it is not rebuilt again.
    """
    engine = _engine_under(cfg)
    _load_snapshot(engine, snapshot)
    checkpoint = engine.calculated_as_of
    if checkpoint is None:
        raise SnapshotError("Cannot resume: the snapshot is not from a replay")
    live = sorted(engine.processed_match_ids - set(engine._ledger_digests))
    if live or any(
        state.live_updates_since_replay or state.inherited_live_updates
        for player in engine.players.values()
        for state in player.ratings.values()
    ):
        raise SnapshotError("Cannot resume: the snapshot has live updates since its replay")
    if not engine._resumable:
        raise SnapshotError(
            "Cannot resume: the engine changed after its replay. Take the checkpoint "
            "snapshot right after replay, before any other call on the engine"
        )
    if as_of < checkpoint:
        raise SnapshotError(
            f"Cannot resume: as_of {as_of.isoformat()} is before the checkpoint "
            f"date {checkpoint.isoformat()}"
        )
    return engine


def _replay(
    matches: Iterable[Match],
    seed_players: Iterable[Player],
    *,
    cfg: Config,
    as_of: date,
    check_seed_dates: bool,
    track: bool,
    start: RatingEngine | None = None,
    whole_ledger: bool = False,
    updates: list[MatchUpdate] | None = None,
) -> RatingEngine:
    """
    replay, with the seed date check optional, from a fresh engine or start.

    Scheduled prequential windows replay to dates before a seed captured
    mid-ledger, which is legitimate there (earlier matches are frozen for
    that player), so they skip the check. They also pass track=False: only
    replay records what a checkpoint needs (row digests), since hashing
    every row in every window would slow evaluation for nothing.

    cfg is a checked, rebuilt Config, used as it is. start is a checked
    checkpoint engine (see _resume_start). Every row is
    checked against its digests before any row is recorded, and only rows
    dated after its checkpoint are recorded.

    Given a list as updates, each counted update of a recorded row is
    appended to it. With None, nothing more is computed than the replay needs.
    """
    engine = _engine_under(cfg) if start is None else start
    named_before = frozenset(engine._ledger_player_ids)
    held = engine._held_identities()
    for player in seed_players:
        engine._add_seed(player, held)
        if player.id in named_before:
            raise SnapshotError(
                f"Cannot resume: the seed for {player.id} names a player in rows the "
                "checkpoint considered; a new seed for that player needs a full replay"
            )
        if check_seed_dates:
            _check_seed_date(player, as_of, "as_of")

    rows = _ledger(matches)
    considered = counted = 0
    created = _zero_by_format()
    checkpoint: date | None = None
    if start is not None:
        checkpoint = start.calculated_as_of
        info = start.replay_info
        if checkpoint is None or info is None:
            raise SnapshotError("Cannot resume: the snapshot is not from a replay")
        _check_resume_rows(rows, checkpoint, start._ledger_digests, whole_ledger)
        considered = info.matches_considered
        counted = info.matches_counted
        created.update(info.net_rating_created)

    for match in rows:
        if match.played_on > as_of:
            continue
        if checkpoint is not None and match.played_on <= checkpoint:
            continue
        considered += 1
        if track:
            engine._ledger_digests[match.match_id] = _match_digest(match)
            engine._ledger_player_ids.update(match.team_a + match.team_b)
        if updates is None:
            result, net = engine._record(match, as_of=as_of)
        else:
            result, net = _record_with_updates(engine, match, as_of, updates)
        if result.counted:
            counted += 1
        # Added in ledger order, so a resume continues from the same float.
        for fmt, value in net.items():
            created[fmt] += value

    engine.calculated_as_of = as_of
    engine._resumable = track
    engine.replay_info = ReplayInfo(
        as_of=as_of,
        config_version=engine.cfg.version,
        config_fingerprint=engine.cfg.fingerprint(),
        params_version=engine.cfg.params_version,
        parameter_fingerprint=engine.cfg.parameter_fingerprint(),
        matches_considered=considered,
        matches_counted=counted,
        net_rating_created=created,
    )
    return engine


def _record_with_updates(
    engine: RatingEngine, match: Match, as_of: date, updates: list[MatchUpdate]
) -> tuple[MatchResult, dict[RatingFormat, float]]:
    """
    engine._record, also appending a MatchUpdate for each update that counted.

    The ratings before are read first, in the match's own format and its
    parent format, since recording replaces the states.
    """
    parent = match.rating_format.parent
    formats = (match.rating_format,) if parent is None else (match.rating_format, parent)
    ids = match.team_a + match.team_b
    before = {fmt: {pid: engine._peek_state(pid, fmt).rating for pid in ids} for fmt in formats}
    result, net = engine._record(match, as_of=as_of)
    for update in (result, result.parent):
        if update is not None and update.counted:
            updates.append(_match_update(engine, match, update, before[update.rating_format]))
    return result, net


def _match_update(
    engine: RatingEngine, match: Match, result: MatchResult, before: dict[str, float]
) -> MatchUpdate:
    """The MatchUpdate of one counted result, from the unrounded ratings before it."""
    return MatchUpdate(
        match_id=match.match_id,
        played_on=match.played_on,
        rating_format=result.rating_format,
        expected_a=result.expected_a,
        actual_a=result.actual_a,
        win_probability_a=_win_probability(engine.cfg, match, before),
        team_a=tuple(_player_update(engine, match, result, pid, before) for pid in match.team_a),
        team_b=tuple(_player_update(engine, match, result, pid, before) for pid in match.team_b),
    )


def _player_update(
    engine: RatingEngine, match: Match, result: MatchResult, pid: str, before: dict[str, float]
) -> PlayerUpdate:
    """One player's PlayerUpdate, called right after the match was recorded."""
    rating_format = result.rating_format
    state = engine._peek_state(pid, rating_format)
    _, reliability = engine._shown_reliability(pid, rating_format, state, match.played_on)
    return PlayerUpdate(
        player_id=pid,
        rating_before=round(before[pid], _SUMMARY_RATING_PLACES),
        rating_after=round(state.rating, _SUMMARY_RATING_PLACES),
        delta=result.deltas[pid],
        reliability_after=reliability,
        frozen=pid in result.frozen,
    )


def _win_probability(cfg: Config, match: Match, ratings: dict[str, float]) -> float | None:
    """
    predict_win_probability for a recorded match, from the ratings given, or None.

    The steps are those of RatingEngine.predict_win_probability. The match
    is valid and the share finite, so match_win_probability raises only for
    a win_by it does not model or a chance too large to compute. Only that
    call may give None: any other error is raised.
    """
    scoring = match.game_format.scoring
    share = expected_point_share(
        math.fsum(ratings[pid] for pid in match.team_a) / len(match.team_a),
        math.fsum(ratings[pid] for pid in match.team_b) / len(match.team_b),
        cfg.scale_by_scoring[scoring],
    )
    try:
        raw = match_win_probability(share, match.game_format, match.best_of)
    except EvaluationError:
        return None
    return calibrate_win_probability(raw, cfg.win_calibration_by_scoring[scoring])


def _check_resume_rows(
    rows: list[Match], checkpoint: date, digests: Mapping[str, str], whole_ledger: bool
) -> None:
    """
    Raise unless every row agrees with the checkpoint.

    A row dated on or before the checkpoint date must be a row the
    checkpoint considered, unchanged. A row dated after it must not reuse
    one of those ids. With whole_ledger, every row the checkpoint
    considered must also be among the rows. Conflicts raise
    LedgerConflictError first, then rows not in the checkpoint raise
    SnapshotError, then (with whole_ledger) checkpointed rows missing from
    the ledger raise SnapshotError, each naming every id, sorted.
    """
    conflicts: set[str] = set()
    missing: set[str] = set()
    for match in rows:
        seen = digests.get(match.match_id)
        if match.played_on > checkpoint:
            if seen is not None:
                conflicts.add(match.match_id)
        elif seen is None:
            missing.add(match.match_id)
        elif seen != _match_digest(match):
            conflicts.add(match.match_id)
    if conflicts:
        raise LedgerConflictError(conflicts)
    if missing:
        raise SnapshotError(
            "Cannot resume: rows dated on or before the checkpoint date are not in the "
            "checkpoint: " + ", ".join(sorted(missing))
        )
    if whole_ledger:
        removed = set(digests) - {match.match_id for match in rows}
        if removed:
            raise SnapshotError(
                "Cannot resume: rows the checkpoint considered are missing from the ledger: "
                + ", ".join(sorted(removed))
            )

"""
The rating math and reliability: expected share, RD, K, and their helpers.

Reference implementation: outputs are not OPEN ratings, and ratings are
provisional (see "Status" in docs/behavior.md).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from datetime import date

from ._config import Config
from ._config_rebuild import _require_config
from ._errors import EvaluationError, InvalidMatchError, ReferenceDateError
from ._model import AssumedMatch, Match, Player, RatingState
from ._types import GameFormat, MatchType, ScoringType
from ._validation import _days_before, _is_plain_date, _is_plain_str, _number_broken, _type_name
from .winprob import calibrate_win_probability, match_win_probability

# ---------------------------------------------------------------------------
# Math helpers
# ---------------------------------------------------------------------------

# The rating model, equation by equation, is in docs/model.md.

# expected_point_share clamps (team B rating - team A rating) / scale to
# -12..12, so 10.0**exponent stays finite whatever the rating range and
# scale. At the clamp the expected share is about 1e-12 from 0 or 1. Under
# the default rating range and scales the exponent stays below 2.1 in
# size (6 / 2.9), so the clamp changes nothing there.
_SHARE_EXPONENT_LIMIT = 12.0

# shown_rating returns a rating of _SHOWN_AS_IS_FROM or more as it is, and
# compresses a lower one into the _SHOWN_SPAN above _SHOWN_MINIMUM. The span
# is also the divisor in the exponent, so the slope is 1 where the two parts
# meet. Declared choices (issue #249), not calibrated ones; they change no
# rating or prediction, so they are not Config fields.
_SHOWN_MINIMUM = 2.0
_SHOWN_AS_IS_FROM = 2.5
_SHOWN_SPAN = _SHOWN_AS_IS_FROM - _SHOWN_MINIMUM

# Reliability blends certainty (from RD) with partner and opponent variety:
# 100 * certainty * (base + variety_weight * variety). A player with no
# variety keeps 60 percent of their certainty, and full variety gives all
# of it. Declared choices, not calibrated ones; they change no rating.
_RELIABILITY_BASE_WEIGHT = 0.60
_RELIABILITY_VARIETY_WEIGHT = 0.40

# _apply_update marks a player clamped when the rating range cut their change:
# the applied rating differs from the unclamped one (old rating + raw
# delta) by more than this. An unclamped rating equals that sum exactly,
# so only a clamp can differ. A clamp that cuts off 1e-12 or less is not
# listed in clamped: that is far below the 5 places a delta is reported to.
_CLAMP_TOLERANCE = 1e-12

# Decimal places of reported numbers. Ratings and states keep full
# precision; only the reported values are rounded.
# MatchResult deltas, expected_a, actual_a, surprise, effective_weight,
# and imbalance, and the evaluation pairs that mirror them (_scored_pairs).
_RESULT_PLACES = 5
# _apply_update also marks a player clamped when float rounding of the new
# rating dropped at least this much of their change: the applied change
# (new rating minus old rating) differs from the raw delta by half a unit
# in the last reported place, so the loss can show in deltas and imbalance
# (issue #129). A smaller loss is ordinary rounding and is not listed: an
# absolute tolerance near 1e-12 would list some players at any rating of
# 2**14 or more in magnitude.
_VISIBLE_LOSS = 0.5 * 10**-_RESULT_PLACES
# PlayerSummary.rating, and PlayerUpdate.rating_before and rating_after.
_SUMMARY_RATING_PLACES = 3
# PlayerSummary.rd.
_SUMMARY_RD_PLACES = 4
# Reliability on the 0 to 100 scale: reliability(), the connectivity cap
# and the verified-match cap as displayed, and so PlayerSummary.reliability
# and PlayerUpdate.reliability_after, and PlayerSummary.imported_reliability.
_RELIABILITY_PLACES = 1
# One unit in the last displayed reliability place, used to show the
# connectivity cap rounded down and the verified-match cap below the
# established threshold.
_RELIABILITY_STEP = 0.1

# The match RatingEngine.reliability_path assumes: league, best of 3 that
# went to three games, to 11 when the config accepts a game to 11. Issue #197
# sets it, so that every app states the same assumption. It is a declared
# choice, not a calibrated one, and it changes no rating.
_ASSUMED_MATCH_TYPE = MatchType.LEAGUE
_ASSUMED_BEST_OF = 3
_ASSUMED_GAMES = 3
_ASSUMED_POINTS_TO = 11
# The most assumed matches reliability_path counts. A config with a tiny
# rd_shrink_per_match could need far more, and one of zero may never get
# there. A larger count would not help a player.
_PATH_MATCH_LIMIT = 1000


def expected_point_share(team_a_rating: float, team_b_rating: float, scale: float) -> float:
    """
    Expected fraction of total points won by team A.

    1 / (1 + 10**((team_b_rating - team_a_rating) / scale)), with the
    exponent clamped to -12..12. See docs/model.md.

    Args:
        team_a_rating: Team A's rating.
        team_b_rating: Team B's rating.
        scale: The rating scale in the formula above.

    Returns:
        Team A's expected share of points.

    Raises:
        EvaluationError: unless each argument is exactly an int or a float
            (not a bool or a subclass) that is finite as a float; then when
            scale is 0 or less; then when the rating difference divided by
            scale is too large to compute.
    """
    for name, value in (
        ("team_a_rating", team_a_rating),
        ("team_b_rating", team_b_rating),
        ("scale", scale),
    ):
        problem = _number_broken(name, value)
        if problem is not None:
            raise EvaluationError(problem)
    if scale <= 0:
        raise EvaluationError("scale must be greater than 0")
    try:
        exponent = (team_b_rating - team_a_rating) / scale
    except OverflowError:
        raise EvaluationError("the rating difference is too large to compute a share") from None
    exponent = max(-_SHARE_EXPONENT_LIMIT, min(_SHARE_EXPONENT_LIMIT, exponent))
    return 1.0 / (1.0 + float(10.0**exponent))


def shown_rating(rating: float) -> float:
    """
    The rating to show a player for a real rating, never below 2.0.

    A rating of 2.5 or more is shown as it is. A lower one is shown as
    2.0 + 0.5 * exp((rating - 2.5) / 0.5), which stays from 2.0 to 2.5. A
    lower rating is never shown above a higher one, but two very close or
    very low ratings can be shown as the same number.

    It is for display only: predictions and rating updates use the real
    rating. It is meant for a parameter set whose min_rating is below 2.0.
    See "The shown rating" in docs/model.md.

    Args:
        rating: The real rating.

    Returns:
        The shown rating, as a float.

    Raises:
        EvaluationError: unless rating is exactly an int or a float (not a
            bool or a subclass) that is finite as a float.
    """
    problem = _number_broken("rating", rating)
    if problem is not None:
        raise EvaluationError(problem)
    real = float(rating)
    if real >= _SHOWN_AS_IS_FROM:
        return real
    # Division and exp of a very low rating give -inf and then 0.0, not an error.
    return _SHOWN_MINIMUM + _SHOWN_SPAN * math.exp((real - _SHOWN_AS_IS_FROM) / _SHOWN_SPAN)


def _share_from_ratings(
    ratings_a: Sequence[float], ratings_b: Sequence[float], scoring: ScoringType, cfg: Config
) -> float:
    """expected_point_share from each player's rating: a team's rating is the mean of its own."""
    return expected_point_share(
        math.fsum(ratings_a) / len(ratings_a),
        math.fsum(ratings_b) / len(ratings_b),
        cfg.scale_by_scoring[scoring],
    )


def _win_probabilities(
    share: float, game_format: GameFormat, best_of: int, cfg: Config, *, nan_if_unmodeled: bool
) -> tuple[float, float]:
    """
    Team A's raw and calibrated chance to win the match, from its expected point share.

    For a valid format and best_of and a finite share, match_win_probability
    raises EvaluationError only for a win_by it does not model or a chance
    too large to compute. With nan_if_unmodeled, both chances are then NaN.
    Only that call may give NaN: any other error is raised.
    """
    try:
        raw = match_win_probability(share, game_format, best_of)
    except EvaluationError:
        if not nan_if_unmodeled:
            raise
        return math.nan, math.nan
    return raw, calibrate_win_probability(raw, cfg.win_calibration_by_scoring[game_format.scoring])


def inflated_rd(state: RatingState, on: date, cfg: Config) -> float:
    """
    RD after inactivity since rd_as_of. The rating itself does not drift.

    sqrt(rd**2 + rd_growth_per_day**2 * days), at most rd_max. With no
    rd_as_of, or on or before it, the stored rd. See docs/model.md.
    """
    if state.rd_as_of is None or on <= state.rd_as_of:
        return state.rd
    days = (on - state.rd_as_of).days
    return min(cfg.rd_max, math.sqrt(state.rd**2 + (cfg.rd_growth_per_day**2) * days))


def player_k(state: RatingState, cfg: Config) -> float:
    """
    The player's K, linear in RD from k_min at rd_min to k_max at rd_max.

    The RD position is clamped to 0..1. _apply_update passes a state whose RD
    is already inflated for inactivity. See docs/model.md.
    """
    fraction = (state.rd - cfg.rd_min) / (cfg.rd_max - cfg.rd_min)
    fraction = max(0.0, min(1.0, fraction))
    return cfg.k_min + (cfg.k_max - cfg.k_min) * fraction


def information_multiplier(match: Match, cfg: Config) -> float:
    """
    How much evidence a match carries for its game length and game count.

    game_length_weights[points_to] * (1 + game_count_bonus * (games - 1)),
    at most max_information_multiplier. See docs/model.md.
    """
    return _information(match.game_format.points_to, len(match.games), cfg)


def _information(points_to: int, games: int, cfg: Config) -> float:
    """information_multiplier for a game length and a number of games."""
    length = cfg.game_length_weights[points_to]
    count = 1.0 + cfg.game_count_bonus * (games - 1)
    return min(cfg.max_information_multiplier, length * count)


def _shrunk_rd(rd: float, effective_weight: float, cfg: Config) -> float:
    """RD after one counted match, from the RD already grown for inactivity."""
    return max(cfg.rd_min, rd * (1.0 - cfg.rd_shrink_per_match * effective_weight))


def _actual_point_share(match: Match, cfg: Config) -> tuple[float, bool]:
    """
    Team A's match performance, and whether team A won.

    (1 - win_weight) * point_share + win_weight * (1 if A won else 0),
    where point_share is team A's share of all points across the games and
    A won when it took more games. See docs/model.md.
    """
    points_a = sum(a for a, _ in match.games)
    points_b = sum(b for _, b in match.games)
    total = points_a + points_b
    if total <= 0:
        raise InvalidMatchError("Match must contain at least one point")
    games_a = sum(a > b for a, b in match.games)
    games_b = len(match.games) - games_a
    a_won = games_a > games_b
    point_share = points_a / total
    actual = (1.0 - cfg.win_weight) * point_share + cfg.win_weight * float(a_won)
    return actual, a_won


def _in_window(interactions: dict[str, date], on: date, window_days: int) -> set[str]:
    """The ids last seen on or after window_days before `on`."""
    cutoff = _days_before(on, window_days)
    return {other for other, last_seen in interactions.items() if last_seen >= cutoff}


def _variety_count(state: RatingState, on: date, cfg: Config) -> int:
    """Partners plus opponents in the diversity window; a player who was both counts twice."""
    return len(_in_window(state.partners, on, cfg.diversity_window_days)) + len(
        _in_window(state.opponents, on, cfg.diversity_window_days)
    )


def _latest(current: date | None, on: date) -> date:
    """The later of a stored date and a match date, so a date never moves back."""
    return on if current is None else max(current, on)


def _is_late(state: RatingState, on: date) -> bool:
    """
    True when a match on `on` is dated before what the state already reflects.

    That is its last match, or its rd_as_of when that is not just the
    imported capture date: a category rating copied from overall doubles
    keeps the doubles rd_as_of but has no last_played.
    """
    if state.last_played is not None and on < state.last_played:
        return True
    return (
        state.rd_as_of is not None
        and state.rd_as_of != state.initial_source_date
        and on < state.rd_as_of
    )


def _seen(interactions: dict[str, date], ids: Iterable[str], on: date) -> None:
    """Record each id as seen on `on`, keeping a later date already stored."""
    for other in ids:
        interactions[other] = _latest(interactions.get(other), on)


def _check_reliability_state(state: object) -> None:
    """Raise EvaluationError unless state and the fields reliability reads have exact types."""
    if type(state) is not RatingState:
        raise EvaluationError(f"state must be a RatingState, not {_type_name(state)}")
    problem = _number_broken("rd", state.rd)
    if problem is not None:
        raise EvaluationError(problem)
    if state.rd_as_of is not None and not _is_plain_date(state.rd_as_of):
        raise EvaluationError(f"rd_as_of must be a date or None, not {_type_name(state.rd_as_of)}")
    for name, seen in (("partners", state.partners), ("opponents", state.opponents)):
        if type(seen) is not dict:
            raise EvaluationError(f"{name} must be a dict, not {_type_name(seen)}")
        if not all(_is_plain_str(key) and _is_plain_date(on) for key, on in seen.items()):
            raise EvaluationError(f"{name} must map str ids to dates")


def reliability(state: RatingState, cfg: Config, as_of: date) -> float:
    """
    OPEN-earned reliability (0-100). Never a conversion of an external score.

    Combines rating certainty (from RD, inflated for inactivity) with rolling
    partner/opponent variety. See docs/model.md for the equation.

    Args:
        state: Exactly a RatingState.
        cfg: Exactly a Config with only its fields. It is rebuilt from its
            field values.
        as_of: The date inactivity and variety are measured at, exactly a date.

    Returns:
        The reliability, from 0 to 100.

    Raises:
        EvaluationError: state is not exactly a RatingState whose rd is
            exactly an int or float that is finite as a float, rd_as_of None
            or exactly a date, and partners and opponents exactly dicts with
            exactly str keys and exactly date values; or its rd is too large
            to inflate for inactivity.
        ConfigError: cfg is not valid.
        ReferenceDateError: as_of is not exactly a date.

    See docs/behavior.md, "Input types".
    """
    _check_reliability_state(state)
    return _reliability(state, _require_config(cfg), as_of)


def _reliability(state: RatingState, cfg: Config, as_of: date) -> float:
    """
    reliability under a checked Config, with the same state and as_of checks.

    The engine's own callers (player_summary) pass self.cfg, the copy
    already rebuilt, so it is not rebuilt on every call.
    """
    _check_reliability_state(state)
    if not _is_plain_date(as_of):
        raise ReferenceDateError(f"reliability as_of must be a date, not {_type_name(as_of)}")
    try:
        rd = inflated_rd(state, as_of, cfg)
    except OverflowError:
        raise EvaluationError("rd is too large to compute reliability") from None
    return _reliability_from(rd, _variety_count(state, as_of, cfg), cfg)


def _reliability_from(rd: float, variety_count: int, cfg: Config) -> float:
    """Reliability from RD at the reference date and _variety_count. See docs/model.md."""
    certainty = 1.0 - (rd - cfg.rd_min) / (cfg.rd_max - cfg.rd_min)
    variety = min(1.0, variety_count / cfg.diversity_target)
    score = 100.0 * certainty * (_RELIABILITY_BASE_WEIGHT + _RELIABILITY_VARIETY_WEIGHT * variety)
    return round(max(0.0, min(100.0, score)), _RELIABILITY_PLACES)


def _shown_below(limit: float) -> float:
    """
    The largest 1-place reliability strictly below limit, and never below 0.0.

    player_summary shows reliability at most this value, below
    Config.established_reliability_threshold, until a state has
    established_min_verified_matches verified matches (issue #164). For a
    limit of 0.0 no value is below it, so it gives 0.0.
    """
    shown = round(float(limit), _RELIABILITY_PLACES)
    if shown >= limit:
        shown = round(shown - _RELIABILITY_STEP, _RELIABILITY_PLACES)
    return max(0.0, shown)


def _verified_capped(earned: float, verified_matches: int, cfg: Config) -> float:
    """
    earned with the verified match cap applied.

    Below the verified minimum, reliability stays below the established
    threshold (issue #164).
    """
    if verified_matches < cfg.established_min_verified_matches:
        return min(earned, _shown_below(cfg.established_reliability_threshold))
    return earned


def _assumed_match(on: date, cfg: Config) -> tuple[AssumedMatch, float]:
    """
    The match reliability_path assumes on a date, and its unrounded weight.

    points_to is 11 when cfg accepts a game to 11 in either scoring type,
    else the shortest length it accepts. A config that accepts no game
    format gives 11 and a weight of 0.0.
    """
    lengths = {points for _, points in cfg.allowed_game_formats}
    points_to = _ASSUMED_POINTS_TO
    weight = 0.0
    if lengths:
        if points_to not in lengths:
            points_to = min(lengths)
        # _compute's product, with the repeat factor of a match that is not
        # self-reported.
        information = _information(points_to, _ASSUMED_GAMES, cfg)
        weight = cfg.match_weights[_ASSUMED_MATCH_TYPE] * 1.0 * information
    assumed = AssumedMatch(
        match_type=_ASSUMED_MATCH_TYPE,
        best_of=_ASSUMED_BEST_OF,
        games_played=_ASSUMED_GAMES,
        points_to=points_to,
        effective_weight=round(weight, _RESULT_PLACES),
        played_on=on,
    )
    return assumed, weight


def _missing_contacts(state: RatingState, on: date, team_size: int, cfg: Config) -> int:
    """
    The fewest new contacts one match can add to the state's variety on a date.

    A match has team_size - 1 partner places and team_size opponent places,
    filled by different people. A place adds nothing when a partner in the
    window fills a partner place, or an opponent in the window an opponent
    place. The min is the most places such people can fill at once.
    """
    partners = _in_window(state.partners, on, cfg.diversity_window_days)
    opponents = _in_window(state.opponents, on, cfg.diversity_window_days)
    places = 2 * team_size - 1
    return places - min(
        places,
        len(partners) + team_size,
        len(opponents) + team_size - 1,
        len(partners | opponents),
    )


def _matches_to_reach(
    target: float,
    state: RatingState,
    on: date,
    effective_weight: float,
    first_contacts: int,
    later_contacts: int,
    cfg: Config,
) -> int | None:
    """
    The fewest matches on a date after which reliability is at least target, or None.

    It steps the state as _apply_update does for a player who is not frozen:
    RD grown to the date, then for each match one RD shrink, one more
    verified match, and the new contacts (first_contacts for the first
    match, later_contacts for each later one).
    Reliability has the verified match cap and not the connectivity cap.
    None means that no count up to _PATH_MATCH_LIMIT reaches the target. A
    config that accepts no game format counts no match.
    """
    rd = inflated_rd(state, on, cfg)
    contacts = _variety_count(state, on, cfg)
    limit = _PATH_MATCH_LIMIT if cfg.allowed_game_formats else 0
    for count in range(limit + 1):
        earned = _reliability_from(rd, contacts, cfg)
        if _verified_capped(earned, state.verified_matches_played + count, cfg) >= target:
            return count
        rd = _shrunk_rd(rd, effective_weight, cfg)
        contacts += first_contacts if count == 0 else later_contacts
    return None


def _clone_state(state: RatingState) -> RatingState:
    """
    A copy of state with its own partners and opponents dicts.

    It names every field, which is faster than dataclasses.replace. A new
    RatingState field goes here too: test_clone_state_copies_every_field
    fails until it does.
    """
    return RatingState(
        rating=state.rating,
        rd=state.rd,
        matches_played=state.matches_played,
        last_played=state.last_played,
        rd_as_of=state.rd_as_of,
        initial_rating=state.initial_rating,
        initial_source=state.initial_source,
        initial_source_date=state.initial_source_date,
        initial_source_reliability=state.initial_source_reliability,
        initial_external_player_id=state.initial_external_player_id,
        initial_evidence_reference=state.initial_evidence_reference,
        live_updates_since_replay=state.live_updates_since_replay,
        partners=dict(state.partners),
        opponents=dict(state.opponents),
        inherited_live_updates=state.inherited_live_updates,
        verified_matches_played=state.verified_matches_played,
    )


def clone_player(player: Player) -> Player:
    """A copy of player with its own ratings, states, and external_ids."""
    return Player(
        id=player.id,
        ratings={fmt: _clone_state(state) for fmt, state in player.ratings.items()},
        external_ids=dict(player.external_ids),
        account_user_id=player.account_user_id,
    )

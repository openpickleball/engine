# Plan: Report per-match results from a Replay (issue #191)

Risk tier: High. It adds to the public API, which the stability promise covers from the next release on, and it runs inside the replay, which hard rule 7 names as security-sensitive.

Domain skills: superpowers:test-driven-development: invoke. humanizer: invoke for the docs. django, django-ninja-api, django-allauth, django-celery, python-fastapi, react, react-native, frontend-design, dataviz, claude-api, brevo: not applicable, because this is a standard library Python package with no service or UI.

## Scope

The issue began as peak ratings. The comments of 2026-11-30, 2026-12-19, 2026-12-20, and 2026-12-23 widened it to per-match values that the backend reduces to peaks, performance, rating changes, upsets, and opponent strength. The engine does not compute peaks or windows.

## Design

A new function, `replay_with_updates`, beside `replay`:

```python
def replay_with_updates(
    matches: Iterable[Match],
    seed_players: Iterable[Player] = (),
    *,
    cfg: Config | None = None,
    as_of: date,
) -> ReplayWithUpdates
```

Three new frozen dataclasses, two in `_model.py` and one in `_replay.py`:

- `ReplayWithUpdates`: `engine: RatingEngine`, `updates: tuple[MatchUpdate, ...]`. Because `_model.py` cannot import `_engine.py`, this one is defined in `_replay.py`.
- `MatchUpdate`, one for each counted update: `match_id`, `played_on`, `rating_format`, `expected_a`, `actual_a`, `win_probability_a: float | None`, `team_a: tuple[PlayerUpdate, ...]`, `team_b: tuple[PlayerUpdate, ...]`. Players keep the match's team order.
- `PlayerUpdate`: `player_id`, `rating_before`, `rating_after`, `delta`, `reliability_after`, `frozen`.

Rules:

- **One entry per rating format updated.** A counted mixed, men's, or women's match gives its own entry, then one for overall doubles when that update counted. A match that does not count gives none. Updates are in ledger order.
- **Same values as a live update.** `expected_a`, `actual_a`, and `delta` are copied from the `MatchResult`, so they equal what `record` reports from the same engine state.
- **Ratings** are rounded to 3 places, like `PlayerSummary.rating`. `delta` keeps the 5 places of `MatchResult.deltas`, so before plus delta can differ from after by rounding.
- **`reliability_after`** is what `player_summary` shows for that player and format right after the match, at `played_on`, with both display caps. Raw `reliability()` can be above the displayed value, so a peak could show a reliability the player never saw.
- **`win_probability_a`** is the calibrated chance that team A wins, from the ratings before the match. It is None when the engine does not model one (a `win_by` other than 1 or 2) or it is too large to compute. A counted match must never make the replay fail because of it.
- **Full replays only.** There is no `from_snapshot`: a resume records only later rows, so its updates would not cover the ledger, and a void needs a full replay anyway. It can be added later as an optional parameter without a breaking change.

Not chosen:

- An option on `replay()`: its return type would depend on an argument.
- A callback: caller code would run in the middle of a replay and could change engine state.
- Storing updates on the engine: they would become engine state, and need a snapshot version bump.
- New fields on `MatchResult`: every live update would pay for reliability.

`replay()` and `record()` keep their behavior, output, and signatures. No `Config` field, fingerprint, or snapshot changes.

## Acceptance criteria

1. `replay_with_updates` returns an engine equal to `replay()`'s for the same input (same `to_snapshot()`), and one `MatchUpdate` per counted update, in ledger order, whatever order the rows arrive in.
2. For each update, `expected_a`, `actual_a`, and every delta equal the `MatchResult` (or its `parent`) that live recording gives for the same ledger in ledger order.
3. `rating_before`, `rating_after`, and `reliability_after` equal `player_summary` just before and just after the match, at `played_on`, including with `connectivity_reliability_cap` set and below the verified minimum.
4. `win_probability_a` equals `predict_win_probability` just before the match, for both formats of a category match, and is None for `win_by=3` and for a `best_of` too large to compute, without raising.
5. A category match gives its own entry and the overall doubles entry. When the overall doubles update is rejected, only its own entry appears. A match that does not count gives none.
6. Voiding a match that set a player's highest rating and replaying can lower the highest `rating_after`. A test shows a ledger where it does. It need not: at the rating ceiling, or when the peak followed a loss, the highest rating can stay or rise.
7. A frozen player is marked `frozen`, with delta 0.0 and the same rating before and after.
8. It checks its arguments in `replay()`'s order and raises the same errors. A bad row raises as in `replay()`.
9. `replay()`, `record()`, and `player_summary()` give the same output as before; the existing suite passes with no test edited except the ones that list the public API.
10. The new names are in `__all__`, the README's "Public API" section, `tests/api_surface.txt`, and the changelog, each with a docstring.

## Files that change

- `src/open_engine/_model.py`: `PlayerUpdate`, `MatchUpdate`.
- `src/open_engine/_engine.py`: move `player_summary`'s reliability steps (the connectivity cap and the verified minimum cap) into one private helper that both callers use. The collector measures connectivity only when `connectivity_reliability_cap` is set.
- `src/open_engine/_replay.py`: `ReplayWithUpdates`, `replay_with_updates`, and an optional private `updates` list on `_replay`. When it is None, the loop does what it does today.
- `src/open_engine/engine.py`, `src/open_engine/__init__.py`: exports.
- `src/open_engine/_errors.py`, `src/open_engine/_math.py`: a docstring and comments that name the public calls and fields a rule covers.
- `src/open_engine/winprob.py`: `_capped` visits only live scores (see "A very large cap" under Risks), with `tests/test_winprob_large_cap.py`.
- `tests/test_replay_with_updates.py` (new), `tests/test_api.py` (its list of public names), `tests/api_surface.txt` (regenerated), and any test that lists public classes or functions by hand.
- `README.md`, `CHANGELOG.md`, `docs/behavior.md` (a "Per-match updates" section after "Replay and resume", and a backend requirement), `docs/model.md` (a list of calls that names `replay`), `CLAUDE.md` (the `_replay.py` line).

## Order of work

1. Move the reliability steps into the helper. The existing suite proves nothing changed. Commit.
2. Write the failing tests for criteria 1 to 8, then the dataclasses, the collector, and the function. Commit.
3. Exports, API surface, README, behavior notes, changelog. Commit.

The collector reads each player's rating with `_peek_state` before `_record`, for the match's format and its parent, then builds the entries from the returned `MatchResult` when it counted. The chance to win uses the unrounded expected share from those ratings, the same steps as `predict_win_probability`. All sums use `math.fsum`.

## Risks

- **Slower and larger.** Reliability costs about 70 microseconds per player and format, against about 120 microseconds per match for the replay itself, so the first estimate was several times as long as `replay()`. Measured, it takes about 1.5 times as long (25,000 matches among 1,500 players under `v1`). Setting `connectivity_reliability_cap` adds a network build per update (about 120 ms for 1,500 players); neither `Config()` nor `v1` sets it. The live drive measures time and memory at 25,000 matches, and the docs say it can cost more. `replay()` is unaffected.
- **A very large cap.** Found while implementing. A match can count with any valid `GameFormat.cap`, however large, and `_capped` looped over every score up to the cap, so its time grew with the square of the cap (0.3 s at 3,000, minutes at 100,000 by that rate). One such row could stall `replay_with_updates`. The loop now stops once no unfinished score has a chance above 0, which for a point chance from 0 to 1 comes soon after `points_to`. The returned floats are the same. Two slow cases remain: a point chance outside 0 to 1 with a very large cap, which only a direct call to the win probability functions can pass, and a capped format with a very large `points_to`, where the time grows with its square (about 2 s at 2,000). A match in such a format counts only when the config allows that `points_to`, so the behavior notes name it.
- **A stale connectivity cache.** The cache is cleared by `_changed`. A test with the cap set covers it.
- **Privacy.** A mixed, men's, or women's entry can reveal a gender division, and ratings before a match reveal the ratings of the others in it. The behavior notes tell the backend to show the overall doubles entry.
- **The name is permanent** once released. Everything returned is a dataclass, so fields can be added at the end.

## Proof

- Criteria 1 to 8: `tests/test_replay_with_updates.py`, on synthetic ledgers with singles, doubles, and category matches, under `Config()` and `v1`.
- Criterion 9: the full suite. Criterion 10: `test_api_surface.py`, `test_readme.py`, `test_docstrings.py`.
- Live drive: a script that replays a made-up ledger with the built package, prints one player's updates and peak, voids the peak match, and replays; then the failure paths (`win_by=3`, a huge `best_of`, a bad row), and time and memory at 25,000 matches.

Measured on the default branch (1448b78, 2026-12-23), with a 400-match synthetic ledger under `v1`:

- Live recording in ledger order and recording with `as_of` give equal `MatchResult`s: 400 of 400, 133 with a parent.
- `predict_point_share` before a match, rounded to 5 places, equals `expected_a`, for the match's format and its parent: 400 of 400.
- A singles match with `win_by=3`, and one with `best_of=3001`, each count in a replay, while `predict_win_probability` raises `EvaluationError` for both.
- `replay()` of 8,000 matches among 1,500 players: 0.97 s.
- The full gate passes: 6,512 tests.

## Not in this change

The release and the backend's pin bump. Several backend issues stay blocked until a release has this.

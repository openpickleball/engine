# Plan: Test that prediction methods reject a blank or non-str player id (issue #182)

Risk tier: Low. Two tests of checks that already exist. Nothing that ships changes. Plans within the issue's scope were pre-approved for this run through the launching session's brief, and Low risk needs no approval.

Domain skills: none apply (no Django, UI, API, data, authentication, payments, or email code).

## Acceptance criteria

1. `tests/test_api.py` has a parametrized test, next to `test_prediction_methods_validate_teams`, with team A's second id as `""`, `"   "`, `3`, and `None`, a bad id in team B, and an id on both teams. Each case runs both `predict_point_share` and `predict_win_probability`.
2. Each case asserts `InvalidMatchError` and its message with `pytest.raises(..., match=...)`.
3. `tests/test_reliability_path.py` has a test with an imported player, a config that accepts no game format, and a target above the player's reliability. It expects `None` for both counts (the comment on #182).
4. In a scratch copy, removing the check a test covers makes that test fail: the player id check, the repeated id check, and the `allowed_game_formats` guard in `_matches_to_reach`, each removed on its own.
5. No file in `src/` changes, and there is no changelog entry.
6. `ruff check .`, `ruff format --check .`, `mypy src`, and `pytest -n auto` pass.

## Files that change

- `tests/test_api.py`: one parametrized test, and no new import.
- `tests/test_reliability_path.py`: one test after `test_a_config_that_accepts_no_game_format_counts_no_match`.

`CLAUDE.md` is not changed here. Its edit for the carry-over rule (proposed in #214) is left to the maintainer to apply or approve directly, since this run may not edit that file on another session's word.

## Order of work

1. In `tests/test_api.py`, after `test_prediction_methods_validate_teams`, add `test_prediction_methods_reject_bad_player_ids(team_a, team_b, message)`. Its rows, with a readable id each:

   | team_a | team_b | message |
   | --- | --- | --- |
   | `("a", "")` | `("c", "d")` | `Player ids must be non-empty strings` |
   | `("a", "   ")` | `("c", "d")` | same |
   | `("a", 3)` | `("c", "d")` | same |
   | `("a", None)` | `("c", "d")` | same |
   | `("a", "b")` | `("c", "")` | same |
   | `("a", "b")` | `("a", "d")` | `cannot appear more than once` |

   The body calls each method on a new `RatingEngine()` in its own `pytest.raises(open_engine.InvalidMatchError, match=message)`: `predict_point_share(team_a, team_b, D)`, then `predict_win_probability(team_a, team_b, D, GameFormat(ScoringType.SIDE_OUT, 11))`.
2. In `tests/test_reliability_path.py`, add `test_an_import_under_a_config_that_accepts_no_game_format_counts_no_match`. Use the config of the test above it, `replay([], cfg=cfg, as_of=ON)`, then `seed_external_rating("p", D, ExternalRatingSnapshot("ext", 4.0, ON, 95.0))`. Assert that `player_summary("p", D).reliability` is below 40, then that `counts(engine.reliability_path("p", D, target=40)) == (None, None)`.
3. Commit the tests, run the removed-check runs under "Proof", and run the full gate.

The tests pass as soon as they are added, because the engine is already correct. The removed-check runs take the place of a red test.

## Risks

- A test could pass for the wrong reason. The `match` patterns, the reliability assertion, and the removed-check runs guard against that.

## Proof

- The new tests cover criteria 1 to 3. For 4, copy `src/`, `tests/`, and `pyproject.toml` (plus any file the tests read) to a scratch directory, remove one check at a time there, and run the two test files with `PYTHONPATH` on the copy's `src`. Confirm `open_engine.__file__` is the copy.
- `git diff --stat origin/main` covers 5, and the gate covers 6.
- No live drive: the gate and the removed-check runs cover the whole change.

Measured on `origin/main` (9d4cdbb) with a script that made these calls, then with all three checks removed in a scratch copy:

| Input | `origin/main` | Checks removed |
| --- | --- | --- |
| each of the six rows, both methods | `InvalidMatchError` with the row's message | 0.5, no error |
| imported player at reliability 32.6, target 40 | `(None, None)` | `(2, None)` |
| imported player, default target 60 | `(None, None)` | `(None, None)`, so it would not catch the removal |

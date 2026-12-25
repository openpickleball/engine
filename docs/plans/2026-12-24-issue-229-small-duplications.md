# Plan: Clean up small duplications, a docstring, and two test gaps (issue #229)

Risk tier: Medium. It starts at Low and rises one tier because it touches five source files. Unit tests cover all of it. No result, error, signature, field, `Config` value, fingerprint, digest, or snapshot changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development for the two test gaps.

## Acceptance criteria

The baseline is 2f483be (see the comment on the issue). No later merge changed a result, so the comparison is with `main` at dd47a9f.

- Each item of the issue is done or has a note that says why not.
- Fits, predictions, and per-match updates are bit-identical to dd47a9f, with no tolerance. Errors keep their class, message, and order.
- Each new test fails when its value changes as the issue describes.
- The opening line of `tests/test_evaluation_unmodeled_rows.py` is narrowed, as a comment on the issue asks.
- Nothing gets slower, except about 1% on `predict_win_probability` alone, which is accepted.

## Design

**One search.** `_scale_search` becomes `_search(loss, low, high, tolerance)` in `_evaluation.py`, where `loss` takes a number and gives its loss. `fit_scale` passes `lambda scale: run(scale)[1]` and `fit_win_calibration` passes `brier`. The body stays as it is, so the order of the calls and every float operation stay too. The copy in `fit_win_calibration` goes away.

**One win probability.** Two private functions in `_math.py`, which every caller already imports and which may import `winprob.py`:

- `_share_from_ratings(ratings_a, ratings_b, scoring, cfg)`: `expected_point_share` of the two team means. `RatingEngine.predict_point_share` and `_replay._win_probability` call it.
- `_win_probabilities(share, game_format, best_of, cfg, *, nan_if_unmodeled)`: the raw and the calibrated chance. `RatingEngine.predict_win_probability`, `_replay._win_probability`, and `_evaluation._prediction` call it.

The issue asks for one function from ratings to both chances. There are two because `_prediction` starts from a share that was read before the match moved the ratings, and `predict_win_probability` gets its share from `predict_point_share`, which checks the teams.

The three callers differ in one thing: with no modeled chance, the engine method raises, replay gives None, and evaluation gives NaN. `nan_if_unmodeled` says which. It lives inside the shared function so that the `try` stays around `match_win_probability` alone. If each caller had its own `try` around the shared function, it would also hide an error from the calibration. Replay turns NaN into None. `calibrate_win_probability` never returns NaN for a finite exponent, so NaN there means only that no chance is modeled.

`_compute` keeps its own two means, since it needs them for the rating gap rules too.

**Small items.**

- `_has_dated_baseline` is inlined as `_baseline_date(...) is None` at its one call, and the docstring that names it names `_baseline_date`.
- The `predict_win_probability` docstring lists all three causes of `EvaluationError`, and when each is checked: `best_of` before the teams, `win_by` and a chance too large to compute after every other check.
- `_prequential` lists its inputs again: done in #239. No work here. The pull request says so.

## Files that change

- `src/open_engine/_math.py`, `_engine.py`, `_replay.py`, `_evaluation.py`, `_snapshot.py`: as above.
- `tests/test_reliability_path.py`: the two new tests.
- `tests/test_evaluation_unmodeled_rows.py`: the docstring, and the monkeypatch target, which moves to `open_engine._math`.
- `tests/test_replay_with_updates.py`: `test_another_error_from_the_chance_is_not_hidden` patches `open_engine._math`, and runs for all three callers.
- `docs/model.md`: "Scale fit" names `_scale_search`. It becomes `_search`, and "Win calibration fit" names it too.
- `CHANGELOG.md`: one "Fixed" line for the docstring.
- This plan.

Older plans that name `_scale_search` or `_has_dated_baseline` are records and stay as they are.

## Order of work

1. The two new count tests. Both pass on the unchanged code, since they pin what it does today. Show that each fails with its mutation, then revert the mutation.
2. The refactor, with the two monkeypatch targets and the test for all three callers.
3. The docstrings, `docs/model.md`, and the changelog.
4. The gate on Python 3.11, 3.12, and 3.13, the comparison, and the timings.

## Risks

- A float operation or a call in another order would change a fit. The comparison records every value that each search tries, in order.
- A `try` that covers too much would hide an error. `test_another_error_from_the_chance_is_not_hidden` checks each of the three callers.

## Proof

New tests, synthetic ids only:

- The limit: a player seeded from an import, under `Config(established_min_verified_matches=1000)`, has both counts at 1000. Under 1001 both are None. This pins the limit from both sides without a slow RD setup.
- No game format: under `Config(allowed_game_formats=frozenset(), game_length_weights={15: 1.0}, established_min_verified_matches=0)`, a player imported with reliability 95.0 shows 32.6. With a target of 33.6 both counts are None.

- Hidden errors: with a `calibrate_win_probability` that raises `EvaluationError`, `RatingEngine.predict_win_probability`, `replay_with_updates`, and `prequential_predictions` each raise that error. With the `try` widened to cover the calibration, the replay and evaluation cases must fail. The engine case fails when, on top of that, the function ignores `nan_if_unmodeled`. Ignoring the flag alone fails `test_a_chance_the_engine_cannot_give_is_none`, which expects the engine method to raise.

Each mutation is run against the new tests, and its failing result is recorded in the pull request.

Outside the repository, against dd47a9f, with the comparison scripts from #224 and one new script for `predict_win_probability`, `replay_with_updates`, and the searches of both fits.

Live drive: `predict_win_probability` for each cause of its `EvaluationError` and for each adjacent pair of checks, then both fits and `replay_with_updates` on a synthetic ledger.

Measured with a prototype of this design, on Python 3.13:

- Existing suite: 8,234 passed, with only the two monkeypatch targets changed.
- On that prototype, `_PATH_MATCH_LIMIT = 1001` and `else 1` each still pass the whole suite, so both gaps are real. With the limit at 1001 the second case of the limit test gives (1001, 1001), and at 999 the first gives (None, None).
- 8,048 evaluation and fit calls, 2,400 replay, resume, and live runs, and 42,912 calls with bad rows: 0 differ.
- 30,000 `predict_win_probability` and 30,000 `predict_point_share` calls, valid and not, 200 `replay_with_updates` ledgers (2,421 updates with no chance), 2,800 `fit_win_calibration` and 80 `fit_scale` searches over seven and two ranges, with each value tried compared in order: 0 differ.
- Instructions in billions, before and after, on 4,000 matches: `fit_win_calibration` 3.26 and 3.28, `replay_with_updates` 6.16 and 6.17, `replay` 3.16 and 3.16, `prequential_predictions` 2.58 and 2.58, 4,000 `predict_win_probability` calls 0.70 and 0.71. `fit_scale` on 1,000 matches: 8.33 and 8.33. Repeat runs differ by about 0.02, so no change beyond noise except about 1% on `predict_win_probability` alone.

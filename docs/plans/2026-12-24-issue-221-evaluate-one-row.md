# Plan: Stop one row from aborting evaluate and the calibration fits (issue #221)

Risk tier: Medium. It starts at Low and rises one tier because it alters existing behavior: four public functions return a result where they raised. It moves no rating, and changes no signature, field, `Config` value, fingerprint, or snapshot.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Acceptance criteria

From the issue:

- A test for each row of the issue's table, for `prequential_predictions`, `evaluate`, `fit_scale`, and `fit_win_calibration`, in both modes. The tests of a changed outcome fail without the fix.
- A rejected row costs no win probability work.
- Ledgers that evaluate today give the same output, bit for bit.

Also: a "Fixed" changelog entry, and docs and docstrings that match the code.

## Approach

All code changes are in `src/open_engine/_evaluation.py`.

- In `_prequential`, `step` reads the expected point share with `engine.predict_point_share` before the match, for an eligible match only. It then records the match, and builds the prediction only when the match counted.
- `_predict_match(engine, match)` becomes `_prediction(cfg, match, expected)`. It calls `match_win_probability` inside a `try` that holds only that call. On `EvaluationError` both win probabilities are `math.nan`. This also covers a `win_by` other than 1 or 2, so the separate `win_by` check goes. `_replay._win_probability` already works this way and gives None.

The share must be read before `record`, since recording moves the ratings. The arithmetic and its inputs do not change, so the output is the same bit for bit.

`calibrate_win_probability` stays outside the `try`: an error there would be a bug, not a missing chance.

Not chosen:

- Catching `EvaluationError` around the whole step: it would hide other failures.
- Computing the share after recording from `MatchResult.expected_a`: that value is rounded to 5 places.
- One helper shared with `_replay._win_probability`: a wider change, and #224 works in that code.
- Making a counted format with a large `points_to` faster: a different problem. It stays slow when the match counts.
- Any work on the window loop, `_ledger`, or `_record`: #222, #223, and #224.

## Files that change

- `src/open_engine/_evaluation.py`: the change above, the comment on `PrequentialPrediction`'s win probabilities (NaN when `win_by` is not 1 or 2, or the chance is too large to compute), and the `prequential_predictions` and `fit_win_calibration` docstrings where they say when a chance is modeled.
- `tests/test_evaluation_unmodeled_rows.py`: new, see Proof.
- `tests/test_exact_input_review2.py`: its "prequential at 600" case expected `EvaluationError` for a counted match whose chance is too large to compute. That is the outcome this issue changes, so the case becomes a test that the prediction has NaN chances.
- `docs/behavior.md`: "Prequential predictions" (the order of the steps, a rejected row gets no win probability work, when a chance is NaN and that the match is still scored on point share), the `EvaluationError` bullet (the four functions do not raise for a chance too large to compute), and "`fit_win_calibration`" (which predictions are skipped).
- `docs/model.md`: "Prequential predictions" and "Win calibration fit", for the same facts and the renamed function.
- `CHANGELOG.md`: a "Fixed" entry under `[Unreleased]`. It says that a caller who relied on the error now gets a prediction with NaN, and that no other output changes.

## Order of work

1. Write the new test file, see the expected failures, and commit it red. Freeze it.
2. Change `_evaluation.py`.
3. Update the docs, docstrings, and changelog.
4. Run the gate, on Python 3.11, 3.12, and 3.13, then the comparison with 0429613.

## Risks

- Reading the share after `record` would leak the result into the prediction. The bit for bit comparison and the existing pins in `tests/test_calibration.py` and `tests/test_refactor_parity_143.py` catch it.
- `fit_win_calibration` skips NaN rows, so its `n` can be below `evaluate`'s `matches_scored`. When no row has a chance it raises its existing "no predictions with a modeled win probability to fit". The docs say so.
- The stability promise says each documented failure keeps its error class. `docs/behavior.md` does not document this failure for the four functions, and the change removes it rather than changing its class, so it fits a minor or patch release, as the issue says.

## Proof

New tests, all with synthetic ids, each in `"live"` and `"scheduled"` mode:

| Criterion | Test |
| --- | --- |
| 1, row 1 | The base ledger of 10 matches gives 5 predictions in all four functions |
| 1, row 2 | `record` rejects the uncapped format to 5001 with `GAME_FORMAT_NOT_ACCEPTED` |
| 1, row 3 | With that row added, each function equals its result on the base ledger |
| 1, row 4 | With a counted `best_of` of 3001 added: 6 predictions, the last with both chances NaN and a finite `expected`; `evaluate` and `fit_scale` score 6; `fit_win_calibration` uses 5. The same holds with a counted uncapped game to 5001, under a `Config` that accepts that format. |
| 1, row 5, and 2 | With a rejected row to 3000 and a cap of 3001, `match_win_probability`, patched in `_evaluation` to count calls, runs only once per returned prediction. In all four functions the calls are the same as without the row. The test counts calls, not seconds. |
| 2 | The same count for rows rejected for other reasons: possible duplicate, self-reported unconfirmed, self-reported repeat limit, and partner gap |
| 1 | A ledger whose only eligible row has no chance: `evaluate` scores 1, and `fit_win_calibration` raises its "no predictions" error |

Rows 1 and 2 of the table do not change, so their tests pass before the fix too. The others must fail without it.

Criterion 3: a script outside the repository runs the four functions from 0429613 and from this branch on seeded synthetic ledgers and compares `float.hex()` of every float. The ledgers cover both modes, singles and all doubles formats, both scorings, capped formats, `win_by` 1, 2, and 3, imported seeds, self-reported rows, rejected rows, `score_from`, `anchor`, and `Config()` and `v1`. The result goes in the pull request.

The script also compares errors: the class, the message, and which one is raised first, for ledgers with invalid rows, conflicting repeats, and bad seeds, alone and in pairs, and for bad arguments. The only allowed differences are the two cases this issue changes. #222 to #224 rely on this baseline.

Live drive: the issue's reproduction, run on this branch.

Measured on `origin/main` at 0429613, before any change:

- The whole suite: 7,226 passed.
- Base ledger: 5 scored in every function and both modes, with the same predictions in both.
- With the uncapped row to 5001: all four functions raise "the game win probability is too large to compute for this format", in both modes. `record` gives `game_format_not_accepted`.
- With the `best_of` 3001 row: all four raise "best_of is too large to compute a win probability", in both modes. `replay_with_updates` gives None for it.
- With a rejected row to 1501 and a cap of 1502: 5 scored, after about 2 s for each pass.

Measured with a prototype of this plan outside the repository: the row to 5001 gives the base results, the `best_of` 3001 row gives 6 scored with NaN last (`fit_win_calibration` uses 5), and the row to 1501 takes under 0.01 s, in both modes.

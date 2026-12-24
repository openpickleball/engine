# Plan: Score scheduled evaluation in one pass over the ledger (issue #222)

Risk tier: Medium. It starts at Low and rises one tier because it replaces how four public functions compute scheduled mode, across three source files, two docs, and the tests. No output, signature, field, `Config` value, fingerprint, or snapshot changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Acceptance criteria

The baseline is `main` at 2f483be, after #231 and #221 (see the comment on the issue).

- Every result is bit-identical to 2f483be, with no tolerance: ratings, RD, reliability, match results, imbalance, predictions, fits, digests, content keys, fingerprints, snapshots, and errors, including which one is raised first.
- The full suite passes on Python 3.11, 3.12, and 3.13.
- A test compares scheduled predictions with ones built from a real `replay` for each window, with a mid-ledger seed, `score_from`, an early `anchor`, and self-reported repeats.

Also: a "Changed" changelog entry that says only the speed changes, and docs and docstrings that match the code.

## Why one pass gives the same result

Scheduled mode predicts the matches of window k from a replay of the earlier windows, then records them live. Windows follow ledger order, so each match is predicted after exactly the matches before it in the ledger. The replay and one engine that records as it goes run the same `_add_seed` and `_record` calls in the same order. They differ in these ways, and none reaches a rating, a rejection, or a prediction:

- `as_of`. `_record` checks its type and that it is not before the match date, which a window's replay always met. After that it decides only whether `live_updates_since_replay` goes up. Predictions do not read that counter, or `inherited_live_updates`, which is copied from it.
- `calculated_as_of`, `replay_info`, and the resumable mark, set at the end of a replay. Only summaries, snapshots, and resume read them.
- The seed date check. The window replays already skipped it, and `_check_prequential_seeds` still runs first in both modes.
- Windows wholly before `score_from`. Their rows were in the later replays but never predicted. In one pass they are recorded and are not eligible, with the same effect.
- A ledger with no completed match. Every row is rejected as `MATCH_NOT_COMPLETED`, so the one pass gives no predictions too, and the early return can go.

Errors: rows, conflicts, and seeds are checked before the first rating step in both modes, as now. No row that passed those checks was found to make `_record` or `predict_point_share` raise: the `Config` bounds keep the arithmetic finite. When every match is before `score_from`, the old code ran no replay at all and the new code records the ledger once. That costs one pass and gives the same empty result.

## Files that change

- `src/open_engine/_evaluation.py`: `_prequential` keeps only the live pass, under a comment that says why it serves both modes. It loses its `mode` and `anchor` parameters, and its four callers stop passing them. `_check_evaluation_arguments` still checks both. `_prequential_windows` and the imports of `_replay` and `_days_before` go. The `prequential_predictions` docstring says that the modes give the same predictions, and that `anchor` and `mode` change nothing in them.
- `src/open_engine/_replay.py`: `_replay` loses `check_seed_dates` and `track`. It always checks seed dates and always records digests, as `_checked_replay`, its only caller now, asked. Its docstring loses the paragraph on scheduled windows.
- `src/open_engine/_validation.py`: the `_days_before` docstring names two callers that move forward. Only the self-reported repeat window remains.
- `tests/test_scheduled_windows.py`: new, see Proof.
- `tests/test_refactor_parity_143.py`: `test_scheduled_windows_keep_their_split`, `WINDOWS_EXPECTED`, `_window_rows`, and imports nothing else uses are removed. They test the removed private helper, and the issue names the removal. The new test holds the window rule instead.
- `docs/behavior.md`: "Prequential predictions" says what each mode means, that they give the same predictions whatever `anchor` and `replay_interval_days` are, and why. "Calibration fits" recommends `mode="scheduled"` for `fit_scale`; that advice loses the mode and keeps `score_from`.
- `docs/model.md`: the scheduled mode paragraph, and the `replay_interval_days` row of the parameter table.
- `CHANGELOG.md`: a "Changed" entry under `[Unreleased]`. #225 edits the changelog at the same time, so a rebase keeps both entries.

Not touched: `_connectivity.py` and the connectivity text in `docs/behavior.md` (#225), `_ledger` and `_record` (#223, #224).

Not chosen:

- An early return in scheduled mode when every match is before `score_from`. It would make the modes run different code to save one pass on a call that predicts nothing.
- Deprecating `mode` or `anchor`. They are public, and the stability promise covers them.

## Order of work

1. Write `tests/test_scheduled_windows.py`. It passes on 2f483be, since no output changes. Commit it first, so that it guards the change. There is no defect, so there is no red test to freeze.
2. Change `_evaluation.py`, then `_replay.py` and `_validation.py`, and remove the old window test.
3. Update the docs, docstrings, and changelog.
4. Run the gate on Python 3.11, 3.12, and 3.13, then the comparison with 2f483be and the timings.

## Risks

- A later change could make a replay differ from live recording, and then one pass is wrong. The new test catches it. Proof below shows that it does.
- Removing `track` and `check_seed_dates` touches the authoritative replay. Both become the values `replay` already passed. The replay, resume, and digest tests cover it, and the comparison includes snapshots of replays.

## Proof

`tests/test_scheduled_windows.py`, with synthetic ids only:

- A helper in the test builds the scheduled predictions from the documented rule alone: for each window, a public `replay` of the matches on or before the window's replay date, then predict and record that window's matches. `replay` refuses a seed dated after `as_of`, so the helper passes the later of the replay date and the last seed date. The rows it passes are only those of earlier windows, and `as_of` does not change ratings (`tests/test_replay_live_parity.py`).
- It compares every field of every `PrequentialPrediction`, floats by `float.hex()`, so a NaN chance equals another NaN and nothing else (`==` on two predictions is true only when both hold the same NaN object). It does so for both modes, over `score_from` unset, mid-window, and after the last match; `anchor` unset, a year early, and after the first match; and intervals of 1, 7, and 30 days, under `Config()`, `v1`, and a config with the rejection filters on.
- The ledger has a mid-ledger seed, a counted match with no modeled chance, self-reported repeats that cross a window edge and reach the limit, repeated content, rejected and non-completed rows, several matches on one day and on a replay date, and category matches that feed overall doubles. The test asserts that each of these occurs, so it cannot pass by missing them.
- Mutation: with an edit that makes `_record` weigh a match differently when `as_of` is set, the new test must fail. The edit is reverted.

Outside the repository, against 2f483be:

- Parity: the comparison script from #221, with most cases moved to scheduled mode, plus replays, resumes, live engines, snapshots, and digests. It compares every float by `float.hex()`, and errors by class, message, and which comes first, alone and in pairs.
- Timings: user-mode CPU instructions of one call, since the machine is shared.

Live drive: the four public functions on a synthetic ledger in both modes, on the branch.

Measured on 2f483be before any change:

- State: on 400 random synthetic ledgers, 3 intervals, and 3 anchors each, the engine a window's replay built and one engine that recorded as it went were compared at the start of every window, on every player, rating state, identity, processed and reserved id, self-reported log, content key, possible duplicate, and seed-sensitive rejection, in insertion order, leaving out the two live counters. 52,331 windows, 4,596 of them with a seed dated after the replay date: 0 differ. The results of 195,957 matches recorded on both engines, with every rejection reason but a repeated id: 0 differ.
- Suite on Python 3.13 with a prototype of this plan's change to `_prequential`: 7,296 passed.
- Comparison script with that prototype: 7,408 calls, 0 differ, and 27 distinct error messages.
- Instructions, before and after, with that prototype: 20.2 and 1.24 billion for 1,000 matches, 81.0 and 4.97 billion for 4,000, both 94% less. `fit_scale` on 1,000 matches: 343 and 21.2 billion. Live mode does not change.

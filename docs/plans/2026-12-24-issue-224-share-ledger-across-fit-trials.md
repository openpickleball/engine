# Plan: Share one checked ledger across fit_scale trials (issue #224)

Risk tier: Medium. It starts at Low and rises one tier because it reworks how four public functions check their rows and seeds before use. It is one source file, and unit tests cover all of it. No output, error, signature, field, `Config` value, fingerprint, or snapshot changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Acceptance criteria

The baseline is 2f483be (see the comment on the issue). No later merge changed a result, so the comparison is with `main` at 33d3690.

- Every result is bit-identical to 33d3690, with no tolerance: ratings, RD, reliability, match results, imbalance, predictions, fits, digests, content keys, fingerprints, snapshots, and errors, including which one is raised first.
- The full suite passes on Python 3.11, 3.12, and 3.13.
- A test checks that a `low` of 0 with an invalid row still raises `ConfigError`, and that a valid `low` with an invalid row raises `InvalidMatchError`.
- One `fit_scale` call runs `_ledger` once. After that it does not read the caller's rows or seeds again.
- No trial changes the rows, seeds, or rating states that a later trial uses.

Also: a "Changed" changelog entry that says only the speed changes.

## Design

`_prequential` does two jobs today: it checks and orders its inputs, then predicts. Split them.

- `_checked_inputs(rows, seeds, cfg)` replaces `_check_prequential_seeds`. It runs `_ledger(rows)`, then the seed checks on a scratch engine and the seed date check, exactly in today's order. The date check reads the scratch engine's copy of the seed, the one that is returned. It returns the ordered rows and `list(scratch.players.values())`.
- `_prequential(ordered, seeds, *, cfg, ...)` takes what `_checked_inputs` returned, adds the seeds to its engine, and predicts. It no longer calls `_ledger`, no longer builds a scratch engine, and no longer copies its two lists.
- `prequential_predictions`, `evaluate`, and `fit_win_calibration` build the checked config, then call one after the other.
- `fit_scale` builds the config at scale `low` first, then calls `_checked_inputs` once with it, then searches. Each trial calls `_prequential` with the same rows and seeds. A small local `trial_config(scale)` builds a trial's config in both places.

The issue proposed one private parameter for a ledger already ordered. The split is preferred: `_prequential` then has one kind of input, and nothing in it has to say which rows are checked.

### Seeds

The seeds get the same treatment as the rows. The scratch engine holds its own plain copy of each seed (`_plain_seed`, then `clone_player`), and it already passed every check. Those copies are the seeds that every trial uses, in input order, since a dict keeps insertion order. So each trial uses the rows and seeds that were checked.

The seed checks that take the config still run in every trial, as the issue asks: `_prequential` adds each seed with `_add_seed`, which checks it under the trial's config. The date check does not take the config, so it runs once. Trial configs differ only in one scale, and no seed rule reads a scale, so a later trial cannot reject a seed that the first one took.

### One trial cannot change the next

- Rows: `_ledger` returns the engine's own copies, and `_record` and `_prediction` only read them. Results hold strings, dates, numbers, and tuples from a row, never its `games` list or `confirmed_by` set.
- Seeds and states: `_add_seed` puts a clone of the seed in the trial's engine, with its own states and dicts. The scratch engine records nothing.
- Each trial has its own engine and config.

### Error order

Today: argument checks, the `cfg` rebuild, the first trial config, rows and conflicts, seeds in order (each with its date check), then prediction. The split keeps that order. `run(low)` is the search's first call, so the config that the checks use is the one the first trial uses.

## Files that change

- `src/open_engine/_evaluation.py`: as above.
- `tests/test_rows_checked_once.py`: the new tests, and `_prequential` and `_checked_inputs` in `CALLERS`.
- `CHANGELOG.md`: a "Changed" entry under `[Unreleased]`.
- This plan.

No docs change: `docs/model.md` and `docs/behavior.md` describe results, not where the checks run. Phase 8 checks this again.

"`_prequential` lists its inputs again" in #229 falls out of the split. A comment on #229 will say so.

## Order of work

1. Add the tests. Those for error order, equal predictions, and unchanged inputs pass before the change and guard it. Those that count the checks of one fit, change its inputs after the first trial, or name `_checked_inputs` fail before it.
2. Change `_evaluation.py`.
3. Changelog, gate on three Python versions, comparison, and timings.

## Risks

- A later change to `_record` or `_add_seed` could write to a shared row or seed. The test below that compares the shared inputs around every trial catches it.
- A new caller could pass unchecked rows to `_prequential`. The `CALLERS` test pins its callers.

## Proof

In `tests/test_rows_checked_once.py`, with synthetic ids only:

- Error order: a `low` of 0 with an invalid row, and with an invalid seed, raises `ConfigError`. A valid `low` with an invalid row raises `InvalidMatchError`, and with an invalid seed raises `InvalidSeedError`. For `fit_scale` and `fit_win_calibration`, a `low` above `high` or a `tolerance` of 0 raises `EvaluationError` before an invalid row or seed does.
- Seeds: for each kind of valid seed (provisional, an external import with a carried reliability, category states, an account id, external ids), the copy `_checked_inputs` returns goes through `_add_seed` again and gives a player equal in every field, type, and dict order to adding the original seed.
- One check: `evaluate`, `fit_win_calibration`, and `fit_scale` check each row once, counted as the existing test does. `fit_scale` also runs more than one trial.
- Same inputs for every trial: when the given rows (a `games` list, a `confirmed_by` set) and seeds (a rating, the ratings dict) change after the first trial, the fit equals the fit of unchanged inputs. The test makes the change from a wrapper around `_prequential`.
- No trial changes the next: a wrapper around `_prequential` compares the canonical form of every shared row, and every field of every shared seed, before and after each trial, with a ledger that rates the seeds. Each trial's predictions equal `prequential_predictions` on fresh inputs with that trial's config, floats by `float.hex()`.

Mutation: with an edit that adds the shared seed to the engine without a clone, the "no trial changes the next" test must fail. The edit is reverted.

Outside the repository, against 33d3690, with the comparison scripts from #223: random synthetic ledgers with fits on every one, pairs of errors in both orders, replays, resumes, live engines, snapshots, and bad rows at every entry point. Timings are user-mode CPU instructions, since the machine is shared.

Live drive: the four public functions on a synthetic ledger, on the branch.

Measured with a prototype of this design:

- Existing suite, Python 3.13: 8,209 passed, with no test changed.
- 8,048 evaluation and fit calls (800 of them `fit_scale` on random ledgers, and 27 distinct error messages): 0 differ. 2,400 replay, resume, and live runs: 0 differ. 42,912 calls with bad rows at every entry point: 0 differ.
- Instructions for one `fit_scale` call with `tolerance=0.5`, before and after: 11.05 and 8.31 billion on 1,000 matches, 22.3 and 16.7 billion on 2,000, both 25% less. `prequential_predictions` on 4,000 matches: 2.57 and 2.58, no change.

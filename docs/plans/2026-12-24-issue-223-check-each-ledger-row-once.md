# Plan: Check each ledger row once in replay and evaluation (issue #223)

Risk tier: High. The change moves input checks, and this repository treats input validation, replay determinism, and provenance as security-sensitive (hard rule 7 in `CLAUDE.md`). The diff itself is small, and no output, signature, field, `Config` value, fingerprint, digest, or snapshot changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Acceptance criteria

The baseline is `main` at 2f483be, after #231 and #221 (see the comment on the issue). #225, #222, and #237 changed no result for a valid input, so everything is compared with 8d50198.

- Every result is bit-identical to the baseline, with no tolerance: ratings, RD, reliability, match results, imbalance, predictions, fits, digests, content keys, fingerprints, snapshots, and errors, including which one is raised first.
- The full suite passes on Python 3.11, 3.12, and 3.13.
- No check is dropped at a public entry point: `record`, `replay`, `replay_with_updates`, `ledger_order`, the evaluation functions, and a resume from a snapshot reject the same input with the same error, in the same order, before any state change.
- A test fails when `RatingState` gains a field that `_clone_state` does not copy.
- Digest tags and the snapshot schema are unchanged.

## Files that change

- `src/open_engine/_model.py`: a private `_checked_copy(match)`, in place of `_validate_match`, which nothing uses any more. It makes the same type check first, copies the row, and validates the copy. The copy has its own `GameFormat` and its own list or set wherever the row has one. Container types stay the same. A value of any other type stays as it is, so `Match.validate` rejects it with the same message. A game format that was not copied is never accepted.
- `src/open_engine/_ledger.py`
  - A private `_order_key(match)` holds the body of `ledger_order` after its checks. `ledger_order` keeps `_require_plain_match` and `Match._validate_field_types`, then returns `_order_key(match)`. `_ledger` sorts with `_order_key`.
  - `_ledger` checks and returns its own copy of each row, so the rows used later are the rows it checked. It still validates every row as it reads it, in input order. It keeps the first row for each `match_id` and builds `_canonical` only for a row whose id repeats. The kept row's form is built once and stored, so many repeats of one id do not rebuild it. The conflict set, and so the error, is the same.
  - `_json_form` returns early for exactly `str`, `int`, and `tuple`, compared with `is`, with the same tag from `_DIGEST_TAGS` and the same value the later branches give.
- `src/open_engine/_engine.py`
  - `record` does the checks `_record` starts with today, in the same order: the row, the type of `as_of`, then `as_of` against `played_on`. It checks the row with `_checked_copy`, so it checks and uses its own copy. It then calls `_record` with that copy.
  - `_record` starts at the `match_id` lookup. Its docstring says that it must get only a checked copy from `_ledger` or `record`, with an `as_of` that is None or a plain date not before the match.
  - `_compute` no longer calls `_validate_teams`. A checked match has the right team sizes for its own format, and a parent format (overall doubles) has the same team size as its categories. `_validate_teams` stays for the prediction methods.
- `src/open_engine/_evaluation.py`: the loop in `_prequential` drops `_validate_match` and calls `engine._record(match)`. It still calls the public `predict_point_share`: skipping its checks saved only 4% more.
- `src/open_engine/_math.py`: `_clone_state` calls `RatingState(...)` with every field by keyword, and its own copies of `partners` and `opponents`. The `replace` import goes.
- `src/open_engine/_seeds.py`: one comment says `_clone_state` would keep a subclass. It will not any more, so the comment changes. The check stays.
- `tests/test_exact_input_types.py`: `test_fit_scale_does_not_use_dataclasses_replace` patches `replace` in `_math`, which no longer has it. It patches the name in every engine module that has one, and `dataclasses.replace`.
- `tests/test_rows_checked_once.py`: new, see Proof.
- `CHANGELOG.md`: a "Changed" entry that says only the speed changes, with the measured counts. `CLAUDE.md` does not change in this branch: a maintainer decides on its text. The docstrings of `_record`, `_order_key`, and `_ledger` say which rows are already checked, and the caller test enforces it.

`_ledger` and `_prequential` keep their signatures. #224 builds on them, and #229 has the small cleanups there.

## The two optional changes

- The short path in `_json_form`: taken. It tests the exact type by identity, so no caller code runs and a subclass takes the old path. An exact `str`, `int`, or `tuple` got the same tag and form there. It takes about 12% more off `replay` at 4,000 matches. Digest strings are compared on every ledger below, and existing tests pin them.
- Not checking stored state again in `_reliability`: not taken. `player_summary` and `reliability_path` share that code, and the engine returns its stored states, which a caller can edit. The check turns such an edit into an `EvaluationError`. Skipping it only inside `replay_with_updates` would need a second unchecked path through three functions.

## Order of work

1. Write `tests/test_rows_checked_once.py`. The call counts, the caller test, and the tests that `_ledger` and `record` copy each row fail before the change. The rest pass before it too.
2. `_clone_state`, then `_ledger.py`, then `record`, `_record`, and `_compute`, then `_prequential`.
3. Comments, docstrings, `CHANGELOG.md`.
4. The gate on Python 3.11, 3.12, and 3.13, then the comparisons and the counts below.

## Risks

- **An unchecked path reached from caller input.** `_record` has four callers: `record`, after its checks, and `_replay`, `_record_with_updates`, and `_prequential`, each with rows from `_ledger`. A test reads the source and fails when any other function calls `_record`, `_consider`, `_compute`, or `_order_key`. It also pins that `_ledger` and `record` are the functions that call `_checked_copy`.
- **A row that changes after its check.** `_ledger` and `record` check and use their own copy of each row. `matches` and `seed_players` are read into lists before any check.
- **Stored state.** `_clone_state` reads live states that a caller can edit. It reads the same fields as before and drops anything else, as before. An edit is unsupported (`docs/behavior.md`, "Stability").
- **A repeated id.** The kept row's form is now built later than before, from `_ledger`'s own copy of that row.

## Proof

`tests/test_rows_checked_once.py`:

- Each bad row (every `Match` field, with a faked `__class__`, an enum lookalike, a subclass, a rewritten frozen field, and an extra instance attribute) gives the error of `Match.validate` at every entry point, a resume included, and `record` leaves the snapshot unchanged. `ledger_order` gives the same type errors.
- `record` with a bad row and a bad `as_of` raises for the row first.
- Counting wrappers: `replay`, `replay_with_updates`, a resume, and `prequential_predictions` validate each row once, and `_canonical` runs only for repeated ids.
- `_ledger` returns rows with the same `_canonical` form, digest, and container types as the input, which share no `Match`, `GameFormat`, list, or set with it. The rows it returns are the rows it validated, and a returned row stays the same when the input changes later. A bad row gives `_ledger` the error of `Match.validate`, a game format it did not copy is rejected even when `Match.validate` finds nothing, and the same row given twice collapses.
- `record` hands `_record` its own copy of the row, with the same form and digest, which shares no `Match`, `GameFormat`, list, or set with the caller's. `Match.validate` runs once, on that copy, and the result and snapshot are the same.
- A category match still records its parent update, with the same result as a separate overall doubles match for the parent part.
- `_clone_state` copies every field in `fields(RatingState)`, each set to its own marker object, and gives new `partners` and `opponents` dicts. A field added and not copied fails it.
- `_json_form` gives an exact `str`, `int`, and `tuple`, a `bool`, an enum member, and a `list` the tag of its exact type.
- The caller test named under Risks.

Measured on the default branch, for each "behave alike" test: the comparison script `entry.py` ran 266 bad rows (each field, pairs of fields, and shape faults) through every entry point in three rating formats, with and without `category_feeds_parent`, and with rows rewritten while they are read. On 8d50198 every such call gave the same outcome as the prototype of this plan: 42,912 calls, 0 differ, 91 distinct messages, and `record` left the snapshot unchanged after every error.

More prototype evidence, Python 3.13.12, all against 8d50198:

- Evaluation functions and error order: 7,408 calls, 0 differ. Replays, a resume, live recording, snapshots, and digests: 2,400, 0 differ.
- The full suite passed, on the prototype built from 5ed027f.
- CPU instructions at 4,000 matches, in billions: `replay` 5.41 to 3.08, `replay_with_updates` 8.44 to 6.09, live `record` 2.38 to 1.98, `prequential_predictions` 4.96 to 2.49. `fit_scale` at 1,000 matches: 21.24 to 10.72.

The branch repeats all of these before the pull request. The live drive runs a replay, a resume, live recording, and an evaluation from an installed copy, with valid and invalid rows.

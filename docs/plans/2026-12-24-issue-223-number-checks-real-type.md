# Plan: Check numbers by their real type (refs #223)

Risk tier: High, since it changes input checks (hard rule 7 in `CLAUDE.md`). The diff is small.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Problem

`docs/behavior.md` ("Input types") says that an object whose `__class__` only claims a type is rejected. The number checks in `_validation.py` still use `isinstance`, which reads `__class__`. So an object that only claims to be a number is not always rejected with the entry point's own error.

## Acceptance criteria

- A number a caller passes is judged by its real type at every entry point that reads one: seeds in `add_player`, `replay`, `replay_with_updates`, and the evaluation functions, `ExternalRatingSnapshot` in `seed_external_rating`, `Config` numbers, mapping values, and game lengths, and snapshot numbers in `from_snapshot` and a resume. An object that only claims to be a number is rejected with that entry point's `OpenEngineError` subclass, and nothing is stored.
- A real int or float subclass is still read once and stored as its plain value.
- Every valid input keeps its result. Every invalid input that is rejected today keeps its error class, message, and order. The one exception is the object the new test uses, whose message can change, since the check now meets it first.
- No signature, field, `Config` value, fingerprint, digest, or snapshot schema changes.
- The full suite passes on Python 3.11, 3.12, and 3.13.

## Files that change

- `src/open_engine/_validation.py`
  - `_plain_number` converts real int and float subclasses, as now, and returns anything else as it is. The predicates reject it. `_SpoofedNumber` and `_SPOOFED_NUMBER` go.
  - `_is_config_number` and `_is_finite_number` test `type(value)` by identity (through `_is_exact_number` and `_is_exact_int`). Both may become a `TypeGuard`. `_is_whole_number` is then the same as `_is_exact_int`, so it goes and its two callers use `_is_exact_int`. `_as_float` tests `type(value) is int`.
  - The comment at the top that says when to use each predicate, and the docstrings, say so.
- `src/open_engine/_seeds.py`: the count check in `_seed_type_broken` uses `_is_exact_int`.
- `src/open_engine/_snapshot.py`: `_snap_number`, `_snap_count`, and the `initial_source_reliability` check use the predicates alone, with no `isinstance`.
- `src/open_engine/_config.py`: one comment names the spoofed number. The other `isinstance` uses there read values that `Config` has already stored as plain numbers, or are not number checks, so they stay.
- `tests/test_number_checks_real_type.py`: new, see Proof.
- `CHANGELOG.md`: an entry under "Fixed".
- `docs/behavior.md`: no change. It already states this rule.

## Order of work

1. The new test, committed alone while it fails.
2. The fix, then comments and docstrings, then the changelog.
3. The gate on Python 3.11, 3.12, and 3.13, and the comparisons.

## Risks

- A predicate that gets a value before `_plain_number` converts it would now reject a real subclass. Each caller is checked, and the comparison passes subclasses at every entry point.
- A changed message or order. The comparison covers both.
- `bool` is an int subclass. `type(value) is int` rejects it, as the checks do now.

## Proof

`tests/test_number_checks_real_type.py`: an object that is not a number, but whose `__class__` claims one, is rejected with the entry point's own error, and nothing is stored, for each seed number field, both `ExternalRatingSnapshot` numbers, each kind of `Config` number, and snapshot numbers and counts. Real int and float subclasses are still stored as plain numbers. On `main` it fails for seeds, external ratings, snapshots, and `Config`.

Measured on `main` at 5ed027f, for "keeps its result and error": a script passed plain values, bools, huge and non-finite numbers, real subclasses, other types, and objects whose `__class__` claims a number as every seed, external, `Config`, and snapshot number. It recorded 8,568 outcomes, which the branch must repeat exactly. A second set of 3,536 calls passes objects like the one the new test uses. `main` does not always reject them. The branch must, every time, with the entry point's own error.

The branch also repeats the comparisons of evaluation, replays, resumes, live recording, snapshots, digests, and bad matches at every entry point.

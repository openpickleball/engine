# Plan: Publish `v2`, a change of rating units (issue #249)

Risk tier: Medium. No migration, auth, or money path. It adds a public function and a published parameter set, and touches more than a few files. Existing sets and `Config()` keep every output.

Domain skills: superpowers:test-driven-development: invoke. Framework, UI, API, database, auth, payments, and email skills: not applicable, because this is a standard library Python package.

## Acceptance criteria

1. `Config.published("v2")` loads. It equals `v1` except: both scales 2.28, `k_min` 0.24604316546762586, `k_max` 1.2302158273381294, `default_rating` 3.0, `min_rating` 0.0. Its parameter fingerprint is `90cd033631e6dc04`.
2. On a synthetic ledger where no rating reaches a bound, with every player new, `v1` and `v2` give the same win probabilities, point shares, RD, and reliability within float rounding, and each `v2` rating is `3.0 + 2.28 * (v1 rating - 3.5)`.
3. A public `shown_rating(rating)` returns the rating at 2.5 and above, and `2.0 + 0.5 * exp((rating - 2.5) / 0.5)` below. It never returns less than 2.0 and never reverses the order of two ratings.
4. `shown_rating` takes exactly an int or a float that is finite, and raises `EvaluationError` for anything else, as `expected_point_share` does.
5. `v1` and `Config()` keep their values, fingerprints, and pinned outputs. No `Config` field is added.
6. The docs state what a gap means under `v2`, the 3.0 start, the shown rating, and that this is a change of units and not an accuracy gain. The provisional and reference labels stay.
7. The README quick start and the example load `v2`.
8. Every move past a cap is in `APPROVED_MOVES`, and the `PARAMETERS.md` entry records it with the reason.

## Files that change

- `src/open_engine/params/v2.json` (new), `_parameter_sets.py` (its pair)
- `src/open_engine/_math.py` (`shown_rating` and its named constants), `engine.py`, `__init__.py`, `_errors.py` (docstring)
- `scripts/check_wheel.py` (`PACKAGE_FILES`)
- `PARAMETERS.md`, `docs/parameters.md`, `docs/model.md`, `docs/behavior.md`, `README.md`, `CHANGELOG.md`, `examples/basic_match.py`. `CLAUDE.md` gains one sentence on `v2`, added by the coordinating session after the review
- Tests: `test_shown_rating.py` and `test_v2_units.py` (new), `test_parameter_set_carry_over.py` (`RELEASED` empty row, `OUTPUTS`), `test_check_parameter_caps.py` (`APPROVED_MOVES`), `test_published_parameter_sets.py`, `test_check_wheel.py`, `test_check_sdist.py`, `test_check_installed_wheel.py`, `test_parameter_set_binding.py`, `test_parameter_set_check_order.py` (the last three used `v2` as an unpublished label or expected one set), `test_api.py`, `test_readme.py`, `test_examples.py`, `api_surface.txt` (by its script)

## Order of work

1. `shown_rating`, test first. Constants 2.0, 2.5 and 0.5 are named in `_math.py`, not `Config` fields.
2. `v2.json` and its table pair, with the units test first. The file says it is derived from `v1`, and holds no data or fit of its own.
3. The caps approvals, wheel list, carry-over rows, and pinned outputs.
4. Docs. `docs/parameters.md` gains a rule for a change of units: the evidence is a check that predictions do not change, plus a recorded maintainer decision, in place of the held-out gate that a retune needs. No shift report is needed while no OPEN rating is published.
5. The register entry. It cites issue #249 and the synthetic check, and lists the known weaknesses from the issue. It reports no new result on match data.
6. README quick start and example move to `v2`.

## Risks

- **The claim that no value is chosen to bring OPEN ratings closer to an external rating** (`docs/model.md`, README) named every published set. It now names `Config()` and `v1`, and says what `v2`'s scale and start are: the maintainer's judgment, as the issue records. `CLAUDE.md` keeps its sentence unscoped, as the rule for choosing values from here on.
- Equal predictions hold only under conditions: no rating reaches a bound, gap filters that are on move by the same factor, and seed ratings are re-expressed in the new units. `docs/model.md` ("Scale and K together") states the full list once, and the other docs point to it. `test_v2_units.py` checks each one.
- Release 1.1.0 on PyPI has neither `v2` nor `shown_rating`. The README says so next to the quick start.
- `shown_rating` is for sets whose minimum is below 2.0. Under `v1` it would change ratings from 2.0 to 2.5, so the docs say not to use it there.
- `v2`'s range is narrower in `v1`'s units: 0.0 to 8.0 covers about 2.18 to 5.69. So a rating can reach a bound under `v2` first. The docs and the register say so.
- Shown gaps below 2.5 do not carry the declared meaning.
- Code outside this repository that holds a limit in rating points sees steps 2.28 times larger under `v2`.

Not done here: a version bump or release, the backend (openpickleball/backend#863), the evaluation method, and any change to `Config()`.

## Proof

Criteria 1, 2: `test_v2_units.py`, `test_published_parameter_sets.py`. Criteria 3, 4: `test_shown_rating.py`. Criterion 5: existing pinned outputs and fingerprints, unedited. Criterion 6: read by the reviewer, with `test_docstrings.py`. Criterion 7: `test_readme.py`, `test_examples.py`. Criterion 8: `test_check_parameter_caps.py`. Live drive: build the wheel, install it alone in a clean environment, load `v2`, record a match, and print the real and shown ratings.

Measured on `origin/main` (c9f987a), with `v2` built by `dataclasses.replace` from `v1`: 6 synthetic ledgers of 400 matches and 24 players, side-out and rally. Largest win probability difference 3.5e-14, largest difference from the mapped rating 5.3e-15, reliability equal. The lowest `v1` rating was 2.49, so no bound was reached.

# Plan: Stop 21 tests from failing on every version bump (issue #220)

Risk tier: Medium. The change touches only tests and docs, which starts at Low, and it edits more than a few files (11 test files and 2 docs), which raises it one tier. No engine code changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development, with the version bump as the failing run.

## Acceptance criteria

From the issue:

- Changing only `__version__` and the README pin fails no test.
- Each changed test still fails when a parameter value or a payload form changes.
- A test checks that two configs that differ only in `version` have different fingerprints.
- `docs/releasing.md` and `docs/parameters.md` match the new steps.

## Approach

Every pin in these tests was computed with `Config.version` equal to `"1.0.0"`. Give the pinned configs that version explicitly, so no pinned value changes. The diff then shows that nothing was re-pinned.

- Add `PIN_VERSION = "1.0.0"` to `tests/helpers.py`, with a comment: it is the version label the pinned fingerprints and snapshot digests were computed with, it is not the package version, and a release does not change it.
- A test that pins `fingerprint()` builds its config with `version=PIN_VERSION`.
- A snapshot also holds `engine_version`, which is `__version__` and not a `Config` field. The two snapshot digest helpers write `PIN_VERSION` over that one key before hashing. The digest still covers every other key, `config_version` and both fingerprints included.

Not chosen:

- `Config(version="pinned")`: it needs every pin replaced, so a reviewer cannot see that nothing else moved.
- `parameter_fingerprint()`: the same, and the tests would stop covering `fingerprint()`.
- Dropping the version and fingerprint keys from the snapshot digests: it covers less, and needs new pins.

## Files that change

- `tests/helpers.py`: `PIN_VERSION`.
- `tests/test_config_checks.py`: `test_defaults_and_fingerprint_do_not_change` pins `Config(version=PIN_VERSION).fingerprint()`. The default values are still checked on `Config()`.
- `tests/test_config_checks_review.py`: `test_fingerprints_match_main` (6 cases).
- `tests/test_config_checks_review2.py`: the two overridden int tests.
- `tests/test_config_float_override.py`: the config of the one pinned test.
- `tests/test_config_immutable.py`: the three tests that compare with `DEFAULT_FINGERPRINT`.
- `tests/test_exact_input_plain_unchanged.py`: the fingerprint test and `_snapshot_sha`.
- `tests/test_config_rebuilt_at_entry.py`: `_pin_config` and `_sha`.
- `tests/test_int_config_overflow.py`: the default fingerprint test.
- `tests/test_float_summation.py`: `test_replay_ratings_rds_and_info_are_pinned` keeps comparing the default replay with `Config().fingerprint()`, and pins `Config(version=PIN_VERSION).fingerprint()` on its own line.
- `tests/test_plain_numbers.py`: the three tests that compare with `PLAIN_FINGERPRINT`.
- `docs/parameters.md`, step 11 of the steps for a release that changes the payload: replace "Most also change in every release, with `Config.version`." It should say that a version change moves none of them, since they are computed with `PIN_VERSION` from `tests/helpers.py`, which stays as it is. The list of pins stays, since a new `Config` field still changes each one.
- `docs/releasing.md`, step 1 of "Making a release": say that a version change moves no pinned fingerprint or digest, so none is replaced in the release pull request, and a pin that fails there shows a real change.

No changelog entry, since the package does not change. No file under `src/` changes.

## Order of work

1. In a scratch copy outside the repository, set the version to 1.1.0 in `_version.py` and in the README pin, run the suite, and record the 21 failures. This is the failing run. Do not add a test that edits the version: the pins themselves are the tests.
2. Add `PIN_VERSION` and change the ten test files. Change no pinned value.
3. Update the two docs.
4. Run the gate, then the checks under Proof.

## Risks

- A test left on the default version passes today, since `__version__` is 1.0.0. Only the run with a changed version catches it, so that run is required.
- The snapshot digests could lose coverage. They do not: only the value of `engine_version` is fixed. `tests/test_snapshot_engine_version.py` covers that key.
- Issue #227 edits `docs/parameters.md` later, so the change there is limited to step 11.
- `PIN_VERSION` looks like something a release should update. Its comment says it is not.

## Proof

| Criterion | Proof |
| --- | --- |
| 1 | In a scratch copy, the whole suite passes with the version and the README pin set to 1.1.0, 1.1.0.dev1, and 1.1.0rc1 |
| 2 | In a scratch copy, the 21 tests all fail after a changed `Config` default, and all fail after a changed payload form in `_canonical` |
| 3 | `test_fingerprint_changes_with_version_and_with_params_version` in `tests/test_parameter_identity.py`, which exists already and is unchanged |
| 4 | Read both docs against the code |

`git diff` must also show no changed 16 or 64 character hash.

Measured on `origin/main` at 51f01c5, Python 3.13, in a scratch copy:

- No change: 7,226 passed.
- Version and README pin set to 1.1.0: 21 failed, 7,205 passed. These are the same 21 tests, in the same 10 files, as the issue lists for 03747f9. #230 and #231 added none.

Measured with a prototype of this plan in the scratch copy, which used the literal in place of `PIN_VERSION`:

- 1.0.0, 1.1.0, 1.1.0.dev1, and 1.1.0rc1: 7,226 passed each.
- `rd_growth_per_day` default changed from 0.012 to 0.013: 21 of the 21 failed.
- `_canonical` writing 0.012 as 0.0120: 21 of the 21 failed.

No live drive is needed beyond these runs: the change has no runtime behavior.

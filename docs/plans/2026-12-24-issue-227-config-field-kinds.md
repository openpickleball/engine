# Plan: Declare each Config field's kind in one place (issue #227)

Risk tier: High. Both changes touch the input checks and the loader of published parameter sets, which are security-sensitive (hard rule 7 in `CLAUDE.md`). No result, error, signature, field, fingerprint, or digest changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

Two pull requests, one after the other. The second starts from `main` once the first has merged, and edits this plan only if it departs from it.

## Acceptance criteria

The baseline is 2f483be (see the comment on the issue). No later merge changed a result, so the comparison is with `main` at 106f2fc.

- A `Config` field with no declared kind fails when the package is imported. A field whose kind does not match its annotation fails a test.
- Every error keeps its class, message, and order.
- Every result is bit-identical, with no tolerance: ratings, RD, reliability, match results, imbalance, predictions, fits, digests, content keys, fingerprints, snapshots, and errors.
- Pickles made on `main` load, and pickles of a config have the same bytes at an equal `PYTHONHASHSEED`. The order of `allowed_game_formats` in a pickle varies with the hash seed on `main` too.
- `tests/api_surface.txt` does not change.
- The two conversion paths stay apart: `from_dict` reads stored JSON, and the rebuild reads an object a caller may have changed.
- `docs/parameters.md` describes the shorter steps. The matching change to `CLAUDE.md` waits for the maintainer, and each pull request says so.
- The full suite passes on Python 3.11, 3.12, and 3.13. Nothing gets slower beyond noise.

## Pull request 1: the kinds ("Refs #227")

### Design

Each field names its kind as `dataclasses.field(metadata=...)`, with one of these private constants in `_config.py`:

| Constant | Fields |
| --- | --- |
| `_NUMBER`, `_WHOLE`, `_OPTIONAL_NUMBER`, `_BOOL` | the scalar fields |
| `_DAYS` | a whole number field that also counts days, checked against `_MAX_DAYS` |
| `_BY_SCORING_TYPE`, `_BY_MATCH_TYPE` | a mapping, with the enum it is keyed by |
| `_BY_GAME_LENGTH`, `_GAME_FORMATS`, `_LABEL` | `game_length_weights`, `allowed_game_formats`, and the two version labels, which have steps of their own |

After the class, `_declared_kinds(Config)` reads the metadata once. It raises `ConfigError` for a field with no known kind, so the import fails. The existing tuples (`_CONFIG_NUMBER_FIELDS` and the rest) and `_CONFIG_ENUM_KEYS` keep their names and are derived from it. Every hand-kept list is in field order today, so the derived ones are the same, and the checks run in the same order.

The checks read these module tables. They never read a config's own `__dataclass_fields__` or metadata. An instance can hide both.

`_store_enum_mappings` and `from_dict` loop over `_CONFIG_ENUM_KEYS` in place of naming the three mappings. The name each enum has in an error message moves to `_ENUM_KEY_LABELS`. `_enum_keyed` and `_rebuilt_mapping` do not change.

Range checks are not part of a kind. They stay in the check helpers, since their order and messages are the published behavior.

### Files that change

- `src/open_engine/_config.py`: as above.
- `tests/test_config_field_kinds.py`: new, see Proof.
- `tests/test_config_checks.py` and `tests/test_config_immutable.py`: the lists of field names come from the field annotations (`f.type`), not from the engine's tables, so they stay an independent check of the metadata. `DAY_FIELDS` is every whole number field whose name ends in `_days`, except `connectivity_min_contact_days`, which counts contact dates and has no day limit.
- `docs/parameters.md`: step 1 of "Adding a `Config` field" says to give the field its kind, and what a field that no kind covers needs by hand. Step 9 drops the two test lists that now come from the annotations, names the lists that are still kept by hand, and names the cases in which a test needs an exception.
- This plan.

`CAPS` in `scripts/check_parameter_caps.py` stays a list. Whether a retune may move a field is a decision for each field, and its test already fails when one is missing.

No changelog entry: nothing visible changes.

## Pull request 2: the modules ("Closes #227")

### Design

- `_parameter_sets.py`, above `_config.py` in import order: the form of a label, the table of published sets and their earlier fingerprints, reading a packaged file, and the checks on a parameter set. `Config.from_parameter_set` gets the checked values, the label, and the recorded fingerprint from it, builds the config with `cls.from_dict`, and compares the fingerprint. So the module never needs `Config`, and no import goes in a circle. It is given the names of the label fields, which `_config.py` derives.
- `_config_rebuild.py`, just below `_config.py`: `_require_config`, `_config_shape`, `_config_or_default`, `_rebuilt_config`, and their helpers. `_math.py`, `_engine.py`, `_replay.py`, and `_evaluation.py` import from it.
- `Config`, `_FrozenMapping`, the checks, and the conversion of stored JSON stay in `_config.py`. Pickles name the first two there, and the issue moves only the other two jobs. The file goes from about 1,400 lines to 1,100.

The public class methods, their signatures, and their docstrings stay on `Config`.

The two checks of the label, exactly a str and then one this release publishes, stay in `Config.published`. A subclass can override `published_sets()`, and the message for a label that is not published lists what that method returns. `_parameter_sets.py` only reads and parses the file.

### Files that change

- `src/open_engine/_config.py`, `_parameter_sets.py` (new), `_config_rebuild.py` (new), the four modules that import from it, and the module list in the docstring of `engine.py`.
- `scripts/check_wheel.py` (`PACKAGE_FILES`) and `scripts/check_installed_wheel.py` (an import).
- `tests/test_module_layout.py` and `tests/test_check_wheel.py`: the two new modules.
- `tests/test_config_rebuilt_at_entry.py`, `test_config_rebuilt_leaves.py`, `test_published_parameter_sets.py`, `test_parameter_sets.py`, `test_parameter_set_carry_over.py`, `test_parameter_set_binding.py`, `test_check_installed_wheel.py`: they patch or import a private name from the module that now holds it. No assertion changes. `test_published_parameter_sets.py` also gets the new tests under Proof.
- `docs/parameters.md`: the module that holds the tables. The command in step 5 becomes `git grep` over `src/open_engine/*.py` at the last tag, since the table is in `_config.py` at v1.0.0 and in `_parameter_sets.py` later. The command must work for both.

## Order of work

Pull request 1:

1. `tests/test_config_field_kinds.py`, red, and the test lists derived from annotations, green on the unchanged code.
2. The metadata, the derived tables, and the two loops.
3. `docs/parameters.md`.
4. The mutations, the gate on the three Python versions, the comparison, and the timings.

Pull request 2:

1. The layout and wheel tests with the new modules, red.
2. `_parameter_sets.py`, then `_config_rebuild.py`. Code moves without rewording where it can.
3. The test imports, `engine.py`, and `docs/parameters.md`.
4. The gate, the package job (sdist, wheel, and installed wheel checks), the comparison, and the timings.

## Risks

- A field in a table it was not in, or a table in another order, would change a check or which error comes first. A comparison over every pair of fields covers both.
- A field marked as a label skips `parameter_fingerprint()`, and a field of a kind with its own step gets no check without more code. A test ties each of those kinds to the fields its steps name.
- A test that patches a private name in the wrong module would pass without testing anything. In the second pull request each patched test is run twice with its patch broken: pointed at `_config.py`, and storing under a name nothing reads. It must fail. Three tests check that something does not happen: `test_a_none_config_is_not_rebuilt`, `test_player_summary_does_not_rebuild_the_config`, and `test_an_earlier_fingerprint_of_another_label_gets_no_advice`. They pass when a patch has no effect, so each one is also run with the engine changed to do that thing, and must fail.

## Proof

New tests in the first pull request, synthetic only:

- Each field's kind, and the enum a mapping is keyed by, matches its annotation.
- `_declared_kinds` raises `ConfigError`, naming the field, for a field with no kind and for one with an unknown kind.
- A copy of the package in which one field has no kind does not import, in a subprocess.
- The day fields are the ones named above.
- The label, game format, and game length kinds hold exactly the fields their steps name.
- An instance that carries its own `__dataclass_fields__` is still checked in full.

Mutations, each of which must fail a test or the import: remove one field's kind, give a number field `_WHOLE`, give a day field `_WHOLE`, give a bool field `_LABEL`, and key `match_weights` by `ScoringType`.

New tests in the second pull request, for a subclass of `Config` that overrides `published_sets()`. They pass on `main`, and the first two failed on the first version of the move:

- `test_the_message_names_the_labels_a_subclass_lists`
- `test_an_error_from_a_subclass_published_sets_propagates`
- `test_a_subclass_published_sets_runs_only_for_an_unpublished_str`

Outside the repository, against 106f2fc, on synthetic data: the comparison scripts of #229 and a new one for `Config`. The new one covers each field with 104 good and bad values of many types, every pair of fields with 169 pairs of values, `from_dict`, `from_parameter_set`, `published`, `replace`, rebuilt configs, extra and missing instance entries, subclasses, copies, and pickles.

Live drive: build, store, load, rebuild, and pickle a config, load `v1`, hit each adjacent pair of checks once, and run a replay with it.

Measured with a prototype of each pull request, on Python 3.13:

- Existing suite: 8,239 passed with the first prototype and no test edited. 8,249 passed with the second and only its listed test edits.
- 714,392 `Config` calls, of which 709,712 raise, with 1,927 distinct errors: 0 differ, for each prototype. 32 loads of pickles from `main` succeed, and the pickled bytes are equal.
- 8,048 evaluation and fit calls, 2,400 replay, resume, and live runs, 42,912 calls with bad rows, and 63,280 chance, share, and search calls: 0 differ, for each prototype.
- On `main`, the lists derived from annotations equal the lists the tests and the engine keep, in the same order.
- A trial field of each of five kinds, with no other edit, is checked, stored, converted, and rebuilt. With its kind removed, the import raises `ConfigError: Config.new_n declares no known kind`.
- The new command for step 5 prints the v1 line at v1.0.0.

Time in microseconds, best of 60 runs of 300 calls, as the range of three rounds:

| | main | first | second |
| --- | --- | --- | --- |
| `Config()` | 26.2 to 26.9 | 26.9 to 27.2 | 26.7 to 26.9 |
| `Config.from_dict` | 41.5 to 41.6 | 41.6 to 42.2 | 41.4 to 41.7 |
| `Config.published("v1")` | 111.6 to 112.5 | 111.1 to 111.8 | 112.0 to 112.3 |
| `RatingEngine(cfg)` | 45.9 to 46.5 | 46.0 to 46.2 | 44.3 to 44.6 |

Importing the package takes 39 to 40 ms in all three. Instructions in billions for main, first, and second: `replay` of 4,000 matches 3.15, 3.15, 3.15; live 2.05, 2.05, 2.05; `fit_scale` on 1,000 matches 8.35, 8.34, 8.32.

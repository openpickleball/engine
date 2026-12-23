# Plan: Carry-over rule for published parameter sets, and change caps (issue #48)

Risk tier: Medium. The only runtime change is the text of one `ConfigError`. The rest is a table, tests, a script, and docs. But the rule decides what a stored fingerprint means, which is provenance.

Plan approval: the maintainer pre-approved Medium and High plans for this run, as long as the plan stays within the issue. The rule and the cap values themselves are proposals: the pull request is held until the maintainer approves them on issue #48.

Domain skills: superpowers:test-driven-development: invoke. humanizer: invoke for the docs. django, django-ninja-api, django-allauth, django-celery, python-fastapi, react, react-native, expo, frontend-design, dataviz, claude-api, brevo: not applicable, because this is a standard library Python package with no service or UI.

PR #159 did the v1 part of the issue. This plan covers what its comments leave open. It adds no `Config` field: issue #196 adds the first one after it and must be able to follow the rule as written.

## The rule (wording for docs/parameters.md)

1. **When a set carries over.** A release may add a `Config` field only with a default that leaves every output unchanged: for the same input, every rating, RD, K, prediction, evaluation, calibration fit, and label is the same as without the field. Only the config itself and its fingerprints differ.
2. **What happens to the set.** Each published set keeps its label. Its file gains the new field at that default, no other value changes, and its new parameter fingerprint is recorded. The earlier fingerprint stays on record for good, in PARAMETERS.md and in the engine's table.
3. **What it means for ratings.** Every fingerprint on record for a label names the same published values. A rating stored with an earlier one stays valid, and the carry-over needs no re-rate and no shift report.
4. **What never carries over.** Removing or renaming a field, or changing how a value is written, needs a new major version. The old label is retired and never reused, and the values continue only under a new label with its own register entry. A field whose default would change an output is not added that way: add it with a default that changes nothing, then turn it on in a new set.

What it means for a pin from release 1.0.0 once a later release has carried v1 over:

| Pin | Meaning |
| --- | --- |
| A stored parameter fingerprint, `f9149f3c38a01efc` | Still names v1. Trust a stored label when its fingerprint is the set's current one or is on the set's "Earlier parameter fingerprints" line in PARAMETERS.md. |
| A snapshot | Does not load, with `SnapshotError`. This is already so for any snapshot from another release under the default `Config.version`. A full replay rebuilds it. The carry-over does not change what that replay gives. |
| A `v1.json` file from 1.0.0 | Does not load in the later release, with a `ConfigError` that says the fingerprint is an earlier one of the same set and names `Config.published("v1")`. It still loads in 1.0.0. |

## Design

- `_config.py`: a private table next to `_PUBLISHED_PARAMETER_SETS`:

  ```python
  # (label, earlier fingerprint, names of the fields the change after it added), oldest first
  _EARLIER_PARAMETER_FINGERPRINTS: tuple[tuple[str, str, tuple[str, ...]], ...] = ()
  ```

  It is empty now, since nothing has carried over yet. Only released fingerprints go in it: a second field added before the same release joins the last entry's names.
- `Config.from_parameter_set`, at the existing published fingerprint check: when the recorded fingerprint is in the table for that same label, the message also says so and names `Config.published("<label>")`. Same class, same place in the order, no new check. Accepting the old file instead was considered: it would need a second set of values in the loader, and `Config.published` already gives the caller the same config.
- No new public API. The stored-fingerprint lookup is a table in the register; the backend pins one release and can read it there.
- `tests/test_parameter_set_carry_over.py`:
  - `carry_problems(...)`, a pure function: for one label, start from the file's parameters, hash them and compare with the current fingerprint, then walk the label's entries newest first, removing each entry's added fields and comparing the hash with that entry's fingerprint. The walk must end at the label's first released fingerprint, and pass every released one. The test writes them out in `RELEASED`, which holds only fingerprints a release shipped: a new set's row is empty until its release, and such a set can have no earlier fingerprint. The rows and entries of a retired label stay, and `RETIRED` in the test names it. Each added field must be at its `Config()` default in the file, or at the value `EARLIER_DEFAULTS` in the test records if a later release changed that default. So an old value that changed, a rename, a removal, or an earlier fingerprint left off the record all fail.
  - It runs on the packaged sets, and on made-up carry-overs of v1: one added field, two carry-overs in a row, two fields in one release (all pass); a changed old value, a renamed field, a removed field, a missing entry, an entry for a set no release shipped, a wrong added name, an added field off its default (all fail, each with its named problem).
  - Pinned outputs: `OUTPUTS`, one digest per section for `Config()` and for every published set, over a synthetic ledger. Sections: match results, replayed state (snapshot without versions and fingerprints), player summaries and reliability paths (at the replay date and after 30, 180, and 400 idle days, without provenance fields), predictions, evaluation, and fits. The ledger has singles, doubles, and category matches, both scoring types, every match type, repeats, an imported seed, rejected rows, and long gaps. A carry-over must leave every digest as it is. The test fails when a published set has no pinned digests.
  - The register lists each earlier fingerprint in its set's section, on a fixed-form line.
  - One changed `Config` value per case moves each section's digest, so the pins are not blind.
  - A 1.0.0 file under patched tables raises the new message; an earlier fingerprint of another label does not get it.
- Two tests in `tests/test_parameter_sets.py` rebuild the pre-`parameter_fingerprint()` hashes from the current fields. They drop the fields added since, from the table, so they keep passing after a carry-over.
- The trial found pins that the steps must also name: ten test files pin the full `Config.fingerprint()` (most move in every release), two of them and no others pin a snapshot digest that holds it, and `tests/test_refactor_parity.py` pins digests of `to_dict()`. The steps list each one. The tests stay as they are.
- A second trial, with a mapping field, found three more places for the steps: the loop of `Config._store_enum_mappings`, `_CONFIG_ENUM_KEYS`, and `MAPPING_FIELDS` in `tests/test_config_immutable.py`. The steps also check the last release tag for a released fingerprint, and a test keeps the published sets in label order.
- `scripts/check_parameter_caps.py`: `CAPS`, one entry for every `Config` field but the version labels, and `cap_problems(current, candidate) -> list[str]`. Command line: `python scripts/check_parameter_caps.py v1 candidate.json`, where each argument is a published label or a JSON file with a `parameters` object. Exit 0 within the caps, 1 with one line per problem. A script and not a public function, because the caps are a governance choice that must stay easy to change, and an exported function would put them under the stability promise.
  - A mapping field is checked key by key, and an added or removed key is a problem. A relative cap allows `abs(new - old) <= cap * abs(old)`, with a 1e-9 relative allowance so a move of exactly the cap passes despite float rounding.
  - `tests/test_check_parameter_caps.py`: every non-label field has a cap and no other name does (so a new field needs one); at, under, and over each kind of cap, both directions; mapping keys; fixed fields, `None` included; the command line; the table in docs/parameters.md matches `CAPS`; and each published set is within the caps of the one before it, except for a move listed in `APPROVED_MOVES`, which is empty.

## Proposed caps, per retune

| Fields | Cap | Reason |
| --- | --- | --- |
| `k_min`, `k_max` | 20% of the current value | A match's rating step scales with K, so no step grows or shrinks by more than about a fifth from K alone. v1 set K about 10% below the defaults. |
| `win_calibration_by_scoring`, each value | 20% | Moves no win probability by more than 5 percentage points, whatever the rating gap. |
| `rd_min`, `rd_max`, `new_player_rd`, `external_seed_rd`, `category_seed_rd`, `rd_shrink_per_match`, `rd_growth_per_day` | 20% | They set K through RD, so they get K's cap. |
| `game_length_weights`, each value, `game_count_bonus`, `max_information_multiplier` | 20% | They scale a match's weight, and so its step, as K does. |
| `win_weight` | 0.10, absolute | Its value is 0, so a relative cap would never let it move. At 0.10 a match's performance moves by at most 0.10. |
| Every other field | no move | A declared policy, the meaning of a rating gap (`scale_by_scoring`), or a label. A retune's accuracy gate is no evidence for these. A change to one is its own decision. |

A move past a cap is published only when maintainers approve it and the set's register entry records the move, the evidence, and the reason.

## Acceptance criteria

1. `docs/parameters.md` states the carry-over rule, what it means for a stored fingerprint, a snapshot, and a parameter set file from 1.0.0, and the steps for a pull request that adds a field. No doc under `docs/`, and not the README, still says the question is undecided. `CLAUDE.md` does until the maintainer approves its edit: this run may not change that file on its own, so the pull request gives the proposed wording.
2. A test enforces the rule on the packaged sets, and is shown to fail for each forbidden change.
3. The rule, the tests, and the steps work for a real new field. Proved by a trial in a scratch copy that adds an off-by-default field by the documented steps; the full suite then passes with only the documented edits.
4. A 1.0.0 parameter set file in a release that carried the set over raises a `ConfigError` that says what to do.
5. The change-cap helper checks a candidate against the current set, has tests, and covers every field. The docs give each cap and its reason.
6. No `Config` field, default, fingerprint, rating, or public name changes. `tests/api_surface.txt` is unchanged.

## Files that change

- `src/open_engine/_config.py`: the table, the message, and the `Config` and `parameter_fingerprint` docstrings where the rule makes them incomplete.
- `tests/test_parameter_set_carry_over.py`, `tests/test_check_parameter_caps.py` (new), `tests/test_parameter_sets.py`.
- `scripts/check_parameter_caps.py` (new).
- `docs/parameters.md`, `docs/behavior.md` (Stability, Config validation, the production requirements), `docs/model.md`, `docs/releasing.md` (add the released fingerprint to the test), `PARAMETERS.md` (the retune rule and an earlier fingerprints line for v1: none yet), `README.md`, `CHANGELOG.md`.

## Order of work

1. The carry-over tests, red, then the table and message.
2. The pinned outputs, taken from this branch before any engine edit.
3. The caps tests, red, then the script.
4. Docs, register, changelog.
5. The full gate, then the trial of criterion 3 in a scratch copy, which is never committed.

## Risks

- The pinned outputs can miss an effect the synthetic ledger does not reach. The docs say so: a new field also needs its own test that its default matches the behavior without it.
- An intended change to an output in an unrelated pull request moves the pins. The docs say to land it separately from a new field, so the pins never move in the pull request that carries a set over.
- Not done: automatic migration of an old file, a public lookup of earlier fingerprints, and issue #196's field.

## Proof

- Criterion 1: read, plus `grep -rn "not decided" docs README.md`, which must find nothing about carry-over.
- Criteria 2 and 4: `tests/test_parameter_set_carry_over.py`.
- Criterion 3: the trial's diff and its full suite output.
- Criterion 5: `tests/test_check_parameter_caps.py`, and the script run on v1 against v1, a small move, and a large move.
- Criterion 6: the existing pins, and `git diff origin/main -- tests/api_surface.txt` empty.

Measured on the default branch:

- `pytest -n auto`: 6913 passed.
- Largest change in `sigmoid(a * x)` when `a` moves 20%, over `x` from 0 to 9 in steps of 0.001: 0.0407 up, 0.0498 down. At 25% down it is 0.0640. So 5 percentage points holds at 20%.

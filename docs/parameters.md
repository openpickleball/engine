# Maintenance and parameter versioning

Status: reference implementation. The engine's output is not an OPEN rating, and no OPEN rating is live. Ratings can change: parameters are retuned on the [schedule](#schedule) below. The ratings come from one club's closed pool, and ratings from pools that share no players are not comparable. This page sets the rules a published parameter set follows. Following them does not make engine output an OPEN rating.

A parameter set is a named group of `Config` values, such as `v1`. The sets live in `src/open_engine/params/` and ship in the package, so an installed wheel loads them without a repository checkout. [PARAMETERS.md](../PARAMETERS.md) lists each one with its values, data, evidence, and fingerprints.

## Identity

A config has two labels and two fingerprints.

- `Config.version` is the package version. It changes in every release.
- `Config.params_version` is the parameter set label, `v<N>`, or `None`. `None` means the config is not a published set. Any config can carry any label, so a label alone proves nothing.
- `Config.parameter_fingerprint()` hashes every field but those two labels. It names the parameter values. The same values under another label, or under another release that does not change the `Config` payload, give the same fingerprint.
- `Config.fingerprint()` hashes every field, both labels included. It names the exact config.

A label is trusted only when the parameter fingerprint is one published for that set. A set can have more than one: PARAMETERS.md lists the current one and every earlier one ([why](#a-release-that-changes-the-config-payload)).

## What a shown rating carries

Every `PlayerSummary` carries `config_version`, `params_version`, and `parameter_fingerprint`, taken from the engine's config. Every replay's `ReplayInfo` carries the config version, both fingerprints, and `params_version`. So a shown rating names the parameter set for people, the values hash that checks the label, and the release.

Take the engine version from the installed package (`open_engine.__version__`), not from `config_version`. A caller can set `Config.version` to any str without changing the parameter fingerprint.

## The file format

Each set is one file, `src/open_engine/params/v<N>.json`, named after its label. It is JSON with sorted keys and a two-space indent, ending in a newline. The loader reads three keys:

- `params_version`: the label, such as `"v1"`.
- `parameter_fingerprint`: the recorded `parameter_fingerprint()` of the values in this release.
- `parameters`: the config's `to_dict()` output without `version` and `params_version`.

The other keys are provenance for people, and the loader does not read them: `frozen_on` (the data freeze date), `data` (match counts, dates, and the data version), `fitted_on_engine` (the engine release, commit, and fingerprints the evaluation ran with), and `evidence` (where the evaluation record lives). A set that no data was fitted for, such as `v2`, has no `frozen_on`, `data`, or `fitted_on_engine`. It has `derived_from` instead (the label of the set it comes from, and a note on what changed), and its `evidence` names the decision and the check behind it. A file never holds match data.

## The loader

`Config.published(label)` loads a set this release publishes from the installed package:

```python
from open_engine import Config

Config.published_sets()  # ("v1", "v2")
cfg = Config.published("v1")
cfg.parameter_fingerprint()  # "f9149f3c38a01efc"
```

`published` takes only a label in `published_sets()`. Any other label raises `ConfigError`, the error `from_parameter_set` raises for a label this release does not publish. It reads the packaged file and passes its parsed JSON to `Config.from_parameter_set(data)`, so the packaged file gets every check below.

`Config.from_parameter_set(data)` takes a parsed file (`json.loads` output) and reads no file itself. It checks the file's label and recorded fingerprint against the sets this release publishes, a table in the engine. The label must name a published set, and the recorded fingerprint must be the one published for it. Then it builds the config with `version` set to the running package version and `params_version` set to the file's label, and checks that the built config's `parameter_fingerprint()` equals the recorded one. So a file cannot pass other values off as a published set or relabel one, which a label set by hand cannot promise. Any failure raises `ConfigError`. A label inside `parameters` is rejected, so the values cannot override the file's label. [Config validation](behavior.md#config-validation) lists every check in order.

Publishing a new set needs an engine release that adds its file under `src/open_engine/params/`, its entry in PARAMETERS.md, and its entry in the engine's table, together. The same pull request adds the set to `OUTPUTS` in `tests/test_parameter_set_carry_over.py`, and to `RELEASED` there with an empty row (`()`), since no release has shipped it yet. The release fills the row ([releasing.md](releasing.md#making-a-release)). CI builds the wheel, installs it alone in a clean environment, and loads every published set from it.

## A published set never changes

A published set's values never change. Retuning, or [a change of units](#a-change-of-units), publishes a new label, and the earlier sets keep their values. The loader enforces this: `Config.published` and `Config.from_parameter_set` load a set only when its values match the parameter fingerprint published for its label, so a config loaded through them always has the published values. A label set by hand proves nothing (see [Identity](#identity)). A change to the `Config()` defaults is a different matter: it comes in a minor release and is recorded in the changelog. Both rules are part of the stability promise ([Stability](behavior.md#stability)). A release that adds a `Config` field changes the set's fingerprint but none of its values: the set [carries over](#a-release-that-changes-the-config-payload) under the same label.

## Why `Config()` is not v1

A new set replaces the `Config()` defaults only when it passes the default-change rule. The rule is fixed before the evaluation runs. It compares `Config()` against the new set on held-out matches, with a bootstrap interval on the difference in Brier score and in log loss. The gain bar needs the lower bound of the improvement above 0 on Brier score or on log loss. The non-inferiority bar needs the Brier lower bound above -0.005.

v1 did not clear the gain bar. It passed the non-inferiority bar, a Brier lower bound above -0.005, so it is no worse on Brier within that margin, but it is not shown to be better. So `Config()` keeps its defaults, and v1 ships as a named set that a caller loads on purpose. PARAMETERS.md has the numbers.

`v2` was not put through the rule. It is a [change of units](#a-change-of-units) from `v1` and makes no claim to predict better, so it does not replace the defaults either.

## Existing ratings when a set changes

When a new parameter set goes live, authoritative ratings are rebuilt by a full replay of the whole ledger under it. There is no mode that applies a new set to future matches only.

- Authoritative ratings already come from full scheduled replays.
- A rating must be reproducible from one ledger, one config, and one engine version. Mixing sets would make a rating depend on when a match was played relative to a parameter change.
- `RatingEngine.from_snapshot` refuses a snapshot whose `replay_info` has a `params_version` or `parameter_fingerprint` that differs from the given config. So a resume cannot carry state from the old set forward.

Before a re-rate goes live, the shift by percentile is published: the old ratings against the new ones on the same ledger. For v1 and v2 no shift report is needed, because no OPEN rating has been published, so there is nothing to shift.

A release that changes a rating rule, so that the same ledger and config can give other ratings, follows the same rule: a full replay, and a published shift by percentile before the re-rate goes live. A security fix may go live first, with the report published after it. No report is needed while no OPEN rating has been published.

## Evidence each new set needs

A new set needs two things, both produced by the evaluation outside this repository, since it reads real match data:

- A gate on held-out data, fixed before the run. For a set that would replace the defaults, that is the default-change rule above. Tuning and scoring on the same matches does not count.
- A shift report: how ratings move by percentile under the new set, on the same ledger.

The register entry cites the evaluation record by repository and path.

The one exception is [a change of units](#a-change-of-units), which has its own evidence.

## A change of units

A change of units publishes a new set that says the same thing in other numbers. It multiplies every scale, `k_min`, `k_max`, and each gap filter that is on (`max_singles_rating_gap`, `max_doubles_partner_gap`) by one factor, and it can move `default_rating`, `min_rating`, and `max_rating`. It changes no other field. It is not a retune, and it is never described as an accuracy gain. In place of the held-out gate, it needs:

- A check that predictions do not change: on synthetic matches that meet the conditions in [What a rating means](model.md#what-a-rating-means) ("Scale and K together"), the new set gives the same predictions as the set it comes from, up to float rounding. A test in this repository holds the check.
- A maintainer decision, recorded in an issue, that states the new meaning of a gap and why.

The register entry and `APPROVED_MOVES` list each move past a [change cap](#change-caps). The [rule for existing ratings](#existing-ratings-when-a-set-changes) applies as for any new set: a full replay, and a shift report once an OPEN rating has been published, since the numbers move. A seed rating in the old units is re-expressed before that replay, as the conditions say, since the engine takes a seed's rating as it is.

`v2` is the first one (issue #249).

## Change caps

Each parameter has a cap on how far it may move in one retune, measured from the current published set. The two version labels have none.

| Fields | Cap | Reason |
| --- | --- | --- |
| `k_min`, `k_max` | 20% of the current value | A match's rating step scales with K, so no step grows or shrinks by more than about a fifth from K alone. v1 set K about 10% below the defaults. |
| `win_calibration_by_scoring`, each value | 20% | Moves no win probability by more than 5 percentage points, whatever the rating gap. |
| `rd_min`, `rd_max`, `new_player_rd`, `external_seed_rd`, `category_seed_rd`, `rd_shrink_per_match`, `rd_growth_per_day` | 20% | They set K through RD, so they get K's cap. |
| `game_length_weights`, each value, `game_count_bonus`, `max_information_multiplier` | 20% | They scale a match's weight, and so its step, as K does. |
| `win_weight` | 0.10, absolute | Its value is 0, so a relative cap would never let it move. At 0.10 a match's performance moves by at most 0.10. |
| Every other field | no move | A declared policy, the meaning of a rating gap (`scale_by_scoring`), or a label. A retune's accuracy gate is no evidence for these. A change to one is its own decision. |

A move of exactly the cap is allowed. In a mapping field, each value has its own cap, and no key is added or removed. A 20% cap on a value of 0 allows no move.

`scripts/check_parameter_caps.py` checks a candidate against the current set. Each argument is a published label or a JSON file with a `parameters` object:

```bash
python scripts/check_parameter_caps.py v2 candidate.json
```

It prints one line per problem and exits with 1, or exits with 0 when every move is within its cap. `tests/test_check_parameter_caps.py` checks each published set against the one before it.

A move past a cap is published only when maintainers approve it and the set's register entry records the move, the evidence, and the reason. The pull request that publishes it lists the move in `APPROVED_MOVES` in that test.

## Schedule

Early on, parameters are retuned at data milestones, such as 5,000, 10,000, and 25,000 matches. Once they settle, they are retuned every six months. A retune ships only when its gate passes.

## A release that changes the `Config` payload

Adding, removing, or renaming a `Config` field changes every parameter fingerprint, the published ones included. Changing how `to_dict()` writes a value changes every fingerprint whose values it touches. A published file then fails to load until the set is carried over or retired.

### The carry-over rule

1. **When a set carries over.** A release may add a `Config` field only with a default that leaves every output unchanged: for the same input, every rating, RD, K, prediction, evaluation, calibration fit, and label is the same as without the field. Only the config itself and its fingerprints differ.
2. **What happens to the set.** Each published set keeps its label. Its file gains the new field at that default, no other value changes, and its new parameter fingerprint is recorded. The earlier fingerprint stays on record for good, in PARAMETERS.md and in the engine's table.
3. **What it means for ratings.** Every fingerprint on record for a label names the same published values. So the carry-over itself needs no re-rate and no shift report for a rating stored with an earlier one. A release that also changes a rating rule follows [the rule for existing ratings](#existing-ratings-when-a-set-changes).
4. **What never carries over.** Removing or renaming a field, or changing how a value is written, needs a new major version. The old label is retired and never reused, and the values continue only under a new label with its own register entry. A field whose default would change an output is not added that way: add it with a default that changes nothing, then turn it on in a new set.

What it means for a pin from release 1.0.0 once a later release has carried v1 over:

| Pin | Meaning |
| --- | --- |
| A stored parameter fingerprint, `f9149f3c38a01efc` | Still names v1. Trust a stored label when its fingerprint is the set's current one or is on the set's "Earlier parameter fingerprints" line in PARAMETERS.md. |
| A snapshot | Does not load, with `SnapshotError`. This is so for a snapshot from any other release, under any `Config`, since its `engine_version` differs. A full replay rebuilds it. The carry-over does not change what that replay gives. |
| A `v1.json` file from 1.0.0 | Does not load in the later release, with a `ConfigError` that says the fingerprint is an earlier one of the same set and names `Config.published("v1")`. It still loads in 1.0.0. |

The engine keeps the earlier fingerprints in `_EARLIER_PARAMETER_FINGERPRINTS` in `src/open_engine/_parameter_sets.py`. `tests/test_parameter_set_carry_over.py` checks the rule. From each packaged file it removes the added fields, step by step, and the rest must hash to each earlier fingerprint, back to the first one a release shipped. A set that no release has shipped yet has no earlier fingerprint.

### Adding a `Config` field

The pull request that adds the field carries every published set over. It changes no output: a change to one that is meant to happen goes in another pull request, before or after. In the steps, "old" is a fingerprint before the change and "new" is the one after it.

1. In `src/open_engine/_config.py`, add the field at the end of `Config`, with a default that changes nothing. Declare its kind as `field(default=..., metadata=<kind>)`, or with `default_factory=` for a mapping. The package does not import while a field has no kind.

   | Kind | Field |
   | --- | --- |
   | `_NUMBER`, `_WHOLE`, `_OPTIONAL_NUMBER`, `_BOOL` | a number, a whole number, a number or `None`, a bool |
   | `_DAYS` | a whole number of days, at most the largest day count |
   | `_BY_SCORING_TYPE`, `_BY_MATCH_TYPE` | a mapping with one number for each member of that enum |

   For these kinds, the type check, the stored value, `Config.from_dict`, and the rebuild of a caller's config need no other code. These parts still need work by hand:

   - A range check goes in the `Config` check helper for the field's group. Name it in that helper's docstring.
   - A mapping keyed by another enum needs a new kind constant, and a name for the enum's members in `_ENUM_KEY_LABELS`.
   - A mapping keyed by whole numbers has the kind `_BY_GAME_LENGTH`, which checks only that it is a mapping of finite numbers. It needs its own store step, like `Config._store_game_lengths`, and its own conversion in `Config.from_dict`. The code there handles `game_length_weights` alone.
   - A type that no kind covers, such as `int | None`, needs a kind constant, with its name in `_FIELD_KINDS`, and a check. The rest depends on its values:
     - A number is also stored through `_plain_number` in `Config._check_scalar_fields`, before its check.
     - A value whose `to_dict()` form is not its own type needs a conversion in `Config.from_dict`, and a case in `norm()` if that has none for it.
     - A value that is not `None`, a bool, a number, or a str needs a step in `_rebuilt_config` in `src/open_engine/_config_rebuild.py`.
   - `_GAME_FORMATS` and `_LABEL` are for the fields that have them now. The code names those fields one by one, so another one would not be checked.
2. In each `src/open_engine/params/v<N>.json`, add the field to `parameters` at its default, as `to_dict()` writes it. Keep the keys sorted. Change nothing else there yet.
3. Get the new fingerprints. The first line is for `Config()`, and there is one more for each set:

   ```bash
   python -c "import json, pathlib; from open_engine import Config; print('Config()', Config().parameter_fingerprint()); [print(p.stem, Config.from_dict({**json.loads(p.read_text())['parameters'], 'version': 'x', 'params_version': None}).parameter_fingerprint()) for p in sorted(pathlib.Path('src/open_engine/params').glob('*.json'))]"
   ```

4. Write each set's new fingerprint in its file's `parameter_fingerprint` and in its pair in `_PUBLISHED_PARAMETER_SETS` in `src/open_engine/_parameter_sets.py`.
5. For each set, check whether the last release shipped the old fingerprint:

   ```bash
   git fetch --tags origin && git grep '"<old>"' "$(git describe --tags --abbrev=0 --match 'v*' origin/main)" -- ':/src/open_engine/*.py'
   ```

   It searches every module, since release 1.0.0 has the table in `_config.py`. Go on only when the command shows no error.

   - If it prints a line, a release shipped the old fingerprint. Add `("v<N>", "<old>", ("<field>",))` at the end of `_EARLIER_PARAMETER_FINGERPRINTS`. If `RELEASED` in `tests/test_parameter_set_carry_over.py` does not list the old fingerprint, add it at the end of the set's row.
   - If it prints nothing, no release shipped it. Add no entry. Add the field's name to the set's last entry, or do nothing more here when the set has no entry.

   Fields added in one pull request go in one entry, such as `("<field>", "<other field>")`.
6. In [PARAMETERS.md](../PARAMETERS.md), for each set, put the new fingerprint in the "File:" line and under "Fingerprints", with the new one for `Config()`. Add the old one at the end of the "Earlier parameter fingerprints, oldest first:" line, in backticks. Entries are separated by a comma and a space, and the first replaces "none". Skip that line when step 5 added no entry.
7. Replace the old fingerprints that pin the current values, for the sets and for `Config()`:
   - `V1_FINGERPRINT` in `scripts/check_installed_wheel.py`.
   - `V1_FINGERPRINT` in `tests/test_parameter_sets.py`, `tests/test_parameter_set_binding.py`, and `tests/test_published_parameter_sets.py`, and `DEFAULT_FINGERPRINT` in the first. `V2_FINGERPRINT` in `tests/test_v2_units.py`.
   - The asserted fingerprints in `tests/test_parameter_identity.py`, `tests/test_verified_reliability_cap.py`, and `tests/test_check_installed_wheel.py`.
   - The example under [The loader](#the-loader) on this page, and step 4 of "Making a release" in [releasing.md](releasing.md).
8. Leave the fingerprints that are history: `_EARLIER_PARAMETER_FINGERPRINTS`, `RELEASED`, `CHANGELOG.md` entries already there, `docs/plans/`, the table of pins from 1.0.0 above, and in PARAMETERS.md the "Earlier parameter fingerprints" lines and the evaluation's fingerprints. Leave the inputs of the tests that reject a malformed fingerprint too. `git grep <old>` then finds only these.
9. Add the field to the lists and tables that need it:
   - `CAPS` in `scripts/check_parameter_caps.py` (`None` for no move). A field with a cap also goes in the table under [Change caps](#change-caps).
   - `_other_value` in `tests/test_parameter_identity.py`, when the default is not a bool, an int, or a float (`None` and every mapping included), or when a small step from the default breaks its range.
   - `expected` in `test_defaults_and_fingerprint_do_not_change` in `tests/test_config_checks.py`, for a field that is not a mapping.
   - `_extremes` in `tests/test_config_checks_review.py`, for a number or a mapping, at its upper bound.
   - `OPTIONAL_VALUES` in `tests/test_plain_numbers.py`, for an optional number.
   - The names in `test_config_bool_fields_exact` in `tests/test_exact_input_types.py`, for a bool.
   - `CONFIG_NUMBERS` in `tests/test_number_checks_real_type.py`, for a mapping.
   - For a mapping keyed by an enum: `MAPPINGS` in `tests/test_exact_input_review2.py`, and the cases of `test_config_rejects_enum_non_member_keys` in `tests/test_exact_input_review.py` and of `test_mapping_values_must_be_config_numbers` in `tests/test_config_checks.py`.

   The lists at the top of `tests/test_config_checks.py`, its `DAY_FIELDS`, `MAPPING_FIELDS` in `tests/test_config_immutable.py`, and the lists in `tests/test_config_field_kinds.py` come from the annotations. They need an edit only in these cases:
   - An annotation new to `Config` goes in `EXPECTED` in `tests/test_config_field_kinds.py` and in the lists at the top of `tests/test_config_checks.py`.
   - A second kind for an annotation already in `EXPECTED`, such as a str that is not a label, needs an exception for the field in the tests of that file that use `EXPECTED`.
   - The name of a `_DAYS` field ends in `_days`. A `_WHOLE` field with such a name is an exception that `tests/test_config_checks.py` and `tests/test_config_field_kinds.py` must name.
   - Another mapping keyed by whole numbers goes in `test_kinds_with_their_own_steps_hold_only_the_fields_those_steps_name`.
10. Run `python tests/test_api_surface.py` to record the new signature in `tests/api_surface.txt`.
11. Replace the pins that hash the whole `Config` payload or hold its `fingerprint()`. A version change moves none of them: they leave the version out or are computed with `PIN_VERSION` from `tests/helpers.py`, which stays as it is. Run the suite: each failing test prints the new value of the first pin it finds wrong. Take it only for the pins below, since any other failure is a real one, and repeat until they pass.
   - `Config.fingerprint()` pins: `tests/test_config_checks.py`, `tests/test_config_checks_review.py`, `tests/test_config_checks_review2.py`, `tests/test_config_float_override.py`, `tests/test_config_immutable.py`, `tests/test_exact_input_plain_unchanged.py`, `tests/test_float_summation.py`, `tests/test_int_config_overflow.py`, `tests/test_plain_numbers.py`, and `PIN_FINGERPRINT` in `tests/test_config_rebuilt_at_entry.py`.
   - Digests of a snapshot, which holds the fingerprints: `SNAPSHOT_SHA` in `tests/test_exact_input_plain_unchanged.py`, and `PIN_REPLAY_SHA` and `PIN_MID_SHA` in `tests/test_config_rebuilt_at_entry.py`.
   - Digests of `to_dict()` in `tests/test_refactor_parity.py`: "valid default" and "valid ints" in `CONFIG_EXPECTED`, and "plain" in `FROM_DICT_EXPECTED`.
12. Add the field to the parameter table in [model.md](model.md#parameters) and its range to [Config validation](behavior.md#config-validation). Add a changelog entry that names the field, its default, and the old and new parameter fingerprint of `Config()` and of each set.
13. Add a test that the default gives the same behavior as the engine without the field. Then run the whole suite. `OUTPUTS` in `tests/test_parameter_set_carry_over.py` must pass as it is: if a digest there moved, the default changes an output, and the field breaks rule 1.

`OUTPUTS` holds digests of the engine's outputs for `Config()` and each published set on a synthetic ledger. It can miss an effect that ledger does not reach, which is why step 13 asks for the field's own test.

If a later release changes the `Config()` default of a field added this way, the published sets keep the value they have. Record that value in `EARLIER_DEFAULTS` in the same test file.

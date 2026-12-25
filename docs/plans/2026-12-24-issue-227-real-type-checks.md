# Plan: Check mappings and snapshot labels by their real type (refs #227)

Risk tier: High, since it changes input checks. The diff is small.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Problem

`docs/behavior.md` ("Input types") says that an object whose `__class__` only claims a type is rejected with the entry point's own error. PR #237 made the number checks follow that rule. Three checks still do not:

- The mapping check in `Config(...)` uses `isinstance`, which reads `__class__`. An object that only claims to be a mapping can raise a plain `AttributeError` instead of `ConfigError`.
- `from_snapshot` compares `replay_info.config_version` and `replay_info.config_fingerprint` with the header before it checks their type.
- `Config.__eq__` also uses `isinstance`. `docs/behavior.md` ("Config validation") says that `==` never raises for a built config, but it can raise `AttributeError` for an object that only claims to be a `Config`.

## Acceptance criteria

- `Config(...)` judges each mapping field by its real type. An object that only claims to be a mapping gets `ConfigError` ("<field> must be a mapping"), and none of its own methods or properties run.
- Every real mapping is accepted as before: dict, `MappingProxyType`, `_FrozenMapping`, `UserDict`, a `Mapping` subclass, and a class registered with `Mapping.register`.
- In `replay_info`, `config_version` and then `config_fingerprint` must be exactly a str, each checked just before its own comparison. Another type gives `SnapshotError` "must be a str". A str that differs keeps "must equal ...". The order of the checks stays.
- When `other` only claims to be a `Config`, `Config.__eq__` does not read it and gives `NotImplemented`. So `Config == other` is False, with no error, unless `other` has its own `__eq__`, which Python then asks. A `weakref.proxy` of an equal `Config` still compares equal that way. A real `Config` subclass compares as before.
- Every valid input keeps its result, and every other bad input keeps its error class, message, and order. One exception: the mapping check and `==` no longer read an object's `__class__`, so an error that came from reading or using it no longer appears. A real mapping that got such an error is now judged like any other.
- No signature, field, `Config` value, fingerprint, digest, or snapshot schema changes. `snapshot_version` stays 9.
- The full suite passes on Python 3.11, 3.12, and 3.13.

Intended changes in outcome, listed in the changelog:

- `weakref.proxy` of a mapping, or another wrapper that is not itself a mapping, was accepted by `Config(...)` and is now rejected. Pass the mapping itself, or a dict of it.
- A str subclass equal to the header's label was accepted in `replay_info` and is now rejected, as it already is in the header and in `parameter_fingerprint`. JSON never gives one.
- A value of any other type in those two labels now always raises, with the message "must be a str" and not "must equal ...".
- `==` between a `Config` and an object that only claims to be one could raise `AttributeError` or compare equal. It is now False unless the object's own `__eq__` says otherwise.

## Files that change

- `src/open_engine/_config.py`
  - `_read_mapping_pairs`: `issubclass(type(value), Mapping)`. The abstract class still accepts a registered type.
  - `Config.__eq__`: `issubclass(type(other), Config)`, with a cast for mypy.
  - Docstrings where they state the rule.
- `src/open_engine/_snapshot.py`, `_snap_replay_info`: `_snap_str` for both labels, each before its own comparison, and the docstring's order.
- `tests/test_real_type_checks.py`: new, see Proof.
- `docs/behavior.md`: the mapping rule in "Config validation", and the two labels in the `from_snapshot` checks.
- `CHANGELOG.md`: an entry under "Fixed".

Checked and left as they are: `allowed_game_formats` and its pairs, `from_dict`, `from_parameter_set`, seeds, matches, game formats, and the header labels already test the real type. `norm()` and the range checks in `_config.py` read values that `Config` has already stored in its own types. `_ledger.py` reads validated rows. `_config_enum_key` stays as it is: a change there is out of scope. `ReplayInfo` is an output dataclass, which is not an input ("Input types").

## Order of work

1. The new test, committed alone while it fails.
2. The fix and its docstrings.
3. `docs/behavior.md` and the changelog.
4. The gate on Python 3.11, 3.12, and 3.13, then the comparisons and timings.

## Risks

- A real mapping that is no longer accepted. The test and the comparison pass each kind listed above.
- A changed message or order. The comparison covers adjacent pairs of failures, such as a wrong-typed label with a wrong `as_of` or a wrong `params_version`.
- Slower construction. `Config()`, `from_dict`, `published`, and `from_snapshot` are timed before and after.

## Proof

`tests/test_real_type_checks.py` covers each criterion above, for each mapping field and each label. It also pins the accepted mappings, the order of the label checks, that none of a rejected mapping's own methods or properties run, and that `==` still asks the other object's own `__eq__`. The cases for rejected objects fail without the fix. No test pins a fingerprint or a whole snapshot digest.

The comparison with `main` at e63b06a repeats the scripts used for the earlier pull requests of this issue: configs, evaluation, error order, replays, resumes, snapshots, digests, and bad matches at every entry point. A new script adds every kind of real mapping, other wrong types in each mapping field, and wrong values in every `replay_info` field, alone and in pairs. Outcomes must match exactly, except those listed as intended.

Measured on `main` at e63b06a, Python 3.13:

- An object that only claims to be a dict, as each of the four mapping fields: `AttributeError`, and its `__class__` property ran.
- `UserDict` and `weakref.proxy(UserDict)` as each of the four mapping fields: accepted.
- `Config() == other`, where `other` only claims to be a `Config`: `AttributeError`.
- `replay_info.config_version` and `config_fingerprint` as 5 or None: `SnapshotError` "must equal ...". As an equal str subclass: accepted.

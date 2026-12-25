"""
The published parameter sets: their table, their packaged files, and the checks on one.

Config.published() and Config.from_parameter_set() call this module. It never
builds a Config: from_parameter_set() does, from the values this module returns,
and then checks that they hash to the recorded fingerprint.

Reference implementation: outputs are not OPEN ratings, and ratings are
provisional (see "Status" in docs/behavior.md).
"""

from __future__ import annotations

import importlib.resources
import json
import re
from typing import cast

from ._errors import ConfigError
from ._validation import _type_name
from ._version import __version__

# The form of Config.params_version: v, then a positive whole number in
# ASCII digits with no leading zero. fullmatch, so no trailing newline passes.
_PARAMS_VERSION = re.compile(r"v[1-9][0-9]*")
_PARAMS_VERSION_FORM = (
    "params_version must be None or v<N>, with N a positive whole number "
    "and no leading zero, such as v1"
)
# The package that ships the parameter set files, and their directory in it.
_PACKAGE = "open_engine"
_PARAMS_DIRECTORY = "params"
# The keys Config.from_parameter_set() reads from a parameter set.
_PARAMETER_SET_KEYS = ("params_version", "parameter_fingerprint", "parameters")
# The form of a Config.parameter_fingerprint(): 16 lowercase hex characters.
_FINGERPRINT_FORM = re.compile(r"[0-9a-f]{16}")
# The parameter sets this release publishes, as (params_version,
# parameter_fingerprint) pairs in label order. A new set is published by
# adding its file under src/open_engine/params/, its PARAMETERS.md entry,
# its path in PACKAGE_FILES in scripts/check_wheel.py, and its pair here,
# in one release. tests/test_parameter_set_binding.py checks that this
# table and the packaged files match.
_PUBLISHED_PARAMETER_SETS: tuple[tuple[str, str], ...] = (("v1", "f9149f3c38a01efc"),)
# The fingerprints published sets had in earlier releases, as (label, earlier
# parameter_fingerprint, names of the fields the change after it added),
# oldest first. A release that adds a Config field carries each set over: the
# pair above takes the new fingerprint, and the old one stays here for good.
# Only released fingerprints go here, so a second field added before the same
# release joins the last entry's names. docs/parameters.md, "A release that
# changes the Config payload", has the rule and the steps, and
# tests/test_parameter_set_carry_over.py checks them.
_EARLIER_PARAMETER_FINGERPRINTS: tuple[tuple[str, str, tuple[str, ...]], ...] = ()


def _published_labels() -> tuple[str, ...]:
    """The labels of the parameter sets this release publishes, in label order."""
    return tuple(label for label, _ in _PUBLISHED_PARAMETER_SETS)


def _packaged_parameter_set_text(label: str) -> str:
    """The text of the packaged file for a published label, read as UTF-8."""
    resource = importlib.resources.files(_PACKAGE) / _PARAMS_DIRECTORY / f"{label}.json"
    return resource.read_text(encoding="utf-8")


def _published_parameter_set(label: object) -> dict[str, object]:
    """
    The parsed JSON of a published set's packaged file, not checked.

    Raises ConfigError for a label that is not exactly a str or that this
    release does not publish, then for a file that is missing, unreadable, or
    not JSON. The value can be any JSON type: _checked_parameter_set rejects
    one that is not a dict.
    """
    if type(label) is not str:
        raise ConfigError(f"Parameter set label must be exactly a str, not {_type_name(label)}")
    # Only a label from the table names a file, so no caller string
    # reaches a path, and the message never grows with the input.
    if label not in dict(_PUBLISHED_PARAMETER_SETS):
        raise ConfigError(
            "Parameter set label is not a parameter set this release publishes"
            f" (it publishes {', '.join(_published_labels())})"
        )
    try:
        data: dict[str, object] = json.loads(_packaged_parameter_set_text(label))
    except (OSError, ValueError, RecursionError) as exc:
        raise ConfigError(
            f"Parameter set {label} could not be read from the installed package: {exc}"
        ) from exc
    return data


def _checked_parameter_set(
    data: object, label_fields: tuple[str, ...]
) -> tuple[dict[str, object], str, str]:
    """
    A parameter set's values for Config.from_dict(), its label, and its fingerprint.

    label_fields names the version labels, which the set's parameters must not
    hold. Raises ConfigError for each failure that Config.from_parameter_set()
    lists before a from_dict() failure, in that order. The values are not
    checked: the caller builds the config from them and checks that it hashes
    to the fingerprint.
    """
    # Exactly dict and exactly str keys, as in Config.from_dict(), checked
    # before any lookup so no caller code runs.
    if type(data) is not dict:
        raise ConfigError(
            f"Parameter set must be a mapping, exactly a dict, not {_type_name(data)}"
        )
    odd = sorted({_type_name(key) for key in data if type(key) is not str})
    if odd:
        raise ConfigError(f"Parameter set has unknown keys: keys of type {', '.join(odd)}")
    missing = sorted(set(_PARAMETER_SET_KEYS) - set(data))
    if missing:
        raise ConfigError(f"Parameter set has missing keys: {', '.join(missing)}")
    label = data["params_version"]
    recorded = data["parameter_fingerprint"]
    params = data["parameters"]
    # A None label would load as an unlabelled config, so the label
    # must be a str here, not only None or a str as Config allows.
    for name, value in (("params_version", label), ("parameter_fingerprint", recorded)):
        if type(value) is not str:
            raise ConfigError(
                f"Parameter set {name} must be exactly a str, not {_type_name(value)}"
            )
    if type(params) is not dict:
        raise ConfigError(
            f"Parameter set parameters must be exactly a dict, not {_type_name(params)}"
        )
    odd = sorted({_type_name(key) for key in params if type(key) is not str})
    if odd:
        raise ConfigError(
            f"Parameter set parameters has unknown keys: keys of type {', '.join(odd)}"
        )
    # The labels come from the file's own params_version and the running
    # package, never from the values.
    smuggled = sorted(name for name in label_fields if name in params)
    if smuggled:
        raise ConfigError(
            f"Parameter set parameters must not hold {', '.join(smuggled)}:"
            " the labels come from params_version and the running package"
        )
    # Both passed the exact str check above.
    label = cast(str, label)
    recorded = cast(str, recorded)
    # Neither str is echoed until it has passed its form check, so a
    # message never grows with the caller's input.
    if _FINGERPRINT_FORM.fullmatch(recorded) is None:
        raise ConfigError(
            "Parameter set parameter_fingerprint must be exactly 16 lowercase hex characters"
        )
    if _PARAMS_VERSION.fullmatch(label) is None:
        raise ConfigError(
            "Parameter set params_version must be v<N>, with N a positive whole"
            " number and no leading zero, such as v1"
        )
    published = dict(_PUBLISHED_PARAMETER_SETS).get(label)
    if published is None:
        raise ConfigError(
            "Parameter set params_version is not a parameter set this release publishes"
            f" (it publishes {', '.join(_published_labels())})"
        )
    if recorded != published:
        advice = ""
        if any((label, recorded) == entry[:2] for entry in _EARLIER_PARAMETER_FINGERPRINTS):
            advice = (
                ". It is an earlier fingerprint of the same set, from before a release"
                f' added Config fields: load the set with Config.published("{label}")'
            )
        raise ConfigError(
            f"Parameter set {label} parameter_fingerprint {recorded!r} differs from"
            f" the published {published!r}{advice}"
        )
    values = {**params, "version": __version__, "params_version": label}
    return values, label, recorded

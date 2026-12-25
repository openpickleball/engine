"""Each Config field declares its kind once, and the checks follow it (issue #227)."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field, fields
from enum import Enum
from pathlib import Path

import pytest

import open_engine
from open_engine import Config, ConfigError, MatchType, ScoringType, _config

# The kind a field's annotation calls for, and the enum its mapping is keyed by.
EXPECTED: dict[str, tuple[str, type[Enum] | None]] = {
    "float": ("number", None),
    "int": ("whole", None),
    "float | None": ("optional number", None),
    "bool": ("bool", None),
    "str": ("label", None),
    "str | None": ("label", None),
    "Mapping[ScoringType, float]": ("mapping", ScoringType),
    "Mapping[MatchType, float]": ("mapping", MatchType),
    "Mapping[int, float]": ("mapping", None),
    "frozenset[tuple[ScoringType, int]]": ("game formats", None),
}


def _expected(kind: str) -> tuple[str, ...]:
    """The fields whose annotation calls for this kind, in field order."""
    return tuple(f.name for f in fields(Config) if EXPECTED[str(f.type)][0] == kind)


# -- each declaration ------------------------------------------------------------


@pytest.mark.parametrize("name", [f.name for f in fields(Config)])
def test_the_kind_matches_the_annotation(name: str) -> None:
    declared = {f.name: f for f in fields(Config)}[name]
    found = (declared.metadata.get("kind"), declared.metadata.get("keyed_by"))
    assert found == EXPECTED[str(declared.type)]


@pytest.mark.parametrize(
    ("table", "kind"),
    [
        ("_CONFIG_NUMBER_FIELDS", "number"),
        ("_CONFIG_WHOLE_FIELDS", "whole"),
        ("_CONFIG_OPTIONAL_NUMBER_FIELDS", "optional number"),
        ("_CONFIG_BOOL_FIELDS", "bool"),
        ("_CONFIG_MAPPING_FIELDS", "mapping"),
        ("_CONFIG_LABEL_FIELDS", "label"),
    ],
)
def test_each_table_holds_its_kind_in_field_order(table: str, kind: str) -> None:
    # The checks run in table order, so the order decides which error comes first.
    assert getattr(_config, table) == _expected(kind)


def test_the_day_fields_are_the_day_counts() -> None:
    # connectivity_min_contact_days counts contact dates and has no day limit.
    counted = tuple(
        name
        for name in _expected("whole")
        if name.endswith("_days") and name != "connectivity_min_contact_days"
    )
    declared = tuple(f.name for f in fields(Config) if f.metadata.get("counts_days"))
    assert declared == counted
    assert counted == _config._CONFIG_DAY_FIELDS


def test_kinds_with_their_own_steps_hold_only_the_fields_those_steps_name() -> None:
    # The code names these fields one by one. Another field of one of these
    # kinds would get no check, and a label also skips parameter_fingerprint().
    kinds = {f.name: f.metadata for f in fields(Config)}
    labels = [name for name, kind in kinds.items() if kind.get("kind") == "label"]
    formats = [name for name, kind in kinds.items() if kind.get("kind") == "game formats"]
    lengths = [
        name
        for name, kind in kinds.items()
        if kind.get("kind") == "mapping" and "keyed_by" not in kind
    ]
    assert labels == ["version", "params_version"]
    assert formats == ["allowed_game_formats"]
    assert lengths == ["game_length_weights"]


# -- a field with no known kind ----------------------------------------------------


@pytest.mark.parametrize(
    "metadata", [None, {}, {"kind": "nubmer"}, {"counts_days": True}], ids=repr
)
def test_a_field_with_no_known_kind_raises(metadata: dict[str, object] | None) -> None:
    @dataclass(frozen=True)
    class Trial:
        good: float = field(default=1.0, metadata={"kind": "number"})
        new: float = field(default=1.0, metadata=metadata)

    with pytest.raises(ConfigError, match=r"^Trial\.new declares no known kind$"):
        _config._declared_kinds(Trial)


IMPORT_COPY = """
import sys
sys.path.insert(0, sys.argv[1])
import open_engine
print(open_engine.__file__)
"""


def _import_copy(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - a script the test wrote, no shell
        [sys.executable, "-I", "-c", IMPORT_COPY, str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_package_does_not_import_while_a_field_has_no_kind(tmp_path: Path) -> None:
    package = tmp_path / "open_engine"
    shutil.copytree(
        Path(open_engine.__file__).parent, package, ignore=shutil.ignore_patterns("__pycache__")
    )
    whole = _import_copy(tmp_path)
    assert (whole.returncode, whole.stdout.strip()) == (0, str(package / "__init__.py"))

    source = package / "_config.py"
    text, changed = re.subn(
        r"^    k_min: float = .*$",
        "    k_min: float = 0.12",
        source.read_text(encoding="utf-8"),
        flags=re.MULTILINE,
    )
    assert changed == 1
    source.write_text(text, encoding="utf-8")
    broken = _import_copy(tmp_path)
    assert broken.returncode != 0
    assert broken.stderr.strip().endswith("ConfigError: Config.k_min declares no known kind")


# -- a config that hides its own fields ----------------------------------------------


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("version", 1, "version must be a str"),
        ("params_version", 1, "params_version must be None or a str"),
        ("k_min", "x", "k_min must be a finite number"),
        ("diversity_target", 1.5, "diversity_target must be a whole number"),
        ("replay_interval_days", 10**8, "replay_interval_days must be at most 3652058"),
        ("max_singles_rating_gap", "x", "max_singles_rating_gap must be None or a finite number"),
        ("category_feeds_parent", 1, "category_feeds_parent must be a bool"),
        ("game_length_weights", [], "game_length_weights must be a mapping"),
        ("match_weights", {}, "match_weights needs a value for every match type"),
        ("scale_by_scoring", {}, "scale_by_scoring needs a value for every scoring type"),
        ("allowed_game_formats", [], "allowed_game_formats must be a set or frozenset"),
    ],
)
def test_a_config_with_its_own_field_list_is_still_checked(
    name: str, value: object, message: str
) -> None:
    cfg = object.__new__(Config)
    object.__setattr__(cfg, "__dataclass_fields__", {})
    assert fields(cfg) == ()
    with pytest.raises(ConfigError, match=f"^{re.escape(message)}$"):
        cfg.__init__(**{name: value})  # type: ignore[misc]

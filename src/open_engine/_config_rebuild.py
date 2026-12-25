"""
The config an entry point uses: the caller's, checked by type, then built again.

object.__setattr__ can change a Config after it was checked, so an entry point
uses a copy rebuilt from the stored values. This module reads an object whose
values a caller may have changed. Config.from_dict() reads stored JSON. The two
have their own checks and errors on purpose.

Reference implementation: outputs are not OPEN ratings, and ratings are
provisional (see "Status" in docs/behavior.md).
"""

from __future__ import annotations

from dataclasses import fields
from enum import Enum
from types import MemberDescriptorType
from typing import cast

from ._config import (
    _CONFIG_ENUM_KEYS,
    _CONFIG_KINDS,
    _CONFIG_MAPPING_FIELDS,
    Config,
    _FrozenMapping,
)
from ._errors import ConfigError
from ._types import ScoringType, _is_member
from ._validation import _type_name

_CONFIG_FIELD_NAMES = frozenset(_CONFIG_KINDS)


def _require_config(cfg: object) -> Config:
    """
    A rebuilt copy of cfg when it is exactly a Config with only its fields.

    Raises ConfigError otherwise, or when the rebuild does (see
    _rebuilt_config). An entry point that drains a caller iterable calls it
    only after it has read matches and seed_players (issue #122), with
    _config_shape as its early check.
    """
    return _rebuilt_config(_config_shape_checked(cfg))


def _config_shape(cfg: object) -> Config | None:
    """None for None, else cfg after the type and field checks, not rebuilt."""
    return None if cfg is None else _config_shape_checked(cfg)


def _config_shape_checked(cfg: object) -> Config:
    """
    cfg when it is exactly a Config with only its fields; ConfigError otherwise.

    A subclass can run its own methods: store a value after __post_init__
    made every number plain, or override fingerprint, _payload, or __eq__
    (issue #118). An exact Config must also hold nothing in its instance
    __dict__ but its own fields: another entry there could hide
    fingerprint, _payload, or the field list (__dataclass_fields__).
    """
    if type(cfg) is not Config:
        raise ConfigError(f"cfg must be exactly a Config, not {_type_name(cfg)}")
    held = vars(cfg)
    # An exact dict, so __len__ and __iter__ cannot hide an entry.
    if (
        type(held) is not dict
        or len(held) != len(_CONFIG_FIELD_NAMES)
        or not all(type(name) is str and name in _CONFIG_FIELD_NAMES for name in held)
    ):
        raise ConfigError("cfg has attributes that are not Config fields")
    return cfg


# The _data slot of _FrozenMapping, read without calling any method of the
# object that holds it (issue #122).
_FROZEN_DATA = cast(MemberDescriptorType, vars(_FrozenMapping)["_data"])


def _leaf_value(name: str, value: object) -> object:
    """
    One stored Config leaf as a plain value, judged by its real type alone.

    An exact bool, an exact str, and None are kept; a real int or float
    subclass becomes the plain int or float of its own value. Anything else
    raises ConfigError. Only type(), issubclass(), and int's and float's own
    methods run, so no caller code does (issue #122). Config(...) then
    checks the plain value as it checks a constructor argument.
    """
    real = type(value)
    if real is bool or real is str or value is None:
        return value
    if issubclass(real, int):
        return int.__int__(cast(int, value))
    if issubclass(real, float):
        return float.__float__(cast(float, value))
    raise ConfigError(f"cfg.{name} must hold a plain value, not {_type_name(value)}")


def _leaf_member(name: str, value: object, kind: type[Enum]) -> object:
    """
    A stored enum key or scoring entry: a member by identity, or an exact str.

    An exact str naming a member becomes that member; any other exact str
    is kept for Config(...) to reject. Anything else raises ConfigError
    without running its code.
    """
    if _is_member(value, kind):
        return value
    if type(value) is str:
        return {member.value: member for member in kind}.get(value, value)
    raise ConfigError(f"cfg.{name} has a key or entry of type {_type_name(value)}")


def _leaf_whole(name: str, value: object) -> int:
    """A stored game length key or format points: a real int, not a bool, as a plain int."""
    real = type(value)
    if real is bool or not issubclass(real, int):
        raise ConfigError(f"cfg.{name} must hold whole numbers, not {_type_name(value)}")
    return int.__int__(cast(int, value))


def _rebuilt_config(cfg: Config) -> Config:
    """
    A fresh Config built from cfg's stored field values (issue #122).

    cfg passed _config_shape_checked, so its instance __dict__ is an exact dict
    holding exactly its fields. object.__setattr__ can still rewrite a
    field after __post_init__ checked it, so every field value goes through
    Config(...) again: every check and the plain-value conversion (#107)
    run on it. First every leaf becomes a plain value by its real type
    alone (_leaf_value, _leaf_member, _leaf_whole), so no caller code runs
    here or in Config(...). A mapping field must hold exactly a dict, or
    exactly a _FrozenMapping whose _data slot holds exactly a dict, read
    through the slot descriptor; its keys are enum members or exact strs
    (game length keys real ints), and two keys that become one raise.
    allowed_game_formats must be exactly a frozenset or set of real tuple
    entries, read through tuple's own methods. Anything else raises
    ConfigError. The result shares nothing with cfg.
    """
    held = vars(cfg)
    values: dict[str, object] = {}
    for f in fields(Config):
        name = f.name
        value = held[name]
        if name in _CONFIG_MAPPING_FIELDS:
            values[name] = _rebuilt_mapping(name, value)
        elif name == "allowed_game_formats":
            values[name] = _rebuilt_formats(value)
        else:
            values[name] = _leaf_value(name, value)
    try:
        return Config(**values)  # type: ignore[arg-type]
    except TypeError as exc:
        raise ConfigError(f"cfg has a value of the wrong type: {exc}") from exc


def _rebuilt_mapping(name: str, value: object) -> dict[object, object]:
    """A stored Config mapping field as a new dict of plain keys and values."""
    if type(value) is _FrozenMapping:
        try:
            value = _FROZEN_DATA.__get__(value, _FrozenMapping)
        except AttributeError:
            raise ConfigError(f"cfg.{name} has no stored mapping") from None
    if type(value) is not dict:
        raise ConfigError(f"cfg.{name} must hold exactly a dict, not {_type_name(value)}")
    kind = _CONFIG_ENUM_KEYS.get(name)
    rebuilt: dict[object, object] = {}
    # dict.items of an exact dict reads no key or value method.
    for key, item in dict.items(cast("dict[object, object]", value)):
        plain = _leaf_whole(name, key) if kind is None else _leaf_member(name, key, kind)
        if plain in rebuilt:
            raise ConfigError(f"cfg.{name} repeats a key")
        rebuilt[plain] = _leaf_value(name, item)
    return rebuilt


def _rebuilt_formats(value: object) -> frozenset[tuple[object, int]]:
    """The stored allowed_game_formats as a new frozenset of plain pairs."""
    name = "allowed_game_formats"
    if type(value) is not frozenset and type(value) is not set:
        raise ConfigError(f"cfg.{name} must be exactly a frozenset or set, not {_type_name(value)}")
    rebuilt: set[tuple[object, int]] = set()
    problems: list[str] = []
    # Iterating an exact set or frozenset calls no method of its entries.
    # Every entry is checked, and the first problem in sorted order is
    # raised, so the message does not depend on set order (issue #145).
    for entry in cast("set[object]", value):
        try:
            rebuilt.add(_rebuilt_format(entry))
        except ConfigError as exc:
            problems.append(str(exc))
    if problems:
        raise ConfigError(min(problems))
    return frozenset(rebuilt)


def _rebuilt_format(entry: object) -> tuple[object, int]:
    """One stored allowed_game_formats entry as a plain pair, by its real types alone."""
    name = "allowed_game_formats"
    if not (issubclass(type(entry), tuple) and tuple.__len__(cast(tuple[object], entry)) == 2):
        raise ConfigError(f"cfg.{name} entries must be pairs, not {_type_name(entry)}")
    pair = cast(tuple[object, object], entry)
    scoring = _leaf_member(name, tuple.__getitem__(pair, 0), ScoringType)
    points = _leaf_whole(name, tuple.__getitem__(pair, 1))
    if type(scoring) is str:
        raise ConfigError(f"cfg.{name} has an unknown scoring type")
    return (scoring, points)


def _config_or_default(cfg: object) -> Config:
    """Config() for None, else cfg checked by _require_config."""
    return Config() if cfg is None else _require_config(cfg)

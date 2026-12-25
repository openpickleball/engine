"""
Mapping, label, and Config equality checks test a value's real type (issue #227).

docs/behavior.md ("Input types") says that an object whose __class__ only
claims a type is rejected. These tests pass such an object as each mapping
field of Config, as each config label of a snapshot's replay_info, and to
Config's ==. All ids are synthetic.
"""

from __future__ import annotations

import json
import weakref
from collections import UserDict
from collections.abc import Callable, ItemsView, Iterator, Mapping
from datetime import date
from types import MappingProxyType
from typing import Any

import pytest

from open_engine import (
    Config,
    ConfigError,
    Match,
    RatingEngine,
    RatingFormat,
    SnapshotError,
    replay,
)
from open_engine._config import _CONFIG_MAPPING_FIELDS
from open_engine.engine import _FrozenMapping

AS_OF = date(2026, 11, 1)
LEDGER = [
    Match(
        "m1",
        ("syn-p", "syn-q"),
        ("syn-r", "syn-s"),
        ((11, 7),),
        date(2026, 10, 5),
        RatingFormat.DOUBLES,
    )
]
LABELS = ("config_version", "config_fingerprint")


def _values(field: str) -> dict[Any, float]:
    """A valid dict for a mapping field that differs from the field's default."""
    return {key: value * 1.25 for key, value in getattr(Config(), field).items()}


class ClaimsType:
    """Its __class__ claims a type it is not. It records every attribute read and method call."""

    def __init__(self, claimed: type, calls: list[str]) -> None:
        object.__setattr__(self, "claimed", claimed)
        object.__setattr__(self, "calls", calls)

    def __getattribute__(self, name: str) -> Any:
        object.__getattribute__(self, "calls").append(name)
        if name == "__class__":
            return object.__getattribute__(self, "claimed")
        return object.__getattribute__(self, name)

    def _called(self, name: str) -> None:
        object.__getattribute__(self, "calls").append(name)

    def __iter__(self) -> Iterator[Any]:
        self._called("__iter__")
        return iter(())

    def __len__(self) -> int:
        self._called("__len__")
        return 0

    def __bool__(self) -> bool:
        self._called("__bool__")
        return True

    def __eq__(self, other: object) -> bool:
        self._called("__eq__")
        return NotImplemented

    def __hash__(self) -> int:
        self._called("__hash__")
        return 1

    def __repr__(self) -> str:
        self._called("__repr__")
        return "ClaimsType"


class ClaimsDictWithItems(ClaimsType):
    """Also has the items of a valid mapping."""

    def __init__(self, claimed: type, calls: list[str], data: dict[Any, float]) -> None:
        super().__init__(claimed, calls)
        object.__setattr__(self, "data", data)

    def items(self) -> ItemsView[Any, float]:
        data: dict[Any, float] = object.__getattribute__(self, "data")
        return data.items()


class ClaimsConfigWithPayload(ClaimsType):
    """Also has the method Config's == reads, with the default config's answer."""

    def _canonical(self) -> object:
        return Config()._canonical()


class MappingSubclass(Mapping[Any, float]):
    def __init__(self, data: dict[Any, float]) -> None:
        self._data = data

    def __getitem__(self, key: Any) -> float:
        return self._data[key]

    def __iter__(self) -> Iterator[Any]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


@Mapping.register
class RegisteredMapping:
    """Not a Mapping subclass, but registered as one."""

    def __init__(self, data: dict[Any, float]) -> None:
        self._data = data

    def items(self) -> ItemsView[Any, float]:
        return self._data.items()


# --- Config mapping fields ---


@pytest.mark.parametrize("field", _CONFIG_MAPPING_FIELDS)
def test_object_that_only_claims_dict_is_rejected_unread(field: str) -> None:
    calls: list[str] = []
    values: dict[str, Any] = {field: ClaimsType(dict, calls)}
    with pytest.raises(ConfigError) as caught:
        Config(**values)
    assert str(caught.value) == f"{field} must be a mapping"
    assert calls == []


@pytest.mark.parametrize("field", _CONFIG_MAPPING_FIELDS)
def test_object_that_only_claims_dict_with_valid_items_is_rejected_unread(field: str) -> None:
    calls: list[str] = []
    values: dict[str, Any] = {field: ClaimsDictWithItems(dict, calls, _values(field))}
    with pytest.raises(ConfigError) as caught:
        Config(**values)
    assert str(caught.value) == f"{field} must be a mapping"
    assert calls == []


@pytest.mark.parametrize("field", _CONFIG_MAPPING_FIELDS)
def test_weak_proxy_of_a_mapping_is_rejected(field: str) -> None:
    mapping = UserDict(_values(field))
    values: dict[str, Any] = {field: weakref.proxy(mapping)}
    with pytest.raises(ConfigError) as caught:
        Config(**values)
    assert str(caught.value) == f"{field} must be a mapping"


@pytest.mark.parametrize("value", [None, 5, "x", [("side_out", 1.0)], {"side_out"}])
@pytest.mark.parametrize("field", _CONFIG_MAPPING_FIELDS)
def test_plain_non_mapping_is_rejected(field: str, value: object) -> None:
    values: dict[str, Any] = {field: value}
    with pytest.raises(ConfigError) as caught:
        Config(**values)
    assert str(caught.value) == f"{field} must be a mapping"


@pytest.mark.parametrize(
    "kind",
    [MappingProxyType, _FrozenMapping, UserDict, MappingSubclass, RegisteredMapping],
)
@pytest.mark.parametrize("field", _CONFIG_MAPPING_FIELDS)
def test_every_real_mapping_gives_the_config_a_dict_gives(
    field: str, kind: Callable[[dict[Any, float]], Any]
) -> None:
    data = _values(field)
    from_dict: dict[str, Any] = {field: data}
    from_kind: dict[str, Any] = {field: kind(data)}
    expected = Config(**from_dict)
    assert expected != Config()
    built = Config(**from_kind)
    assert built == expected
    assert built.fingerprint() == expected.fingerprint()


# --- replay_info labels ---


class OwnComparisons:
    """Not a str. It has its own __eq__ and __ne__."""

    def __eq__(self, other: object) -> bool:
        return True

    def __ne__(self, other: object) -> bool:
        return False

    __hash__ = None  # type: ignore[assignment]


class StrSubclass(str):
    pass


def _load(snapshot: dict[str, Any]) -> object:
    return RatingEngine.from_snapshot(snapshot, Config())


def _resume(snapshot: dict[str, Any]) -> object:
    return replay(LEDGER, as_of=AS_OF, from_snapshot=snapshot, whole_ledger=True)


ENTRY_POINTS = pytest.mark.parametrize("enter", [_load, _resume])


@pytest.fixture
def snapshot() -> dict[str, Any]:
    """A resumable snapshot, as plain JSON data."""
    data: dict[str, Any] = json.loads(json.dumps(replay(LEDGER, as_of=AS_OF).to_snapshot()))
    return data


@ENTRY_POINTS
def test_unchanged_snapshot_loads(
    snapshot: dict[str, Any], enter: Callable[[dict[str, Any]], object]
) -> None:
    enter(snapshot)


@ENTRY_POINTS
@pytest.mark.parametrize(
    "wrong",
    [lambda label: OwnComparisons(), StrSubclass, lambda label: 5, lambda label: None],
    ids=["own comparisons", "equal str subclass", "int", "None"],
)
@pytest.mark.parametrize("label", LABELS)
def test_replay_info_label_must_be_exactly_a_str(
    snapshot: dict[str, Any],
    label: str,
    wrong: Callable[[str], object],
    enter: Callable[[dict[str, Any]], object],
) -> None:
    info = snapshot["replay_info"]
    info[label] = wrong(info[label])
    with pytest.raises(SnapshotError) as caught:
        enter(snapshot)
    assert str(caught.value) == f"snapshot.replay_info.{label} must be a str"


@ENTRY_POINTS
@pytest.mark.parametrize("label", LABELS)
def test_different_str_label_keeps_its_message(
    snapshot: dict[str, Any], label: str, enter: Callable[[dict[str, Any]], object]
) -> None:
    snapshot["replay_info"][label] = "other"
    with pytest.raises(SnapshotError) as caught:
        enter(snapshot)
    assert str(caught.value) == f"snapshot.replay_info.{label} must equal {label}"


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"as_of": "2026-10-31", "config_version": 5}, "as_of must equal calculated_as_of"),
        ({"config_version": 5, "config_fingerprint": 5}, "config_version must be a str"),
        ({"config_version": 5, "config_fingerprint": "other"}, "config_version must be a str"),
        (
            {"config_version": "other", "config_fingerprint": 5},
            "config_version must equal config_version",
        ),
        ({"config_fingerprint": 5, "params_version": 5}, "config_fingerprint must be a str"),
        ({"config_fingerprint": 5, "params_version": "v1"}, "config_fingerprint must be a str"),
        (
            {"config_fingerprint": "other", "params_version": 5},
            "config_fingerprint must equal config_fingerprint",
        ),
    ],
)
def test_replay_info_checks_run_in_order(
    snapshot: dict[str, Any], changes: dict[str, object], message: str
) -> None:
    snapshot["replay_info"].update(changes)
    with pytest.raises(SnapshotError) as caught:
        _load(snapshot)
    assert str(caught.value) == f"snapshot.replay_info.{message}"


# --- Config equality ---


@pytest.mark.parametrize("kind", [ClaimsType, ClaimsConfigWithPayload])
def test_config_is_not_equal_to_an_object_that_only_claims_to_be_one(
    kind: type[ClaimsType],
) -> None:
    other = kind(Config, [])
    assert (Config() == other) is False
    assert (Config() != other) is True
    assert (other == Config()) is False


@pytest.mark.parametrize("kind", [ClaimsType, ClaimsConfigWithPayload])
def test_config_eq_reads_nothing_from_an_object_that_only_claims_to_be_one(
    kind: type[ClaimsType],
) -> None:
    # Called directly: == would go on to run the other object's own __eq__.
    calls: list[str] = []
    assert Config().__eq__(kind(Config, calls)) is NotImplemented
    assert calls == []


def test_weak_proxy_of_an_equal_config_compares_equal() -> None:
    config = Config()
    proxy = weakref.proxy(config)
    assert Config() == proxy
    assert proxy == Config()
    assert not (Config() != proxy)


def test_weak_proxy_of_a_different_config_is_not_equal() -> None:
    config = Config(k_max=Config().k_max * 2)
    proxy = weakref.proxy(config)
    assert Config() != proxy
    assert proxy != Config()
    assert not (Config() == proxy)


def test_config_eq_still_asks_the_other_objects_own_eq() -> None:
    class SaysEqual(ClaimsType):
        def __eq__(self, other: object) -> bool:
            self._called("__eq__")
            return True

        __hash__ = ClaimsType.__hash__

    calls: list[str] = []
    assert (Config() == SaysEqual(Config, calls)) is True
    assert "__eq__" in calls


def test_config_subclass_compares_by_value() -> None:
    class SubConfig(Config):
        pass

    assert Config() == SubConfig()
    assert SubConfig() == Config()
    assert Config() != SubConfig(k_max=Config().k_max * 2)

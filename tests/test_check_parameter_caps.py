"""Tests for scripts/check_parameter_caps.py, the change caps of a retune (issue #48)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections.abc import Callable
from dataclasses import fields
from pathlib import Path
from types import ModuleType

import pytest

from open_engine import Config

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_parameter_caps.py"
LABELS = {"version", "params_version"}

# Moves past a cap that maintainers approved, as (label of the new set, the
# value moved), such as ("v2", "k_max") or
# ("v2", "win_calibration_by_scoring[rally]").
# The new set's PARAMETERS.md entry records the move, the evidence, and the
# reason.
APPROVED_MOVES: frozenset[tuple[str, str]] = frozenset(
    {
        # The change of units, approved in issue #249.
        ("v2", "default_rating"),
        ("v2", "k_max"),
        ("v2", "k_min"),
        ("v2", "min_rating"),
        ("v2", "scale_by_scoring"),
    }
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_parameter_caps", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # A dataclass looks its module up by name while it is built.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def caps() -> ModuleType:
    return _load()


def _values(label: str = "v1") -> dict[str, object]:
    values = Config.published(label).to_dict()
    return {name: value for name, value in values.items() if name not in LABELS}


def _moved(name: str, value: object, key: str | None = None) -> dict[str, object]:
    values = _values()
    if key is None:
        values[name] = value
    else:
        held = values[name]
        assert isinstance(held, dict)
        values[name] = {**held, key: value}
    return values


# -- the table covers every field -------------------------------------------------


def test_every_field_but_the_labels_has_a_cap_entry(caps: ModuleType) -> None:
    assert set(caps.CAPS) == {f.name for f in fields(Config)} - LABELS


def test_the_docs_table_matches_the_caps(caps: ModuleType) -> None:
    text = (ROOT / "docs" / "parameters.md").read_text(encoding="utf-8")
    section = text.split("\n## Change caps\n", 1)[1].split("\n## ", 1)[0]
    rows = [
        [cell.strip() for cell in line.strip("|").split("|")]
        for line in section.splitlines()
        if line.startswith("|")
    ]
    assert rows[0] == ["Fields", "Cap", "Reason"]
    assert rows[-1][:2] == ["Every other field", "no move"]
    stated: dict[str, tuple[str, float]] = {}
    for names, cap, _ in rows[2:-1]:
        relative = re.match(r"(\d+)%", cap)
        absolute = re.fullmatch(r"([\d.]+), absolute", cap)
        assert relative or absolute, cap
        for name in re.findall(r"`(\w+)`", names):
            assert name not in stated, name
            if relative:
                stated[name] = ("relative", int(relative[1]) / 100)
            elif absolute:
                stated[name] = ("absolute", float(absolute[1]))
    held = {name: (cap.kind, cap.limit) for name, cap in caps.CAPS.items() if cap is not None}
    assert stated == held


# -- each kind of cap -------------------------------------------------------------


def test_the_same_values_are_within_the_caps(caps: ModuleType) -> None:
    assert caps.cap_problems(_values(), _values()) == []


@pytest.mark.parametrize("factor", [0.8, 0.81, 1.0, 1.19, 1.2])
@pytest.mark.parametrize("name", ["k_min", "k_max", "rd_growth_per_day", "game_count_bonus"])
def test_a_relative_move_up_to_the_cap_passes(caps: ModuleType, name: str, factor: float) -> None:
    current = _values()[name]
    assert isinstance(current, float)
    assert caps.cap_problems(_values(), _moved(name, current * factor)) == []


@pytest.mark.parametrize("factor", [0.0, 0.79, 0.7999, 1.2001, 1.21, -1.0])
def test_a_relative_move_past_the_cap_fails(caps: ModuleType, factor: float) -> None:
    current = _values()["k_max"]
    assert isinstance(current, float)
    [problem] = caps.cap_problems(_values(), _moved("k_max", current * factor))
    assert problem.startswith("k_max: ")
    assert problem.endswith("is past the cap of 20% of the current value")


def test_a_relative_cap_on_zero_allows_no_move(caps: ModuleType) -> None:
    current = _moved("game_count_bonus", 0.0)
    assert caps.cap_problems(current, _moved("game_count_bonus", 0.0)) == []
    [problem] = caps.cap_problems(current, _moved("game_count_bonus", 0.001))
    assert problem.startswith("game_count_bonus: ")


@pytest.mark.parametrize(
    ("old", "new", "passes"),
    [
        (0.0, 0.1, True),
        (0.0, 0.1001, False),
        (0.3, 0.4, True),
        (0.3, 0.2, True),
        (0.3, 0.19, False),
        (0.3, 0.41, False),
    ],
)
def test_the_absolute_cap_on_win_weight(
    caps: ModuleType, old: float, new: float, passes: bool
) -> None:
    found = caps.cap_problems(_moved("win_weight", old), _moved("win_weight", new))
    if passes:
        assert found == []
    else:
        assert found == [f"win_weight: {old} to {new} is past the cap of 0.1"]


@pytest.mark.parametrize("value", [True, None, "0.5", float("nan"), float("inf")])
def test_a_capped_value_that_is_not_a_finite_number_fails(caps: ModuleType, value: object) -> None:
    [problem] = caps.cap_problems(_values(), _moved("k_max", value))
    assert problem.startswith("k_max: ")


# -- mapping fields ---------------------------------------------------------------


def test_each_mapping_value_is_checked_on_its_own(caps: ModuleType) -> None:
    name = "win_calibration_by_scoring"
    assert caps.cap_problems(_values(), _moved(name, 0.5, "side_out")) == []
    [problem] = caps.cap_problems(_values(), _moved(name, 0.6, "side_out"))
    assert problem.startswith("win_calibration_by_scoring[side_out]: 0.476 to 0.6 ")


def test_an_added_or_removed_mapping_key_fails(caps: ModuleType) -> None:
    name = "game_length_weights"
    longer = _moved(name, 1.3, "25")
    assert caps.cap_problems(_values(), longer) == [f"{name}[25]: added"]
    assert caps.cap_problems(longer, _values()) == [f"{name}[25]: removed"]


# -- fields that do not move ------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("default_rating", 3.6),
        ("max_singles_rating_gap", 2.0),
        ("connectivity_reliability_cap", 0),
        ("category_feeds_parent", False),
        ("category_feeds_parent", 1),
        ("allowed_game_formats", [["side_out", 11]]),
        ("scale_by_scoring", {"side_out": 1.01, "rally": 1.0}),
        ("match_weights", {}),
    ],
)
def test_a_field_with_no_cap_does_not_move(caps: ModuleType, name: str, value: object) -> None:
    for old, new in ((_values(), _moved(name, value)), (_moved(name, value), _values())):
        [problem] = caps.cap_problems(old, new)
        assert problem.startswith(f"{name}: ")
        assert problem.endswith("but a retune does not move this field")


def test_missing_and_unknown_fields_fail(caps: ModuleType) -> None:
    values = _values()
    del values["k_max"]
    assert caps.cap_problems(_values(), values) == ["k_max: missing from the candidate"]
    assert caps.cap_problems(values, _values()) == ["k_max: missing from the current set"]
    assert caps.cap_problems(_values(), _moved("made_up", 1)) == ["made_up: not a Config field"]


def test_every_problem_is_listed(caps: ModuleType) -> None:
    candidate = {**_values(), "k_max": 5.0, "k_min": 5.0, "min_rating": 1.0}
    found = caps.cap_problems(_values(), candidate)
    assert [problem.split(":")[0] for problem in found] == ["k_max", "k_min", "min_rating"]


# -- the command line -------------------------------------------------------------


@pytest.fixture
def write(tmp_path: Path) -> Callable[[object], str]:
    def write(data: object) -> str:
        path = tmp_path / "candidate.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return str(path)

    return write


def test_main_passes_a_set_against_itself(
    caps: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    assert caps.main(["v1", "v1"]) == 0
    assert capsys.readouterr().out == "ok: v1 is within the change caps of v1\n"


def test_main_reads_a_candidate_file(
    caps: ModuleType, write: Callable[[object], str], capsys: pytest.CaptureFixture[str]
) -> None:
    path = write({"parameters": _moved("k_max", 0.6)})
    assert caps.main(["v1", path]) == 0
    assert capsys.readouterr().out == f"ok: {path} is within the change caps of v1\n"


def test_main_prints_one_line_per_problem(
    caps: ModuleType, write: Callable[[object], str], capsys: pytest.CaptureFixture[str]
) -> None:
    path = write({"parameters": {**_values(), "k_max": 0.9, "default_rating": 3.0}})
    assert caps.main(["v1", path]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert [line.split(":")[0] for line in lines] == ["default_rating", "k_max"]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "no parameters object"),
        ({"parameters": []}, "no parameters object"),
        ({"parameters": {}}, "missing keys"),
        ({"parameters": {**_values(), "k_max": 0.01}}, "K-factor bounds are invalid"),
    ],
)
def test_main_rejects_a_file_that_is_not_a_config(
    caps: ModuleType,
    write: Callable[[object], str],
    capsys: pytest.CaptureFixture[str],
    data: object,
    message: str,
) -> None:
    path = write(data)
    assert caps.main(["v1", path]) == 1
    out = capsys.readouterr().out
    assert out.startswith(f"{path}: ")
    assert message in out


def test_main_names_a_file_it_cannot_read(
    caps: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{", encoding="utf-8")
    for path in (str(tmp_path / "none.json"), str(broken), "v999"):
        assert caps.main(["v1", path]) == 1
        assert capsys.readouterr().out.startswith(f"{path}: ")


@pytest.mark.parametrize("args", [[], ["v1"], ["v1", "v1", "v1"]])
def test_main_needs_two_arguments(
    caps: ModuleType, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert caps.main(args) == 1
    assert capsys.readouterr().err.startswith("usage: check_parameter_caps.py ")


# -- the published sets -----------------------------------------------------------


def _unapproved(
    caps: ModuleType,
    sets: list[tuple[str, dict[str, object]]],
    approved: frozenset[tuple[str, str]],
) -> list[tuple[str, str]]:
    """Each move past a cap from one set to the next that is not in approved."""
    moves = [
        (label, problem.split(": ")[0])
        for (_, before), (label, after) in zip(sets, sets[1:], strict=False)
        for problem in caps.cap_problems(before, after)
    ]
    return [move for move in moves if move not in approved]


def test_each_published_set_is_within_the_caps_of_the_one_before(caps: ModuleType) -> None:
    sets = [(label, _values(label)) for label in Config.published_sets()]
    assert _unapproved(caps, sets, APPROVED_MOVES) == []


def test_a_move_past_a_cap_needs_an_approval(caps: ModuleType) -> None:
    sets = [("v1", _values()), ("v2", _moved("k_max", 0.9)), ("v3", _values())]
    assert _unapproved(caps, sets, frozenset()) == [("v2", "k_max"), ("v3", "k_max")]
    assert _unapproved(caps, sets, frozenset({("v2", "k_max")})) == [("v3", "k_max")]

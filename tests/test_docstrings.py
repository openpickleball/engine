"""Tests for the layout of the engine module docstring and the public docstrings."""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path

import pytest

import open_engine
import open_engine.engine as engine_module

MODULE_DOC_MAX_LINES = 40
PUBLIC_DOC_MAX_LINES = 30
SUMMARY_MAX_CHARS = 100
REPO_ROOT = Path(__file__).parents[1]
SOURCE_MODULES = sorted((REPO_ROOT / "src" / "open_engine").glob("*.py"))
STATUS_DOCS = [
    REPO_ROOT / "README.md",
    REPO_ROOT / "PARAMETERS.md",
    REPO_ROOT / "pyproject.toml",
    REPO_ROOT / "docs" / "behavior.md",
    REPO_ROOT / "docs" / "model.md",
    REPO_ROOT / "docs" / "parameters.md",
]
# The old label for every rating (issue #252). It must not match the technical uses:
# a live update between replays, or a player's provisional state.
OLD_LABEL = re.compile(
    r"(ratings|outputs) are provisional|as (a )?provisional rating", re.IGNORECASE
)


def _public_objects() -> list[tuple[str, object]]:
    """Every exported name, and every public method or property of an exported class."""
    found: list[tuple[str, object]] = []
    for name in open_engine.__all__:
        obj = getattr(open_engine, name)
        if isinstance(obj, str):
            continue
        found.append((name, obj))
        if not isinstance(obj, type):
            continue
        for attr, member in vars(obj).items():
            if attr.startswith("_"):
                continue
            if isinstance(member, (staticmethod, classmethod)):
                member = member.__func__
            if isinstance(member, property) or callable(member) and not isinstance(member, type):
                found.append((f"{name}.{attr}", member))
    return found


def _own_doc(obj: object) -> str:
    doc = obj.__dict__.get("__doc__") if isinstance(obj, type) else getattr(obj, "__doc__", None)
    assert isinstance(doc, str)
    return inspect.cleandoc(doc)


def _has_parameters(obj: object) -> bool:
    if isinstance(obj, (type, property)) or not callable(obj):
        return False
    params = list(inspect.signature(obj).parameters)
    return bool([p for p in params if p not in ("self", "cls")])


PUBLIC = _public_objects()
FUNCTIONS_WITH_PARAMETERS = [(name, obj) for name, obj in PUBLIC if _has_parameters(obj)]


def test_module_docstring_keeps_the_status_label() -> None:
    doc = engine_module.__doc__
    assert doc is not None
    text = " ".join(doc.split())
    assert "Status: reference implementation." in text
    assert "The outputs are not OPEN ratings." in text
    assert "Ratings can change" in text
    assert "An app may show the outputs to players with the safeguards" in text
    assert '"Pilot rating"' in text
    assert "openpickleball/evaluation" in text
    assert "forthcoming" not in text
    assert "Do not use this engine to rate real players" not in text


@pytest.mark.parametrize("path", SOURCE_MODULES, ids=[path.name for path in SOURCE_MODULES])
def test_every_module_docstring_carries_the_status_label(path: Path) -> None:
    doc = ast.get_docstring(ast.parse(path.read_text(encoding="utf-8")))
    assert doc is not None, path.name
    text = " ".join(doc.split())
    assert "reference implementation" in text.lower(), path.name
    assert "not OPEN ratings" in text, path.name
    assert "without notice" not in text, path.name
    assert "demonstration" not in text.lower(), path.name


@pytest.mark.parametrize(
    "path",
    STATUS_DOCS + SOURCE_MODULES,
    ids=[path.relative_to(REPO_ROOT).as_posix() for path in STATUS_DOCS + SOURCE_MODULES],
)
def test_no_file_labels_every_rating_provisional(path: Path) -> None:
    text = " ".join(path.read_text(encoding="utf-8").split())
    found = [match.group() for match in OLD_LABEL.finditer(text)]
    assert found == [], path.name


def test_module_docstring_stays_short_and_points_to_the_docs() -> None:
    doc = engine_module.__doc__
    assert doc is not None
    assert len(inspect.cleandoc(doc).splitlines()) <= MODULE_DOC_MAX_LINES
    assert "docs/model.md" in doc
    assert "docs/behavior.md" in doc


@pytest.mark.parametrize(("name", "obj"), PUBLIC, ids=[name for name, _ in PUBLIC])
def test_public_docstring_has_a_summary_line(name: str, obj: object) -> None:
    lines = _own_doc(obj).splitlines()
    assert lines and lines[0].strip(), name
    assert len(lines[0]) < SUMMARY_MAX_CHARS, name
    if len(lines) > 1:
        assert lines[1] == "", f"{name}: the summary must be one line followed by a blank line"


@pytest.mark.parametrize(("name", "obj"), PUBLIC, ids=[name for name, _ in PUBLIC])
def test_public_docstring_stays_within_the_line_limit(name: str, obj: object) -> None:
    lines = _own_doc(obj).splitlines()
    assert len(lines) <= PUBLIC_DOC_MAX_LINES, f"{name}: {len(lines)} lines"


@pytest.mark.parametrize(
    ("name", "obj"),
    FUNCTIONS_WITH_PARAMETERS,
    ids=[name for name, _ in FUNCTIONS_WITH_PARAMETERS],
)
def test_public_function_with_parameters_has_an_args_section(name: str, obj: object) -> None:
    lines = _own_doc(obj).splitlines()
    assert "Args:" in lines, name


def _written_inits() -> list[tuple[str, object]]:
    """Each exported class's own __init__ that has a docstring, not a generated one."""
    found: list[tuple[str, object]] = []
    for name in open_engine.__all__:
        obj = getattr(open_engine, name)
        if not isinstance(obj, type):
            continue
        init = vars(obj).get("__init__")
        if init is None or not getattr(init, "__doc__", None):
            continue
        found.append((f"{name}.__init__", init))
    return found


INITS = _written_inits()


def test_some_public_init_docstring_is_checked() -> None:
    assert "RatingEngine.__init__" in [name for name, _ in INITS]


@pytest.mark.parametrize(("name", "obj"), INITS, ids=[name for name, _ in INITS])
def test_public_init_docstring_follows_the_layout(name: str, obj: object) -> None:
    lines = _own_doc(obj).splitlines()
    assert len(lines[0]) < SUMMARY_MAX_CHARS, name
    if len(lines) > 1:
        assert lines[1] == "", f"{name}: the summary must be one line followed by a blank line"
    assert len(lines) <= PUBLIC_DOC_MAX_LINES, f"{name}: {len(lines)} lines"
    if _has_parameters(obj):
        assert "Args:" in lines, name

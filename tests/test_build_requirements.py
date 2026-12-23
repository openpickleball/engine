"""Tests that CI's locked build tools match the build requirements in pyproject.toml."""

from __future__ import annotations

import tomllib
from pathlib import Path

PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"


def test_build_group_repeats_every_build_system_requirement() -> None:
    # uv.lock records the build group but not [build-system], so `uv sync --locked`
    # does not notice when only [build-system] changes.
    pyproject = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    required = pyproject["build-system"]["requires"]
    group = pyproject["dependency-groups"]["build"]

    assert required
    missing = [requirement for requirement in required if requirement not in group]
    assert not missing, f"[dependency-groups] build lacks {missing}"

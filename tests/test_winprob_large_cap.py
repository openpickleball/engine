"""A game format with a very large cap has a win probability that is quick to compute (#191).

A match with such a format can count, so a slow answer would stall every
replay that reports win probabilities. The check runs in a subprocess, so
a slow answer fails the test instead of hanging the suite.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from open_engine import GameFormat, game_win_probability

_CODE = """
from open_engine import GameFormat, game_win_probability
print(repr(game_win_probability({p}, GameFormat(points_to=11, win_by=2, cap=10**9))))
"""


@pytest.mark.parametrize("p", [0.5, 0.55, 0.999])
def test_a_very_large_cap_gives_the_uncapped_probability_quickly(p: float) -> None:
    try:
        done = subprocess.run(  # noqa: S603 - a script the test wrote, no shell
            [sys.executable, "-c", _CODE.format(p=p)],
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("game_win_probability did not finish for a cap of 10**9")
    uncapped = game_win_probability(p, GameFormat(points_to=11, win_by=2))
    assert float(done.stdout) == pytest.approx(uncapped, abs=1e-12)

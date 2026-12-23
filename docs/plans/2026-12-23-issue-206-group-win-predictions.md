# Plan: Group win predictions and compare them with results (issue #206)

Risk tier: Medium. It adds to the public API, which the stability promise covers from the next release on. It reads no ledger and moves no rating.

Plan approval: the maintainer pre-approved Medium and High plans for this run, as long as the plan stays within the issue.

Domain skills: superpowers:test-driven-development: invoke. humanizer: invoke for the docs. django, django-ninja-api, django-allauth, django-celery, python-fastapi, react, react-native, expo, frontend-design, dataviz, claude-api, brevo: not applicable, because this is a standard library Python package with no service or UI.

## Scope

`evaluate` groups predicted point share. This adds the same grouping for the chance to win, so the backend can publish how predictions turned out (openpickleball/backend#735) with no math of its own.

The issue's third criterion asks to reproduce the published evaluation table from the same predictions. Those predictions come from real matches, which this repository never holds, and neither does it hold evaluation results. Criterion 3 below replaces it here, and openpickleball/evaluation#11 has the check on real predictions.

## Design

In `_evaluation.py`:

```python
def group_win_predictions(
    predictions: Iterable[tuple[float | None, bool]],
) -> tuple[WinPredictionGroup, ...]
```

`WinPredictionGroup` is a frozen dataclass: `lower: float`, `upper: float`, `mean_predicted: float`, `win_rate: float`, `count: int`.

- **Input is pairs**, one per match: a team's predicted chance to win and whether that same team won. The backend groups stored predictions, and it holds chances from `MatchUpdate`, not `PrequentialPrediction` objects. A pair serves both: `(p.win_probability, p.team_a_won)`, or a stored `win_probability_a` with the result. It also serves an upset rate, with the chance and result of the team that had the lower chance.
- **No modeled chance** is None (as in `MatchUpdate`) or NaN (as in `PrequentialPrediction`). Both are skipped, after the pair is checked.
- **Ten groups**, each 0.1 wide, with the edges `evaluate` uses: `index / 10 <= chance < (index + 1) / 10`, and the last group also takes 1.0. The chance is not rounded before it is grouped.
- **Only groups with a prediction are listed**, lowest first, as `evaluate` lists its bins, so every mean is of at least one match. No predictions, or none with a modeled chance, gives an empty tuple.
- **Means are not rounded.** The caller rounds once for display. Rounding here to 4 places and again to 3 could differ from a table rounded once to 3.
- **Sums use `math.fsum`**, so the result does not depend on the order of the predictions or the Python version.
- **Input checks**, in this order for each pair, in the order given, each raising `EvaluationError` that names the pair's position: exactly a tuple of two items; the chance None or exactly an int or float; the chance NaN or from 0 to 1; the result exactly a bool. The iterable is read once into a list before any pair is checked, like `matches`. This is one more iterable in the third carve-out of "Input types".

`_report_from_predictions` and the new function share one private helper, `_tenths(pairs)`, that partitions (value, outcome) pairs and gives each nonempty group's edges, unrounded means, and count, so the two cannot drift apart. `evaluate` keeps its rounding and its output.

Not chosen:

- Taking `PrequentialPrediction` objects: the backend would have to invent an expected share, players, and an actual share for each stored row.
- Returning empty groups: their means would need None or NaN, and a caller can fill in the missing groups.
- A minimum group size, intervals, or a grouping width argument: the issue leaves minimum sizes to the caller, and nothing uses the others.

## Acceptance criteria

1. `group_win_predictions` returns, for each group with a prediction, the average predicted chance, the actual win rate, and the count. Every prediction with a modeled chance lands in exactly one group, on and next to every edge included, so the counts add up to the number of predictions with one.
2. The same predictions give the same output, in any order.
3. On synthetic predictions in groups 0.1 wide, it gives a table worked out by hand, and from `prequential_predictions` on a synthetic ledger it gives a table worked out independently with exact fractions.
4. A prediction with no modeled chance (None or NaN) is skipped. No predictions gives an empty tuple.
5. A pair that breaks an input rule raises `EvaluationError` naming its position, in the order the docs state, and runs none of the caller's code.
6. `evaluate`, `fit_scale`, and `fit_win_calibration` give the same output as before.
7. The new names are in `__all__`, the README's "Public API" section, `tests/api_surface.txt`, and the changelog, each with a docstring, and `docs/behavior.md` and `docs/model.md` describe the function.

## Files that change

- `src/open_engine/_evaluation.py`: `WinPredictionGroup`, `group_win_predictions`, `_tenths`, and `_report_from_predictions` using it.
- `src/open_engine/engine.py` (docstring list and re-exports), `src/open_engine/__init__.py`.
- `tests/test_group_win_predictions.py` (new), `tests/test_api.py` (its list of public names), `tests/api_surface.txt` (regenerated), and any test that lists public functions or classes by hand.
- `README.md` (Public API), `CHANGELOG.md` (Added), `docs/behavior.md` (a "Grouped win predictions" section after "Prequential predictions", and the "Input types" carve-out), `docs/model.md` ("Evaluation and calibration"), `CLAUDE.md` (its list of calibration calls and its "Exact input types" carve-out).

The behavior notes also tell the caller to give each match once, for a team chosen without looking at the result; to keep predictions made under different parameters apart; that a category match's prediction can reveal a gender division; and that minimum group sizes are the caller's job.

## Order of work

1. Write the failing tests for criteria 1 to 5, then the helper, dataclass, and function, with the exports, API surface, and README and changelog entries those tests need. Commit.
2. Behavior notes, model page, and `CLAUDE.md`. Commit.

## Risks

- **`evaluate` could change.** The shared helper takes over its binning. The existing bin, summation, and parity tests pin its output.
- **The name and input shape are permanent** once released. Fields can be added at the end of the dataclass.
- **A caller could pass both teams of a match**, which doubles the count. The engine cannot tell, so the notes say it.

## Proof

- Criteria 1 to 5: `tests/test_group_win_predictions.py`. Criterion 6: the full suite. Criterion 7: `test_api_surface.py`, `test_api.py`, `test_docstrings.py`, `test_readme.py`.
- Live drive: with the built wheel installed outside the checkout, group the predictions of a synthetic ledger from `prequential_predictions` and from `replay_with_updates`, then the failure paths.

Measured on the default branch (d425719, 2026-12-23): `group_win_predictions` does not exist, and the suite passes (6,593 tests). No planned test asserts that two inputs behave alike on the default branch.

## Not in this change

The release, the backend's pin bump, and any run on real match data.

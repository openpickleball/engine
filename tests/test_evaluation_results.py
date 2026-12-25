"""
The results of evaluation and calibration, pinned from main before issue #143.

Issue #143 split _prequential and fit_scale into helpers with no behavior
change. Each case calls prequential_predictions, evaluate, fit_scale, or
fit_win_calibration and compares its outcome. The error cases break two checks
at once, or one alone, so a helper that runs its checks in another order fails
here. All ids are synthetic.

The pinned predictions and fits depend on Config's defaults and the rating
math, so a change to either, which changes published ratings anyway, needs
them pinned again.
"""

from __future__ import annotations

import copy
import dataclasses
from collections.abc import Callable
from datetime import datetime, timedelta

import pytest

from open_engine import (
    ExternalRatingSnapshot,
    MatchStatus,
    RatingEngine,
    evaluate,
    fit_scale,
    fit_win_calibration,
    prequential_predictions,
)
from pinned_ledger import CONFIGS, D0, DBL, RA, ROWS, SO, outcome_of, seeds_for


def _evaluation_cases() -> dict[str, Callable[[], object]]:
    cases: dict[str, Callable[[], object]] = {}
    for cfg_name in ("default", "strict", "nofeed"):
        cfg = CONFIGS[cfg_name]
        seeds = seeds_for(cfg)
        for mode in ("live", "scheduled"):
            for scoring, score_from, anchor in (
                (None, None, None),
                (SO, D0 + timedelta(days=40), None),
                (RA, None, D0 - timedelta(days=3)),
                (None, D0 + timedelta(days=200), D0 + timedelta(days=11)),
            ):
                tag = f"{cfg_name} {mode} {scoring} {score_from} {anchor}"
                kw = {
                    "cfg": cfg,
                    "scoring": scoring,
                    "burn_in_matches": 1,
                    "mode": mode,
                    "score_from": score_from,
                    "anchor": anchor,
                }
                cases[f"prequential {tag}"] = lambda kw=kw, seeds=seeds: prequential_predictions(
                    ROWS, seeds, **kw
                )
                cases[f"evaluate {tag}"] = lambda kw=kw, seeds=seeds: evaluate(ROWS, seeds, **kw)
            for scoring in (SO, RA):
                tag = f"{cfg_name} {mode} {scoring}"
                cases[f"fit_scale {tag}"] = lambda m=mode, sc=scoring, cfg=cfg, seeds=seeds: (
                    fit_scale(
                        ROWS[:30],
                        seeds,
                        cfg=cfg,
                        scoring=sc,
                        burn_in_matches=1,
                        mode=m,
                        tolerance=0.1,
                    )
                )
                cases[f"fit_win {tag}"] = lambda m=mode, sc=scoring, cfg=cfg, seeds=seeds: (
                    fit_win_calibration(
                        ROWS[:30],
                        seeds,
                        cfg=cfg,
                        scoring=sc,
                        burn_in_matches=1,
                        mode=m,
                        tolerance=0.01,
                    )
                )
    cfg = CONFIGS["default"]
    seeds = seeds_for(cfg)
    scratch = RatingEngine(cfg)
    later = ExternalRatingSnapshot("ext", 4.0, D0 + timedelta(days=400), None, "x-late", None)
    scratch.seed_external_rating("late", DBL, later)
    late = copy.deepcopy(scratch.players["late"])
    bad_row = dataclasses.replace(ROWS[3], best_of=2)
    conflict = dataclasses.replace(ROWS[5], sequence=ROWS[5].sequence + 9)
    twin = copy.deepcopy(seeds[1])
    rows = ROWS[:30]
    errors: dict[str, tuple[list[object], list[object], dict[str, object]]] = {
        "score_from then mode": (rows, seeds, {"score_from": "x", "mode": "Live"}),
        "anchor then mode": (rows, seeds, {"anchor": datetime(2025, 1, 1), "mode": 1}),
        "mode then scoring": (rows, seeds, {"mode": "x", "scoring": "rally"}),
        "scoring then burn": (rows, seeds, {"scoring": 1, "burn_in_matches": 1.0}),
        "burn then cfg": (rows, seeds, {"burn_in_matches": True, "cfg": "x"}),
        "cfg then row": (rows + [bad_row], seeds, {"cfg": 1}),
        "row then conflict": (rows + [bad_row, conflict], seeds, {}),
        "conflict then seed": (rows + [conflict], seeds + [twin], {}),
        "not a match then seed": (rows + ["x"], seeds + [late], {}),
        "seed then late seed": (rows, seeds + [twin, late], {}),
        "late seed": (rows, seeds + [late], {}),
        "not a seed": (rows, seeds + ["x"], {}),
        "only non-completed rows": (
            [dataclasses.replace(m, status=MatchStatus.INCOMPLETE, games=()) for m in rows],
            seeds + [late],
            {},
        ),
    }
    for name, (ms, ss, kw) in errors.items():
        for mode in ("live", "scheduled"):
            full = {"cfg": cfg, "burn_in_matches": 1, "mode": mode, **kw}
            cases[f"prequential error {mode} {name}"] = lambda ms=ms, ss=ss, kw=full: (
                prequential_predictions(ms, ss, **kw)  # type: ignore[arg-type]
            )
            fit_kw = {"scoring": SO, "tolerance": 0.5, **full}
            cases[f"fit_scale error {mode} {name}"] = lambda ms=ms, ss=ss, kw=fit_kw: fit_scale(
                ms,
                ss,
                **kw,  # type: ignore[arg-type]
            )
    cases["fit_scale low 0"] = lambda: fit_scale(rows, seeds, low=0.0)
    cases["fit_scale scoring None"] = lambda: fit_scale(rows, seeds, scoring=None)  # type: ignore[arg-type]
    cases["fit_scale bounds"] = lambda: fit_scale(rows, seeds, low=5.0, high=2.0)
    cases["fit_scale empty"] = lambda: fit_scale([], [])
    cases["fit_scale tiny tolerance"] = lambda: fit_scale(
        rows, seeds, low=2.0, high=2.0000001, tolerance=1e-12, burn_in_matches=0
    )
    cases["fit_win empty"] = lambda: fit_win_calibration([], [])
    return cases


EVALUATION_CASES = _evaluation_cases()
EVALUATION_EXPECTED: dict[str, str] = {
    "evaluate default live None 2025-07-20 2025-01-12": "EvaluationError: No established "
    "matches to evaluate",
    "evaluate default live None None None": "ok 63d4ecc2691d47df",
    "evaluate default live rally None 2024-12-29": "ok 7ade33da245b1acd",
    "evaluate default live side_out 2025-02-10 None": "ok c537ef2be8566f15",
    "evaluate default scheduled None 2025-07-20 2025-01-12": "EvaluationError: No "
    "established matches to "
    "evaluate",
    "evaluate default scheduled None None None": "ok 63d4ecc2691d47df",
    "evaluate default scheduled rally None 2024-12-29": "ok 7ade33da245b1acd",
    "evaluate default scheduled side_out 2025-02-10 None": "ok c537ef2be8566f15",
    "evaluate nofeed live None 2025-07-20 2025-01-12": "EvaluationError: No established "
    "matches to evaluate",
    "evaluate nofeed live None None None": "ok c878c5ead3f71d50",
    "evaluate nofeed live rally None 2024-12-29": "EvaluationError: No established "
    "matches to evaluate",
    "evaluate nofeed live side_out 2025-02-10 None": "ok 46044d756577c2b0",
    "evaluate nofeed scheduled None 2025-07-20 2025-01-12": "EvaluationError: No "
    "established matches to "
    "evaluate",
    "evaluate nofeed scheduled None None None": "ok c878c5ead3f71d50",
    "evaluate nofeed scheduled rally None 2024-12-29": "EvaluationError: No established "
    "matches to evaluate",
    "evaluate nofeed scheduled side_out 2025-02-10 None": "ok 46044d756577c2b0",
    "evaluate strict live None 2025-07-20 2025-01-12": "EvaluationError: No established "
    "matches to evaluate",
    "evaluate strict live None None None": "ok f9dde7f60e06968b",
    "evaluate strict live rally None 2024-12-29": "ok db6da43856582cb7",
    "evaluate strict live side_out 2025-02-10 None": "ok 0e5d912f6d33a136",
    "evaluate strict scheduled None 2025-07-20 2025-01-12": "EvaluationError: No "
    "established matches to "
    "evaluate",
    "evaluate strict scheduled None None None": "ok f9dde7f60e06968b",
    "evaluate strict scheduled rally None 2024-12-29": "ok db6da43856582cb7",
    "evaluate strict scheduled side_out 2025-02-10 None": "ok 0e5d912f6d33a136",
    "fit_scale bounds": "EvaluationError: low must be less than high",
    "fit_scale default live rally": "ok 5ae84fbd41481b6e",
    "fit_scale default live side_out": "ok ef9e90846ed8837f",
    "fit_scale default scheduled rally": "ok 5ae84fbd41481b6e",
    "fit_scale default scheduled side_out": "ok ef9e90846ed8837f",
    "fit_scale empty": "EvaluationError: No established matches to evaluate",
    "fit_scale error live anchor then mode": "EvaluationError: anchor must be a plain "
    "date, not datetime",
    "fit_scale error live burn then cfg": "EvaluationError: burn_in_matches must be an "
    "int, not bool",
    "fit_scale error live cfg then row": "ConfigError: cfg must be exactly a Config, not int",
    "fit_scale error live conflict then seed": "LedgerConflictError: Conflicting ledger "
    "rows for match_id: m005",
    "fit_scale error live late seed": "InvalidSeedError: Seed for late in doubles: "
    "initial_source_date must not be after the last "
    "completed ledger match",
    "fit_scale error live mode then scoring": "EvaluationError: mode must be 'live' or "
    "'scheduled', not 'x'",
    "fit_scale error live not a match then seed": "InvalidMatchError: match must be a "
    "Match, not str",
    "fit_scale error live not a seed": "InvalidSeedError: Seed must be a Player, not str",
    "fit_scale error live only non-completed rows": "EvaluationError: No established "
    "matches to evaluate",
    "fit_scale error live row then conflict": "InvalidMatchError: best_of must be a "
    "positive odd number",
    "fit_scale error live score_from then mode": "EvaluationError: score_from must be a "
    "plain date, not str",
    "fit_scale error live scoring then burn": "EvaluationError: scoring must be a "
    "ScoringType or None, not int",
    "fit_scale error live seed then late seed": "PlayerError: Player already exists: q1",
    "fit_scale error scheduled anchor then mode": "EvaluationError: anchor must be a "
    "plain date, not datetime",
    "fit_scale error scheduled burn then cfg": "EvaluationError: burn_in_matches must be "
    "an int, not bool",
    "fit_scale error scheduled cfg then row": "ConfigError: cfg must be exactly a Config, not int",
    "fit_scale error scheduled conflict then seed": "LedgerConflictError: Conflicting "
    "ledger rows for match_id: m005",
    "fit_scale error scheduled late seed": "InvalidSeedError: Seed for late in doubles: "
    "initial_source_date must not be after the "
    "last completed ledger match",
    "fit_scale error scheduled mode then scoring": "EvaluationError: mode must be 'live' "
    "or 'scheduled', not 'x'",
    "fit_scale error scheduled not a match then seed": "InvalidMatchError: match must be "
    "a Match, not str",
    "fit_scale error scheduled not a seed": "InvalidSeedError: Seed must be a Player, not str",
    "fit_scale error scheduled only non-completed rows": "EvaluationError: No established "
    "matches to evaluate",
    "fit_scale error scheduled row then conflict": "InvalidMatchError: best_of must be a "
    "positive odd number",
    "fit_scale error scheduled score_from then mode": "EvaluationError: score_from must "
    "be a plain date, not str",
    "fit_scale error scheduled scoring then burn": "EvaluationError: scoring must be a "
    "ScoringType or None, not int",
    "fit_scale error scheduled seed then late seed": "PlayerError: Player already exists: q1",
    "fit_scale low 0": "ConfigError: scales must be positive",
    "fit_scale nofeed live rally": "EvaluationError: No established matches to evaluate",
    "fit_scale nofeed live side_out": "EvaluationError: No established matches to evaluate",
    "fit_scale nofeed scheduled rally": "EvaluationError: No established matches to evaluate",
    "fit_scale nofeed scheduled side_out": "EvaluationError: No established matches to evaluate",
    "fit_scale scoring None": "EvaluationError: scoring must be a ScoringType, not NoneType",
    "fit_scale strict live rally": "ok cc92b8147b29ef82",
    "fit_scale strict live side_out": "ok c3664f848c8996d8",
    "fit_scale strict scheduled rally": "ok cc92b8147b29ef82",
    "fit_scale strict scheduled side_out": "ok c3664f848c8996d8",
    "fit_scale tiny tolerance": "ok 08239fa0327f1ac9",
    "fit_win default live rally": "ok c0b0608dda3381e5",
    "fit_win default live side_out": "ok a7f64233b374a9fe",
    "fit_win default scheduled rally": "ok c0b0608dda3381e5",
    "fit_win default scheduled side_out": "ok a7f64233b374a9fe",
    "fit_win empty": "EvaluationError: no predictions with a modeled win probability to fit",
    "fit_win nofeed live rally": "EvaluationError: no predictions with a modeled win "
    "probability to fit",
    "fit_win nofeed live side_out": "EvaluationError: no predictions with a modeled win "
    "probability to fit",
    "fit_win nofeed scheduled rally": "EvaluationError: no predictions with a modeled win "
    "probability to fit",
    "fit_win nofeed scheduled side_out": "EvaluationError: no predictions with a modeled "
    "win probability to fit",
    "fit_win strict live rally": "ok 2ec84c2dbd790d3d",
    "fit_win strict live side_out": "ok 1b23cb194ee1bb9f",
    "fit_win strict scheduled rally": "ok 2ec84c2dbd790d3d",
    "fit_win strict scheduled side_out": "ok 1b23cb194ee1bb9f",
    "prequential default live None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential default live None None None": "ok 859b35d7e330367f",
    "prequential default live rally None 2024-12-29": "ok 4a7893454eee7792",
    "prequential default live side_out 2025-02-10 None": "ok 14dc6effec3c63c4",
    "prequential default scheduled None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential default scheduled None None None": "ok 859b35d7e330367f",
    "prequential default scheduled rally None 2024-12-29": "ok 4a7893454eee7792",
    "prequential default scheduled side_out 2025-02-10 None": "ok 14dc6effec3c63c4",
    "prequential error live anchor then mode": "EvaluationError: anchor must be a plain "
    "date, not datetime",
    "prequential error live burn then cfg": "EvaluationError: burn_in_matches must be an "
    "int, not bool",
    "prequential error live cfg then row": "ConfigError: cfg must be exactly a Config, not int",
    "prequential error live conflict then seed": "LedgerConflictError: Conflicting ledger "
    "rows for match_id: m005",
    "prequential error live late seed": "InvalidSeedError: Seed for late in doubles: "
    "initial_source_date must not be after the last "
    "completed ledger match",
    "prequential error live mode then scoring": "EvaluationError: mode must be 'live' or "
    "'scheduled', not 'x'",
    "prequential error live not a match then seed": "InvalidMatchError: match must be a "
    "Match, not str",
    "prequential error live not a seed": "InvalidSeedError: Seed must be a Player, not str",
    "prequential error live only non-completed rows": "ok b3283bf184bb082f",
    "prequential error live row then conflict": "InvalidMatchError: best_of must be a "
    "positive odd number",
    "prequential error live score_from then mode": "EvaluationError: score_from must be a "
    "plain date, not str",
    "prequential error live scoring then burn": "EvaluationError: scoring must be a "
    "ScoringType or None, not int",
    "prequential error live seed then late seed": "PlayerError: Player already exists: q1",
    "prequential error scheduled anchor then mode": "EvaluationError: anchor must be a "
    "plain date, not datetime",
    "prequential error scheduled burn then cfg": "EvaluationError: burn_in_matches must "
    "be an int, not bool",
    "prequential error scheduled cfg then row": "ConfigError: cfg must be exactly a "
    "Config, not int",
    "prequential error scheduled conflict then seed": "LedgerConflictError: Conflicting "
    "ledger rows for match_id: m005",
    "prequential error scheduled late seed": "InvalidSeedError: Seed for late in doubles: "
    "initial_source_date must not be after the "
    "last completed ledger match",
    "prequential error scheduled mode then scoring": "EvaluationError: mode must be "
    "'live' or 'scheduled', not 'x'",
    "prequential error scheduled not a match then seed": "InvalidMatchError: match must "
    "be a Match, not str",
    "prequential error scheduled not a seed": "InvalidSeedError: Seed must be a Player, not str",
    "prequential error scheduled only non-completed rows": "ok b3283bf184bb082f",
    "prequential error scheduled row then conflict": "InvalidMatchError: best_of must be "
    "a positive odd number",
    "prequential error scheduled score_from then mode": "EvaluationError: score_from must "
    "be a plain date, not str",
    "prequential error scheduled scoring then burn": "EvaluationError: scoring must be a "
    "ScoringType or None, not int",
    "prequential error scheduled seed then late seed": "PlayerError: Player already exists: q1",
    "prequential nofeed live None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential nofeed live None None None": "ok 74f4fe54d2a7b36f",
    "prequential nofeed live rally None 2024-12-29": "ok b3283bf184bb082f",
    "prequential nofeed live side_out 2025-02-10 None": "ok 74f4fe54d2a7b36f",
    "prequential nofeed scheduled None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential nofeed scheduled None None None": "ok 74f4fe54d2a7b36f",
    "prequential nofeed scheduled rally None 2024-12-29": "ok b3283bf184bb082f",
    "prequential nofeed scheduled side_out 2025-02-10 None": "ok 74f4fe54d2a7b36f",
    "prequential strict live None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential strict live None None None": "ok 575b1a800339dd71",
    "prequential strict live rally None 2024-12-29": "ok 00ed90a70cd8204a",
    "prequential strict live side_out 2025-02-10 None": "ok 0230f71920aa5009",
    "prequential strict scheduled None 2025-07-20 2025-01-12": "ok b3283bf184bb082f",
    "prequential strict scheduled None None None": "ok 575b1a800339dd71",
    "prequential strict scheduled rally None 2024-12-29": "ok 00ed90a70cd8204a",
    "prequential strict scheduled side_out 2025-02-10 None": "ok 0230f71920aa5009",
}


@pytest.mark.parametrize("name", sorted(EVALUATION_CASES))
def test_evaluation_keeps_its_results(name: str) -> None:
    assert outcome_of(EVALUATION_CASES[name]) == EVALUATION_EXPECTED[name]

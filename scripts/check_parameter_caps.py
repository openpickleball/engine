"""Check how far a candidate parameter set moves from the current one in one retune.

Usage: python scripts/check_parameter_caps.py CURRENT CANDIDATE

Each argument is the label of a published set, such as v1, or the path of a JSON
file with a "parameters" object in the form Config.to_dict() gives. The version
labels may be left out. Run it with an interpreter that has open_engine installed.

CAPS holds the cap of every Config field but the version labels. docs/parameters.md,
"Change caps", gives the reasons, and tests/test_check_parameter_caps.py checks that
the two agree.

Exits 1, with one line per problem, when a value moves past its cap, when a mapping
gains or loses a key, when a file cannot be read, or when its values are not a valid
Config. Exits 1 with a usage line when not given two arguments. Exits 0 otherwise.
Standard library only, besides open_engine.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Cap:
    """The most a number may move: a share of its current value, or an absolute amount."""

    kind: str  # "relative" or "absolute"
    limit: float

    def allows(self, current: float, candidate: float) -> bool:
        """True when the move is at most the cap. A move of exactly the cap passes."""
        most = self.limit * abs(current) if self.kind == "relative" else self.limit
        return abs(candidate - current) <= most * (1 + ROUNDING)

    def __str__(self) -> str:
        if self.kind == "relative":
            return f"{self.limit:.0%} of the current value"
        return f"{self.limit}"


# So that float rounding does not reject a move of exactly the cap.
ROUNDING = 1e-9
FIFTH = Cap("relative", 0.20)

# None: a retune does not move the field. A mapping field's cap holds for each value.
CAPS: dict[str, Cap | None] = {
    "min_rating": None,
    "max_rating": None,
    "default_rating": None,
    "scale_by_scoring": None,
    "win_calibration_by_scoring": FIFTH,
    "k_min": FIFTH,
    "k_max": FIFTH,
    "rd_min": FIFTH,
    "rd_max": FIFTH,
    "new_player_rd": FIFTH,
    "external_seed_rd": FIFTH,
    "category_seed_rd": FIFTH,
    "rd_shrink_per_match": FIFTH,
    "rd_growth_per_day": FIFTH,
    "win_weight": Cap("absolute", 0.10),
    "match_weights": None,
    "allowed_game_formats": None,
    "game_length_weights": FIFTH,
    "game_count_bonus": FIFTH,
    "max_information_multiplier": FIFTH,
    "replay_interval_days": None,
    "diversity_window_days": None,
    "diversity_target": None,
    "self_reported_requires_both_teams": None,
    "self_reported_repeat_window_days": None,
    "self_reported_repeat_factor": None,
    "self_reported_max_repeats": None,
    "reject_content_duplicates": None,
    "import_reliability_carry_matches": None,
    "import_reliability_max_age_days": None,
    "established_reliability_threshold": None,
    "established_min_verified_matches": None,
    "connectivity_reliability_cap": None,
    "connectivity_min_shared_contacts": None,
    "connectivity_min_contact_days": None,
    "connectivity_min_outside_players": None,
    "category_feeds_parent": None,
    "max_singles_rating_gap": None,
    "max_doubles_partner_gap": None,
}


def cap_problems(current: Mapping[str, object], candidate: Mapping[str, object]) -> list[str]:
    """
    Every move past a cap from current to candidate, in field name order.

    Both are Config.to_dict() output without the version labels. Each problem
    starts with the value it is about and a colon, such as "k_max:" or
    "win_calibration_by_scoring[rally]:".
    """
    found: list[str] = []
    for name in sorted({*CAPS, *current, *candidate}):
        if name not in CAPS:
            found.append(f"{name}: not a Config field")
        elif name not in current:
            found.append(f"{name}: missing from the current set")
        elif name not in candidate:
            found.append(f"{name}: missing from the candidate")
        else:
            found += _field_problems(name, CAPS[name], current[name], candidate[name])
    return found


def _field_problems(name: str, cap: Cap | None, old: object, new: object) -> list[str]:
    if cap is None:
        # As JSON text, so True and 1 differ, as they do in the fingerprint.
        if json.dumps(old, sort_keys=True) == json.dumps(new, sort_keys=True):
            return []
        return [f"{name}: {old} to {new}, but a retune does not move this field"]
    if not (isinstance(old, dict) and isinstance(new, dict)):
        return _value_problems(name, cap, old, new)
    found: list[str] = []
    for key in sorted({*old, *new}):
        place = f"{name}[{key}]"
        if key not in old:
            found.append(f"{place}: added")
        elif key not in new:
            found.append(f"{place}: removed")
        else:
            found += _value_problems(place, cap, old[key], new[key])
    return found


def _value_problems(place: str, cap: Cap, old: object, new: object) -> list[str]:
    before, after = _number(old), _number(new)
    if before is None or after is None:
        return [f"{place}: {old!r} to {new!r}, not two finite numbers"]
    if cap.allows(before, after):
        return []
    return [f"{place}: {old} to {new} is past the cap of {cap}"]


def _number(value: object) -> float | None:
    """value when it is a finite int or float and not a bool, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if math.isfinite(value) else None


def _load(source: str) -> dict[str, object]:
    """The values of a published label or a file, checked by Config, without the labels."""
    from open_engine import Config, __version__

    if source in Config.published_sets():
        cfg = Config.published(source)
    else:
        data = json.loads(Path(source).read_text(encoding="utf-8"))
        parameters = data.get("parameters") if isinstance(data, dict) else None
        if not isinstance(parameters, dict):
            raise ValueError("no parameters object")
        cfg = Config.from_dict({"version": __version__, "params_version": None, **parameters})
    values = cfg.to_dict()
    del values["version"], values["params_version"]
    return values


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("usage: check_parameter_caps.py CURRENT CANDIDATE", file=sys.stderr)
        return 1
    loaded: list[dict[str, object]] = []
    for source in args:
        try:
            loaded.append(_load(source))
        # Every engine error is a ValueError, and so is bad JSON.
        except (OSError, ValueError) as exc:
            print(f"{source}: {exc}")
            return 1
    found = cap_problems(*loaded)
    for problem in found:
        print(problem)
    if found:
        return 1
    print(f"ok: {args[1]} is within the change caps of {args[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

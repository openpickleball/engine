"""A release that adds a Config field carries every published set over (issue #48).

The rule is in docs/parameters.md, "A release that changes the Config
payload". Here carry_problems checks that a set gained fields and nothing
else, and that no released fingerprint fell off the record. The pinned
outputs check that the values still give the same results. They can miss an
effect the synthetic ledger does not reach, so a new field also needs its own
test that its default matches the behavior without it. All ids are synthetic.
"""

from __future__ import annotations

import copy
import dataclasses
import functools
import hashlib
import json
from collections.abc import Callable
from datetime import date, timedelta
from enum import Enum
from pathlib import Path

import pytest

import open_engine._parameter_sets as sets_module
from open_engine import (
    Config,
    ConfigError,
    ExternalRatingSnapshot,
    GameFormat,
    Match,
    MatchStatus,
    MatchType,
    Player,
    RatingEngine,
    RatingFormat,
    RejectionReason,
    ScoringType,
    SnapshotError,
    evaluate,
    fit_scale,
    fit_win_calibration,
    prequential_predictions,
    replay,
    replay_with_updates,
)

ROOT = Path(__file__).resolve().parents[1]
PARAMS_DIR = ROOT / "src" / "open_engine" / "params"

# Every parameter fingerprint a release shipped each set with, oldest first.
# Written out here, so the engine's own table cannot lose one unseen. A new
# set starts with an empty row, since no release has shipped it yet. The pull
# request for a release adds each set's current fingerprint when its row does
# not end with it (docs/releasing.md). Only append.
RELEASED: dict[str, tuple[str, ...]] = {
    "v1": ("f9149f3c38a01efc",),
    "v2": ("90cd033631e6dc04",),
}

# Labels a major version retired (rule 4 in docs/parameters.md). A retired
# label is never published again. Its row in RELEASED, its entries in the
# engine's table, and its PARAMETERS.md section stay.
RETIRED: frozenset[str] = frozenset()

# The value an added field had when a set was carried over, as to_dict()
# writes it, for a field whose Config() default changed in a later release.
# A field that is not here must still be at its Config() default.
EARLIER_DEFAULTS: dict[str, object] = {}

Entry = tuple[str, str, tuple[str, ...]]


# -- the walk back to the first published fingerprint ---------------------------


def _text(value: object) -> str:
    return json.dumps(value, sort_keys=True)


def _hash(parameters: dict[str, object]) -> str:
    """The parameter fingerprint of a file's parameters object."""
    return hashlib.sha256(_text(parameters).encode()).hexdigest()[:16]


def carry_problems(
    label: str,
    parameters: dict[str, object],
    current: str,
    earlier: tuple[Entry, ...],
    released: tuple[str, ...],
    defaults: dict[str, object],
) -> list[str]:
    """
    What breaks the carry-over rule for one set, empty when nothing does.

    From the file's parameters, walk the label's entries newest first. Each
    step removes the fields that change added, and what is left must hash to
    the entry's fingerprint. So every value the set had before is unchanged.
    """
    values = dict(parameters)
    computed = _hash(values)
    if computed != current:
        return [f"{label}: the file's values hash to {computed}, not to the current {current}"]
    walked = [current]
    for _, fingerprint, added in reversed([entry for entry in earlier if entry[0] == label]):
        if not added:
            return [f"{label}: the entry for {fingerprint} names no added field"]
        for name in added:
            if name not in values:
                return [f"{label}: the added field {name} is not in the file"]
            value = values.pop(name)
            # As sorted JSON text: False and 0 differ, and a mapping's key order does not matter.
            if name not in defaults or _text(value) != _text(defaults[name]):
                return [f"{label}: the added field {name} is not at its default"]
        computed = _hash(values)
        if computed != fingerprint:
            return [
                f"{label}: without {', '.join(added)} the values hash to {computed},"
                f" not to the earlier {fingerprint}"
            ]
        walked.append(fingerprint)
    if not released:
        if len(walked) == 1:
            return []
        return [f"{label}: no release shipped the set, so it can have no earlier fingerprint"]
    problems = [
        f"{label}: the released fingerprint {fingerprint} is not on record"
        for fingerprint in released
        if fingerprint not in walked
    ]
    if walked[-1] != released[0]:
        problems.append(
            f"{label}: the record starts at {walked[-1]}, not at the first published {released[0]}"
        )
    return problems


def _parameters(label: str) -> dict[str, object]:
    data = json.loads((PARAMS_DIR / f"{label}.json").read_text(encoding="utf-8"))
    parameters = data["parameters"]
    assert type(parameters) is dict
    return parameters


def _entries(label: str) -> list[Entry]:
    return [entry for entry in sets_module._EARLIER_PARAMETER_FINGERPRINTS if entry[0] == label]


@pytest.mark.parametrize("label", Config.published_sets())
def test_every_published_set_is_carried_over_by_the_rule(label: str) -> None:
    assert label in RELEASED, f"add {label} to RELEASED, with an empty row"
    assert (
        carry_problems(
            label,
            _parameters(label),
            dict(sets_module._PUBLISHED_PARAMETER_SETS)[label],
            sets_module._EARLIER_PARAMETER_FINGERPRINTS,
            RELEASED[label],
            {**Config().to_dict(), **EARLIER_DEFAULTS},
        )
        == []
    )


def test_every_released_or_earlier_label_is_published_or_retired() -> None:
    published = set(Config.published_sets())
    labels = {label for label, _, _ in sets_module._EARLIER_PARAMETER_FINGERPRINTS}
    assert labels | set(RELEASED) <= published | RETIRED
    assert not RETIRED & published


def test_no_fingerprint_is_on_record_twice() -> None:
    recorded = [
        *(fingerprint for _, fingerprint in sets_module._PUBLISHED_PARAMETER_SETS),
        *(fingerprint for _, fingerprint, _ in sets_module._EARLIER_PARAMETER_FINGERPRINTS),
    ]
    assert len(recorded) == len(set(recorded))


# -- the walk catches each forbidden change -------------------------------------


def _first_v1() -> dict[str, object]:
    """v1's parameters as first published, whatever has been added since."""
    added = {name for _, _, names in _entries("v1") for name in names}
    return {name: value for name, value in _parameters("v1").items() if name not in added}


MADE_UP_DEFAULTS: dict[str, object] = {
    "made_up_a": None,
    "made_up_b": 0,
    "made_up_c": False,
    # In the order to_dict() gives, which is not the file's sorted order.
    "made_up_map": {"side_out": 1.0, "rally": 0.5},
}


def _walk(
    parameters: dict[str, object],
    earlier: list[tuple[dict[str, object], tuple[str, ...]]],
    released: list[dict[str, object]] | None = None,
) -> list[str]:
    """carry_problems for made-up versions of v1, each fingerprint hashed from its values."""
    versions = [_first_v1()] if released is None else released
    return carry_problems(
        "v1",
        parameters,
        _hash(parameters),
        tuple(("v1", _hash(values), added) for values, added in earlier),
        tuple(_hash(values) for values in versions),
        MADE_UP_DEFAULTS,
    )


def test_the_first_version_of_v1_has_its_published_fingerprint() -> None:
    assert _hash(_first_v1()) == RELEASED["v1"][0]


def test_an_added_field_passes() -> None:
    first = _first_v1()
    assert _walk({**first, "made_up_a": None}, [(first, ("made_up_a",))]) == []


def test_two_carry_overs_in_a_row_pass() -> None:
    first = _first_v1()
    second = {**first, "made_up_a": None}
    third = {**second, "made_up_b": 0}
    entries = [(first, ("made_up_a",)), (second, ("made_up_b",))]
    assert _walk(third, entries, [first, second, third]) == []


def test_two_fields_in_one_release_pass() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None, "made_up_c": False}
    assert _walk(values, [(first, ("made_up_a", "made_up_c"))]) == []


def test_another_labels_entry_is_not_walked() -> None:
    first = _first_v1()
    entries: tuple[Entry, ...] = (("v2", "0" * 16, ("made_up_a",)),)
    assert carry_problems("v1", first, _hash(first), entries, (_hash(first),), {}) == []


def test_a_changed_old_value_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None, "k_max": 0.6}
    [problem] = _walk(values, [(first, ("made_up_a",))])
    assert problem.startswith("v1: without made_up_a the values hash to ")
    assert problem.endswith(f"not to the earlier {RELEASED['v1'][0]}")


def test_a_renamed_field_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None}
    values["k_top"] = values.pop("k_max")
    [problem] = _walk(values, [(first, ("made_up_a",))])
    assert problem.startswith("v1: without made_up_a the values hash to ")


def test_a_renamed_field_named_as_added_fails() -> None:
    first = _first_v1()
    values = dict(first)
    values["k_top"] = values.pop("k_max")
    [problem] = _walk(values, [(first, ("k_top",))])
    assert problem == "v1: the added field k_top is not at its default"


def test_a_removed_field_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None}
    del values["max_doubles_partner_gap"]
    [problem] = _walk(values, [(first, ("made_up_a",))])
    assert problem.startswith("v1: without made_up_a the values hash to ")


def test_a_removed_field_with_an_entry_that_adds_nothing_fails() -> None:
    first = _first_v1()
    values = dict(first)
    del values["max_doubles_partner_gap"]
    [problem] = _walk(values, [(first, ())])
    assert problem == f"v1: the entry for {RELEASED['v1'][0]} names no added field"


def test_a_missing_entry_fails() -> None:
    values = {**_first_v1(), "made_up_a": None}
    first = RELEASED["v1"][0]
    assert _walk(values, []) == [
        f"v1: the released fingerprint {first} is not on record",
        f"v1: the record starts at {_hash(values)}, not at the first published {first}",
    ]


def test_a_missing_middle_entry_fails() -> None:
    # One entry that names both fields skips the release in between.
    first = _first_v1()
    second = {**first, "made_up_a": None}
    third = {**second, "made_up_b": 0}
    entries = [(first, ("made_up_a", "made_up_b"))]
    assert _walk(third, entries, [first, second, third]) == [
        f"v1: the released fingerprint {_hash(second)} is not on record"
    ]


def test_a_wrong_added_name_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None}
    assert _walk(values, [(first, ("made_up_b",))]) == [
        "v1: the added field made_up_b is not in the file"
    ]


@pytest.mark.parametrize("value", [0.01, 0, False, "None"])
def test_an_added_field_off_its_default_fails(value: object) -> None:
    first = _first_v1()
    assert _walk({**first, "made_up_a": value}, [(first, ("made_up_a",))]) == [
        "v1: the added field made_up_a is not at its default"
    ]


def test_an_added_mapping_field_at_its_default_passes_in_any_key_order() -> None:
    first = _first_v1()
    values = {**first, "made_up_map": {"rally": 0.5, "side_out": 1.0}}
    assert _walk(values, [(first, ("made_up_map",))]) == []


def test_an_added_mapping_field_off_its_default_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_map": {"rally": 1.0, "side_out": 1.0}}
    assert _walk(values, [(first, ("made_up_map",))]) == [
        "v1: the added field made_up_map is not at its default"
    ]


def test_an_unreleased_set_is_carried_over_without_an_entry() -> None:
    # Merged, then a field was added before any release shipped the set.
    values = {**_first_v1(), "made_up_a": None}
    assert _walk(values, [], []) == []


def test_an_unreleased_set_with_an_entry_fails() -> None:
    first = _first_v1()
    values = {**first, "made_up_a": None}
    assert _walk(values, [(first, ("made_up_a",))], []) == [
        "v1: no release shipped the set, so it can have no earlier fingerprint"
    ]


def test_a_file_that_does_not_hash_to_the_current_fingerprint_fails() -> None:
    first = _first_v1()
    [problem] = carry_problems("v1", first, "0" * 16, (), RELEASED["v1"], {})
    assert problem.endswith(f"hash to {RELEASED['v1'][0]}, not to the current {'0' * 16}")


# -- the register lists every earlier fingerprint --------------------------------


def _register_line(label: str, earlier: tuple[Entry, ...]) -> str:
    found = [f"`{fingerprint}`" for name, fingerprint, _ in earlier if name == label]
    return f"Earlier parameter fingerprints, oldest first: {', '.join(found) or 'none'}."


def _register_section(label: str) -> list[str]:
    lines = (ROOT / "PARAMETERS.md").read_text(encoding="utf-8").splitlines()
    rest = lines[lines.index(f"## {label}") + 1 :]
    ends = [i for i, line in enumerate(rest) if line.startswith("## ")]
    return rest[: ends[0]] if ends else rest


@pytest.mark.parametrize("label", Config.published_sets())
def test_the_register_lists_the_earlier_fingerprints(label: str) -> None:
    line = _register_line(label, sets_module._EARLIER_PARAMETER_FINGERPRINTS)
    assert _register_section(label).count(line) == 1, line


def test_the_register_line_form() -> None:
    earlier: tuple[Entry, ...] = (
        ("v1", "a" * 16, ("made_up_a",)),
        ("v2", "b" * 16, ("made_up_a",)),
        ("v1", "c" * 16, ("made_up_b",)),
    )
    start = "Earlier parameter fingerprints, oldest first: "
    assert _register_line("v1", earlier) == f"{start}`{'a' * 16}`, `{'c' * 16}`."
    assert _register_line("v3", earlier) == f"{start}none."


# -- pins from an earlier release ------------------------------------------------


def _earlier_file() -> dict[str, object]:
    """v1.json as first published."""
    data = json.loads((PARAMS_DIR / "v1.json").read_text(encoding="utf-8"))
    return {**data, "parameters": _first_v1(), "parameter_fingerprint": RELEASED["v1"][0]}


def _patch_tables(
    monkeypatch: pytest.MonkeyPatch, current: str, earlier: tuple[Entry, ...]
) -> None:
    monkeypatch.setattr(sets_module, "_PUBLISHED_PARAMETER_SETS", (("v1", current),))
    monkeypatch.setattr(sets_module, "_EARLIER_PARAMETER_FINGERPRINTS", earlier)


def test_a_file_from_an_earlier_release_says_what_to_do(monkeypatch: pytest.MonkeyPatch) -> None:
    first = RELEASED["v1"][0]
    _patch_tables(monkeypatch, "0123456789abcdef", (("v1", first, ("made_up_a",)),))
    with pytest.raises(ConfigError) as info:
        Config.from_parameter_set(_earlier_file())
    assert str(info.value) == (
        f"Parameter set v1 parameter_fingerprint '{first}' differs from the published"
        " '0123456789abcdef'. It is an earlier fingerprint of the same set, from before a"
        ' release added Config fields: load the set with Config.published("v1")'
    )


def test_an_earlier_fingerprint_of_another_label_gets_no_advice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first = RELEASED["v1"][0]
    _patch_tables(monkeypatch, "0123456789abcdef", (("v2", first, ("made_up_a",)),))
    with pytest.raises(ConfigError) as info:
        Config.from_parameter_set(_earlier_file())
    assert str(info.value) == (
        f"Parameter set v1 parameter_fingerprint '{first}' differs from the published"
        " '0123456789abcdef'"
    )


def test_a_snapshot_from_before_a_carry_over_does_not_load(monkeypatch: pytest.MonkeyPatch) -> None:
    # A new field changes config_fingerprint even under the same Config.version.
    snapshot = replay([], cfg=Config(), as_of=date(2026, 3, 2)).to_snapshot()
    payload = Config._payload
    monkeypatch.setattr(Config, "_payload", lambda self: {**payload(self), "made_up_a": None})
    with pytest.raises(SnapshotError, match="fingerprint"):
        RatingEngine.from_snapshot(snapshot, Config())


# -- a carry-over changes no output ----------------------------------------------

START = date(2026, 1, 5)
AS_OF = date(2027, 3, 1)
IDLE_DAYS = (0, 30, 180, 400)
S, D, MX, MEN = (
    RatingFormat.SINGLES,
    RatingFormat.DOUBLES,
    RatingFormat.MIXED_DOUBLES,
    RatingFormat.DOUBLES_MEN,
)
SO, RA = ScoringType.SIDE_OUT, ScoringType.RALLY
GAMES = (GameFormat(), GameFormat(RA, 21), GameFormat(SO, 15), GameFormat(RA, 11), GameFormat())
# Provenance: it names the release or the config, and a carry-over changes it.
PROVENANCE = {
    "engine_version",
    "snapshot_version",
    "config_version",
    "config_fingerprint",
    "params_version",
    "parameter_fingerprint",
}


def _match(i: int, played_on: date) -> Match:
    """Match i of the made-up ledger. Arithmetic only, so it is the same on every Python."""
    rating_format = (D, S, D, MX, D, MEN, S)[i % 7]
    size = rating_format.team_size
    # Multiplying by a nonzero number mod 13 reorders 1 to 12.
    order = [(n * (i % 12 + 1) + i // 12) % 13 for n in range(1, 13)]
    ids = [n for n in order if n < 12][: 2 * size]
    team_a, team_b = ids[:size], ids[size:]
    a_wins = sum(team_a) + (i * 7) % 9 - 4 < sum(team_b)
    game_format = GAMES[i % 5]
    best_of = 3 if i % 3 == 0 else 1
    top = game_format.points_to
    games = [(top, (i * 5 + g * 3) % (top - 2)) for g in range(best_of // 2 + 1)]
    if best_of == 3 and i % 2:
        games.insert(1, (top - 3, top))
    names = tuple(f"syn-p{n}" for n in ids)
    return Match(
        f"syn-m{i:03d}",
        names[:size],
        names[size:],
        tuple(games if a_wins else [(b, a) for a, b in games]),
        played_on,
        rating_format,
        match_type=tuple(MatchType)[i % 4],
        best_of=best_of,
        game_format=game_format,
        confirmed_by=frozenset() if i % 11 == 3 else frozenset(names),
    )


@functools.cache
def _ledger() -> tuple[Match, ...]:
    """In play order, but for two late rows at the end."""
    rows = [_match(i, START + timedelta(days=2 * i + (150 if i >= 60 else 0))) for i in range(110)]
    middle = START + timedelta(days=100)
    # One pair of singles players reporting each other again and again.
    for i in range(7):
        rows.append(
            Match(
                f"syn-repeat{i}",
                ("syn-p2",),
                ("syn-p3",),
                ((11, i),),
                middle + timedelta(days=9 * i),
                S,
                match_type=MatchType.SELF_REPORTED,
                confirmed_by=frozenset({"syn-p2", "syn-p3"}),
            )
        )
    rows.append(dataclasses.replace(rows[20], match_id="syn-same-content"))
    rows.append(
        dataclasses.replace(rows[21], match_id="syn-forfeit", games=(), status=MatchStatus.FORFEIT)
    )
    rows.append(
        dataclasses.replace(
            rows[0],
            match_id="syn-to-7",
            games=((7, 2),),
            best_of=1,
            game_format=GameFormat(SO, 7),
        )
    )
    # Two players who met nobody else, so the network has two groups.
    rows.append(
        Match("syn-apart", ("syn-p20",), ("syn-p21",), ((11, 9),), middle, S, MatchType.LEAGUE)
    )
    rows.sort(key=lambda match: match.played_on)
    return (*rows, _match(110, middle), _match(113, middle))


def _seeds(cfg: Config) -> list[Player]:
    """Two imported seeds: one from before every match, one from the middle of the ledger."""
    seeder = RatingEngine(cfg)
    early = ExternalRatingSnapshot("syn-source", 4.6, START - timedelta(days=60), 80.0)
    middle = ExternalRatingSnapshot("syn-source", 4.1, START + timedelta(days=60), 95.0)
    late = ExternalRatingSnapshot("syn-source", 3.9, AS_OF - timedelta(days=90), 90.0)
    seeder.seed_external_rating("syn-p0", D, early)
    seeder.seed_external_rating("syn-p5", S, middle)
    seeder.seed_external_rating("syn-p30", D, late)
    return [seeder.players[pid] for pid in ("syn-p0", "syn-p5", "syn-p30")]


def _plain(value: object) -> object:
    """value as JSON data, without provenance fields."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        held = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
        return _plain(held)
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(_plain(k)): _plain(v) for k, v in value.items() if k not in PROVENANCE}
    if isinstance(value, (tuple, list)):
        return [_plain(item) for item in value]
    if isinstance(value, date):
        return value.isoformat()
    assert value is None or type(value) in (str, int, float, bool), type(value)
    return value


def _results(cfg: Config) -> object:
    """Every live MatchResult, and what each counted match did in a replay."""
    engine = RatingEngine(cfg)
    for player in _seeds(cfg):
        engine.add_player(copy.deepcopy(player))
    live = [engine.record(match) for match in _ledger()]
    return [live, replay_with_updates(_ledger(), _seeds(cfg), cfg=cfg, as_of=AS_OF).updates]


def _replayed(cfg: Config) -> RatingEngine:
    return replay(_ledger(), _seeds(cfg), cfg=cfg, as_of=AS_OF)


def _state(cfg: Config) -> object:
    return _replayed(cfg).to_snapshot()


def _summaries(cfg: Config) -> object:
    engine = _replayed(cfg)
    return [
        [
            engine.player_summary(pid, fmt, as_of=on),
            engine.reliability_path(pid, fmt, as_of=on),
            engine.reliability_path(pid, fmt, as_of=on, target=90),
        ]
        for pid in sorted(engine.players)
        for fmt in (S, D, MX)
        for on in (AS_OF + timedelta(days=days) for days in IDLE_DAYS)
    ]


def _predictions(cfg: Config) -> object:
    engine = _replayed(cfg)
    pairs = [
        (("syn-p0", "syn-p1"), ("syn-p2", "syn-p3")),
        (("syn-p4", "syn-p9"), ("new", "syn-p5")),
    ]
    return [
        [prequential_predictions(_ledger(), _seeds(cfg), cfg=cfg, burn_in_matches=2, mode="live")],
        [
            prequential_predictions(
                _ledger(), _seeds(cfg), cfg=cfg, burn_in_matches=2, mode="scheduled"
            )
        ],
        [engine.predict_point_share(a, b, D, scoring) for a, b in pairs for scoring in ScoringType],
        [
            engine.predict_win_probability(a, b, D, game_format, best_of)
            for a, b in pairs
            for game_format in GAMES
            for best_of in (1, 3)
        ],
    ]


def _evaluation(cfg: Config) -> object:
    return [
        evaluate(_ledger(), _seeds(cfg), cfg=cfg, scoring=scoring, burn_in_matches=2, mode=mode)
        for scoring in (None, SO, RA)
        for mode in ("live", "scheduled")
    ]


def _fits(cfg: Config) -> object:
    return [
        [
            fit_scale(
                _ledger(), _seeds(cfg), cfg=cfg, scoring=scoring, burn_in_matches=2, tolerance=0.1
            ),
            fit_win_calibration(
                _ledger(), _seeds(cfg), cfg=cfg, scoring=scoring, burn_in_matches=2, tolerance=0.1
            ),
        ]
        for scoring in ScoringType
    ]


SECTIONS: dict[str, Callable[[Config], object]] = {
    "results": _results,
    "state": _state,
    "summaries": _summaries,
    "predictions": _predictions,
    "evaluation": _evaluation,
    "fits": _fits,
}

# A digest of each section for Config() and for every published set. The pull
# request that adds a Config field must leave each one as it is. An intended
# change to an output moves them: make it in its own pull request, without a
# new field, and replace the values there. A new published set adds its row.
# test_an_output_is_as_pinned prints the current digest when it fails.
OUTPUTS: dict[str, dict[str, str]] = {
    "Config()": {
        "results": "49b63da6deffa510",
        "state": "8400f9c85d397c58",
        "summaries": "bd0863a833fd5eca",
        "predictions": "8c2a53307e8f7570",
        "evaluation": "3b0cfb1fb41b1a38",
        "fits": "988fd929d87bea1e",
    },
    "v1": {
        "results": "f0b3d505c3a3a33f",
        "state": "4b740b2523964508",
        "summaries": "3a60649ae85b4635",
        "predictions": "019d9dcefd3647d7",
        "evaluation": "c7a1ac469da49816",
        "fits": "4fa4f6f4a9345ae5",
    },
    "v2": {
        "results": "3e92d27a79446f85",
        "state": "838317dccff53802",
        "summaries": "b89c9eb6fe59eb7c",
        "predictions": "46690a378d1c08dd",
        "evaluation": "d00b02081c7ddaae",
        "fits": "3a8d861a9e3fcb17",
    },
}


def _config(name: str) -> Config:
    return Config() if name == "Config()" else Config.published(name)


def _digest(section: str, cfg: Config) -> str:
    text = json.dumps(_plain(SECTIONS[section](cfg)), sort_keys=True)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


@pytest.mark.parametrize("section", SECTIONS)
@pytest.mark.parametrize("name", ["Config()", *Config.published_sets()])
def test_an_output_is_as_pinned(name: str, section: str) -> None:
    assert name in OUTPUTS, f"add the digests of {name} to OUTPUTS"
    assert _digest(section, _config(name)) == OUTPUTS[name].get(section)


@pytest.mark.parametrize(
    ("section", "changed"),
    [
        ("results", {"k_max": 0.59}),
        ("results", {"reject_content_duplicates": True}),
        ("results", {"self_reported_repeat_factor": 0.6}),
        ("results", {"self_reported_max_repeats": 5}),
        ("results", {"max_singles_rating_gap": 0.3}),
        ("results", {"max_doubles_partner_gap": 0.3}),
        ("results", {"max_information_multiplier": 1.25}),
        ("state", {"rd_growth_per_day": 0.0121}),
        ("state", {"win_weight": 0.01}),
        ("state", {"category_seed_rd": 0.45}),
        ("summaries", {"diversity_target": 13}),
        ("summaries", {"diversity_window_days": 300}),
        ("summaries", {"established_reliability_threshold": 55.0}),
        ("summaries", {"established_min_verified_matches": 5}),
        ("summaries", {"connectivity_reliability_cap": 20.0}),
        ("summaries", {"import_reliability_carry_matches": 0}),
        ("summaries", {"import_reliability_max_age_days": 60}),
        ("predictions", {"win_calibration_by_scoring": {SO: 1.01, RA: 1.0}}),
        ("predictions", {"win_calibration_by_scoring": {SO: 1.0, RA: 1.01}}),
        ("evaluation", {"scale_by_scoring": {SO: 2.8, RA: 2.9}}),
        ("fits", {"scale_by_scoring": {SO: 2.9, RA: 2.8}}),
    ],
    ids=lambda value: value if type(value) is str else next(iter(value)),
)
def test_a_changed_value_moves_its_section(section: str, changed: dict[str, object]) -> None:
    # So the pins are not blind to what they claim to cover.
    cfg = Config(**changed)  # type: ignore[arg-type]
    assert _digest(section, cfg) != _digest(section, Config())


def test_the_ledger_reaches_what_the_pins_claim() -> None:
    ledger = _ledger()
    assert {match.match_type for match in ledger} == set(MatchType)
    assert {match.game_format.scoring for match in ledger} == set(ScoringType)
    assert {match.rating_format for match in ledger} == {S, D, MX, MEN}
    engine = RatingEngine()
    for player in _seeds(Config()):
        engine.add_player(player)
    results = [engine.record(match) for match in ledger]
    assert {result.reason for result in results} >= {
        None,
        RejectionReason.GAME_FORMAT_NOT_ACCEPTED,
        RejectionReason.SELF_REPORTED_UNCONFIRMED,
        RejectionReason.SELF_REPORTED_REPEAT_LIMIT,
        RejectionReason.MATCH_NOT_COMPLETED,
    }
    assert any(result.late for result in results)
    assert any(result.frozen for result in results)
    assert any(result.possible_duplicate_of for result in results)
    assert any(result.parent for result in results)

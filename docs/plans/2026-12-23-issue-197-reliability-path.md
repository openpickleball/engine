# Plan: Report what would raise a player's reliability (issue #197)

Risk tier: Medium. It adds to the public API, which the stability promise covers from the next release on, and it moves one line of the rating update (the RD shrink) into a shared helper. It changes no rating.

Plan approval: the maintainer pre-approved Medium and High plans for this run, as long as the plan stays within the issue.

Domain skills: superpowers:test-driven-development: invoke. humanizer: invoke for the docs. django, django-ninja-api, django-allauth, django-celery, python-fastapi, react, react-native, expo, frontend-design, dataviz, claude-api, brevo: not applicable, because this is a standard library Python package with no service or UI.

## Design

```python
def reliability_path(
    self,
    player_id: str,
    rating_format: RatingFormat,
    as_of: date | None = None,
    target: float | None = None,
) -> ReliabilityPath
```

Two new frozen dataclasses in `_model.py`, both exported:

`AssumedMatch`: the match every count assumes.

- `match_type: MatchType`: `LEAGUE`.
- `best_of: int`: 3.
- `games_played: int`: 3. The issue's weight, 0.90 x 1.24, is for a best of 3 that goes to three games. A 2-0 match weighs less, so the field says which one is meant.
- `points_to: int`: 11. When the config accepts no games to 11 in either scoring type, the shortest game length it accepts.
- `effective_weight: float`: rounded to 5 places, as `MatchResult.effective_weight` is. 1.116 under `Config()` and v1.
- `played_on: date`: the reference date.

`ReliabilityPath`:

- `target: float`: the reliability asked for, by default `cfg.established_reliability_threshold`, as a float.
- `verified_matches_needed: int`: `max(0, established_min_verified_matches - verified_matches_played)`. It is for `established` and does not depend on `target`.
- `matches_needed_new_contacts: int | None`
- `matches_needed_same_contacts: int | None`
- `contacts_for_full_variety: int`: `max(0, diversity_target - count)`, with the count `_reliability` uses.
- `connectivity_capped: bool`
- `assumed_match: AssumedMatch`

### What the counts mean

Each count is the fewest assumed matches, 0 included, that would bring `PlayerSummary.reliability` at the same reference date to at least `target`, starting from the stored state, under the assumption that `docs/behavior.md`, "Reliability path", states. It is measured as displayed: rounded to 1 place, with the verified match cap (issue #164) and the connectivity cap applied. With the default target above 0, that is also when `established` becomes true.

The method steps the state match by match in the way `_apply_update` does: RD inflated to the reference date, then one shrink per match, the verified count up by one, and contacts dated on the reference date.

- **New contacts:** each match adds `2 * team_size - 1` contacts (doubles 3, singles 1).
- **Same contacts:** the player adds as few contacts as the format allows. A player whose contacts in the window can fill a match (a partner from their partners and two others from their opponents, or in singles one opponent) adds none, so variety stays where it is. Otherwise the first match has to bring the missing ones, and every later match repeats the same people. The issue defines the field as "variety stays where it is", but a new player cannot play a match with no new contacts. Its own example (15 matches with "the same three people every time") and its rule that each count matches an actual replay need the first match's people counted. For a new doubles player that gives 15, not the 23 or so that zero variety would give.

  The number missing, with P the partners and O the opponents in the window and t the team size, is `(2t - 1) - min(2t - 1, |P| + t, |O| + t - 1, |P | O|)`. This is the largest number of different known people who can fill the t - 1 partner places and t opponent places (the same person can be in both P and O, but fills one place).

- **None** means no count up to 1,000 matches reaches the target that way. The limit (`_PATH_MATCH_LIMIT`, a named constant in `_math.py`) keeps a config with a tiny or zero `rd_shrink_per_match` from looping for a very long time, and a larger count would not help a player. `matches_needed_new_contacts` can be None too, for such a config.
- **Connectivity:** `connectivity_capped` is true when `connectivity_reliability_cap` is set, the player is not connected at the reference date, and the cap as displayed (rounded down to 1 place) is below `target`. Both counts are then None, since no count reaches the target while the player is not connected. The counts hold connectivity as it is at the reference date, for a connected player too. Real matches can change it.
- **Imports:** a player's imported baseline freezes them in a match on or before its capture date. The counts assume the player is not frozen in it even then: None would tell a newly imported player that nothing helps, when matches from the next day on do.
- **A config that accepts no game format** counts no match. `points_to` is 11, `effective_weight` is 0.0, and each count is 0 when the player is already at the target and None otherwise.

### Shared math

So the path cannot drift from the engine, these are split out and used by both sides, with the same float operations in the same order:

- `_math._information(points_to, games, cfg)`, from `information_multiplier`.
- `_math._shrunk_rd(rd, effective_weight, cfg)`, from `_apply_update`.
- `_math._reliability_from(rd, variety_count, cfg)` and `_math._variety_count(state, as_of, cfg)`, from `_reliability`.
- `_math._verified_capped(earned, verified_matches, cfg)`, the verified match cap, from `_shown_reliability`. It is in `_math.py` because the stepping (`_math._matches_to_reach`) is there too.
- In `RatingEngine`: the reference date and lookup steps of `player_summary`, and the displayed connectivity cap (None when it does not apply), from `_shown_reliability`.

The effective weight is `match_weights[LEAGUE] * 1.0 * information`, the product `_compute` forms for a league match.

### Checks, in order

`ReferenceDateError` for `as_of` that is not exactly a date, then for no usable reference date; `PlayerError` for the id; `UnknownPlayerError`; `PlayerError` for the format; then `EvaluationError` for a `target` that is not None and not exactly an int or float finite as a float, then for one outside 0 to 100. The first four are `player_summary`'s, with messages that name the method called.

Not chosen:

- Letting the caller choose the assumed match: the issue asks for one stated assumption, and it can be added later as an optional keyword.
- Closed form counts: rounding and the shared float operations make stepping the only way to equal a replay exactly, and it takes about 25 steps.
- New fields on `PlayerSummary`: the issue rules it out.

## Decisions

- The condition a count rests on is stated once, in `docs/behavior.md`, "Reliability path", and every other place points to it. Review found it restated wrongly in several places three times. On 2026-12-23 the maintainer chose this (option A in the issue comment) and allowed one more review round.

## Acceptance criteria

1. `reliability_path` returns the fields above for a stored player and for a known player with no state in the format, with `player_summary`'s reference date rules and errors.
2. Each count that is not None equals an actual replay: after that many assumed matches `player_summary(...).reliability` is at least the target, and after one fewer it is below. Checked in singles and doubles, for new and same contacts, under `Config()` and v1. A new doubles player gives 8 and 15; a new singles player 10 and 19.

   Limit: this holds where the assumption in the behavior notes does, and the reference date is after every match the player's stored state reflects. With an `as_of` before one of those matches, the count starts from the stored state, and where the assumption holds it equals assumed matches recorded live, late, on that date. A replay that puts them in date order can need more or fewer. The reason is `player_summary`'s reference date rules, which the issue asks for: an earlier `as_of` does not rebuild past state.
3. Tests cover a new player, a player blocked only by the verified minimum, one blocked only by certainty, one already at the target (all zeros where the issue says so), a target that the same contacts cannot reach, and a connectivity-capped player.
4. The call changes no engine state: the snapshot, a resume, and every state object are the same after it, and only the connectivity cache can fill.
5. No rating, RD, reliability, `Config` field, fingerprint, or snapshot changes, and `PlayerSummary` does not change.
6. The new names are in `__all__`, the README's "Public API" section, `tests/api_surface.txt`, and the changelog, each with a docstring.
7. The docstring and `docs/behavior.md` say the counts are estimates under the stated assumption, that real matches have other weights and dates, and that inactivity grows RD. `docs/model.md` names the function.

## Files that change

- `src/open_engine/_math.py`: the shared helpers, the stepping, the assumed match constants, the match limit.
- `src/open_engine/_model.py`: `AssumedMatch`, `ReliabilityPath`.
- `src/open_engine/_engine.py`: `reliability_path` and the shared lookup and cap helpers.
- `src/open_engine/engine.py`, `src/open_engine/__init__.py`: re-exports.
- `tests/test_reliability_path.py` (new), `tests/test_api.py`, `tests/api_surface.txt` (regenerated), `tests/test_read_only_lookups.py` and `tests/test_exact_identity_types.py` (a row each for the new read).
- `README.md` (Public API: the method, the two classes, and the label rules the promise leaves out), `CHANGELOG.md` (Added), `docs/behavior.md` (a "Reliability path" section after "Player summaries", the "Errors" entries, and the label rules under "Stability"), `docs/model.md` ("Reliability" and the list of fixed constants).

## Order of work

1. Write the failing tests for criteria 1 to 4, then the helpers, dataclasses, and method, with the exports, API surface, README entries, and changelog entry the existing tests need. Commit.
2. Behavior notes and model page. Commit.

## Risks

- **The shared helpers touch the rating update.** They must keep every float operation and its order. The existing suite pins ratings, and the live drive compares snapshots with `main`.
- **The names and field meanings are permanent** once released. Fields can be added at the end.
- **A count read as a promise.** The docs call them estimates and name what they leave out.

## Proof

- Criteria 1 to 4: `tests/test_reliability_path.py`. Criterion 5: the full suite and the live drive. Criterion 6: `test_api_surface.py`, `test_api.py`, `test_docstrings.py`, `test_readme.py`. Criterion 7: `test_docstrings.py` for the docstring, and the review for the rest.
- Live drive: with the built wheel installed outside the checkout, ask for the path of a new player, play that many assumed matches, and see the target reached; the failure paths; and snapshots of synthetic ledgers equal to the ones `main` gives.

Measured on the default branch (15a5525, 2026-12-23): the suite passes (6,675 tests). Replaying n league matches, best of 3 that went to three games to 11, all on one date, for a new player: `established` first holds at n = 8 (doubles, 3 new people each), 15 (doubles, the same 3 people), 10 (singles, a new opponent each), and 19 (singles, the same opponent), the same under `Config()` and v1. `Config(allowed_game_formats=frozenset())` and a config with only games to 15 are both valid.

## Not in this change

The release, the backend's pin bump and API (openpickleball/backend#567), and any run on real match data.

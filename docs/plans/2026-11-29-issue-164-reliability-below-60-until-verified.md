# Plan: Keep reliability below 60 until a player has organizer-submitted matches (issue #164)

Risk tier: Medium. It changes an existing displayed value (`PlayerSummary.reliability`) that apps show beside every rating, in a few files, but it is label-only and fully covered by unit tests. No rating math, snapshot, API surface, or `Config` field changes.

Domain skills: superpowers:test-driven-development, invoke. django, django-ninja-api, django-allauth, django-celery, python-fastapi, React and Expo skills: not applicable because this is a standard-library Python package with no web framework, UI, or database.

## Decision

Option 2 from the issue thread: a fixed rule of the standard, not a `Config` field. Adding a field would change every parameter fingerprint, v1's included (`f9149f3c38a01efc`), and how a published set carries across such a change is undecided (#48). The rule reuses the two existing label fields, `established_reliability_threshold` and `established_min_verified_matches`, so the `Config` payload and every fingerprint stay the same. It cannot be turned off, except by setting `established_min_verified_matches` to 0, which already means "established by reliability alone".

## The rule

In `RatingEngine.player_summary`, after the connectivity cap:

- When `state.verified_matches_played < cfg.established_min_verified_matches`, `reliability` is at most the verified-match cap.
- The verified-match cap is the largest 1-place value strictly below `cfg.established_reliability_threshold`, and never below 0.0:
  - `shown = round(threshold, 1)`; if `shown >= threshold`, `shown = round(shown - 0.1, 1)`; then `shown = max(0.0, shown)`.
  - So the cap is 59.9 for the default threshold 60.0, 59.9 for 59.95, 59.9 for 59.94, and 0.0 for a threshold of 0.0 (the one case where no value can be below the threshold).
- Both caps apply when both hold, so the lower one wins.
- `imported_reliability` is computed against the reliability before the verified-match cap (after the connectivity cap, as today), so it is unchanged by this rule, as the issue requires.
- `established` keeps its formula. It is unchanged by construction: below the minimum, reliability is below the threshold (for any threshold above 0) and the minimum fails anyway.
- `reliability()` (the public function) is unchanged: it gives the value from RD and variety for one state, as it does today for the connectivity cap.

This is a label only. No rating, RD, K, `MatchResult`, prediction, `evaluate`, `prequential_predictions`, `fit_scale`, `fit_win_calibration`, replay, or snapshot output reads it.

## Acceptance criteria

1. A synthetic player with many confirmed self-reported matches and no verified ones (for example 30, which shows 68.3 on main) shows reliability 59.9 under `Config()` and under `Config.published("v1")`.
2. Once the player has `established_min_verified_matches` verified matches in the format, reliability is not capped and equals `reliability(state, cfg, as_of)` (today's value).
3. With 1 or 2 verified matches (below the minimum of 3), reliability is still capped.
4. With `established_min_verified_matches=0`, no player is capped.
5. The cap is the largest 1-place value below the threshold for thresholds 60.0, 59.95, 59.94, 0.05, and 100.0, and 0.0 for a threshold of 0.0.
6. With `connectivity_reliability_cap` set and the player not connected, the lower of the two caps applies.
7. `imported_reliability` equals what it is on main for the same inputs: a seeded player with imported reliability 65.0 and 7 self-reported matches shows `imported_reliability` None (earned before the cap is 65.5), not 65.0.
8. `established` equals `reliability_before_cap >= threshold and verified >= minimum` for the cases above.
9. Ratings, RDs, `MatchResult`s, `prequential_predictions`, `evaluate`, and replay outputs are identical before and after (the rule changes only `player_summary`). `test_cap_changes_no_rating_or_rd` compares a replay's ratings and RDs with the cap on (`Config()`) and off (`established_min_verified_matches=0`), and `test_cap_changes_no_match_result_prediction_or_evaluation` compares every `MatchResult` from `record`, `prequential_predictions`, and `evaluate` on a ledger of self-reported and verified matches, the same way. The existing parity tests stay green.
10. `Config().parameter_fingerprint()` and v1's `f9149f3c38a01efc` are unchanged, `tests/api_surface.txt` is unchanged, and `snapshot_version` is unchanged.
11. `docs/behavior.md`, `docs/model.md`, the README, the `PlayerSummary` and `player_summary` docstrings, and `CHANGELOG.md` describe the rule. RFC 0001 (openpickleball/rating-spec#4) is not in this repository, so listing the rule there is a follow-up comment, not part of this PR.

## Files that change

- `src/open_engine/_math.py`: a private helper `_shown_below(limit: float) -> float` that returns the largest 1-place value strictly below `limit`, never below 0.0. The connectivity cap keeps its own "at most the cap" rounding, which is a different rule (at most, not strictly below).
- `src/open_engine/_engine.py`: `player_summary` applies the cap; its docstring states the rule.
- `src/open_engine/_model.py`: the `PlayerSummary` docstring and the `reliability` field comment.
- `tests/test_verified_reliability_cap.py` (new): the criteria above.
- `tests/test_verified_established.py`: `test_self_reported_only_never_established` and `test_established_after_verified_matches` assert `reliability >= 60.0` for players below the minimum. That is the behavior this issue removes. Change those asserts to `reliability < 60.0` (59.9), keep the `established` asserts, and keep the `>= 60.0` assert for the player with 3 verified matches.
- Any other existing test that asserts reliability at or above the threshold for a state below the minimum, found by running the suite after the change. Each such edit is listed in the PR body with the reason.
- `tests/test_network_connectivity.py`: `test_the_default_keeps_the_earned_reliability` asserted the shown reliability equals the earned value with the connectivity cap off. It held only because no fixture player was below the verified minimum. Renamed `test_the_default_applies_no_connectivity_cap`, it adds two self-reported-only players (`solo0`, `solo1`) who play the wide pool, expects `min(earned, _shown_below(threshold))` below the verified minimum and `earned` otherwise, and asserts that those two players took the below-minimum branch.
- `docs/behavior.md` "Stability" and the README's "Public API" restatement: the label rules of `PlayerSummary` are not covered, and a minor release may change them without changing `parameter_fingerprint()`.
- `src/open_engine/_config.py`: the comment on `established_reliability_threshold` and `established_min_verified_matches` names the cap and says a minimum of 0 turns it off.
- `tests/test_established.py`: `test_threshold_changes_no_ratings_or_evaluation` asserted that a threshold of 0.0 and one of 100.0 give the same shown reliability for players with no verified matches. Under this rule the shown value follows the threshold below the minimum (5.1 becomes 0.0 at threshold 0.0, a value at the threshold for a state below the minimum). It now compares the earned `reliability()` value, and the shown `player_summary` reliability for every player with the verified minimum (p, with 11 league matches), and keeps the rating, RD, matches, and `evaluate` asserts.
- `docs/behavior.md`: "Imported ratings and reliability display", "Reference dates", "Established", "Network connectivity" (the cap paragraph names both caps, and the limits name the verified match cap), "Player summaries", and "`PlayerSummary` fields".
- `docs/model.md`: "Reliability" ("three labels" becomes four, with the new rule), and the parameter table rows for the two established fields.
- `README.md`: the "Player summaries" bullet and the `reliability` public API line.
- `CHANGELOG.md`: an entry under `## [Unreleased]`, `### Changed`.

## Order of work

1. Write `tests/test_verified_reliability_cap.py` with criteria 1 to 10. Run it: it fails on criteria 1, 3, 5 (helper `_shown_below` missing), 6, and on the asserts in the criterion 7 and 9 tests that the shown reliability is capped, and passes on 2, 4, 7's `imported_reliability`, 8, and 10 where they already hold.
2. Add the helper and the cap in `player_summary`. Run the new tests green.
3. Run the full suite. Update the asserts in `tests/test_verified_established.py` and any others the change breaks for the stated reason.
4. Docstrings, docs, README, changelog.
5. Full gate.

## Risks

- **Imported reliability.** Computing it against the capped value would make an import appear where it did not before (criterion 7's case). The plan keeps it on the pre-cap value. A reviewer may prefer the other choice; the PR body names it.
- **Threshold 0.** No value can be below 0, so the cap is 0.0 and reliability can still equal the threshold. Documented, not hidden.
- **Hard-coded 60 in docs.** The docs say "60 by default" where they mean the threshold; the cap follows the configured threshold.
- **Category states** derived from overall doubles start `verified_matches_played` at 0, so they are capped until they have their own verified matches. That matches `established` today.
- **Frozen matches** do not add to `verified_matches_played`, as today.

What I chose not to do: no new `Config` field, no change to `reliability()`, no change to `established`, no version bump (versions move only in a release; this ships in 1.1.0).

## Proof

- Criterion 1, main: `self_reported_wins(30)` from `tests/test_verified_established.py`, `player_summary("p", D, as_of=last)` gives `reliability 68.3`, `established False`, `verified_matches_played 0`.
- Criterion 7, main: a player seeded with `ExternalRatingSnapshot(source="ext", rating=3.5, captured_on=START - 1 day, reliability=65.0)` and n self-reported wins gives (n, reliability, imported_reliability): (6, 64.0, 65.0), (7, 65.5, None), (8, 66.8, None). With the rule, n=7 must still show `imported_reliability` None.
- Baseline: `pytest -n auto` on the new branch, 6466 passed.

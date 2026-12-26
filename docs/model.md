# The OPEN rating model

> **Status:** This engine is the reference implementation of the OPEN rating method. Its outputs are not OPEN ratings, and no OPEN rating is live. It was evaluated on one club's closed pool (1,601 doubles matches, 189 players), described in the [published evaluation](https://github.com/openpickleball/evaluation). Ratings are provisional: pools that share no players are not comparable ([What a rating means](#what-a-rating-means)), and parameters are retuned on a published schedule ([parameters.md](parameters.md#schedule)). Parameter set `v1` did not pass the gain bar of the rule for changing defaults, so `Config()` keeps its defaults and `v1` is loaded explicitly ([parameters.md](parameters.md#why-config-is-not-v1)). Parameter set `v2` is `v1` in other rating units, not a more accurate set, and it is loaded explicitly too. Each default parameter value is an uncalibrated placeholder, a declared choice, or a label that changes no rating, as the [parameter table](#parameters) marks it.

This page states every equation the engine uses to move a rating, to report reliability, and to predict and evaluate matches. It follows a match through the engine in the order the code processes it. Each equation names the function in `src/open_engine/` that computes it (most are in `_math.py`, `_engine.py`, `_evaluation.py`, and `winprob.py`), so you can check one against the other.

The engine's edge cases (input types, ledger order, late matches, duplicates, snapshots, and the rest) are in the published behavior notes in [`docs/behavior.md`](behavior.md). This page does not repeat them. Where a rule here has an edge case, it links to the note.

In short: a rating is a performance-based Elo rating. Each match compares the share of points a team won with the share its rating predicted. Each player moves by their own K, which grows with their rating uncertainty (RD). Once a state has an `rd_as_of` (from its first counted match, an imported capture date, or, for a category state derived from overall doubles, the doubles state's `rd_as_of`), RD can grow with inactivity, up to `rd_max`. It can shrink with each counted match, down to `rd_min`. A frozen player's RD does not change. Reliability, a 0 to 100 label, combines RD with the variety of a player's partners and opponents.

## Contents

1. [Notation](#notation)
2. [Rating state](#rating-state)
3. [Starting states](#starting-states)
4. [When a match does not count](#when-a-match-does-not-count)
5. [Team rating](#team-rating)
6. [Expected point share](#expected-point-share)
7. [What a rating means](#what-a-rating-means)
8. [Match performance](#match-performance)
9. [Evidence weight](#evidence-weight)
10. [Inactivity](#inactivity)
11. [K](#k)
12. [The update](#the-update)
13. [Categories and overall doubles](#categories-and-overall-doubles)
14. [A worked example](#a-worked-example)
15. [Reliability](#reliability)
16. [Win probability](#win-probability)
17. [Evaluation and calibration](#evaluation-and-calibration)
18. [Parameters](#parameters)
19. [Assumptions](#assumptions)
20. [What the model does not do](#what-the-model-does-not-do)

## Notation

Equations are plain text. `cfg.x` is the `Config` field `x`. `clamp(x, lo, hi)` is `max(lo, min(hi, x))`. `mean` is the arithmetic mean, computed with `math.fsum`. Team A and team B are the two sides of a match as recorded. The rating math reads dates, not times: `played_at` only orders matches within a day (see the ledger order note). The engine never reads the wall clock.

## Rating state

Each player has a separate `RatingState` in each rating format: singles, overall doubles, and the three doubles categories (mixed, men's, and women's doubles). The fields the math reads are:

| Field | Meaning |
| --- | --- |
| `rating` | The rating, between `cfg.min_rating` and `cfg.max_rating`. |
| `rd` | Rating deviation, OPEN's internal uncertainty, between `cfg.rd_min` and `cfg.rd_max`. |
| `rd_as_of` | The date inactivity is measured from. A counted match moves it forward to the match date, never back, so a match dated before the state's own `rd_as_of` leaves it as it was. Each player's date moves on its own, so a match flagged `late` because of one player can still move another player's `rd_as_of` forward. A frozen player's state is not changed. An imported seed sets it to its capture date. A category state derived from overall doubles keeps the doubles `rd_as_of`, though its RD is raised to at least `cfg.category_seed_rd`. `None` for a new player. |
| `initial_source_date` | The capture date of an imported rating, else `None`. Matches on or before it are frozen for this player. |
| `matches_played`, `verified_matches_played` | Counted matches, and counted tournament, league, and recreational verified matches. |
| `last_played` | The date of the player's latest counted match in this format in which the player was not frozen. |
| `partners`, `opponents` | The latest date this player played with or against each other player. |

A counted match can move the rating. A frozen player gets 0.0, and a player at a rating bound can stay put. A new seed can also replace an unplayed state: `seed_external_rating(..., replace_unplayed_seed=True)` can replace an unplayed seed, and under `cfg.category_feeds_parent` a new overall doubles seed replaces each stored, unplayed category state derived from doubles (`initial_source` `open_parent:doubles`). `seed_external_rating` refuses in several cases, including a derived `open_parent:` state, a format where a counted match included the player (even frozen, so `matches_played` can still be 0), and a format with a rejected update a seed could change. [External seeds](behavior.md#external-seeds) lists the full rules.

## Starting states

A seed given to `RatingEngine.add_player`, `replay`, or `replay_with_updates` sets a state directly, under the seed rules listed in `add_player`. It can carry any rating in range, including an `open_provisional` one other than `cfg.default_rating`. Otherwise the engine builds one of these three states itself.

**New player** (`RatingEngine._new_state`):

```
rating   = cfg.default_rating
rd       = cfg.new_player_rd
rd_as_of = None
```

Because `rd_as_of` is `None`, RD does not grow before the player's first match, however late it comes.

**Imported seed** (`RatingEngine.seed_external_rating`):

```
rating              = snapshot.rating
rd                  = cfg.external_seed_rd
rd_as_of            = snapshot.captured_on
initial_source_date = snapshot.captured_on
```

An imported rating is a seed only. It sets the starting state above, including `initial_source_date`, which freezes the player in matches on or before it. The imported reliability is never converted: it is stored for display (`PlayerSummary.imported_reliability`) and never sets RD or OPEN-earned reliability. RD grows from the capture date, so an older import starts with more uncertainty. `seed_external_rating` refuses to replace a rating in a format where a counted OPEN match included the player.

**Category derived from overall doubles** (`RatingEngine._new_state`). When `cfg.category_feeds_parent` is on, the player has no stored state in the category, and the player's overall doubles state has a counted match or an `initial_source_date` (an imported baseline), the category state starts from it:

```
rating              = doubles.rating
rd                  = max(doubles.rd, cfg.category_seed_rd)
rd_as_of            = doubles.rd_as_of
initial_source_date = doubles.initial_source_date
```

`doubles.rd` is the stored RD, before any inactivity growth. Growth then runs from the doubles `rd_as_of` at the category match. Otherwise the category starts as a new player. Until the player has a stored category state, each category match derives it again from the current doubles state.

## When a match does not count

`RatingEngine.record` (through `_record`, `_consider`, and `_compute`) checks a match in this order. The first check that fails stops it, and the result names a `RejectionReason`. A match that does not count changes no rating.

1. The `match_id` was already processed or reserved: `DUPLICATE_MATCH_ID`.
2. The match is not completed (a forfeit, retirement, or unfinished match): `MATCH_NOT_COMPLETED`.
3. Its game format (scoring type, points to) is not in `cfg.allowed_game_formats`: `GAME_FORMAT_NOT_ACCEPTED`.
4. It has the same content as an earlier counted match and `cfg.reject_content_duplicates` is on: `POSSIBLE_DUPLICATE`.
5. It is self-reported, `cfg.self_reported_requires_both_teams` is on, and `confirmed_by` does not name a player from each team: `SELF_REPORTED_UNCONFIRMED` (see [Backend requirements](behavior.md#backend-requirements) for what the backend must do for the players who did not confirm).
6. It is self-reported and the same two teams already have at least `cfg.self_reported_max_repeats` counted self-reported matches within the repeat window, before or after its date, in this format or in any format that shares its repeat count: `SELF_REPORTED_REPEAT_LIMIT` (see [Evidence weight](#evidence-weight)).

Then, for each rating format the match updates (`_compute`, with the frozen players from `_frozen_players` and the two filters in `_gap_rejection`):

7. Every player in it is frozen, that is, the match is on or before each player's `initial_source_date`: `BEFORE_IMPORTED_BASELINE`.
8. In singles, with `cfg.max_singles_rating_gap` set, `abs(R_A - R_B)` is above it: `SINGLES_RATING_GAP`.
9. In any doubles format, with `cfg.max_doubles_partner_gap` set, the two ratings on either team differ by more than it: `DOUBLES_PARTNER_GAP`.

The behavior notes on [duplicates](behavior.md#likely-duplicates), [match status](behavior.md#match-status), and [resubmission](behavior.md#match-ids-rejections-and-resubmission) cover what each rejection reserves and when a corrected match can be sent again.

## Team rating

`RatingEngine._compute`. A team's rating is the mean of its players' ratings in the format being updated, before the match:

```
R_A = mean(rating of each player on team A)
R_B = mean(rating of each player on team B)
```

A frozen player's rating counts in the mean, though that player does not move.

## Expected point share

`expected_point_share`. Team A's expected share of all points in the match:

```
x = clamp((R_B - R_A) / scale, -12, 12)
E = 1 / (1 + 10**x)
```

`scale` is `cfg.scale_by_scoring[scoring]`, one value for side-out and one for rally scoring. The scale must be greater than 0: `Config` raises `ConfigError` for a scale of 0 or less, and `expected_point_share` raises `EvaluationError` for one. A rating gap equal to `scale` gives 10:1 expected point-share odds. The clamp keeps `10**x` finite for any rating range and scale. Under the default rating range and scales, `abs(x)` is at most 6 / 2.9, about 2.1, so the clamp never applies there.

## What a rating means

**A rating gap.** The expected point share depends only on the gap between the two team ratings, divided by the scale (`x` above). So the scale sets what a gap means. Each published parameter set declares it, for side-out and for rally scoring (see [PARAMETERS.md](../PARAMETERS.md)):

| Team rating gap | Points the stronger team is expected to win, `v2` (scale 2.28) | `v1` (scale 1.0) |
| --- | --- | --- |
| 0.5 | about 62.4% | about 76.0% |
| 1.0 | about 73.3% | about 90.9% |
| 2.0 | about 88.3% | about 99.0% |

Under `v2`, a gap of 1.0 means a side-out game of about 11-4, since 11/15 of the points is 73.3%. The figures come from `expected_point_share`, such as `expected_point_share(4.0, 3.0, 2.28)` (0.7330...) and `expected_point_share(4.0, 3.0, 1.0)` (10/11, 0.9090...). Load a set with `Config.published("v2")` or `Config.published("v1")`. A gap means different things under the two sets, so never compare a `v1` rating with a `v2` rating.

A gap is stated as a point share, not a win probability. The chance of winning a match also depends on the game format, the number of games, and the win calibration (`cfg.win_calibration_by_scoring`). See [Win probability](#win-probability).

This meaning is fixed by declaration: the scale in `v1` and in `v2` is declared, not fitted, so it does not move when the data or the fit changes. The parameter set records it, and `params_version` and the parameter fingerprint record it for every replay under it. Changing what a gap means takes a changed published parameter set, with a new parameter fingerprint, an engine release, and an entry in [PARAMETERS.md](../PARAMETERS.md), so any change is a visible, versioned decision (see [Maintenance and parameter versioning](parameters.md)).

**`Config()` does not carry this meaning.** The `Config()` defaults are placeholders, the scale (2.9) included. Under them, a gap of 0.5 gives the stronger team about 59.8% of the points and a gap of 1.0 about 68.9% (`expected_point_share(3.75, 3.25, 2.9)` and `expected_point_share(4.0, 3.0, 2.9)`), and these figures are not a declared meaning. For a declared meaning, load a published set. The defaults were not changed to `v1`'s values: the evaluation's default-change rule, fixed before it ran, did not find a large enough gain (see "Default-change rule and result" in [PARAMETERS.md](../PARAMETERS.md)). Whether they change later is the engine maintainers' decision.

**Scale and K together.** The scale and K set only the units of a rating, until a rating reaches a bound. A run under a second config is the same run in other units when all of these hold, for one factor `c > 0`:

- The second config multiplies every value in `cfg.scale_by_scoring`, `cfg.k_min`, `cfg.k_max`, and each gap filter that is on (`cfg.max_singles_rating_gap`, `cfg.max_doubles_partner_gap`) by `c`. A filter that is off stays off.
- `cfg.default_rating`, `cfg.min_rating`, and `cfg.max_rating` can differ. Every other field is the same, but for the two version labels.
- Both engines get the same matches in the same order.
- Every player starts as a new player, or with a seed whose ratings (`rating` and `initial_rating`) are re-expressed for the second config as `new start + c * (rating - old start)`, where a start is that config's `default_rating`. Everything else in the seed is the same.
- No rating reaches `cfg.min_rating` or `cfg.max_rating` under either config, and no gap is within float rounding of a gap filter that is on.

Then both runs count the same matches and give the same expected point shares, win probabilities, RD, and reliability, up to float rounding. Every rating change is `c` times as large, and every rating is the first run's, re-expressed as above. This holds because `player_k` uses RD only through its position between `rd_min` and `rd_max`, so every change is `c` times as large, and the expected point share divides the gap by the scale. Moving the start moves every rating by the same amount, so it changes no gap.

Each condition is needed. The clamp at a bound cuts a rating that the other config would not cut. Under the defaults, every new player starts at 3.5, only 1.5 above the 2.0 floor, so a large `c` reaches it. A gap filter left at its old number can reject matches that the other run counts. A seed rating left as it is can mean another level in the new units, since the engine takes it as it is and converts nothing. `tests/test_scale_k_ridge.py` and `tests/test_v2_units.py` check these cases. A scale passed to a function is in rating points too: the `scale` of `expected_point_share`, and the `low`, `high`, and `tolerance` of `fit_scale`.

**`v2` is `v1` in other units.** `v2` multiplies `v1`'s scales, `k_min`, and `k_max` by 2.28, and moves two more values: `default_rating` from 3.5 to 3.0 and `min_rating` from 2.0 to 0.0. Both gap filters are off in both sets. So under the conditions above both sets give the same predictions, and each `v2` rating is `3.0 + 2.28 * (v1 rating - 3.5)`. `v2` is therefore a change of units, not an accuracy gain. The bounds are not the same in both units: `v2`'s range of 0.0 to 8.0 covers about 2.18 to 5.69 in `v1`'s units, so a rating can reach a bound under `v2` and not under `v1`, and from then on the predictions can differ.

**Ratings from sets in different units are not comparable.** The same number can mean another level under each set. Before a rating from one set is a seed under another set in other units, re-express it: from `v1` to `v2`, `3.0 + 2.28 * (rating - 3.5)`, so 4.25 becomes 4.71. The same goes for a limit in rating points, such as a gap filter: multiply it by 2.28.

**The level.** A new player with no seed starts at `cfg.default_rating` (3.0 in `v2`, 3.5 in `v1` and by default). The start is a convention, not a measured average. A rating places a player relative to the players they have played, directly or through others. It is not tied to an outside measure of skill. Take a pool in singles or in overall doubles where every player starts as a new player, with no seed or imported rating. After a replay, the pool's total rating in that format is `cfg.default_rating` times the number of players, plus that format's `ReplayInfo.net_rating_created`, up to float rounding. That total is the sum, over the counted updates, of `team_size` times the unrounded imbalance (see [The update](#the-update)). So the pool's mean rating moves only through imbalance, and it stays near `cfg.default_rating` whatever the players' skill when the imbalance total is small. A category pool can differ, because a category state can start from the player's overall doubles rating (see [Starting states](#starting-states)). Ratings from two pools that share no players are not comparable: the same rating can stand for a different level in each. Matches between players of the two pools link them.

**External ratings.** An imported rating is a seed only, never a conversion: it sets a starting state (see [Starting states](#starting-states)), and nothing turns an external rating into an OPEN rating. The imported reliability is shown separately from OPEN-earned reliability, and it is never converted into RD or OPEN-earned reliability. The evaluation's seeding test (GeoBradDev/open-engine-evaluation#24) did not pass its rule, so OPEN's first release does not seed players from external ratings: every player starts as a new player, at `cfg.default_rating` in singles and overall doubles. The engine still accepts seeds. Counted OPEN matches after the capture date then move the rating like any other (a match on or before that date freezes the player). `seed_external_rating` cannot replace a state once a counted match included the player in that format. [External seeds](behavior.md#external-seeds) holds the full rules.

**No tuning toward an external rating.** No value in `Config()` or `v1` is chosen to bring OPEN ratings closer to an external rating. `v2` changes only the units. Its scale and start are the maintainer's judgment, and they were not fitted to an external rating. A default that changes a rating or a prediction changes only when out-of-sample prediction supports it, or for an integrity reason (manipulation resistance, determinism, provenance, or input validation).

## The shown rating

`shown_rating`. The number an app shows a player for a real rating `R`, when the parameter set's `min_rating` is below 2.0:

```
shown = R                                   when R >= 2.5
shown = 2.0 + 0.5 * exp((R - 2.5) / 0.5)    when R < 2.5
```

A shown rating is never below 2.0, and a lower rating is never shown above a higher one. Two ratings that are very close or very low can be shown as the same number, more often once an app rounds them.

It is for display only. The engine never calls it: every rating, prediction, and update uses the real rating, and `PlayerSummary.rating`, `MatchResult.deltas`, and `PlayerUpdate` hold real ratings and real changes. Keep the real rating, and never feed a shown one back to the engine. To show a change next to shown ratings, subtract the shown rating before from the shown rating after. Below 2.5 that is smaller than the real change.

A gap between two shown ratings below 2.5 is smaller than the real gap, so the meaning of a gap holds for shown ratings only from 2.5 up. Use it with `v2`, whose `min_rating` is 0.0. Do not use `shown_rating` with a `min_rating` of 2.0 or more, such as in `Config()` and `v1`. No rating is below 2.0 there, and it would only change the ratings from 2.0 to 2.5.

## Match performance

`_actual_point_share`. Team A's performance in the match:

```
P = points_A / (points_A + points_B)        summed over every game
W = 1 if team A won more games, else 0
S = (1 - cfg.win_weight) * P + cfg.win_weight * W
surprise = S - E
```

The default `win_weight` is 0.0, so `S` is the pooled point share. A team can win and still lose rating when it wins by less than its expected share, or wins a best of 3 with fewer total points. The [match performance note](behavior.md#match-performance) states the full policy, including what holds and what does not across game formats and game counts.

## Evidence weight

`_compute`, `information_multiplier`, and `_self_reported_factor`. How much a match counts:

```
weight = cfg.match_weights[match_type] * repeat_factor * M
M      = min(cfg.max_information_multiplier,
             cfg.game_length_weights[points_to] * (1 + cfg.game_count_bonus * (games - 1)))
```

`games` is the number of games recorded. Under the default weights, longer games and more games carry more evidence, up to the cap. With `cfg.game_count_bonus` at 0, or game length weights that do not rise with length, they need not.

`repeat_factor` is 1.0 except for a self-reported match (`_self_reported_factor`, called by `_consider`):

```
prior         = self-reported matches between the same two teams that the engine
                has already counted, in the formats that share the repeat count,
                dated from (played_on - cfg.self_reported_repeat_window_days)
                to (played_on + cfg.self_reported_repeat_window_days)
repeat_factor = cfg.self_reported_repeat_factor ** prior
```

The two teams are compared as sets of players, so either side may be team A. A match with `prior` at or above `cfg.self_reported_max_repeats` is rejected.

The window reaches both ways because a live engine takes matches in arrival order. If it counted only earlier dates, the same two teams could pass the limit by sending their newest match first. A replay takes matches in ledger order, so when it considers a match, no match it has counted has a later date, and only the days up to `played_on` matter. A live match that arrives out of play order can therefore get another weight than in a replay, or be rejected where a replay counts it (see [Late live matches](behavior.md#late-live-matches)).

With `cfg.category_feeds_parent` on, the four doubles formats (overall, mixed, men's, and women's) share one repeat count, because a match in any of them can move the overall doubles rating. If each format had its own count, the same two teams could report one matchup in all four and pass the limit in overall doubles. A counted category match is in the count even when its overall doubles update was rejected. With `cfg.category_feeds_parent` off, each format has its own count. Singles always has its own.

A category match's overall doubles update uses the same `repeat_factor` as the category update.

## Inactivity

`inflated_rd`. Before the update, each player who is not frozen has their RD grown for the days since `rd_as_of`:

```
if rd_as_of is None or played_on <= rd_as_of:
    rd' = rd
else:
    days = played_on - rd_as_of
    rd'  = min(cfg.rd_max, sqrt(rd**2 + cfg.rd_growth_per_day**2 * days))
```

Inactivity can widen RD, which can raise K and lower reliability, but by itself it never moves a rating. The rating does not drift, and an old match's update is never shrunk or discounted. A match dated before a player's `rd_as_of` (a late live match) grows no RD.

## K

`player_k`. Each player's K comes from their own RD after inactivity:

```
f = clamp((rd' - cfg.rd_min) / (cfg.rd_max - cfg.rd_min), 0, 1)
K = cfg.k_min + (cfg.k_max - cfg.k_min) * f
```

A partner's or opponent's RD never changes a player's K.

## The update

`RatingEngine._apply_update`, which `_compute` calls through `_update_players` for each player who is not frozen, team A first:

```
sign       = +1 for team A, -1 for team B
raw_delta  = sign * K * weight * surprise
rating_new = clamp(rating + raw_delta, cfg.min_rating, cfg.max_rating)
rd_new     = max(cfg.rd_min, rd' * (1 - cfg.rd_shrink_per_match * weight))
```

The player is listed in `MatchResult.clamped` when either holds:

```
abs(rating_new - (rating + raw_delta)) > 1e-12      the clamp cut the change
abs((rating_new - rating) - raw_delta) >= 5e-6      rounding dropped part of it
```

Both are evaluated in floating point. The first is the range check; an unclamped `rating_new` equals the rounded sum exactly. The second catches a change that float rounding of `rating_new` drops, at half a unit in the fifth place, where the loss can show in the reported delta and imbalance (`_VISIBLE_LOSS`). A smaller rounding loss is not listed. Rounding drops that much only at very large magnitudes: with the old and new rating both below 2**34 (about 1.7e10) in magnitude it cannot, and in a measured sweep with steps up to 1 the first such loss came at ratings of 2**36 (about 6.9e10). The RD update starts from the inflated `rd'`, not the stored `rd`, and never goes below `cfg.rd_min`. The update also sets:

```
rd_as_of     = max(rd_as_of, played_on)        played_on when rd_as_of is None
last_played  = max(last_played, played_on)     played_on when last_played is None
matches_played          += 1
verified_matches_played += 1                   for a tournament, league, or rec_verified match
partners[p], opponents[p] = the later of the stored date and played_on
```

Dates never move back, so a late live match does not rewind inactivity (see the [late match note](behavior.md#late-live-matches)).

**Frozen players.** A player is frozen when `played_on <= initial_source_date`: the imported rating already reflects the match. A frozen player's rating counts in the team rating, but their change is 0.0 and their state is not written. Their teammates move by their own K.

**Imbalance.** Each player moves by their own K, so a match need not move the two teams by equal and opposite amounts:

```
applied_i = rating_new_i - rating_i            0.0 for a frozen player
imbalance = mean(applied_i on team A) + mean(applied_i on team B)
```

The mean divides by the full team size, frozen players included. `MatchResult.imbalance` is this value rounded to 5 places (`_build_result`). A match adds `team_size * imbalance`, with the unrounded imbalance, to the pool's total rating. `ReplayInfo.net_rating_created` totals it per rating format: `_replay` takes `math.fsum` of the unrounded `applied_i` of each counted update and adds those sums with `+=` in ledger order. In exact arithmetic the changes cancel when the two teams have the same mean K and no player is clamped or frozen. Unequal K, a clamped player, or a frozen player can make imbalance nonzero. A rounding loss of 5e-6 or more lists the player in `clamped`. With nothing clamped or frozen and the same mean K, float rounding is left: unlisted losses under 5e-6 each can add up to plus or minus 1e-5 at ratings near 2**36 in magnitude, and rounding of the steps themselves can show at the fifth place for steps far larger than the default config gives. The [K and imbalance notes](behavior.md#k-and-imbalance) cover the rest, including why the backend should monitor the total.

`MatchResult` reports `expected_a = E`, `actual_a = S`, `surprise`, `effective_weight = weight`, and each player's delta, each rounded to 5 places. The stored rating keeps full precision.

## Categories and overall doubles

A mixed, men's, or women's doubles match updates its category. When `cfg.category_feeds_parent` is on (the default) and the category update counts, the same match also updates overall doubles (`_consider`). The overall doubles update runs every step above on the players' overall doubles states, with the same match, performance, and `repeat_factor`. It is reported in `MatchResult.parent`. Both updates are computed from the states before the match.

A rejection of the overall doubles update (a frozen baseline or a gap filter) does not stop the category update. A rejected category update sends nothing to overall doubles.

## A worked example

Four new doubles players, default config, one tournament game of side-out scoring to 11, won 11-7 by team A. Every player starts at rating 3.5 and RD 0.80, with no `rd_as_of`.

```
R_A = R_B = 3.5            E = 1 / (1 + 10**0) = 0.5
P = 11 / 18 = 0.61111      S = P (win_weight 0)       surprise = 0.11111
M = 1.00 * (1 + 0.12 * 0) = 1.0                       weight = 1.00 * 1.0 * 1.0 = 1.0
rd' = 0.80 (no rd_as_of)   f = 1                      K = 0.60
team A delta = +0.60 * 1.0 * 0.11111 = +0.06667       team B delta = -0.06667
rd_new = max(0.10, 0.80 * (1 - 0.08 * 1.0)) = 0.736   imbalance = 0.0
team A after = 3.56667                                team B after = 3.43333
```

Sixty days later the same four players meet in a league best of 3 (11-9, 8-11, 11-6). Each RD first grows: `rd' = sqrt(0.736**2 + 0.012**2 * 60) = 0.7418463`, so `K = 0.12 + 0.48 * (rd' - 0.10) / 0.70 = 0.56012`, computed from the unrounded `rd'`. The weight is `0.90 * 1.0 * min(1.30, 1.00 * (1 + 0.12 * 2)) = 1.116`.

```
R_A = 3.56667   R_B = 3.43333   E = 1 / (1 + 10**(-0.13333 / 2.9)) = 0.52644
P = 30 / 56 = 0.53571            S = P (win_weight 0)       surprise = 0.00927
rd' = 0.7418463                  K = 0.56012                weight = 1.116
team A delta = +0.56012 * 1.116 * 0.00927 = +0.00580      team B delta = -0.00580
rd_new = max(0.10, 0.7418463 * (1 - 0.08 * 1.116)) = 0.67561    imbalance = 0.0
team A after = 3.57246                                    team B after = 3.42754
```

Team A won 30 of the 56 points, a little more than the 52.6% point share its higher rating predicted, so it gains a little. Both teams have the same K, and nothing is clamped or frozen, so the changes cancel. The figures are rounded for display: `rd'` in the second match to 7 places, the rest to at most 5. `E`, `P`, surprise, weight, the deltas, and imbalance are the values `MatchResult` reports, which it rounds to 5 places. The ratings after and `rd_new` are the stored state, which keeps full precision. The engine computes from unrounded values, so a figure recomputed from the rounded ones can differ in the last place. `tests/test_model_worked_example.py` records both matches and checks each computed figure here against the engine and against this text. The `Config` values in the equations (such as 0.12, 0.08, and 0.90) are inputs, and it does not check them.

## Reliability

`reliability` and `_reliability`. OPEN-earned reliability, from 0 to 100, at a reference date `as_of`:

```
rd_ref    = inflated_rd(state, as_of)
certainty = 1 - (rd_ref - cfg.rd_min) / (cfg.rd_max - cfg.rd_min)
count     = partners last seen on or after (as_of - cfg.diversity_window_days)
          + opponents last seen on or after (as_of - cfg.diversity_window_days)
variety   = min(1, count / cfg.diversity_target)
score     = 100 * certainty * (0.60 + 0.40 * variety)
reliability = round(clamp(score, 0, 100), 1)
```

A player with no variety keeps 60 percent of their certainty. Partners and opponents are counted separately, so a player who was both counts twice. Reliability is never a conversion of an external score.

`player_summary` (`RatingEngine.player_summary`) adds four labels on top. None of them changes a rating, an RD, K, a prediction, or an evaluation:

- With `cfg.connectivity_reliability_cap` set, a player who is not connected has reliability at most the cap, shown rounded down to 1 place. The [network connectivity note](behavior.md#network-connectivity) defines connected and its limits.
- While `verified_matches_played` is below `cfg.established_min_verified_matches`, reliability is at most the largest 1-place value below `cfg.established_reliability_threshold` (`_shown_below`): 59.9 for the default 60, and 0.0 for a threshold of 0. When the connectivity cap also applies, the lower one wins. A minimum of 0 turns it off (issue #164).
- `established` is true when the reliability before the verified match cap is at least `cfg.established_reliability_threshold` and `verified_matches_played` is at least `cfg.established_min_verified_matches`.
- `imported_reliability` (`_imported_reliability`) shows the imported value, rounded to 1 place, while it is carried. It is compared with reliability before the verified match cap. The rules for carrying it are in [`PlayerSummary` fields](behavior.md#playersummary-fields).

`reliability_path` (`RatingEngine.reliability_path`) estimates how many matches would bring the shown reliability to a target. It steps the state match by match (`_matches_to_reach`), all on the reference date, for one assumed match (`_assumed_match`): a league match, best of 3 that went to three games, to 11 when the config accepts that length. RD is grown to the date once and shrinks once per match, as in [the update](#the-update), and `count` grows by the new contacts each match brings (`_missing_contacts` gives the first match's for a player who keeps playing the same people). It changes no rating. The [reliability path note](behavior.md#reliability-path) states the assumption the counts rest on.

The summary also reports `rating` rounded to 3 places and `rd` (RD inflated to the reference date) rounded to 4. The notes on [reference dates](behavior.md#reference-dates) and on [`established`](behavior.md#established) explain which date a summary is measured at.

## Win probability

`winprob.py`. The expected point share becomes a probability that team A wins the match.

**Assumptions.** Points are independent, and team A wins each point with the same probability `p`, the expected point share `E`. Games are independent, each with the same game win probability. The result is exact under these assumptions. They suit rally scoring and only approximate side-out scoring, where only the serving side can score.

**Game** (`game_win_probability`, `q = 1 - p`, `n = points_to`):

```
win_by 1, no cap:  G = sum over k = 0 .. n-1 of C(n-1+k, k) * p**n * q**k
win_by 2, no cap:  G = sum over k = 0 .. n-2 of C(n-1+k, k) * p**n * q**k
                     + C(2(n-1), n-1) * (p*q)**(n-1) * p**2 / (p**2 + q**2)
with a cap:        a dynamic program over scores (_capped); a game ends when a side
                   has at least n points and leads by win_by, or reaches the cap
```

A `win_by` other than 1 or 2 has no modeled win probability.

**Match** (`match_win_probability`, best of `N`, `w = N // 2 + 1` games to win):

```
P_match = sum over k = 0 .. w-1 of C(w-1+k, k) * G**w * (1 - G)**k
```

**Calibration** (`calibrate_win_probability`), with `a = cfg.win_calibration_by_scoring[scoring]`:

```
p_c = clamp(P_match, 1e-6, 1 - 1e-6)
P   = 1 / (1 + exp(-a * ln(p_c / (1 - p_c))))
```

`a = 1.0`, the default, leaves the probability unchanged apart from the clip. `RatingEngine.predict_win_probability` returns the calibrated value. Win probability is a prediction only: no rating reads it.

**A gap as a win probability.** Under the default config (scale 2.9, `a = 1.0`), take one side-out game to 11, win by 2, with no cap (`GameFormat()`), best of 1. A team rating gap of 0.5 gives the higher team an expected point share of about 59.8% and about 83.1% to win the game. A gap of 1.0 gives about 68.9% of the points and about 97.1% to win. A small edge on each point adds up over a game, so the win probability is much further from 50% than the point share. These figures rest on a placeholder scale and a placeholder calibration `a`, and on the point independence assumption above, which only approximates side-out scoring. Do not read them as measured win rates. A different `points_to`, `win_by`, cap, or `best_of` can give different figures. `tests/test_model_worked_example.py` checks these four figures against `RatingEngine.predict_point_share` and `RatingEngine.predict_win_probability`.

## Evaluation and calibration

**Prequential predictions** (`prequential_predictions`, `_prequential`, `_prediction`). Each match's expected point share comes from ratings that have not seen it, then the match is recorded. A match is predicted when it is completed, every player's state in the format (stored, or the starting state `record` would use) has an `initial_source_date` or at least `burn_in_matches` counted matches, its scoring matches `scoring` when given, and it is on or after `score_from` when given. A prediction is kept only when `record` then counts the match, and only then is its win probability computed, from the share read before the match. Both win probabilities are NaN when `win_by` is not 1 or 2, or when the chance is too large to compute. This eligibility rule is separate from `PlayerSummary.established`.

- `"live"` mode means that every match is recorded in ledger order in one engine.
- `"scheduled"` mode means that ratings are rebuilt on production's replay schedule, with matches arriving in ledger order. Replay dates are `anchor + k * cfg.replay_interval_days`. Each match is predicted from a replay to the latest replay date strictly before its own date, after the matches between that replay date and it in ledger order are recorded live.

Both modes give the same predictions, whatever `anchor` and `replay_interval_days` are, because a replay gives the same ratings as recording the same matches live in ledger order. So `_prequential` makes one pass over the ledger for both.

**Evaluation report** (`evaluate`, `_scored_pairs`, `_report_from_predictions`). Each prediction gives a pair, both rounded to 5 places as in `MatchResult`:

```
expected = E
actual   = (1 - cfg.win_weight) * P + cfg.win_weight * W
error    = actual - expected
mse  = mean(error**2)        mae = mean(abs(error))        bias = mean(error)
```

`mse`, `mae`, and `bias` are reported to 6 places. The calibration table has ten bins, `lower = index / 10` and `upper = (index + 1) / 10` for index 0 to 9. A pair is in a bin when `lower <= expected < upper`, and the last bin also takes `expected == 1.0`. One bin's upper edge is the same float as the next bin's lower edge, so the bins partition `[0, 1]`: every pair is in exactly one bin, and the counts add up to `matches_scored`. Only bins with at least one pair are listed. Each listed bin gives its lower bound, mean expected, mean actual (4 places), and count.

**Grouped win predictions** (`group_win_predictions`, `_tenths`). For predictions given as (chance, won) pairs, the same ten groups by predicted chance to win, where the calibration table groups by expected point share. For the pairs in one group:

```
mean_predicted = mean(chance)        win_rate = mean(won)        won = 1 or 0
```

The chance is not rounded before it is grouped, and the means are not rounded. A pair with no modeled chance (None or NaN) is skipped, and only groups with at least one pair are listed.

**Scale fit** (`fit_scale`, `_search`). For one scoring type, the scale that minimizes the unrounded prequential MSE on `[low, high]`. Each trial scale reruns the whole prequential pass, since the ratings depend on the scale. The search evaluates a grid of 15 points (14 intervals), then a golden-section search within one grid step of the best point until the bracket is no wider than `tolerance`, or stops shrinking at float spacing. The result is the bracket midpoint rounded to 3 places. Trial scales that round to the same 6 places share one result.

**Win calibration fit** (`fit_win_calibration`, `_search`). For one scoring type, the exponent `a` that minimizes the Brier score over predictions that have a modeled win probability (one that is not NaN):

```
brier(a) = mean((calibrated(P_match, a) - won)**2)        won = 1 or 0
```

`a` is evaluated rounded to 6 places. The predictions are made once, with the config's scale, so fit the scale first. The search is the same as for the scale, with the same two stopping rules, and the result is rounded to 3 places.

**Identification.** A fit within `tolerance` of `low` or `high` has `at_bound` set. `ScaleFit.profile` lists every scale `fit_scale` ran, as its 6-place cache key, with its unrounded MSE, sorted by scale. That includes the grid, the search, and the runs at the fitted scale and at the config's default scale. Either of those two can lie outside `[low, high]`: the default scale is whatever the config holds, and the fitted scale is rounded to 3 places, which can move it slightly past a bound. A fit at a bound, or with a flat profile, is not identified: the data do not pin down the value. Fits on real match data run outside this repository.

## Parameters

Every `Config` field the math reads, with its default. Status says what the default is:

- **Placeholder**: an uncalibrated placeholder. It needs fitting or out-of-sample evaluation on real match data.
- **Declared**: a declared choice (OPEN policy or a modeling choice), not a calibrated one. It changes only when out-of-sample evaluation supports another value.
- **Label**: a label or display rule only. It changes no rating, prediction, or evaluation.

`Config.fingerprint()` hashes every field, and every replay records the fingerprint in its `ReplayInfo`, so the exact values behind a replay's ratings are on record. `Config.parameter_fingerprint()` hashes every field but the two version labels, `version` and `params_version`, so it identifies the parameter values alone and stays the same across a release that changes no parameter value. A release that adds, removes, or renames a `Config` field, or changes how a value is written in the payload, changes every parameter fingerprint even when no value changes. A published set keeps its label when a field is added, and its earlier fingerprints stay on record ([The carry-over rule](parameters.md#the-carry-over-rule)). The fields marked Label in the table below change no rating but are still in the parameter fingerprint; only the two version labels are left out. `ReplayInfo` records it and `params_version` too. A published rating is identified by the engine version (the code, which holds the constants below that are not `Config` fields), `params_version`, and the parameter fingerprint. Take the engine version from the installed package (`open_engine.__version__` of the pinned release), not from `ReplayInfo.config_version`, which is `Config.version` and can be set to any str. No value is chosen to bring OPEN ratings closer to an external rating (see [What a rating means](#what-a-rating-means)).

| Field | Default | Role | Status |
| --- | --- | --- | --- |
| `min_rating`, `max_rating` | 2.0, 8.0 | The rating range. Every rating is clamped to it. | Declared |
| `default_rating` | 3.5 | A new player's rating. | Declared |
| `scale_by_scoring` | side-out 2.9, rally 2.9 | `scale` in the expected point share. | Placeholder (fit with `fit_scale`). Set `v1` declares 1.0 instead, and `v2` 2.28 (see [What a rating means](#what-a-rating-means)). |
| `win_calibration_by_scoring` | side-out 1.0, rally 1.0 | `a` in win probability calibration. | Placeholder (fit with `fit_win_calibration`) |
| `k_min`, `k_max` | 0.12, 0.60 | K at `rd_min` and at `rd_max`. | Placeholder |
| `rd_min`, `rd_max` | 0.10, 0.80 | The RD range. | Placeholder |
| `new_player_rd` | 0.80 | A new player's RD. | Placeholder |
| `external_seed_rd` | 0.42 | An imported seed's RD. | Placeholder |
| `category_seed_rd` | 0.50 | The least RD of a category state derived from overall doubles. | Placeholder |
| `rd_shrink_per_match` | 0.08 | RD shrink per unit of weight. | Placeholder |
| `rd_growth_per_day` | 0.012 | RD growth per day of inactivity, in quadrature. | Placeholder |
| `win_weight` | 0.0 | Blend of the match result into performance. | Declared |
| `match_weights` | tournament 1.00, league 0.90, rec_verified 0.75, self_reported 0.40 | Weight by match type. | Declared |
| `allowed_game_formats` | side-out and rally, to 11, 15, and 21 | Game formats that can count. | Declared |
| `game_length_weights` | 11: 1.00, 15: 1.10, 21: 1.20 | Information multiplier by game length. | Placeholder |
| `game_count_bonus` | 0.12 | Information multiplier added per extra game. | Placeholder |
| `max_information_multiplier` | 1.30 | Cap on the information multiplier. | Placeholder |
| `self_reported_requires_both_teams` | True | A self-reported match needs a confirmation from each team. | Declared |
| `self_reported_repeat_window_days` | 90 | Window, in days, before and after a match's date, for counting repeat self-reported matches. Doubles formats share the count under `category_feeds_parent`. | Declared |
| `self_reported_repeat_factor` | 0.5 | Weight factor per repeat already counted in the window. | Declared |
| `self_reported_max_repeats` | 4 | Repeats already counted in the window at which a self-reported match is rejected. | Declared |
| `reject_content_duplicates` | False | Reject, rather than flag, a likely duplicate. | Declared |
| `category_feeds_parent` | True | Category matches also update overall doubles, categories start from it, and all doubles formats share one self-reported repeat count. | Declared |
| `max_singles_rating_gap` | None (off) | Reject a singles match with a larger rating gap. | Declared |
| `max_doubles_partner_gap` | None (off) | Reject a doubles match with a larger gap between partners. | Declared |
| `replay_interval_days` | 7 | The published replay schedule, and the days between the replay dates of scheduled evaluation. It changes no prediction. | Declared |
| `diversity_window_days` | 365 | Window for reliability variety and connectivity. | Label |
| `diversity_target` | 12 | Partners plus opponents for full variety. | Label |
| `established_reliability_threshold` | 60.0 | Reliability needed for `established`; below the verified minimum, the shown reliability stays under it. | Label |
| `established_min_verified_matches` | 3 | Verified matches needed for `established` and to lift the shown reliability cap; 0 turns the cap off. | Label |
| `import_reliability_carry_matches` | 10 | Matches after which imported reliability is no longer shown. | Label |
| `import_reliability_max_age_days` | 365 | Age after which imported reliability is no longer shown. | Label |
| `connectivity_reliability_cap` | None (off) | Reliability cap for a player who is not connected. | Label |
| `connectivity_min_shared_contacts` | 4 | Shared contacts for a tie. | Label |
| `connectivity_min_contact_days` | 3 | Distinct dates for a tie or for outside contact. | Label |
| `connectivity_min_outside_players` | 8 | Outside players for a pool to be connected. | Label |

Two fields are version labels that change no rating and are not in the table. `version` names the release. `params_version` (default `None`) names a published parameter set as `v<N>`, such as `v1`; `None` means the config is not one. Both labels are in `fingerprint()` and left out of `parameter_fingerprint()`. The defaults above are not a published set. The published sets ship in the package (`src/open_engine/params/`), listed in [PARAMETERS.md](../PARAMETERS.md). `Config.published(label)` loads one through `Config.from_parameter_set`, after checking its label and values against the sets this release publishes, so a new set needs an engine release that adds it (see [Maintenance and parameter versioning](parameters.md)). Set `v1` changes four values: `scale_by_scoring`, `win_calibration_by_scoring`, `k_min`, and `k_max`. Set `v2` changes the same four and `default_rating` and `min_rating`. Its win calibration is `v1`'s. The valid range of each field is in [Config validation](behavior.md#config-validation).

The engine also has fixed constants in `_math.py`, each with a comment saying why it has its value: the expected-share exponent clamp (12), the shown rating's minimum (2.0) and the rating it starts to compress below (2.5), the reliability blend (0.60 and 0.40), the clamp detection tolerance (1e-12), the visible rounding loss (5e-6), the match `reliability_path` assumes (league, best of 3 played to three games, to 11) and the most matches it counts (1,000), and the reported decimal places (5 for `MatchResult` numbers, 3 for `PlayerSummary.rating`, 4 for `PlayerSummary.rd`, 1 for reliability). The win probability clip (1e-6) is `PROBABILITY_CLIP` in `winprob.py`. They are not `Config` fields, so the fingerprint does not record them. A change to one changes the engine itself, so it needs a release and a changelog entry.

## Assumptions

These are assumptions of how the update works, not claims that they hold for real play. Whether ratings built on them predict well is a question for out-of-sample evaluation. The README's [Known limitations](../README.md#known-limitations) lists what the evaluation's simulations found where they meet fixed partners and gaming.

- **Matches are independent given the ratings before them.** Each update reads the match and the players' stored states before it: in the format being updated and, for a category match that feeds overall doubles, in overall doubles. No other match's result moves a rating in it. No match later in ledger order revises an earlier update: a replay records its rows one at a time in ledger order, with no batch or retroactive fit. Three checks do look at matches the engine has already considered, which on a live engine can be dated later (see [When a match does not count](#when-a-match-does-not-count)). A repeated `match_id` is rejected (`DUPLICATE_MATCH_ID`). The self-reported repeat count sets `repeat_factor` and can reject a match (see [Evidence weight](#evidence-weight)). The likely-duplicate check can reject a match with the same content as an earlier one. All three count or compare matches already considered. None feeds another match's result into the update.
- **One model for singles and doubles.** Singles, overall doubles, and each doubles category use the same expected point share, match performance, evidence weight, K, and update. A player has a separate state in each rating format. The scale and the win calibration depend on the scoring type, not the rating format. The formats differ in team size, in which gap filter applies (`cfg.max_singles_rating_gap` in singles, `cfg.max_doubles_partner_gap` in any doubles format), in the link from a category to overall doubles, both its starting state and its update (see [Starting states](#starting-states) and [Categories and overall doubles](#categories-and-overall-doubles)), and in which formats share a self-reported repeat count (see [Evidence weight](#evidence-weight)).
- **No partner effect.** A team rating is the mean of its players' ratings. The model has no term for a pair, or for how well two partners play together. A partner enters a player's update through the partner's rating in the team mean. In a self-reported match a partner also enters through `repeat_factor`, which depends on how many self-reported matches between the same two teams, compared as sets of players, the engine has already counted within the repeat window in the formats that share the repeat count, so the same match with a different partner can carry a different weight (see [Evidence weight](#evidence-weight)). The partner gap filter can reject a match, but it changes no update that counts.
- **A closed pool.** A rating is measured against the players a player has met, directly or through others. In a pool with no seeds or imported ratings, it is not tied to an outside measure of skill. An imported rating can anchor a player's starting state to an external rating (see [What a rating means](#what-a-rating-means) and [Starting states](#starting-states)).
- **Win probability** adds its own assumptions about points and games. They are stated in [Win probability](#win-probability).

## What the model does not do

- **No rating drift for inactivity.** Inactivity can widen RD, which can raise K and lower reliability. It never moves a rating.
- **No rating for a match that is not completed.** A forfeit, retirement, or unfinished match changes no rating. Rating a retirement on its finished games would need a declared `Config` parameter backed by out-of-sample evaluation.
- **No zero-sum guarantee.** Each player moves by their own K, so a match can add rating to the pool or remove it. `imbalance` and `ReplayInfo.net_rating_created` report it, and the engine does not cap it.
- **No floor on a winner's change** other than the rating range. The match performance note gives the cases.
- **No conversion of external scores.** An imported rating is a seed only: it sets a starting state (see [Starting states](#starting-states)), and an imported reliability is never turned into RD or OPEN reliability.
- **No use of game order in the update.** From the game scores, the rating update reads only each team's total points, the number of games, and which team won more games. The likely-duplicate check does compare scores in order, so under `cfg.reject_content_duplicates` a copy with its games reordered can count where a copy in the same order is rejected.
- **No dependence on the replay date, for the rows it counts.** `replay(as_of=d)` records only the rows dated on or before `d`, and gives the same ratings as recording those rows live in ledger order. The replay date decides which rows are recorded and labels the result, but changes no update of a row it records.

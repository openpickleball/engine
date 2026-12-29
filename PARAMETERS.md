# Parameter sets

This register lists every published parameter set in `src/open_engine/params/`, which the package ships. Each set is a named group of `Config` values, loaded on purpose with `Config.published("<label>")`, which reads the packaged file and checks it with `Config.from_parameter_set` against the sets this engine release publishes. `Config()` is not a published set. [docs/parameters.md](docs/parameters.md) explains the file format, the loader, and the rules for a new set.

A release that adds a `Config` field gives each set a new parameter fingerprint and changes none of its values. Each set lists its current fingerprint and every earlier one, and all of them name the same values ([The carry-over rule](docs/parameters.md#the-carry-over-rule)). A new set stays within the [change caps](docs/parameters.md#change-caps), or its entry records each move past a cap, the evidence, and the reason.

Status: reference implementation. The engine's output is not an OPEN rating, and no OPEN rating is live. Ratings can change: parameters are retuned on a published schedule ([docs/parameters.md](docs/parameters.md#schedule)). The ratings come from one club's closed pool, and ratings from pools that share no players are not comparable. A published parameter set does not change that.

## v1

File: `src/open_engine/params/v1.json`. Parameter fingerprint: `f9149f3c38a01efc`.

Earlier parameter fingerprints, oldest first: none.

### Reason

v1 is the first set fitted on match data. The `Config()` defaults are uncalibrated placeholders. v1 declares a scale of 1.0 for side-out and for rally scoring, scales K by the fitted side-out scale (1.0 / 1.112), and fits the side-out win calibration, which the defaults leave at 1.0. It ships as a named set, not as the default (see "Default-change rule and result").

### Values

Four values differ from `Config()`. Every other field is at its `Config()` default.

| Field | v1 | `Config()` | How it was set |
| --- | --- | --- | --- |
| `scale_by_scoring` | side-out 1.0, rally 1.0 | side-out 2.9, rally 2.9 | Declared: the unit scale. |
| `win_calibration_by_scoring` | side-out 0.476, rally 1.0 | side-out 1.0, rally 1.0 | Side-out fitted, not at its search bound, on 667 predictions. Rally declared, since the data had no rally matches. |
| `k_min` | 0.1079136690647482 | 0.12 | The default times 1.0 / s_fit, with s_fit = 1.112 fitted, not at its search bound, on 667 scored matches. |
| `k_max` | 0.539568345323741 | 0.6 | As `k_min`. |

The file holds the K values exactly as the evaluation recorded them. Recomputing them, for example as `0.12 / 1.112`, gives a different last digit and a different fingerprint.

### Data

- 1,601 matches from 2025-08-10 to 2026-11-20, on 52 match dates, with 189 players.
- All doubles and all side-out scoring: 1,283 league and 318 tournament matches, 0 rally matches.
- Data frozen on 2026-11-20. The fit window starts on 2026-04-12. Data version `28bcab9de3af`.
- No match touched the rating floor or ceiling.

The match data is not in this repository and never will be. The file holds no match data.

### Default-change rule and result

The rule was fixed before the run. It compared `Config()` against v1 on 1,018 pooled matches over 6 folds, with a two-way bootstrap and 95% intervals. A difference is `Config()` minus v1, so a positive value favors v1.

- Brier score: +0.004680, interval [-0.004359, +0.013895].
- Log loss: +0.009338, interval [-0.010563, +0.029472].

The gain bar needed a lower bound above 0 on Brier score or on log loss. It failed: neither lower bound is above 0. The non-inferiority bar, a Brier lower bound above -0.005, passed. It is set on Brier only: the log loss lower bound is below -0.005, so v1 is not shown to be no worse on log loss. So `Config()` keeps its defaults, and v1 ships as a named set that a caller loads on purpose. The evaluation had registered a test on later matches in advance. It was [withdrawn on 2026-12-05](https://github.com/openpickleball/evaluation/blob/main/preregistration/README.md) and will not be scored. Under the evaluation's [draft method](https://github.com/openpickleball/evaluation/blob/main/METHOD.md), each later cycle scores the locked release, which is v1 at first, and reports `Config()` beside it for information. Whether the defaults change is the engine maintainers' decision, and a cycle result is evidence for it.

### Shift summary

None: no OPEN rating has been published, so there is nothing to shift.

### Fingerprints

- Parameter fingerprint on this engine: `f9149f3c38a01efc`. `Config().parameter_fingerprint()` is `1058623faf5d9367`.
- The evaluation recorded `22b53a37587d6881` for v1 and `17f2981186edf96c` for `Config()`. It ran engine 0.3.0.dev0 at commit `e62468c508126ed46b5a26a82f175ba17dd78371`.

The evaluation's fingerprints differ from this engine's because it used the scheme before `parameter_fingerprint()`. That scheme hashed the package version, and its payload had no `params_version` key. `parameter_fingerprint()` leaves out both labels, and it covers any `Config` field added since. The values the evaluation used are the same: hashing the file's `parameters`, without any field added since v1 was published and with `version` set to `"0.3.0.dev0"`, gives `22b53a37587d6881` again, and a test checks it. The rating math has not changed between that commit and the engine that added v1.

### Evidence

GeoBradDev/open-engine-evaluation, reports/v1-fit-2026-11/v1-fit.md, evaluation commit `995de996541608632b585c1d59d1089b2b6bc2c4`. That repository is private, because it reads real match data.

## v2

File: `src/open_engine/params/v2.json`. Parameter fingerprint: `90cd033631e6dc04`.

Earlier parameter fingerprints, oldest first: none.

### Reason

v2 is a change of rating units, decided by the maintainer in [issue #249](https://github.com/openpickleball/engine/issues/249) before any OPEN rating is live. Everyone starts at 3.0, and a one-point gap between teams means a side-out game of about 11-4. Under v1 a one-point gap means about 11-1, so players of clearly different levels show nearly the same number.

It is not an accuracy gain. Under the conditions in [What a rating means](docs/model.md#what-a-rating-means) ("Scale and K together"), v2 gives the same predictions as v1, up to float rounding. A v1 rating and a v2 rating are not comparable, and that section says how to re-express one.

### Values

Five values differ from v1. Every other value is v1's, the win calibration included.

| Field | v2 | v1 | How it was set |
| --- | --- | --- | --- |
| `scale_by_scoring` | side-out 2.28, rally 2.28 | side-out 1.0, rally 1.0 | Declared: 11-4 is 11/15 of the points, and `1 / log10(11/4)` is about 2.28. |
| `k_min` | 0.24604316546762586 | 0.1079136690647482 | v1's times 2.28, so the predictions stay the same. |
| `k_max` | 1.2302158273381294 | 0.539568345323741 | As `k_min`. |
| `default_rating` | 3.0 | 3.5 | Declared: a convention. |
| `min_rating` | 0.0 | 2.0 | Declared: in the wider units more ratings would reach 2.0, and a rating cut there can change predictions. |

| Team rating gap | Points the stronger team is expected to win, v2 | v1 |
| --- | --- | --- |
| 0.5 | about 62.4% | about 76.0% |
| 1.0 | about 73.3% | about 90.9% |
| 2.0 | about 88.3% | about 99.0% |

A real rating can be below 2.0. An app shows players `shown_rating(rating)`, which never is ([The shown rating](docs/model.md#the-shown-rating)).

### Moves past the change caps

Each move in the first table is past its [cap](docs/parameters.md#change-caps): `scale_by_scoring`, `k_min`, `k_max`, `default_rating`, and `min_rating`. The maintainer approved all five in issue #249. The reason is the change of units. The evidence is the check below. A cap limits a retune, and a change of units has [its own rule](docs/parameters.md#a-change-of-units).

### Data

None. No data was fitted for v2. The win calibration and the K values come from v1's fit.

### Known weaknesses

- **11-4 is one person's judgment.** It is a declared starting value. The answer matters: 11-3 would give a scale of about 1.77, and 11-5 about 2.92. [openpickleball/evaluation#47](https://github.com/openpickleball/evaluation/issues/47) sets in advance what evidence would reopen it.
- **The values were not chosen blind.** Ratings under several scales and starts were looked at before these were proposed.
- **The 3.0 start is a convention,** not a measured average. It reflects a judgment about the typical regular at one club. Pools that share no players are still not comparable.
- **v2 does not place new players better.** Someone far from 3.0 still needs matches to get there, more so when courts are grouped by level.
- **Rally uses the same scale without evidence of its own.** The 11-4 judgment is about side-out games.
- **The meaning of a gap holds for shown ratings only from 2.5 up.** Below that, a gap between shown ratings is smaller than the real one.
- **The rating range is narrower in v1's units.** 0.0 to 8.0 covers about 2.18 to 5.69 there, against 2.0 to 8.0 under v1. So a rating can reach a bound under v2 and not under v1, and from then on the predictions can differ.

### Default-change rule and result

Not run. v2 makes no claim to predict better than v1 or `Config()`, so `Config()` keeps its defaults.

### Shift summary

None: no OPEN rating has been published, so there is nothing to shift.

### Fingerprints

- Parameter fingerprint on this engine: `90cd033631e6dc04`. `Config().parameter_fingerprint()` is `1058623faf5d9367`.
- No evaluation recorded a fingerprint for v2, since none fitted it.

### Evidence

Issue #249 records the decision. `tests/test_v2_units.py` checks on synthetic matches, side-out and rally, that v1 and v2 give the same predictions, RD, and reliability, and that each v2 rating is `3.0 + 2.28 * (v1 rating - 3.5)`. It also checks a gap filter and a seed, each with and without the change of units, and that the match stops once a rating reaches the minimum.

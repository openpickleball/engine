# Plan: State each reliability label rule once in behavior.md (issue #228)

Risk tier: Low. Only docs change: no code, docstring, `Config` value, or rating output does. Because `docs/behavior.md` is the published contract, the review is larger than the tier asks: two finders, who check a ledger of every changed sentence in both directions against the code.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. No test-driven development, since no behavior changes.

Measured at 926dfb2: 21,694 words, 588 lines. Every paragraph, list item, and table row is one line. 25 lines are longer than 1,000 characters, the longest 3,360 (External seeds).

## Acceptance criteria

- The `established` rule, the verified match cap, and the connectivity cap are each stated in full once in `docs/behavior.md`.
- No statement about behavior is lost, weakened, strengthened, or changed, except the corrections listed below. Each removed, moved, split, or reworded sentence is checked against the one that stays.
- No paragraph is longer than 1,000 characters. A list item and a table row each count as a paragraph.
- Every existing heading keeps its text, and every internal link and anchor in the README and the docs resolves.
- The tests that check doc references pass. Nothing under `src/` changes, and neither does `tests/api_surface.txt`.

## Files that change

- `docs/behavior.md`.
- `docs/model.md`: one table row, `last_played` (correction 6).
- `CHANGELOG.md`: two entries, one for the `==` correction and one for corrections 4 and 5.

Not changed: the docstrings in `_model.py` and `_engine.py`. They state one short part of the rule for a reader of that call and name the section that holds the rest. The rest of `docs/model.md` agrees with the code and with the new text. `CLAUDE.md` stays true.

## Order of work

### 1. One home for each label rule

**Established** holds the `established` rule and, in a new last subsection `### Reliability caps`, both caps. **Network connectivity** holds the definitions (contact, group, main network, tie, pool, fringe, outside players, connected), the limits, and why the cap is off by default.

Established, in this order:

1. The rule: `PlayerSummary.established` is True when both hold, as two list items: OPEN-earned reliability, as displayed (rounded to 1 place), is at least `Config.established_reliability_threshold` (60 by default); and the state has at least `Config.established_min_verified_matches` (3 by default) counted tournament, league, or recreational verified matches (`RatingState.verified_matches_played`).
2. The rest of today's first paragraph, unchanged.
3. "Imported reliability never counts toward established. established is measured at the same reference date as reliability (see Reference dates), so it can lapse with inactivity. With the connectivity cap set, it can also change when connectivity changes, with no new match by the player (see Network connectivity)." (correction 2)
4. The match counts and the "usually call provisional" and "label only" text, split, otherwise unchanged. The label-only sentence links to Reliability caps instead of "as above".
5. `### Reliability caps`:
   - Intro: `PlayerSummary.reliability` is the lowest of the value from RD and variety (what `reliability()` gives) and each cap below that applies. So when both apply, the lower one wins.
   - **Verified match cap** item(s): everything today's second paragraph of Established says.
   - **Connectivity cap** item(s): `Config.connectivity_reliability_cap` is None (off) by default. When it is set, a player who is not connected (link) has reliability at most the cap, shown rounded down to 1 place. So with a cap below the established threshold they are not established.
   - Both caps are labels only: no rating, RD, K, prediction, `evaluate`, `prequential_predictions`, `fit_scale`, or `fit_win_calibration` output reads either (correction 3).

The other places then say only what is specific to them, and link:

- Imported ratings and reliability display: stays, but links to `PlayerSummary` fields for when an import is carried (correction 4).
- Reference dates: the shown reliability is the lowest of the values Reliability caps lists. Keep both consequences that follow it.
- Network connectivity: connectivity is always reported; when the cap is set it limits a player who is not connected (link). The reason the cap is off by default stays here, beside the limits. The limits become a list, one item each.
- `NetworkConnectivity` fields: one item per field (`pool_size`, `fringe_players`, `outside_players`, `outside_days`, `group_size`, `in_main_network`, `connected`), saying what it holds as the comments in `_model.py` do, and a link to Network connectivity for the definitions and rule. Keep that it is a label only, changes no rating, and can be gamed through group sizes (link to the limits).
- Player summaries: connectivity is measured at the same reference date over every player's stored state in the format; both caps apply to reliability (link).
- `PlayerSummary` fields: a list, one item per field group. `reliability` is always OPEN-earned and has the caps applied (link). `established` says whether the player meets the Established rule (link). The `imported_reliability`, live update, and provenance notes stay whole here. This is the home of the carry rule: when an imported reliability is shown is stated in full here only. Text that only repeats Established goes.
- Reliability path, Per-match updates, Stability, Backend requirements: unchanged, except that a link to the cap points at Reliability caps.

Definitions stated twice today (Network connectivity, and `NetworkConnectivity` fields) are the same rule. Merge clause by clause, so the kept one has every clause of both: the fringe is "every player outside the pool who is in contact with it and whose own contacts are all in the pool or in contact with it", and outside_days counts the distinct contact dates between the pool and its outside players.

### 2. Split every other line over 1,000 characters

Break it at sentence or clause boundaries, into shorter paragraphs where it is prose and into a list where it lists things. Keep the words: outside step 1, only list markers, punctuation, capitals, conjunctions that a list replaces, repeated subjects, and short lead-in lines may differ. Do not improve wording in passing. Do not add backticks.

- `EvaluationError` (Errors): nested items by function. Keep each statement of order ("before any prediction work", "first", "then", "after its type and finiteness checks").
- `from_snapshot` checks: lists by snapshot part. The text promises no order between them, so the lead-in must not add one. Keep "Raises SnapshotError naming the first bad value".
- `allowed_game_formats` in Config validation: a numbered list for the passes, since their order is promised. Check it against `_store_game_formats` and `__post_init__`.
- External seeds: what it refuses, what a doubles seed refreshes, and what stays fixed are separate paragraphs or lists. A pronoun ("it", "those", "this") must still point at the same thing after a split; repeat the noun when it would not.

### 3. Corrections

Each is checked against the code. Nothing else changes in meaning.

1. Config validation says `==` on a built config never raises. `Config.__eq__` gives way to the other object's own `__eq__`. New text: "fingerprint() and hash() never raise, and neither does == between two built configs that are each exactly a Config. With any other object, a Config subclass included, that object's own `__eq__` can raise." (A `Config` subclass can override `__eq__`, and Python calls the subclass's one first.)
2. "established ... lapses with inactivity unless the connectivity cap is set and connectivity changes" (twice). With a threshold of 0 and the minimum met it never lapses, so: "can lapse".
3. "The [connectivity] cap changes the displayed reliability only." It also decides `established` (as the same paragraph says) and what `imported_reliability` is compared with. So the text says "labels only".
4. Imported reliability is shown "until OPEN-earned reliability ... exceeds it or the carry limits in Config are reached". `_imported_reliability` shows it only while it is higher, comparing values rounded to 1 place, so an equal value ends it. An import exactly `import_reliability_max_age_days` old is still shown, so reaching that limit does not end it, while reaching `import_reliability_carry_matches` does. "Until" is wrong too: it comes back when OPEN-earned reliability falls below it again. The match limit reads the stored `matches_played` whatever the reference date is, and only a state that itself holds an imported reliability can show one, which a category state derived from overall doubles does not. The full rule is now stated once, in `PlayerSummary` fields, with the exact edge of each limit, and Imported ratings and reliability display links to it.
5. Snapshot schema says that the `RatingEngine.from_snapshot` section lists every check. Each check in `_snapshot.py` was compared with that section, and these were missing or not stated in full. They are now in its list:
   - `replay_info`: `as_of` equals `calculated_as_of`, and `matches_counted` is no more than `matches_considered`.
   - Self-reported log: `rating_format` is a `RatingFormat` value, no team repeats a player, each entry has at least one date, and no matchup repeats.
   - Every str, dict keys included, is exactly a str. The text said so only for some of them.
   - `snapshot_version` is exactly an int.
   - Dates name a real date, and the text says which can be null.
   - Numbers and counts are never a bool, numbers are finite, and an imported reliability can be null.
6. The default reference date is "the later of the last replay date and the player's last match" (Reference dates), or "the player's last_played" (Player summaries and `PlayerSummary` fields). `_state_at` reads `last_played` of the state in the requested format, so a singles match does not move the default date of a doubles summary. A counted match in which the player was frozen does not set it either. New text: "the player's last_played in the format", and a player with a later one, from live matches since, is measured at that date.

A further wrong statement found on the way is checked against the code, fixed, and added here.

## Risks

- A clause lost in a merge or a split. The ledger has one row for each sentence that was removed, moved, split, or reworded, and two reviewers who did not write the change check it both ways. A script compares the words of each section before and after, so a change outside the ledger shows.
- A list that implies an order the code does not have, or drops one it does.
- A pronoun or an "above" or "below" that points elsewhere after a move.
- A link to a moved rule. All anchors are checked.

Not done: rewriting sections that are short enough, removing other repeated text (such as the reference date rule), and a test that limits paragraph length. The issue asks for none of them.

## Proof

- A script lists every line over 1,000 characters: 25 before, none after.
- A script resolves every link and anchor in the README, `docs/*.md`, `PARAMETERS.md`, and `CHANGELOG.md` to this repository's files, and lists the headings before and after: only `### Reliability caps` is new.
- `git diff --stat origin/main -- src tests` is empty.
- The full gate passes.
- The ledger, in short form, is in the pull request.

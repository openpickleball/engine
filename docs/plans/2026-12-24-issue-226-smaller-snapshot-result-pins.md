# Plan: Shrink the pinned snapshot table (issue #226)

Risk tier: Low. Only tests and this plan change. Nothing under `src/` changes, and mutants run before and after show whether a check lost its test.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code.

## Acceptance criteria

From the issue:

- No case holds a full message twice, and the snapshot part is under 500 lines.
- Every mutant of the named functions that the suite catches today is still caught.
- The documented order of the snapshot checks still has a test for each adjacent pair.

The second criterion is narrowed in one way. The old table pinned every message word for word, so it also caught a changed word anywhere in a message. The new file pins a fragment of each message, enough to name the check and, for most, the place. A mutant that changes only the text outside the fragments is no longer caught. The issue asks for this (a break and a message fragment, not a whole message), and the stability promise does not cover message text.

Also:

- The live record, evaluation, validation, and summary parts keep every case and every expected value.
- Each pair is shown to fail both checks: each of its two breaks, applied alone, gives its own error.
- Files that name the moved tests stay right.

## Measured on main (183ac5d)

- `tests/test_refactor_parity_143.py`: 5,333 lines, 645 tests, about 6.5 s in one process. The suite: 8,406 tests, 13.8 s with 20 workers, 85 s in one process.
- 150 mutants of `_check_resumable`, `_check_resumable_dates`, `_check_rejection_key`, `_snap_seed_sensitive_rejections`, `_names_category_match`, and `_baseline_date`, plus one unchanged control. 118 change one condition, call, or loop. 32 swap the order of two checks, two of them in `_read_snapshot` and one in `_snap_object`, whose order the table also pins. The whole suite ran on each, with `PYTHONHASHSEED=0`.
- 240 mutants (151 to 390) were added to the set after review. 14 are swaps for neighbors that the first pair lists missed. The others make a loop or a check skip some items, weaken a set check, or run a check under only some configs. The set is then 390 mutants and one control, 46 of them swaps. The counts below are of the first 150. The pull request gives the before and after results of the others.
- These added mutants change nothing either:
  - 169 to 171 and 175 to 177, on the two loops over the log: a late log date is always reported at a state first, as below;
  - 329, which skips singles in `_names_category_match`: singles is not a category of doubles, so the loop skips it anyway;
  - 345 and 348, which run the last two checks of a processed key only with `category_feeds_parent`: without it the check before them has already failed.
- The suite catches 125 of the 150. 19 of them are caught by the snapshot table alone: 16 swaps, both `opponents` entries of the two date passes, and the opponents test of `_names_category_match`.
- 25 are caught by nothing. Eight cannot change an outcome, or another check rejects the same input:
  - the self-reported log date after `calculated_as_of`: `_check_log_players` needs a named player whose own state has a date at least as late, and that state fails first;
  - each operand of `as_of is None or info is None`: `_snap_replay_info` allows one to be null only with the other;
  - `state.last_played is None` on a played state: `_check_state_invariants` rejects it;
  - `matches_played == 0` in `_names_category_match`: an unplayed state has no partners;
  - the sort of candidate partners there: the function only says whether one fits;
  - `parent is None` in `_baseline_date`: no state is stored under None, so the result is None either way;
  - the processed branch and the reserved branch swapped: no id is in both.
- The other 17 are cheap to cover, and the new file covers them (see Proof).

## Design

`tests/test_refactor_parity_143.py` goes away. Its parts move to files named after what they protect:

- `tests/pinned_ledger.py`: the shared synthetic ledger, seeds, configs, digests, and `outcome_of`, imported as `helpers.py` is. Names that other files import get public names (`outcome_of`, `digest_of`, `snapshot_digest`, `seeds_for`, `replay_pinned`), which differ from the local variables the moved tests already use.
- `tests/test_match_check_order.py`: `VALIDATE_CASES`, `VALIDATE_EXPECTED`, and their test.
- `tests/test_live_record_results.py`: `RECORD_EXPECTED` and its test.
- `tests/test_evaluation_results.py`: `EVALUATION_EXPECTED` and its test.
- `tests/test_player_summary_results.py`: `SUMMARY_EXPECTED`, `SUMMARY_ARGUMENTS_EXPECTED`, and their tests.
- `tests/test_snapshot_check_order.py`: new, in place of `SNAPSHOT_EXPECTED`.

Test function names, case names, and expected values of the moved parts do not change. Each docstring keeps the part of the old one that is about it: what the pins depend on, and why they were pinned again.

The new snapshot file has a small ledger of its own, written by hand, so each edit names a player and a match. It does not use `tests/pinned_ledger.py`. Each break is a name, an edit that breaks one check of a good snapshot, and a fragment of that check's message. The breaks of a rejection entry are built once for each of the three entries. A list of short chains, each in the order of the code, gives the pairs: each two neighbors in a chain, first the one whose check must win. For each pair the test checks:

- each break alone raises `SnapshotError` with its own fragment, so the combined input really fails both checks;
- both breaks together raise the first one's fragment and not the second's, whichever edit is applied first, from `RatingEngine.from_snapshot` and from `replay(..., from_snapshot=...)`.

An edit that fails to apply is an error, not a skip. The good snapshot itself must load and resume, which one test checks.

Each check is also tested on a later item of each loop around it. One fault at a time is put at the first, a middle, or the last player, at each of one player's three states (ann's), at the first, a middle, or the last contact, in each of three rejection entries, and at different places in an entry's players. So a check that skips some of these items fails a test. Each break is also tested alone under every config where it fails its check: the default, `reject_content_duplicates`, that with a partner gap rule, and the first and last of these without `category_feeds_parent`.

The rule for the pairs: each check is paired with every check that can come next. That is both checks when the next value can fail in two ways, and, at the end of a loop body, the first check of the next iteration (state, player, or rejection entry). A check that ends the read of an entry is followed by the next entry's first check. A loop that runs zero times, or a block that is skipped, adds no pair of its own, since the pairs through it already fix the order of the checks on either side.

Pairs, in the order of the code. "Other player" and "other entry" mean the loser sits later in the snapshot order, or earlier where the test must show that a whole pass comes first.

`_read_snapshot`: a reserved id fault before a rejection entry fault, and before rejections that are not an object; a rejection entry fault before a resumable date fault; rejections that are not an object, or an entry's `ledger_player_ids` fault, before a null `calculated_as_of`.

`_check_resumable_dates`:

1. played player missing from `ledger_player_ids`, then that player's `initial_source_date`
2. `initial_source_date`, then `last_played`
3. `last_played`, then `rd_as_of`
4. `rd_as_of`, then `inherited_live_updates` (one derived category state)
5. `inherited_live_updates`, then a partner date (the same state)
6. a partner date, then an opponent date
7. an earlier player's state date, then a later player's missing `ledger_player_ids` entry
8. the opponent date of a player's last state, then the next player's missing `ledger_player_ids` entry; also from an earlier state of a player further back
9. an earlier state's opponent date, then the next state's `initial_source_date` (one player)
10. an earlier state's opponent date, then a later state's `last_played` (one player)

A self-reported log date has no pair: a log date after `calculated_as_of` loads only when a named player's own state has a date at least as late, and that state fails first, so the log break alone can never give its own error. A single case shows that the state is reported, not the log.

`_check_resumable`:

1. a null `calculated_as_of`, then a player missing from `ledger_player_ids`
2. a later player's date after `calculated_as_of`, then an earlier player's `last_played` on `initial_source_date`; also with the opponent date of the last player's last state as the first of the two
3. `last_played` on or before `initial_source_date`, then a partner on or before it
4. a partner, then an opponent, on or before it
5. an opponent on or before it, then the next state's `last_played` (one player), and then a later player's; also from an earlier player's last state to the next player's first one
6. a later player's `last_played` on `initial_source_date`, then an earlier player's `live_updates_since_replay`; also with the last player's opponent as the first of the two
7. `live_updates_since_replay` in a later format of an earlier player, then in an earlier format of a later player
8. `live_updates_since_replay`, of an earlier and of a later player, then `matches_considered`
9. `matches_considered`, then `matches_counted`
10. `matches_counted`, then a processed id with no digest

`_snap_seed_sensitive_rejections` and `_check_rejection_key`:

1. a blank key, then an entry that is not an object (one entry)
2. a blank key, then an entry with a key that is not a str
3. an entry that is not an object, then the next entry's blank key
4. a key that is not a str, then a missing key
5. a missing key, then an unknown key
6. an unknown key, then `rating_format`
7. `rating_format`, then `players` that is not a list
8. `rating_format`, then a blank player id
9. a blank player id, then the player count
10. the player count, then the player order
11. the player order, then a key in neither id set
12. processed key: the format, then `category_feeds_parent`
13. processed key: `category_feeds_parent`, then a player not in `players`
14. processed key: a player not in `players`, then no matching category state
15. the last key check of each branch (no matching category state, a possible duplicate, a key in neither id set), then a player with no dated baseline
16. a possible duplicate, then a player not in `ledger_player_ids`
17. no dated baseline, then a player not in `ledger_player_ids`
18. an earlier entry's `ledger_player_ids` fault, then the next entry's blank key
19. an earlier entry's `ledger_player_ids` fault, then the next entry's `rating_format`

A check that ends the read of a value has no pair with a check of what that value holds, since no input fails both: an entry that is "not an object" has no keys, and `players` that is "not a list" has no blank id. So `rating_format` gets a pair with each of the two `players` checks. The docstring says so.

Neighbors left out:

- The player order, then the first key check of the processed or reserved branch of `_check_rejection_key`, and `players` that is not a list, then any key check. That call is one statement after the players are read, so only a check copied out of the helper could come first.
- A men's or women's doubles state. The ledger has only mixed category states, so a check that skips only a men's or women's doubles state is not tested in this file (mutant 328, which skips women's doubles in `_names_category_match`, is one). `tests/test_category_seed_fuzz.py` catches that mutant.
- Two faults of one check in a loop over ids (contact dates in `_check_resumable_dates`, blank ids, and the named players): both sides are the same check. One fault alone is tested at more than one place, except for a blank id. The loops that sort have single cases below.

Each break names the configs where it fails its check, which is all of them unless it needs the feed, no feed, a possible duplicate in the reserved ids, or no partner gap rule. A pair runs under the first config that its two breaks share. Only a processed key without the feed and an unknown player share none, since without the feed every processed doubles key fails the feed check first. That pair runs without the feed.

Single cases in the same file, for what the pairs cannot show:

- An opponent after `calculated_as_of`, an opponent on `initial_source_date`, and a processed key whose named player has one other named player as a partner and not the other two as opponents, each alone. The test of each break alone covers these.
- A log date after `calculated_as_of`, as above.
- With several faults of one kind, the first in sorted order is named: three states of one player in both passes that sort (with the snapshot's `ratings` in reverse order), two contacts (in reverse order), and several processed ids with no digest. The last depends on the hash seed: a set can give the smallest id first by chance, so the test adds many counted ids with no digest, and as many rejected ids with one, which keeps both counts right.
- A dated state is checked when a state that sorts before it is unplayed (jon) or has no date (ivy). `rating_format` as a list, which cannot be hashed, and a repeated player raise `SnapshotError`. The test of each break alone covers these three.
- An entry of a counted mixed match loads when only one of its four players still has a mixed state, for each of the four, when that player has also partnered the other two. A config with a wide partner gap rule turns off the baseline check here, since two of the four have no date.
- In the other direction, an entry is rejected when only a player it does not name shows the match, and when its match is found but a player has no dated baseline. A singles entry with no dated singles baseline is rejected with a partner gap rule too, since that rule is for doubles. The test of each break alone covers these.

Not chosen:

- Building the pairs from one flat list: the order has branches, passes, and loops over players, so one list would miss the pairs across players and entries. The file uses many short chains.
- Every pair under every config: the order does not depend on the config, and the test of each break alone already covers each config.
- Removing the helpers that `tests/test_refactor_parity.py` repeats: another file, outside this issue.

## Files that change

The files in Design, and this plan. `CLAUDE.md`, `docs/parameters.md`, and the other tests do not name the old file. Two older plans do (issues #221 and #222). They are records and stay as they are. No changelog entry: the package does not change.

## Order of work

1. Move the four parts and the shared module, and show that the values are identical. The old file keeps only the snapshot part.
2. Add `tests/test_snapshot_check_order.py` and delete the old file.
3. Run the gate and the mutants.

## Risks

- A moved pin that changes on the way. A script loads the old file from `origin/main` and the new modules, and compares every case name, expected value, and shared input.
- A break that also trips an earlier check would make a pair prove nothing. The test of each break alone guards that, and the swap mutants confirm it.
- Shared inputs built at import cost time in each worker. The snapshot is replayed once per config and copied for each case.

## Proof

- The gate, on Python 3.11, 3.12, and 3.13.
- The same 150 mutants and the 240 added after review, whole suite on each. All 125 of the 150 caught before must still be caught, and the 17 that can be covered must be caught too.
- The comparison of the moved values.
- Test counts and run times before and after.

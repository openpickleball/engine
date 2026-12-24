# Plan: Make player_summary cheaper after each live match (issue #225)

Risk tier: Low. Only how the contact graph is built changes. No result, signature, `Config` field, fingerprint, or snapshot changes, and unit tests and a comparison with the baseline cover it fully.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code. The implementer uses test-driven development.

## Acceptance criteria

- Every result is bit-identical to `main` at 2f483be (the baseline the issue comment sets), with no tolerance: ratings, RD, reliability, match results, imbalance, predictions, fits, digests, content keys, fingerprints, snapshots, and errors, including which one is raised first.
- The full suite passes on Python 3.11, 3.12, and 3.13.
- A test builds the same state in different contact orders and gets equal connectivity.
- `docs/behavior.md` states that the first summary after a state change measures the whole format, with the cap off too, and tells apps with a large pool to take summaries in a batch.
- A "Changed" changelog entry says that only the speed changes.

## Files that change

- `src/open_engine/_connectivity.py`
- `tests/test_network_connectivity.py`
- `docs/behavior.md`, only "Network connectivity" and "Player summaries" (#222 edits "Prequential predictions" at the same time)
- `CHANGELOG.md`

## Order of work

1. Tests, in `tests/test_network_connectivity.py`. See Proof. They pass before the change too, so there is no failing test to freeze: this is a speed change, not a defect.
2. `_contact_graph`: make the nodes in sorted order. Then, for each node, loop over `contacts.items()` without sorting, keep the checks in their order (self, not a node, before the cutoff), and store the date in both rows only when there is none yet or it is later. The two rows always hold the same date for each other, so one comparison is enough. A comment says why the order cannot matter: each entry ends as the latest date. Drop the unused `_latest` import.
3. `_link_contacts`: loop over the row without sorting it, and skip a pair whose players are already in one pool. A pool is always inside one group, since two players are joined in `network` before they are joined in `pools`, so the skip can come before both. A comment says why the order cannot matter: each group's root is its smallest id, and joining more ids that are already together changes nothing. Whether a pair ties depends on the finished graph only, never on the pools so far.
4. Correct the docstrings of `_link_contacts` and `_network_connectivity`, which say that every loop is sorted.
5. `docs/behavior.md`. The first summary for a format and reference date after a state change measures every player in the format, with the cap off too. Later summaries for the same format and date reuse it. An app with a large pool should record its matches first and then take the summaries together, with one `as_of`: with no `as_of`, players can have different reference dates, and each date is measured on its own. The cost sentence there becomes an upper bound, since tied pairs are now skipped.
6. `CHANGELOG.md`: one entry under "Changed" of `[Unreleased]`.

## Risks

- `CLAUDE.md` bans iteration over unordered dicts on paths that affect ratings. Connectivity changes no rating. It can change a displayed reliability, so the order still must not matter; the comments and the test cover that.
- Skipping a pair before `network.union` would be wrong if a pool could span two groups. It cannot.

Not chosen:

- Clearing only the cache entries of the formats that changed. It gains nothing for a summary in the format just played, the case in the issue, and it would make each of the ten places that change state say which formats it touched. A mistake there gives a stale label.
- Updating the graph in place after each match. It would change the growth rate, but contacts leave the window with the reference date, and it is a new piece of state to keep right.

## Proof

- Contact order: random states of one format, with one-sided, self, stale, repeated, and stateless contacts. Shuffle the order of the players and of each `partners` and `opponents` dict, and compare the whole result, item order included. Check that the cases contain connected players, pools over 1, fringe players, and outside players.
- Pinned definition: compare the result with a direct, slow reading of the definition in the test (every tie from the finished graph, pools and groups as connected components), so a wrong skip fails. It must also fail when "keep the later date" is replaced with "keep the last one seen". The shuffle test cannot catch that: players are read in sorted order, and each one's partners before opponents, so shuffling the dicts does not reorder the dates of one pair.
- Comparison with 2f483be on 2,000 random graphs, live and replayed ledgers, and the evaluation functions, on Python 3.11 and 3.13.
- Instructions and time for one `record` and one `player_summary`, before and after.
- Live drive: covered by the gate and the comparison.

Measured on the default branch: the shuffled states above, 2,000 random graphs at 2f483be, gave equal results in every case (`compare_conn.py`, which asserts it for each graph).

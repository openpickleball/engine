# Plan: Test that snapshots reject dates in other ISO 8601 forms (issue #183)

Risk tier: Low. Seven rows in one existing test table. Nothing that ships changes. Plans within the issue's scope were pre-approved for this run through the launching session's brief, and Low risk needs no approval.

Domain skills: none apply (no Django, UI, API, data, authentication, payments, or email code).

## Acceptance criteria

1. `MALFORMED` in `tests/test_snapshot.py` has the seven rows below, each with the exact field path in its `match` pattern.
2. With the `isoformat()` check removed from `_snap_date`, the new date rows fail. With it in place, every row passes.
3. With the player id check removed from `_snap_log_entry`, the two new team rows fail.
4. No file in `src/` changes, no file in `docs/` changes other than this plan, and there is no changelog entry.
5. `ruff check .`, `ruff format --check .`, `mypy src`, and `pytest -n auto` pass.

## Files that change

- `tests/test_snapshot.py`: seven rows in `MALFORMED`. `test_from_snapshot_rejects_a_malformed_snapshot` already runs every row, so there is no new test function and no new helper.

## Order of work

Add each row next to the row it resembles, exactly as the issue gives it:

- After `"date form"`:
  - `("date basic form", _set("calculated_as_of", "20250630"), r"calculated_as_of must be a date in YYYY-MM-DD form")`
  - `("date week form", _set("calculated_as_of", "2025-W27-1"), r"calculated_as_of must be a date in YYYY-MM-DD form")`
- After `"info as_of"`: `("info as_of basic form", _set_info("as_of", "20250630"), r"replay_info.as_of must be a date")`
- After `"last played"`: `("last played week form", _set_state("last_played", "2025-W10-3"), r"last_played must be a date")`
- After `"log team size"`:
  - `("log team blank id", _set_log("teams", [[""], ["syn-b"]]), r"teams\[0\] must be a team of 1 player id")`
  - `("log team int id", _set_log("teams", [[3], ["syn-b"]]), r"teams\[0\] must be a team of 1 player id")`
- After `"log date"`: `("log date basic form", _set_log("dates", ["20250305"]), r"dates\[0\] must be a date")`

Let `ruff format` wrap the long rows. Then run the mutation checks under "Proof" in a scratch copy, never in the worktree, and run the full gate.

These rows pass as soon as they are added, because the engine already rejects the values. The removed-check runs take the place of a red test.

## Risks

- A row could pass for the wrong reason, on an error from a later check. The `match` patterns prevent that, and the removed-check runs confirm it.

## Proof

- The seven rows cover criterion 1. The removed-check runs cover 2 and 3: copy `src/`, `tests/`, and `pyproject.toml` to a scratch directory, delete one check there, and run `tests/test_snapshot.py` against the copy.
- `git diff --stat origin/main` covers 4, and the gate covers 5.
- No live drive: the gate and the removed-check runs cover the whole change.

Measured on `origin/main` (621c006) by applying each row's change to the file's `snapshot` fixture and calling `RatingEngine.from_snapshot`. Today all seven raise `SnapshotError` with the expected path and message. With both checks removed in a scratch copy:

| Row | Result with the checks removed |
| --- | --- |
| date basic form, date week form, info as_of basic form, last played week form | accepted, no error |
| log date basic form | a different error, that the count of self-reported matches does not add up |
| log team blank id, log team int id | a different error, `teams names '', which is not in players` (and `'3'`) |

So every row fails when its check is gone.

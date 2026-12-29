# Plan: Stop telling apps to label ratings "provisional" (issue #252)

Risk tier: Low. Only prose changes: docs, docstrings, the package description, and the tests that check their wording. No code path, API name, or output changes. The change touches many files, but each module docstring gets the same sentence, and a test covers every file.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code.

## Acceptance criteria

1. `README.md` (the status note, two places), `PARAMETERS.md`, `docs/parameters.md`, and the description in `pyproject.toml` no longer call ratings or outputs provisional. They say in plain words that ratings can change and that the outputs are not OPEN ratings.
2. The README status note says that an app showing OPEN's pilot ratings uses the label "Pilot rating", not "provisional". It reads correctly for someone who uses the engine without OPEN.
3. The safeguards from openpickleball/.github#14 stay in the README: never call the outputs OPEN ratings, show reliability beside each one, and rebuild by a full replay when parameters are retuned.
4. The word stays where it describes a live update between replays (such as `README.md:123`) or names a state or field. No code or API name changes.
5. No other current doc or docstring still gives the old rule: `docs/behavior.md`, `docs/model.md`, and the module docstrings match the README.

Criterion 5 goes past the lines the issue lists. The README and those files state one rule, and the README links to them, so leaving them would publish two rules at once.

## Files that change

- `README.md`, `PARAMETERS.md`, `docs/parameters.md`, `docs/behavior.md` ("Status"), `docs/model.md` (the status note), `pyproject.toml`.
- Module docstrings only: `src/open_engine/__init__.py`, `src/open_engine/engine.py`, and every other `src/open_engine/*.py` that says "ratings are provisional".
- `tests/test_docstrings.py`: the wording checks, and a new check.
- `CHANGELOG.md`, "Unreleased", "Changed".

Not changed: released entries in `CHANGELOG.md`, earlier plans, the sections of `docs/behavior.md` on live updates and provisional states, and `CLAUDE.md`. Its status paragraph and hard rule 3 still state the old rule. The pull request names them for the maintainer to edit.

## Order of work

1. Tests first, in `tests/test_docstrings.py`. In `test_module_docstring_keeps_the_status_label`, replace the two assertions on "provisional" with `"Ratings can change" in text` and `'"Pilot rating"' in text`. Also assert `"An app may show the outputs to players with the safeguards" in text`, so the general rule stays apart from the pilot label. Add a test, parametrized over `README.md`, `PARAMETERS.md`, `pyproject.toml`, `docs/behavior.md`, `docs/model.md`, `docs/parameters.md`, and `SOURCE_MODULES`. It collapses whitespace and asserts that no match of `(ratings|outputs) are provisional|as (a )?provisional rating` (ignoring case) is present. "Ratings recorded live are provisional" does not match and must stay. The docs are not in the sdist but other tests already read them. See the tests fail.
2. README status note, first paragraph:
   > **Project status:** This engine is the reference implementation of the OPEN rating method. Its outputs are not OPEN ratings, and they can change. An app may show them to players if it never calls them OPEN ratings, shows reliability beside each one, and rebuilds them by full replay when parameters are retuned ([safeguards](https://github.com/openpickleball/.github/issues/14)). An app that shows the pilot ratings OPEN serves labels each one "Pilot rating", not "provisional". OPEN is in early development. No official OPEN rating is live. Pilot ratings are unofficial and can change.

   Third paragraph: "Ratings are provisional." becomes "Ratings can change." The rest stays.
3. `docs/behavior.md`, "Status": the same rule in the first paragraph, and "Ratings can change." in the third.
4. `PARAMETERS.md`, `docs/parameters.md`, `docs/model.md`: "Ratings can change: parameters are retuned on a published schedule (link)." Then the pool facts each one has now, as their own sentence, with every link kept.
5. `pyproject.toml`: `(reference implementation; outputs can change and are not OPEN ratings)`.
6. Docstrings. The shared sentence becomes "Reference implementation: outputs are not OPEN ratings, and ratings can change (see "Status" in docs/behavior.md)." `engine.py` and `__init__.py` get the rule in short, with the label "Pilot rating" for the pilot ratings OPEN serves. `engine.py` states the two rules separately: "An app may show the outputs to players with the safeguards in docs/behavior.md, "Status". An app that shows the pilot ratings OPEN serves labels each one "Pilot rating"." Keep its docstring within 40 lines. To make room, its last paragraph drops the clause that says which linked page "docs/behavior.md" means, since the link ends in that path.
7. Changelog entry with "(issue #252)". It says that PyPI shows the new description and README from the next release, and that no code, API name, or output changes.

## Risks

- Removing the word where it is technical. The new test's pattern is narrow, and the diff must leave every such use.
- A docstring edit that changes code. Compare the syntax tree of each module, without docstrings, against `origin/main`.
- Dropping a safeguard. Criterion 3 lists them.

## Proof

- Criteria 1 and 5: the new test. Criterion 2 and 3: read the README, and `tests/test_docstrings.py` for the module docstring.
- Criterion 4: the syntax tree comparison, `tests/api_surface.txt` unchanged, and `README.md`'s live update sentence unchanged.
- The full gate, then a build: `twine check --strict` passes and the wheel's `METADATA` shows the new Summary and README.
- Measured on `origin/main` (fe0ef13), for the "phrase absent" test: a search for `\bprovisional\b` finds the phrases in all six docs and in every module docstring in `src/open_engine/` except `_version.py`, so the test fails there before the change.

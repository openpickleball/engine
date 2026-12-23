# Plan: Test that every docs section named in a docstring or README link exists (issue #184)

Risk tier: Low. One new test file. No change to `src/`, the other docs, `README.md`, or the package.

Plan approval: pre-approved by Brad for this run, for Medium and High plans that stay within the issue. This plan is Low, so it needs none.

Domain skills: none apply. No framework, UI, API, data, authentication, payments, or email code is touched.

## Acceptance criteria

- `tests/test_doc_references.py` exists and checks every quoted section name in `src/open_engine/*.py` and every docs anchor link in `README.md`.
- A reference that wraps across lines is checked.
- Renaming a referenced heading makes the test fail with a message that names the file and the missing section or anchor.
- The test passes on the current docs with no changes to `src/`, `docs/` (other than this plan), or `README.md`, and no CHANGELOG entry is added.
- `ruff check .`, `ruff format --check .`, `mypy src`, and `pytest -n auto` pass.
- The test also passes on the trees of `issue-48-carry-over-and-caps` and `issue-188-signed-release-provenance`.

## Files that change

- `tests/test_doc_references.py` (new)

## Design

The issue lists three reference forms, all with the path first. The source uses more, and "every quoted section name" includes them, so the test reads these too:

- Name first: `"Status" in docs/behavior.md` (in nearly every module docstring), `"Likely duplicates" in docs/behavior.md`. The path may have an opening backtick.
- Several names after one path: `docs/behavior.md, "Player summaries", "Established", and "Network connectivity"`, and `"Recording a match" and "Match ids, rejections, and resubmission"`. Names are joined by a comma, `and`, or both. Every name is checked.
- References in comments, which can wrap with a `#` at the start of the next line. Strip a leading `#` marker from each line before collapsing whitespace.

A quoted name with no docs path next to it (such as `that "Status" lists` in `__init__.py`) is out of scope: nothing says which file it is in.

Helpers, all private and typed:

- `_headings(path, max_level=6)`: the heading texts of a Markdown file, backticks removed, skipping fenced code blocks, where a `#` line is a shell or Python comment. Section names use `max_level=3`, as the issue says. Anchors use every heading.
- `_section_references(text)`: `(doc file name, section)` pairs from source text, in all the forms above.
- `_anchor(heading)`: the GitHub anchor: lowercase, drop backticks and every character that is not a letter, digit, space, `-`, or `_`, then spaces to `-`.

Tests:

1. `test_section_names_in_source_exist`: collects every broken reference as a string that names the source file, the docs file, and the section, and asserts the list is empty. A reference to a docs file that does not exist is broken, not a crash. It also asserts that at least one reference was found, so a pattern that stops matching cannot pass.
2. `test_readme_anchor_links_exist`: the same for `https://github.com/openpickleball/engine/blob/main/docs/<name>.md#<anchor>` links and in-page `(#<anchor>)` links, with at least one of each found.
3. `test_anchor`: parametrized, the two pairs in the issue.
4. `test_section_references_forms`: parametrized over short invented text, one case per form, including a name that wraps in a docstring and one that wraps in a `#` comment. This freezes the coverage that a pass on the current docs does not show.

Use `Path(__file__).resolve().parents[1]`. Do not scan `tests/`. Do not change `pyproject.toml`.

## Order of work

1. Write the test file and commit it.
2. Prove it catches broken references (below), in scratch copies, not in the worktree.
3. Run the gate.

## Risks

- A pattern that silently misses a form. Test 4 and the nonempty checks cover this. The mutation runs confirm it.
- The two unmerged branches change docs. Checked under Proof.
- Duplicate headings get a `-1` suffix on GitHub, which `_anchor` does not model. No docs file has a duplicate heading, and a link to one would fail loudly.

## Proof

Mutation runs, each in a scratch copy of the tree, must fail and name the file and the target:

- `## Late live matches` to `## Late matches` in `docs/behavior.md`: names `README.md` and `late-live-matches`.
- `## Config validation` renamed: names `_config.py` and `Config validation` (and the README link).
- `## Network connectivity` renamed: names `_model.py`, where it is the last name in a list.
- `## Status` renamed: names the module docstrings that use the name-first form.
- `## Known limitations` renamed in `README.md`: names the in-page link.

(Heading levels above are illustrative: rename the heading whatever its level.)

Measured on the default branch at 6a733a8 with a throwaway script using these patterns: every reference in `src/` and every README anchor resolves. The same script finds no broken reference in the trees of `issue-48-carry-over-and-caps` (5cdf604) and `issue-188-signed-release-provenance` (90f2b44). Repeat with the finished test on an exported copy of each tree.

No live drive: the automated gate and the mutation runs fully cover a test-only change.

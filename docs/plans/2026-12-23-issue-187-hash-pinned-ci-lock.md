# Plan: Install CI dependencies from a hash-pinned lock (issue #187)

Risk tier: Medium. The change is CI and developer tooling only, and the pull request's own CI run exercises it, but the release gate runs the same workflow and no unit test covers it. The plan was pre-approved for this run through the launching session's brief, as long as it stays within the issue.

Domain skills: none apply (no Django, UI, API, data, authentication, payments, or email code).

## Acceptance criteria

1. No `pip install` in a workflow without hashes. (The `package` job and the release build already use `--require-hashes`, and then install only the wheel they built, with `--no-index --no-deps`.)
2. A pull request that changes the dependencies in `pyproject.toml` without updating `uv.lock` fails CI.
3. The lock resolves and installs on 3.11, 3.12, and 3.13, and a release's version bump does not make it stale.
4. Dependabot updates the lock.
5. The contributing docs say how to update the lock.
6. The job names `test (3.11)`, `test (3.12)`, and `test (3.13)` stay, and `release.yml` can still call `test.yml`.
7. The next Scorecard run shows Pinned-Dependencies 10. This can be confirmed only after merge.

## Files that change

- `.gitignore`: stop ignoring `/uv.lock`.
- `pyproject.toml`: a `build` dependency group with `hatchling>=1.33.0` (the floor in `[build-system]`) and `editables`. A dependency group is not published in the package's metadata. The `dev` extra and every published range stay as they are.
- `uv.lock`: new, from `uv lock`.
- `tests/test_build_requirements.py`: new. It checks that every `[build-system]` requirement appears unchanged in the `build` group.
- `.github/workflows/test.yml`: the `lint` and `test` jobs. The `package` job does not change.
- `.github/dependabot.yml`: the `/` entry moves from `pip` to `uv`.
- `README.md`: "Setup and tests" says how to install from the lock and update it.

## Order of work

1. Edit `pyproject.toml` and `.gitignore`, run `uv lock`, and commit them with the lock.
2. In `lint` and `test`, keep `actions/setup-python`, without its pip cache, and add `astral-sh/setup-uv` pinned to `36300bab3f61b84e19f32b6bd26b7897f3c7e951` (v10.4.2). Give it an exact uv `version` for which that release bundles a checksum, `require-checksums: true`, `python-version` set to the job's Python, and `enable-cache: false`. Set `UV_PYTHON_DOWNLOADS: never`, so uv uses the Python that `setup-python` installed.
3. Install with `uv sync --locked --extra dev --group build --no-build-isolation-package openpickleball-engine`. Without the last two options, uv builds the editable install in an isolated environment and fetches the newest `hatchling` for it, outside the lock. With a stale lock and an empty cache, as in CI, this command fails while it builds the package's metadata, and the error names a missing `hatchling`, not the lock. A comment in the workflow and the README say so.
4. Run each tool with `uv run --no-sync`, so no step can change the environment after the install. The tools and their arguments stay the same.
5. Change Dependabot's `/` entry to `uv`, with `allow: dependency-type: all`, so packages that only other packages need are updated too. The `pip` updater changes `pyproject.toml` alone, which criterion 2 would now fail.
6. Update the README.

## Risks

- The release gate: `release.yml` calls `test.yml` with `contents: read`, which is all these steps need. `--locked` would block a release if a version bump made the lock stale. The version is dynamic and the lock does not record it, so it does not.
- A cache could carry files from one run to the release gate, so caching is off. The install takes seconds.
- Dependabot does not update the uv `version` in the workflow. It is changed by hand.
- Not done: no `CHANGELOG.md` entry, since nothing the package ships changes. No `CLAUDE.md` edit, since its commands stay true and the issue allows the contributing docs instead. No test that parses the workflows, since Scorecard checks them. `--locked` checks the lock, except for `[build-system]`, which `uv.lock` does not record. The new test covers that gap.

## Proof

- Criterion 1: `grep -rn "pip install" .github/workflows`.
- Criterion 2: raise a range in a scratch copy of `pyproject.toml` and run the CI install command. It must exit nonzero. Raise the `hatchling` floor in `[build-system]` alone and run `tests/test_build_requirements.py`. It must fail, and pass again once the file is restored.
- Criterion 3: run the CI install command on each Python version, then the test suite. Change `__version__` in a scratch copy and run `uv lock --check`. It must pass.
- Criteria 4 and 5: read the files. The first Dependabot run after merge confirms 4.
- Criterion 6: the pull request's checks, and `actionlint` on both workflows.
- Live drive: the pull request's CI run.

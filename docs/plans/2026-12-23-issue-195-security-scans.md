# Plan: Add pip-audit, gitleaks, and ruff security rules (issue #195)

Risk tier: High. The change is security tooling with a scheduled job, and its worst defect is a check that passes without checking anything. No engine code or rating changes.

Approval: pre-approved by Brad for this run (Medium and High plans that stay within the issue and its context).

Domain skills: none apply (no Django, API, UI, data, authentication, payments, or email code). The implementer uses test-driven development.

CodeQL `extended` is already done (ticked in the issue), so it is not part of this plan.

## Acceptance criteria

1. `ruff check .` passes with `S` selected. `S101` and `S311` are ignored for `tests/**` only, each with a comment that says why. Every other finding is fixed or has its own `# noqa: S###` with a reason. `src/`, `scripts/`, and `examples/` have no ignore in the configuration, so the uses of `random` that `S311` knows, such as `random.random()` and `random.Random()`, are still reported in engine code. `S311` misses others, such as `random.shuffle()` and `random.gauss()`, so it does not prove that engine code is deterministic.
2. CI fails on a known vulnerability in a locked dependency that is not in `.github/pip-audit-exceptions.toml`. Locked means every package in `uv.lock` (whatever its platform or Python marker) and in `.github/requirements/release.txt`.
3. An exception needs an id, a package, a reason, and an expiry date. It covers its own package only, and the audit fails once the date has passed.
4. A `gitleaks` job scans the changes in the full history on every pull request and every push to `main`, and fails when it could not scan all of it. Making it a required check is a ruleset change that Brad makes: this run may not. The check name to add is `gitleaks`.
5. The required check names (`sign-off`, `test (3.11)`, `test (3.12)`, `test (3.13)`, `pull-request / check`) and the release path do not change.

## Design

**Separate workflows.** `audit.yml` and `secrets.yml`, not new jobs in `test.yml`. `release.yml` calls `test.yml` as its gate, so a job there would let an advisory published overnight, or an outage of the advisory service, stop a release of a package that has no runtime dependencies. Both checks still run on the push to `main` that a release tag points at. `test.yml` and `release.yml` do not change.

**pip-audit.** It comes from a new `audit` dependency group, locked in `uv.lock`. It is a group and not part of the `dev` extra, because the extra is published in the package's metadata. The job installs that group alone with `uv sync --locked --only-group audit --no-build`.

`scripts/audit_dependencies.py`, adapted from the backend's script of the same name (same organization, same license):

- It reads the pins from `uv.lock` and `release.txt` itself instead of using `uv export`. An exported file keeps environment markers, and pip-audit skips each line whose marker does not match the machine it runs on, so Windows-only and Python 3.11-only packages would go unchecked without a word.
- It writes plain `name==version` lines, and runs pip-audit with `--no-deps --disable-pip --strict`, the `osv` service, and JSON output. pip-audit refuses one name at two versions, even across files, and the two locks do hold different versions of some packages. So the script groups the pins into batches with no repeated name, and runs pip-audit once per batch.
- It refuses what it cannot audit: a package in `uv.lock` whose source is not PyPI (the project itself, `editable = "."`, is the one exception), and a line in `release.txt` that is not a pin, a hash, a comment, or blank. It fails when either lock gives no pins.
- It fails when a pin it asked about is missing from pip-audit's report, or was skipped, or pip-audit gave no report or an exit status other than 0 or 1.
- Exceptions are applied by the script, per package, by id or alias, not with `--ignore-vuln`, which would hide an advisory in every package. An exception for a package neither lock holds fails, so stale entries are removed.

**gitleaks.** It is a Go binary, so it cannot come from `uv.lock`. The job downloads release 8.30.1 (the latest) and checks it against a sha256 written in the workflow: `551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb` for `gitleaks_8.30.1_linux_x64.tar.gz`, which matches the release's checksums file and GitHub's asset digest. That is as strong as a SHA-pinned action, and unlike the official action it needs no license key for an organization.

`scripts/scan_secrets.sh` and `scripts/check_scan_secrets.sh` are ported from the backend, with their issue references written as `openpickleball/backend#N`. The first scans the changes in one revision's whole history, redacts findings, and fails when the scan was incomplete (gitleaks itself exits 0 when its `git log` fails). The second proves that on throwaway repositories, and runs in the job before the real scan.

The first script differs from the backend's in three ways. `git log -p` can leave content out while the scan still passes, so the script passes options that make it show the root commit, files git treats as binary or that a `.gitattributes` marks as such, and renamed files in full. It also ignores the user's and the system's git configuration, and replacement objects. And it prints the entries of a `.gitleaksignore` before the scan, so the log shows which findings were accepted. That file stays supported as the reviewed list of false positives, but none is added, since there are no findings to list.

gitleaks matches the text of the changes and the paths of the changed files, so the scan finds no key in a commit message, an author name, or a tag. It also finds none in a file that git stores as UTF-16, and none under the paths gitleaks skips by default, such as images and lock files like `poetry.lock`.

**ruff.** Add `S` to `select`, and `[tool.ruff.lint.per-file-ignores]` with `"tests/**" = ["S101", "S311"]`. Outside those rules there are 11 findings, all in tests: `S301` (6, pickle round trips of objects or fixed bytes the test made), `S603` (4, subprocess calls with a fixed command), and `S102` (1, the README examples test). Each gets `# noqa: S### - reason` on its line.

## Files that change

- `pyproject.toml`: the `audit` group; ruff `S`, and the two per-file ignores.
- `uv.lock`: from `uv lock` (uv 0.13.12, the version CI uses). Only additions: no locked version moves.
- `scripts/audit_dependencies.py`, `tests/test_audit_dependencies.py`: new.
- `.github/pip-audit-exceptions.toml`: new. A header comment that explains the format, and no entries.
- `scripts/scan_secrets.sh`, `scripts/check_scan_secrets.sh`: new.
- `.github/workflows/audit.yml`: pull requests, pushes to `main`, weekly, and by hand. Job name `audit`. Set up like the `lint` job (same pinned actions, `persist-credentials: false`, `UV_PYTHON_DOWNLOADS: never`), `contents: read`, a timeout.
- `.github/workflows/secrets.yml`: pull requests, pushes to `main`, and by hand. Job name `gitleaks`, `fetch-depth: 0`, `contents: read`, a timeout.
- The test files with the 11 findings.
- `README.md` (development section), `docs/releasing.md` (the gate does not run these two), `CLAUDE.md` (facts this change makes stale: the ruff rule list, scripts, CI workflows): in the docs step.

No changelog entry: nothing in the package's behavior, public API, or `Config` changes.

## Order of work

1. ruff `S`: turn it on, see the findings, add the noqa comments.
2. The `audit` group and `uv.lock`.
3. `audit_dependencies.py`, tests first, then `audit.yml` and the exceptions file.
4. The two shell scripts and `secrets.yml`.

## Risks

- A check that passes without checking. Covered by the report completeness check, the refusals above, and `check_scan_secrets.sh`.
- The tests must not use the network, and must pass from an unpacked sdist, which has no `.github/`. So they use text and temporary files, never the real exceptions file or `release.txt`. The audit job itself reads the real ones.
- A new advisory can turn `audit` red on an unrelated pull request. That is what the exceptions file is for. `audit` is not proposed as a required check.
- Python 3.11 syntax and standard library only (`tomllib` is in 3.11).

## Not done

- No ruleset or settings change.
- No check of each file URL in `uv.lock`, which the backend has. The issue does not ask for it.

## Proof

- Criterion 1: `ruff check .`; `ruff check src scripts examples --select S311` on a scratch file under `src/` that calls `random.random()` still reports it.
- Criteria 2 and 3: `tests/test_audit_dependencies.py` covers each rule for exceptions (missing key, unknown key, wrong type, expired, expires today still valid, duplicate, unknown package), pins from both locks, markers not dropping a package, batches, refusals, alias matching, an exception not covering another package, a missing or skipped pin, and the exit status of `main` with pip-audit replaced by a stub.
- Criterion 4: `check_scan_secrets.sh` passes on every case, including a key behind a `.gitattributes`, a NUL byte, a rename from a path gitleaks skips, a git configuration that leaves out the root commit, and a replaced commit.
- Live drive: the real audit passes on the real locks. With a scratch copy of the repository whose lock holds a known vulnerable version (`jinja2` 2.10), it exits 1 and names the advisory; with a matching exception it passes; with an expired one it fails. The real gitleaks scan passes on this history and fails on a scratch clone with a made-up key. Break the detection both ways, not only the passing path.
- Criterion 5: `git diff origin/main -- .github/workflows/test.yml .github/workflows/release.yml` is empty.

Measured on `main` at f81dda2:

- `ruff check . --select S --ignore S101,S311`: the 11 findings above. `ruff check src scripts examples --select S`: none.
- gitleaks 8.30.1 with the backend's `scan_secrets.sh` on `HEAD`: 343 commits scanned, no leaks.
- The backend's script exits 0 on each of the five hidden keys named under criterion 4 in Proof. With the added options it exits 1.
- pip-audit 2.10.1 (osv) on the 53 pins of `uv.lock` and the 34 pins of `release.txt`: no known vulnerabilities. Eleven packages differ in version between the two locks.
- pip-audit with `jinja2==2.10` and `jinja2==3.1.6`, in one file or in two: exits 1 with "has duplicate requirements".
- pip-audit on a package that does not exist: exits 0 with no vulnerabilities. So a package from outside PyPI would pass, which is why the script refuses one.
- Adding the group and running `uv lock`: 18 packages added, none changed. `uv sync --locked --only-group audit --no-build` works with an empty cache.

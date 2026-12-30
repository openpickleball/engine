# Plan: Call the shared secret scan (issue #257)

Risk tier: Medium. The change replaces a security check, whose worst defect is a scan that passes without reading the whole history. No package code changes.

Approval: Brad chose option 1 of the issue (call the shared workflow) and approved this plan on 2026-12-30.

Domain skills: none apply (no Django, API, UI, data, authentication, payments, or email code).

## Acceptance criteria

1. The secret scan fails when `git log` stops early without an error message.
2. The check that runs before the real scan covers this case.
3. If the status check's name changes, the rules that require it are updated.

Criterion 3 needs no change: the ruleset on `main` requires `sign-off`, `test (3.11)`, `test (3.12)`, `test (3.13)`, and `pull-request / check` (read on 2026-12-30). It does not require `gitleaks`. The new name is `secrets / gitleaks`.

## Design

The reusable `secrets` workflow of openpickleball/.github, released as v1.1.0, holds the fixed scan and its check, including the "git log that stops early" case. This repository calls it and keeps no copy. The call is pinned to the release's commit, `fd1961975359c6d320ad9565435f6b76e6bc49ca`, with the version in a comment, as `pull-request.yml` does. Dependabot's `github-actions` updates keep it current.

## Files that change

- `.github/workflows/secrets.yml`: the `gitleaks` job becomes a `secrets` job that calls the shared workflow. The triggers (`pull_request`, `push` to `main`, `workflow_dispatch`) and `contents: read` stay. The header comment says what runs, where the limits of the scan are written, that a real secret is rotated, that the status check is `secrets / gitleaks`, and why this is not a job in `test.yml`.
- `scripts/scan_secrets.sh`, `scripts/check_scan_secrets.sh`: deleted.
- `CLAUDE.md`: the bullet for the two scripts goes. The sentence on CI workflows names the `secrets / gitleaks` check and its source.

`docs/plans/2026-12-23-issue-195-security-scans.md` records past work and stays as it is. `README.md` and `docs/releasing.md` stay true. `CHANGELOG.md` gets no entry: nothing in behavior, the public API, or `Config` changes.

## Order of work

1. Prove the defect and the fix on throwaway repositories (see Proof).
2. Change the workflow and delete the scripts in one commit, with the `CLAUDE.md` edit.
3. Run the gate.

## Risks

- The shared workflow uses `$/actions/secret-scan`, which must resolve to openpickleball/.github at the pinned commit, not to this repository. The pull request's own run proves it.
- The pinned commit is wrong. Compare it with what the `v1.1.0` tag resolves to.
- The job reads only part of the history. The run's log must show a commit count that matches the history of the checked-out commit. gitleaks counts only commits whose log shows a change, so the count leaves out empty commits and merges that changed nothing by hand. On 2026-12-30 it was 376 at the plan's commit, `4a809f1`: 404 commits, less 27 merges and one empty commit.

## Proof

- Criterion 1: with a `git` stand-in that cuts `git log` to two commits, prints nothing, and exits 137, the script on `main` exits 0 and the v1.1.0 script exits 3. Without the stand-in both exit 1. This uses a made-up key in a throwaway repository.
- Criterion 2: v1.1.0's `check_scan_secrets.sh` passes, and its output names the "git log that stops early" case. The pull request's run shows the same.
- Criterion 3: the ruleset's required checks, read from the GitHub API.
- No new pytest test: the behavior lives in the shared repository, whose checks cover it.

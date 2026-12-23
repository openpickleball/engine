# Plan: Attach signed provenance to every GitHub release (issue #188)

Risk tier: High. The change grants write permissions in the release workflow and makes a security claim that people outside the project rely on. Its worst defects are a release that says it is signed but does not verify, and one that cannot be corrected because releases are immutable. No engine code or rating changes.

Approval: pre-approved by Brad for this run (Medium and High plans that stay within the issue and its context). Brad chose `actions/attest-build-provenance`, pinned by SHA (comment on the issue).

Domain skills: none apply (no Django, API, UI, data, authentication, payments, or email code). The implementer uses test-driven development.

## Acceptance criteria

1. Every `v*` tag that reaches PyPI gets a GitHub release, created by `release.yml` from the same `dist` artifact that went to PyPI. Its assets are exactly the wheel, the sdist, and one Sigstore bundle for each, named `<asset>.sigstore.json`.
2. Only the new job has `contents: write` and `attestations: write`. `id-token: write` is held by it and the two publish jobs, and by no other job. Every action is pinned by SHA with the version in a comment.
3. The workflow works with immutable releases on: every asset is attached before the release is published, and nothing is added after.
4. The workflow runs the documented verification on both files before it creates the release, so a release whose provenance does not verify is not published. A release that already exists for the tag stops the workflow in `build`, before anything is published.
5. The documented command succeeds for an untouched asset and fails for a modified one, another tag, or another workflow.
6. The docs say how to verify a release asset, where Brad turns on immutable releases (this run may not), and what changes in the release steps. They say that GitHub releases up to 1.0.0 have no provenance bundles: no existing release is touched.
7. Scorecard's Signed-Releases check recognizes the bundles by their file extension.

## Facts checked

- `actions/attest-build-provenance` v4.2.2 is `4d101475d8b20a2381f78447822ac1eab6504dd8` in its own repository. Since v4 it is a wrapper that calls `actions/attest`, itself pinned by SHA. Its README points new users to `actions/attest`. The decision names the wrapper, so this plan uses it. Moving later is a one-line change per step.
- It needs `id-token: write` and `attestations: write`. `artifact-metadata: write` is only for storage records, which need `push-to-registry`, so it is not granted.
- One call makes one attestation, whatever the number of files, and its `bundle-path` output is a file with a fixed name in a new temporary directory. So each file gets its own step, and its bundle is copied to the asset name.
- Scorecard's `releasesAreSigned` probe matches the suffix `.sigstore.json`.
- `gh release create` with files creates a draft, uploads every file, then publishes, and deletes the draft if an upload fails. Its help describes this for immutable releases.
- Immutable releases: Settings, then the "Releases" section of the General page, "Enable release immutability". It covers future releases only. Assets and the tag are then locked. The title, the notes, and the pre-release and latest marks can still be edited.
- `gh attestation verify --bundle` works without signing in, also with `GITHUB_ACTIONS=true` and no token. This was tried on 2.108.0 and on 2.106.0, the version the runner image lists. So the verify step gets no token.

## Files that change

- `.github/workflows/release.yml`: a new last job, `github-release`.
- `tests/test_release_workflow.py`: new.
- `docs/releasing.md`: what the workflow does, one-time setup, which control does what, the release steps, and a new "Verifying a release" section.
- `README.md` (Install): a pointer to that section.
- `CLAUDE.md`: the sentence on what a `v*` tag does.
- `CHANGELOG.md`: an entry under Unreleased, Added.

## Design

`build` gets a step right after "Check tagged commit is on main": "Check no GitHub release exists for the tag". Publishing a release in the GitHub UI with a new `v*` tag starts the workflow, and `gh release create` would notice the clash only after the PyPI upload, which cannot be undone. The step lists the releases with `gh api --paginate` and fails if one has the tag. Listing, unlike `gh release view`, makes "none" a success, so every API error fails the step. It needs only the `contents: read` that `build` has. That token does not see drafts, and a release made after `build` ran is not caught.

`github-release` has `needs: publish-pypi`, so a version rejected at either approval gets no release. It does not check out the repository. Permissions: `attestations: write`, `contents: write`, `id-token: write`. Steps:

1. Download the `dist` artifact (same pinned action as the publish jobs).
2. Attest `dist/*.whl` (id `attest-wheel`), then `dist/*.tar.gz` (id `attest-sdist`).
3. "Name and verify the bundles": copy each bundle to `dist/<file>.sigstore.json`, then run `gh attestation verify <file> --bundle <file>.sigstore.json --repo "$GITHUB_REPOSITORY" --signer-workflow "$GITHUB_REPOSITORY/.github/workflows/release.yml" --source-ref "$GITHUB_REF"` for both.
4. "Create the GitHub release": `gh release create "$TAG"` with exactly the four files, `--repo`, `--verify-tag`, the version as the title, and short notes. The notes link the changelog and the verification section at the tag, and carry the status caveat (reference implementation, outputs are not OPEN ratings, no OPEN rating is live). Add `--prerelease` when the version is a dev release or a release candidate (canonical versions hold `a`, `b`, `rc`, or `dev` only then; a post release is final).

Expressions such as `github.ref_name` and step outputs reach the shell through `env`, never inside `run`.

Release candidates and dev releases get a release too, marked as a pre-release. Until now they had none. The issue asks for every release the workflow makes, and a candidate then proves this job before a final version needs it.

Not chosen: attesting in the `build` job, which would give the job that runs the build tools a signing token; `softprops/action-gh-release` or similar, a third-party action holding `contents: write` where `gh` is enough; taking the notes from `CHANGELOG.md`, which needs a checkout or a second artifact, while the notes stay editable after publishing.

## Order of work

1. Write `tests/test_release_workflow.py` and see it fail.
2. Add the job; see the tests pass. Run `actionlint`.
3. Docs, README, CLAUDE.md, CHANGELOG.
4. Full gate, then the live drive.

## Risks

- The job cannot run before a real tag. The tests run the shell steps that call `gh` against a stub `gh`; signing, the uploads, and publishing are proven only by the first release.
- It fails after PyPI already has the version. "Re-run failed jobs" reruns only this job on the same artifact. Check the Releases page first, and delete a leftover draft.
- A maintainer could delete a release that the workflow cannot make again. Brad chose the recovery text that never advises deleting a published release (option A, comment on the issue, 2026-12-23), after two versions that listed when to delete one each got a case wrong. The cost: a release published by hand too early uses up a version number.
- Someone who can push a `v*` tag can change `release.yml` on that commit, and what it signs still verifies. Provenance ties a file to a tag and its commit. It does not show that anyone approved it. The docs say so.

## Proof

`tests/test_release_workflow.py` reads `release.yml` as text (no YAML parser is a dev dependency), and skips when the file is absent, as in an unpacked sdist, which ships no `.github`. It covers:

- criterion 2: the write permissions each job holds;
- criteria 1, 3, and 4, by running the job's two shell steps with `bash -e` and a stub `gh` that records its arguments: both files are verified with the documented flags; a failed verification of either file fails the step; the release gets exactly four assets in one `gh release create` call with `--verify-tag`; `--prerelease` for `v1.1.0rc1`, `v1.1.0.dev1`, `v1.1.0a1`, and `v1.1.0b2`, and not for `v1.1.0` or `v1.1.0.post1`;
- the check in `build`: it fails when a release has the tag and when `gh` fails, passes when there is none, and comes before the artifact upload;
- the order: `github-release` needs `publish-pypi`.

Live drive: `actionlint`; build the real `dist`, and run the two extracted steps on it with a stub `gh`; run the documented command with the real `gh` on a public release of another project that carries GitHub provenance, then on a modified copy, with another `--source-ref`, and with another `--signer-workflow`, and see only the first succeed. Run the check in `build` with the real `gh` against this repository, read-only: `v1.0.0` fails, a tag with no release passes, and a bad token fails. Create no release and no tag, and do not run `release.yml`.

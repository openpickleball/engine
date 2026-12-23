# Releasing

Pushing a tag that starts with `v` runs `.github/workflows/release.yml`. It builds the package, publishes it to TestPyPI, and then publishes the same files to PyPI. Each publish waits for its own approval. Last, it signs the same files and creates the GitHub release with them. The engine is the reference implementation, and a published package is not an OPEN rating.

The workflow uses Trusted Publishing. TestPyPI and PyPI each trust a short-lived token that GitHub issues to this one workflow and environment, so no upload token is stored anywhere.

## What the workflow does

1. `gate` reruns `test.yml` on the tagged commit: lint, type check, and tests on every supported Python version, plus the package build check. It does not run the vulnerability audit (`audit.yml`) or the secret scan (`secrets.yml`), which run on the push to `main`.
2. `build` checks that the tagged commit is on `main`, and that no published GitHub release exists for the tag yet. It fails if there is one, or if it cannot list the releases. It installs `build`, `hatchling`, and `twine` from the hash-pinned lock in `.github/requirements/release.txt` and builds the sdist and wheel once. Then it runs `scripts/check_sdist.py`, `scripts/check_wheel.py` (which fails unless the wheel holds only the `open_engine` modules and parameter set files and one complete dist-info directory), `scripts/check_installed_wheel.py` (run with the Python of a clean virtual environment that has only the built wheel installed, which fails unless every published parameter set loads from it), and `scripts/check_release.py`, which fails unless the tag is exactly `v` plus the version in both file names and `dist/` holds nothing else. It runs `twine check --strict` and uploads `dist/` as an artifact.
3. `publish-testpypi` runs in the `testpypi` environment. It downloads that artifact and publishes it to TestPyPI.
4. `publish-pypi` runs in the `pypi` environment, only after `publish-testpypi` succeeds. It downloads the same artifact and publishes it to PyPI.
5. `github-release` runs only after `publish-pypi` succeeds, and needs no approval of its own. It downloads the same artifact and signs a provenance statement for the wheel and one for the sdist. Each statement is saved as a bundle named after its file, with `.sigstore.json` added. The job then runs the check in "Verifying a release" on both files, and stops if either one fails. Last, it creates the GitHub release for the tag with four files: the wheel, the sdist, and their two bundles. The files are uploaded to a draft, which is published once they are all there. Nothing is added after that.

The two publish jobs and `github-release` are the only jobs with `id-token: write`, and none of them checks out the repository. `github-release` is the only job that can write to the repository's releases (`contents: write`) or store provenance on GitHub (`attestations: write`). Every `v*` tag publishes to TestPyPI and then, once approved, to PyPI, release candidates and final versions included. If TestPyPI fails, nothing is published to PyPI.

## One-time setup

A repository admin does this by hand. Steps 1 to 4 come before the first tag is pushed. Step 5 can be done at any time.

1. **Create the GitHub environments first.** In the repository settings, under Environments, create `testpypi` and `pypi`, and set up each the same way. Add a required reviewer. Under deployment branches and tags, allow only tags matching `v*`. Once there is a second maintainer, turn on "Prevent self-review" so the person who tags cannot also approve. If a tag is pushed before an environment exists, GitHub creates it with no protection at all.
2. **Protect release tags.** Add a tag ruleset for `v*` that limits who can create, update, or delete those tags.
3. **Add the pending publisher on TestPyPI.** Sign in at test.pypi.org, open your account menu, then "Publishing", and add a pending GitHub publisher with these values:
   - PyPI project name: `openpickleball-engine`
   - Owner: `openpickleball`
   - Repository name: `engine`
   - Workflow name: `release.yml`
   - Environment name: `testpypi`
4. **Add the pending publisher on PyPI.** Do the same at pypi.org, with the same values except the environment:
   - PyPI project name: `openpickleball-engine`
   - Owner: `openpickleball`
   - Repository name: `engine`
   - Workflow name: `release.yml`
   - Environment name: `pypi`

   Do this before pushing the first tag that should reach PyPI. Without it, `publish-pypi` fails after TestPyPI has already taken the version. If that happens, register the publisher on pypi.org and, within 30 days of the run, use "Re-run failed jobs" on it, not "Re-run all jobs": TestPyPI rejects a second upload of the same version.
5. **Turn on immutable releases.** In the repository settings, on the General page, find the "Releases" section and select "Enable release immutability". It covers only releases published after it is turned on. The files and the tag of such a release can no longer be changed. The release workflow works with it on or off.

The first successful publish to each index turns its pending publisher into a normal one and creates the project there.

### Which control does what

GitHub runs the `release.yml` from the tagged commit. Someone who can push a tag could push one on a commit whose workflow skips `gate` and the `main` check. TestPyPI and PyPI would still accept the upload, because each publisher matches the repository, the workflow file name, and the environment, not the commit or the tag. So:

- The `gate` job and the `main` check catch mistakes, such as tagging an unmerged commit or one whose tests fail.
- The tag ruleset controls who can start a release.
- The required reviewers on `testpypi` and `pypi` are the last checks that the tagged commit is the one meant for release. Approving `testpypi` does not approve `pypi`: PyPI gets its own approval, after the TestPyPI upload can be checked.
- Allowing only `v*` tags in each environment keeps branch runs out of it. It does not stop a bad `v*` tag.
- The provenance on a GitHub release ties each file to this repository, the `release.yml` workflow, the tag, and the commit it was built from. A file that was changed or swapped after signing does not verify. Provenance does not show that anyone approved the release, that the tests passed, or that the code is safe: someone who can push a `v*` tag can also change `release.yml` on that commit, and what it signs still verifies.
- Immutable releases, once on, stop anyone from changing the files or the tag of a published release.

## Making a release

1. In a pull request, set `__version__` in `src/open_engine/_version.py` to the new version. It is the one place the version is set: `open_engine.__version__`, the `Config.version` default, and the build all read it. A dev release such as `0.3.0.dev1` or a release candidate such as `1.0.0rc1` counts as a release. Use the canonical version form (`0.3.0.dev1`, not `0.3.0-dev1`; `1.0.0rc1`, not `1.0.0-rc1`). Update the pinned version in the Install section of `README.md` (`openpickleball-engine==<version>`) to the same version; `tests/test_readme.py` fails if it pins any other. Leave the plain install line, `pip install openpickleball-engine`, as it is. For every release, dev releases and release candidates included, move the `## [Unreleased]` entries in `CHANGELOG.md` under a new section for the version, and update the compare links at the bottom. For each published set, look at its row in `RELEASED` in `tests/test_parameter_set_carry_over.py`. If the row does not end with the set's current parameter fingerprint, add it at the end. That is the case for a new set, whose row is empty, and after a `Config` field was added. From then on the tests fail if the fingerprint drops off the record.
2. Merge it, then tag the commit on `main` and push the tag. Until the tag is pushed, merge no pull request that adds a `Config` field: the release would ship a parameter fingerprint that `RELEASED` does not list.

   ```bash
   git fetch origin && git tag v0.3.0.dev1 origin/main && git push origin v0.3.0.dev1
   ```

   If you tag a local commit instead (for example after pushing straight to `main`), push `main` first. A tag on a commit that is not yet on `main` fails the `main` check.

   Push the tag with git, as above. Do not make it by publishing a release in the GitHub UI: that also starts the workflow, and `build` stops when a release already exists for the tag. See "If the GitHub release goes wrong".
3. Watch the Release run. The `testpypi` approval request appears only after `build` succeeds. Before approving, check that the commit SHA of the run is the merged release commit on `main`.
4. Check the project page at https://test.pypi.org/p/openpickleball-engine, then install the release from TestPyPI in a clean virtual environment outside the checkout and load a published parameter set. The package has no dependencies, so TestPyPI alone is enough:

   ```bash
   python3 -m venv --clear /tmp/open-engine-check && /tmp/open-engine-check/bin/pip install --no-cache-dir -i https://test.pypi.org/simple/ openpickleball-engine==1.0.0 && cd /tmp && /tmp/open-engine-check/bin/python -I -c "import open_engine; print(open_engine.__version__, open_engine.Config.published('v1').parameter_fingerprint())"
   ```

   Use the version you tagged. It prints that version and `v1`'s parameter fingerprint, `f9149f3c38a01efc`. A release candidate or dev release installs only when the version is pinned, as here, or with `pip install --pre`. A final release such as 1.0.0 needs neither.
5. Approve `pypi` only after that check passes. Its request appears only after `publish-testpypi` succeeds. Check the commit SHA again before approving. If the check fails, reject the request: the version stays on TestPyPI only, and the fix ships as the next version.
6. Check the project page at https://pypi.org/p/openpickleball-engine, then run the same check against PyPI: the same command without `-i https://test.pypi.org/simple/`.
7. Wait for `github-release` to finish. It creates the GitHub release, so do not create one by hand or attach files to it. Check that the release on the [Releases page](https://github.com/openpickleball/engine/releases) has the wheel, the sdist, and a `.sigstore.json` file for each, then run the commands in "Verifying a release". GitHub also lists two source code archives, which it makes itself and which have no bundle. A dev release or a release candidate is marked as a pre-release. The notes are short, and the title and notes can still be edited after publishing, with immutable releases on too.

   If the job fails, see "If the GitHub release goes wrong".

A version can be uploaded only once. If a publish to TestPyPI or PyPI fails after the upload, or the build was wrong, bump to the next version and tag again: the next dev number for a dev release (`0.3.0.dev2`), the next candidate number for a release candidate (`1.0.0rc3`), or the next patch version for a final release (`0.3.1`). Do not move an existing tag.

### If the GitHub release goes wrong

This is for versions after 1.0.0. The releases up to 1.0.0 were not made by the workflow: leave them as they are.

The workflow can create the release only when the tag has none. Look at the [Releases page](https://github.com/openpickleball/engine/releases) before you change anything.

1. Never delete a release that has both `.sigstore.json` files, or one marked as immutable. If the release has the wheel, the sdist, and both `.sigstore.json` files, it is done, whatever the run says.
2. If a draft is left over from a failed `github-release` job, or someone published a release by hand and it is not immutable, delete it and keep its tag. Then, if a job failed, use "Re-run failed jobs" on the run, not "Re-run all jobs". If the run is still going or waiting for approval, let it go on.
3. Some cases cannot be fixed this way:
   - An immutable release was published by hand for the tag, even if it has been deleted since. GitHub does not allow another release for that tag name.
   - The job has a bug. A rerun uses the `release.yml` of the tagged commit.
   - More than 30 days have passed since the run. GitHub no longer allows a rerun.

   If PyPI does not have the version yet, reject any waiting approval and ship the next version. If PyPI has it, leave the version without a release from the workflow.

## Verifying a release

Every GitHub release that the workflow creates carries signed provenance: a statement, signed through Sigstore, of which repository, workflow, tag, and commit a file came from. Releases up to and including 1.0.0 were made before this and have no `.sigstore.json` files, so these commands do not work for them.

You need a recent [GitHub CLI](https://cli.github.com/). The 2.45.0 that Ubuntu 24.04 packages is too old: it has no `gh attestation`. In each command, replace `<version>` with the release's version, such as `X.Y.Z`, without the `v`.

Download the files into a new directory:

```bash
gh release download "v<version>" --repo openpickleball/engine --dir "open-engine-<version>" && cd "open-engine-<version>"
```

Older versions of the GitHub CLI ask you to sign in for this command. You can also download the files from the [Releases page](https://github.com/openpickleball/engine/releases) in a browser, without signing in.

Check the wheel:

```bash
gh attestation verify "openpickleball_engine-<version>-py3-none-any.whl" --bundle "openpickleball_engine-<version>-py3-none-any.whl.sigstore.json" --repo openpickleball/engine --signer-workflow openpickleball/engine/.github/workflows/release.yml --source-ref "refs/tags/v<version>"
```

Check the sdist:

```bash
gh attestation verify "openpickleball_engine-<version>.tar.gz" --bundle "openpickleball_engine-<version>.tar.gz.sigstore.json" --repo openpickleball/engine --signer-workflow openpickleball/engine/.github/workflows/release.yml --source-ref "refs/tags/v<version>"
```

With `--bundle`, the check reads the provenance from the file you downloaded and needs no GitHub sign-in. It still uses the network to fetch the public keys it trusts.

When a file verifies, a terminal shows `Verification succeeded!` and the command exits with code 0. In a script it can print nothing, so check the exit code. When a file was changed, or came from another repository, workflow, or tag, the command prints a line that starts with `Error:` and exits with a code other than 0. Do not install a file that fails.

The workflow uploads the same wheel and sdist to PyPI. To check a file downloaded from PyPI, run the same command on it with the bundle from the GitHub release.

The command checks the repository, the workflow, and the tag. To check the commit too, add `--source-digest <commit SHA>` with the full SHA of the commit you expect. The command then fails if the file was built from any other commit.

"Which control does what" says what provenance does not show.

## The build tool lock

`.github/requirements/release.txt` pins every build tool with hashes. Do not edit it by hand. Dependabot (the `uv` ecosystem) is set to update it weekly. To regenerate it yourself, run the command in its header on Linux:

```bash
uv pip compile .github/requirements/release.in --generate-hashes --python-version 3.12 -o .github/requirements/release.txt
```

The command resolves for the platform it runs on, and the lock has no platform markers. Run on Linux, it matches the runner the workflows use; run on macOS or Windows, it drops Linux-only packages and the install on the runner fails. Recompile it if a workflow moves to another Python version or operating system. Dependabot may rewrite the command in the header in a slightly different form. That is fine as long as it keeps `--generate-hashes` and `--python-version 3.12`.

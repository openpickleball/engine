# Plan: Use a version placeholder in the release commands (issue #247)

Risk tier: Low. Two example commands in one doc change. No code, test, or package behavior changes.

Domain skills: none applies. The change has no framework, UI, API, database, authentication, payments, or email code.

## Acceptance criteria

- The TestPyPI install check in `docs/releasing.md` pins no fixed version. It uses the placeholder `<version>`.
- The tag command in `docs/releasing.md` names no fixed version. It uses `v<version>` in both places.
- The text next to each command says to replace `<version>`, and the rest of each command stays the same.
- Either command, pasted without replacing the placeholder, fails before it runs anything.

## Files that change

- `docs/releasing.md`, "Making a release", steps 2 and 4.

## Order of work

1. Step 2: change the command to `git fetch origin && git tag v<version> origin/main && git push origin v<version>`. Add a sentence, before or after it, that says to replace `<version>` with the version set in step 1.
2. Step 4: change the pin to `openpickleball-engine==<version>`. Replace "Use the version you tagged." with a sentence that says to replace `<version>` with the version you tagged. The next sentence still has to read correctly after it.
3. Leave the placeholders without quotes. The shell reads an unquoted `<version>` as a redirect, so a command pasted as is stops with an error. Inside quotes, `v<version>` is a valid tag name, so the command would create and push that tag and start the release workflow.

Not changed: the version numbers in the prose of steps 1 and 4 and the paragraph on failed uploads. They show the form of a version (`0.3.0.dev1`, `1.0.0rc1`) and are not stale. "Releases up to and including 1.0.0" and "versions after 1.0.0" are facts about that release.

No changelog entry: the package does not change.

## Risks

- A maintainer replaces only one `<version>` in the tag command. The one that is left still makes the shell stop.
- No test covers the commands. A test of doc wording would cost more than it protects, so the proof is the drive below.

## Proof

- `git diff` shows only the two steps of `docs/releasing.md` and this plan.
- Extract both commands from the edited doc. In an empty scratch directory, parse each with `bash -n` and `zsh -n` as written, and record that it is rejected.
- Replace `<version>` with `1.1.0` in each. The results must equal the old commands with their versions replaced by `1.1.0`, and must parse. Do not run the tag command.
- Run the TestPyPI check with `1.1.0`, in a scratch directory in place of `/tmp`. It must print `1.1.0 f9149f3c38a01efc`.
- The full gate passes.

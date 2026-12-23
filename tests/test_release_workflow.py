"""Tests for the github-release job of .github/workflows/release.yml.

The job cannot run before a real tag, so its two shell steps run here with bash
and a stub ``gh`` that records how it was called. No test uses the network. The
source distribution ships no .github directory, so the tests skip there.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "release.yml"
if not WORKFLOW.is_file():
    pytest.skip("release.yml is not in this tree", allow_module_level=True)
TEXT = WORKFLOW.read_text(encoding="utf-8")

JOB = "github-release"
VERIFY_STEP = "Name and verify the bundles"
CREATE_STEP = "Create the GitHub release"
REPOSITORY = "example/engine"
WHEEL = "openpickleball_engine-1.1.0-py3-none-any.whl"
SDIST = "openpickleball_engine-1.1.0.tar.gz"
ASSETS = {WHEEL, f"{WHEEL}.sigstore.json", SDIST, f"{SDIST}.sigstore.json"}

STUB_GH = """\
import json, os, sys

args = sys.argv[1:]
with open(os.environ["STUB_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\\n")
failing = os.environ.get("STUB_FAIL")
sys.exit(1 if failing and any(arg.endswith(failing) for arg in args) else 0)
"""


def blocks(text: str, indent: int) -> dict[str, str]:
    """Split YAML text into its keys at one indent, each with the text under it."""
    parts = re.split(rf"^ {{{indent}}}([\w-]+):", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def jobs() -> dict[str, str]:
    return blocks(blocks(TEXT, 0)["jobs"], 2)


def steps(job: str) -> list[dict[str, str]]:
    """Return a job's steps, each as its keys and the text under them."""
    text = blocks(jobs()[job], 4)["steps"]
    return [blocks(f"        {step}", 8) for step in re.split(r"^ {6}- ", text, flags=re.M)[1:]]


def step_named(name: str) -> dict[str, str]:
    (step,) = [step for step in steps(JOB) if step.get("name", "").strip() == name]
    return step


def write_permissions(job: str) -> set[str]:
    granted = blocks(jobs()[job], 4)["permissions"]
    assert not granted.splitlines()[0].strip(), "permissions must be listed one per line"
    levels = {name: value.split("#")[0].strip() for name, value in blocks(granted, 6).items()}
    assert set(levels.values()) <= {"read", "write", "none"}
    return {name for name, level in levels.items() if level == "write"}


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A job workspace: the dist artifact, a bundle for each file, and a stub gh."""
    (tmp_path / "dist").mkdir()
    (tmp_path / "bin").mkdir()
    for number, name in enumerate((WHEEL, SDIST), start=1):
        (tmp_path / "dist" / name).write_text(name, encoding="utf-8")
        (tmp_path / f"bundle-{number}").mkdir()
        bundle = tmp_path / f"bundle-{number}" / "attestation.json"
        bundle.write_text(f"bundle for {name}", encoding="utf-8")
    gh = tmp_path / "bin" / "gh"
    gh.write_text(f"#!{sys.executable}\n{STUB_GH}", encoding="utf-8")
    gh.chmod(0o755)
    return tmp_path


def run_step(
    workspace: Path, name: str, tag: str = "v1.1.0", fail_on: str = ""
) -> tuple[int, list[list[str]]]:
    """Run a shell step as the runner does; return its exit code and the gh calls."""
    step = step_named(name)
    values = {
        "github.ref_name": tag,
        "github.token": "stub-token",
        "steps.attest-wheel.outputs.bundle-path": str(workspace / "bundle-1/attestation.json"),
        "steps.attest-sdist.outputs.bundle-path": str(workspace / "bundle-2/attestation.json"),
    }
    env = {
        key: re.sub(r"\$\{\{ (.+?) \}\}", lambda found: values[found[1]], value.strip())
        for key, value in blocks(step.get("env", ""), 10).items()
    }
    first, _, script = step["run"].partition("\n")
    assert first.strip() == "|"
    # An expression inside the script would let a tag name inject shell code.
    assert "${{" not in script
    log = workspace / "gh.log"
    log.write_text("", encoding="utf-8")
    done = subprocess.run(  # noqa: S603 - runs this repository's own workflow step
        ["bash", "-e", "-c", script],  # noqa: S607 - bash from PATH, as on the runner
        cwd=workspace,
        env={
            **env,
            "PATH": f"{workspace / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "GITHUB_REPOSITORY": REPOSITORY,
            "GITHUB_REF": f"refs/tags/{tag}",
            "STUB_LOG": str(log),
            "STUB_FAIL": fail_on,
        },
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    return done.returncode, calls


def test_each_job_holds_only_the_write_permissions_it_needs() -> None:
    assert blocks(TEXT, 0)["permissions"].strip() == "{}"
    assert {job: write_permissions(job) for job in jobs()} == {
        "gate": set(),
        "build": set(),
        "publish-testpypi": {"id-token"},
        "publish-pypi": {"id-token"},
        JOB: {"attestations", "contents", "id-token"},
    }


def test_every_action_is_pinned_by_commit_with_its_version_in_a_comment() -> None:
    uses = re.findall(r"^\s*(?:- )?uses: (.+)$", TEXT, flags=re.MULTILINE)
    actions = [use for use in uses if not use.startswith("./")]
    assert actions
    pinned = re.compile(r"[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+")
    assert [use for use in actions if not pinned.fullmatch(use)] == []


def test_the_release_is_created_after_pypi_and_after_verification() -> None:
    assert blocks(jobs()[JOB], 4)["needs"].strip() == "publish-pypi"
    assert [step.get("name", "").strip() for step in steps(JOB)][-2:] == [VERIFY_STEP, CREATE_STEP]
    # A step or job that carries on after a failure would publish unverified files.
    assert "continue-on-error" not in jobs()[JOB]
    assert not any("if" in step for step in steps(JOB))


def test_each_file_gets_its_own_attestation() -> None:
    attested = {
        step["id"].strip(): blocks(step["with"], 10)["subject-path"].strip()
        for step in steps(JOB)
        if step.get("uses", "").strip().startswith("actions/attest-build-provenance@")
    }
    assert attested == {"attest-wheel": "dist/*.whl", "attest-sdist": "dist/*.tar.gz"}


def test_both_files_are_verified_against_their_own_bundle(workspace: Path) -> None:
    code, calls = run_step(workspace, VERIFY_STEP)
    assert code == 0
    assert {path.name for path in (workspace / "dist").iterdir()} == ASSETS
    for name in (WHEEL, SDIST):
        bundle = workspace / "dist" / f"{name}.sigstore.json"
        assert bundle.read_text(encoding="utf-8") == f"bundle for {name}"
    assert calls == [
        [
            *("attestation", "verify", f"dist/{name}"),
            *("--bundle", f"dist/{name}.sigstore.json"),
            *("--repo", REPOSITORY),
            *("--signer-workflow", f"{REPOSITORY}/.github/workflows/release.yml"),
            *("--source-ref", "refs/tags/v1.1.0"),
        ]
        for name in (WHEEL, SDIST)
    ]


@pytest.mark.parametrize("name", [WHEEL, SDIST])
def test_a_file_that_does_not_verify_fails_the_step(workspace: Path, name: str) -> None:
    code, calls = run_step(workspace, VERIFY_STEP, fail_on=name)
    assert f"dist/{name}" in calls[-1]
    assert code != 0


@pytest.mark.parametrize(
    ("tag", "prerelease"),
    [
        ("v1.1.0", False),
        ("v1.1.0.post1", False),
        ("v1.1.0rc1", True),
        ("v1.1.0.dev1", True),
        ("v1.1.0a1", True),
        ("v1.1.0b2", True),
    ],
)
def test_one_call_creates_the_release_with_every_asset(
    workspace: Path, tag: str, prerelease: bool
) -> None:
    run_step(workspace, VERIFY_STEP, tag)
    code, calls = run_step(workspace, CREATE_STEP, tag)
    assert code == 0
    (args,) = calls
    assert args[:3] == ["release", "create", tag]
    assets = [arg for arg in args if arg.startswith("dist/")]
    assert sorted(assets) == sorted(f"dist/{name}" for name in ASSETS)
    assert "--verify-tag" in args
    assert args[args.index("--repo") + 1] == REPOSITORY
    assert args[args.index("--title") + 1] == tag.removeprefix("v")
    assert ("--prerelease" in args) is prerelease


def test_the_notes_link_the_tag_and_carry_the_status(workspace: Path) -> None:
    run_step(workspace, VERIFY_STEP)
    _, (args,) = run_step(workspace, CREATE_STEP)
    notes = args[args.index("--notes") + 1]
    base = f"https://github.com/{REPOSITORY}/blob/v1.1.0"
    assert f"{base}/CHANGELOG.md" in notes
    assert f"{base}/docs/releasing.md#verifying-a-release" in notes
    assert "reference implementation" in notes
    assert "not OPEN ratings, and no OPEN rating is live" in notes


def test_a_release_that_cannot_be_created_fails_the_step(workspace: Path) -> None:
    run_step(workspace, VERIFY_STEP)
    code, _ = run_step(workspace, CREATE_STEP, fail_on="v1.1.0")
    assert code != 0

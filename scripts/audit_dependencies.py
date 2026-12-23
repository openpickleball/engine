"""Check the locked dependencies for known vulnerabilities with pip-audit.

Usage, with a Python that has the `audit` dependency group installed:

    python scripts/audit_dependencies.py

It audits every package in uv.lock, whatever its platform or Python marker,
and every pin in .github/requirements/release.txt. Exits 1, naming the
problem, when:
- .github/pip-audit-exceptions.toml has an entry without an id, a package, a
  reason, and an expiry date, one whose date has passed (UTC), or one for a
  package that neither lock holds;
- uv.lock has a package, other than this project, that does not come from
  PyPI. The advisories are about PyPI's packages, and pip-audit reports a
  package it does not know as having no vulnerability;
- release.txt has a line that is not a pin, a hash, a comment, or blank;
- either lock gives no pins;
- pip-audit fails, or its report leaves out or skips a pin;
- a package has a known vulnerability that no exception covers. An exception
  covers its advisory in its own package only.
Exits 0 otherwise. Needs the network, for the OSV advisory service. Standard
library only, apart from the pip-audit it runs.

The script reads the locks itself. A file from `uv export` keeps environment
markers, and pip-audit skips a line whose marker does not match the machine it
runs on, so a Windows-only package would go unchecked.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UV_LOCK = "uv.lock"
RELEASE_LOCK = ".github/requirements/release.txt"
EXCEPTIONS = ".github/pip-audit-exceptions.toml"

PROJECT_SOURCE = {"editable": "."}
PYPI_SOURCE = {"registry": "https://pypi.org/simple"}

NAME = r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"
VERSION = r"[A-Za-z0-9][A-Za-z0-9.!+_-]*"
PIN_LINE = re.compile(rf"({NAME})==({VERSION})(?: \\)?")
HASH_LINE = re.compile(r"\s+--hash=sha256:[0-9a-f]{64}(?: \\)?")
# Such as GHSA-xxxx-xxxx-xxxx, CVE-2026-1234, or PYSEC-2026-1.
ADVISORY_ID = re.compile(r"[A-Z][A-Z0-9]*-[A-Za-z0-9-]+")
EXCEPTION_KEYS = frozenset({"id", "package", "reason", "expires"})


class AuditError(Exception):
    """The audit could not be done, or its input breaks a rule."""


@dataclass(frozen=True)
class AcceptedException:
    """A known vulnerability accepted in one package until its expiry date."""

    id: str
    package: str
    reason: str
    expires: dt.date


@dataclass(frozen=True)
class Pin:
    """One locked version of a package."""

    name: str
    version: str

    def __str__(self) -> str:
        return f"{self.name}=={self.version}"


@dataclass(frozen=True)
class Finding:
    """A known vulnerability pip-audit reported in a pin."""

    pin: Pin
    id: str
    aliases: tuple[str, ...]
    fix_versions: tuple[str, ...]

    def __str__(self) -> str:
        fixes = f"fixed in {', '.join(self.fix_versions)}" if self.fix_versions else ""
        return f"{self.pin}: {self.id} ({fixes or 'no fixed version'})"


def normalize(name: str) -> str:
    """Return a package name in its normalized form (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def _parse_toml(text: str, name: str) -> dict[str, object]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise AuditError(f"{name} is not valid TOML: {error}") from None


def _unknown_keys(table: Iterable[str], allowed: frozenset[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise AuditError(f"{where}: unknown keys: {', '.join(unknown)}")


def _text(entry: dict[str, object], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AuditError(f"{where}: {key} must be a non-empty string")
    return value.strip()


def load_exceptions(text: str, today: dt.date) -> list[AcceptedException]:
    """Parse the exceptions file, refusing malformed, repeated, and expired entries."""
    data = _parse_toml(text, EXCEPTIONS)
    _unknown_keys(data, frozenset({"exception"}), EXCEPTIONS)
    entries = data.get("exception", [])
    if not isinstance(entries, list):
        raise AuditError("exception must be an array of tables ([[exception]])")
    accepted: list[AcceptedException] = []
    seen: set[tuple[str, str]] = set()
    for number, entry in enumerate(entries, start=1):
        where = f"exception {number}"
        if not isinstance(entry, dict):
            raise AuditError(f"{where}: must be a table")
        _unknown_keys(entry, EXCEPTION_KEYS, where)
        advisory = _text(entry, "id", where)
        if not ADVISORY_ID.fullmatch(advisory):
            raise AuditError(f"{where}: {advisory!r} is not an advisory id")
        where = f"exception {advisory}"
        package = _text(entry, "package", where)
        # One advisory can cover several packages, each with its own entry.
        if (normalize(package), advisory) in seen:
            raise AuditError(f"{where}: listed more than once for {package}")
        seen.add((normalize(package), advisory))
        reason = _text(entry, "reason", where)
        expires = entry.get("expires")
        # A TOML date-time loads as a datetime, which is a subclass of date.
        if not isinstance(expires, dt.date) or isinstance(expires, dt.datetime):
            raise AuditError(f"{where}: expires must be a date, such as 2027-01-31")
        if expires < today:
            raise AuditError(
                f"{where}: expired on {expires.isoformat()}; upgrade the package, "
                "or review the exception and set a new date"
            )
        accepted.append(AcceptedException(advisory, package, reason, expires))
    return accepted


def uv_lock_pins(text: str) -> list[Pin]:
    """Return a pin for every package in uv.lock except this project.

    Markers are ignored, so a package for another platform or Python version
    is included. Raises AuditError for a package that does not come from PyPI.
    """
    packages = _parse_toml(text, UV_LOCK).get("package", [])
    if not isinstance(packages, list) or not all(isinstance(item, dict) for item in packages):
        raise AuditError(f"{UV_LOCK} has no list of packages")
    pins: list[Pin] = []
    for package in packages:
        if package.get("source") == PROJECT_SOURCE:
            continue
        name = package.get("name")
        if not isinstance(name, str) or not re.fullmatch(NAME, name):
            raise AuditError(f"{UV_LOCK} has a package with no usable name")
        if package.get("source") != PYPI_SOURCE:
            raise AuditError(f"{UV_LOCK}: {name} does not come from PyPI, so it cannot be audited")
        version = package.get("version")
        if not isinstance(version, str) or not re.fullmatch(VERSION, version):
            raise AuditError(f"{UV_LOCK}: {name} has no usable version")
        pins.append(Pin(name, version))
    if not pins:
        raise AuditError(f"{UV_LOCK} holds no pins")
    return pins


def release_pins(text: str) -> list[Pin]:
    """Return every pin in release.txt, refusing any line it does not know."""
    pins: list[Pin] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#") or HASH_LINE.fullmatch(line):
            continue
        match = PIN_LINE.fullmatch(line)
        if match is None:
            raise AuditError(
                f"{RELEASE_LOCK} line {number} is not a pin (name==version), a hash, or a comment"
            )
        pins.append(Pin(match[1], match[2]))
    if not pins:
        raise AuditError(f"{RELEASE_LOCK} holds no pins")
    return pins


def batches(pins: Iterable[Pin]) -> list[list[Pin]]:
    """Split pins into lists that never repeat a package name, dropping repeated pins.

    pip-audit refuses one name at two versions, and the two locks can hold
    different versions of a package.
    """
    result: list[dict[str, Pin]] = []
    for pin in dict.fromkeys(pins):
        name = normalize(pin.name)
        for batch in result:
            if name not in batch:
                batch[name] = pin
                break
        else:
            result.append({name: pin})
    return [list(batch.values()) for batch in result]


def check_exception_packages(accepted: list[AcceptedException], pins: list[Pin]) -> None:
    """Refuse an exception for a package that is not audited."""
    locked = {normalize(pin.name) for pin in pins}
    for item in accepted:
        if normalize(item.package) not in locked:
            raise AuditError(
                f"exception {item.id}: {item.package} is in neither lock; remove the exception"
            )


def _report_findings(report: object, batch: list[Pin]) -> list[Finding]:
    """Return the findings in a pip-audit report, checking that it covers the batch."""
    findings: list[Finding] = []
    reported: set[tuple[str, str]] = set()
    try:
        for row in report["dependencies"]:  # type: ignore[index]
            if "skip_reason" in row:
                raise AuditError(f"pip-audit skipped {row['name']}: {row['skip_reason']}")
            pin = Pin(row["name"], row["version"])
            reported.add((normalize(pin.name), pin.version))
            findings.extend(
                Finding(pin, vuln["id"], tuple(vuln["aliases"]), tuple(vuln["fix_versions"]))
                for vuln in row["vulns"]
            )
    except (KeyError, TypeError):
        raise AuditError("pip-audit's report is not in the expected form") from None
    missing = [str(pin) for pin in batch if (normalize(pin.name), pin.version) not in reported]
    if missing:
        raise AuditError(f"pip-audit did not report on {', '.join(missing)}")
    return findings


def run_pip_audit(batch: list[Pin]) -> list[Finding]:
    """Run pip-audit on one batch and return every vulnerability it found."""
    with tempfile.TemporaryDirectory() as directory:
        requirements = Path(directory) / "requirements.txt"
        report_file = Path(directory) / "report.json"
        requirements.write_text("".join(f"{pin}\n" for pin in batch), encoding="utf-8")
        command = [
            sys.executable,
            "-m",
            "pip_audit",
            "--requirement",
            str(requirements),
            # The locks list every package, so nothing is resolved or installed.
            "--no-deps",
            "--disable-pip",
            "--strict",
            "--vulnerability-service",
            "osv",
            "--progress-spinner",
            "off",
            # Exceptions are applied here, per package. --ignore-vuln would
            # hide an advisory in every package it covers.
            "--format",
            "json",
            "--output",
            str(report_file),
        ]
        status = subprocess.run(command, check=False).returncode  # noqa: S603 - no shell
        # 1 means it found a vulnerability, or that it failed.
        if status not in (0, 1):
            raise AuditError(f"pip-audit failed with exit status {status}")
        try:
            report = json.loads(report_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise AuditError("pip-audit gave no report") from None
    findings = _report_findings(report, batch)
    if status == 1 and not findings:
        raise AuditError("pip-audit failed with exit status 1 and reported no vulnerability")
    return findings


def _read(root: Path, name: str) -> str:
    try:
        return (root / name).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise AuditError(f"cannot read {name}: {error}") from None


def main(root: Path = ROOT) -> int:
    today = dt.datetime.now(dt.UTC).date()
    try:
        accepted = load_exceptions(_read(root, EXCEPTIONS), today)
        pins = [*uv_lock_pins(_read(root, UV_LOCK)), *release_pins(_read(root, RELEASE_LOCK))]
        check_exception_packages(accepted, pins)
        findings = [finding for batch in batches(pins) for finding in run_pip_audit(batch)]
    except AuditError as error:
        print(f"audit_dependencies: {error}", file=sys.stderr)
        return 1
    for item in accepted:
        print(f"Accepted until {item.expires.isoformat()}: {item.id} in {item.package}")
    covered = {(normalize(item.package), item.id) for item in accepted}
    # Keyed by pin and id, since pip-audit can report one advisory twice.
    open_findings = {
        (finding.pin, finding.id): finding
        for finding in findings
        if not any(
            (normalize(finding.pin.name), advisory) in covered
            for advisory in (finding.id, *finding.aliases)
        )
    }
    for finding in open_findings.values():
        print(finding)
    if open_findings:
        count = len(open_findings)
        noun, verb = ("vulnerability", "is") if count == 1 else ("vulnerabilities", "are")
        print(f"audit_dependencies: {count} known {noun} that {verb} not accepted", file=sys.stderr)
        return 1
    print(f"Audited {len(set(pins))} locked packages: no known vulnerability that is not accepted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

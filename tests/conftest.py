"""Fixtures for the claim-validator tests.

Every test starts from a claim set that is *known to be valid* and mutates
exactly one thing. That discipline is the point: if a test built its own broken
claim from scratch it could fail for a reason other than the one it names, and
would still pass. Starting from a valid baseline and changing one field means
the deviation under test is the only candidate explanation for the failure.

The baseline itself is exercised by `test_valid_claims_exit_zero`. Without that
positive control, a validator hard-coded to `return 1` would satisfy every
negative test in the file.
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml

_CODE_RE = re.compile(r"\[([a-z0-9-]+)\]")

_VALID_EMPIRICAL: dict[str, Any] = {
    "kind": "empirical",
    "id": "E-001",
    "text": "The measured quantity behaves as described.",
    "status": "supported",
    "scope": "Not swept: anything other than the single configuration measured.",
    "falsifier": "A run on the recorded parameters that disagrees with the stated bound.",
    "depends_on": [],
    "run_ids": ["20260101T000000Z-baseline"],
    "analysis_ref": None,
    "params_hash": None,
}

_VALID_THEOREM: dict[str, Any] = {
    "kind": "theorem",
    "id": "T-001",
    "text": "The construction satisfies the stated property.",
    "status": "supported",
    "scope": "The stated property only. Nothing is claimed about any other property.",
    "falsifier": "An adversary violating the property within the stated model.",
    "depends_on": [],
    "assumption": ["q-DLOG"],
    "model": "AGM",
    "setup": "universal",
    "proof_path": None,
    "machine_checked": None,
    "extractor_path": None,
}


def empirical(**overrides: Any) -> dict[str, Any]:
    return {**_VALID_EMPIRICAL, **overrides}


def theorem(**overrides: Any) -> dict[str, Any]:
    return {**_VALID_THEOREM, **overrides}


def without(claim: dict[str, Any], key: str) -> dict[str, Any]:
    """A copy of `claim` with `key` genuinely absent, not null."""
    if key not in claim:
        raise KeyError(f"{key!r} is not in the baseline claim; the test would prove nothing")
    stripped = dict(claim)
    del stripped[key]
    return stripped


@dataclass(frozen=True)
class Outcome:
    exit_code: int
    codes: frozenset[str]
    output: str

    def assert_rejected(self, code: str) -> None:
        assert self.exit_code != 0, f"expected a non-zero exit, got 0\n{self.output}"
        assert code in self.codes, (
            f"expected violation {code!r}, saw {sorted(self.codes)}\n{self.output}"
        )


@pytest.fixture
def write_claims(tmp_path: Path):
    def _write(*claims: dict[str, Any], name: str = "claims.yaml") -> Path:
        path = tmp_path / name
        path.write_text(yaml.safe_dump({"claims": list(claims)}, sort_keys=False), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def validate(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    """Run the validator in-process and report its exit code and violation codes."""

    def _run(*paths: Path, root: Path | None = None) -> Outcome:
        from zk_lab_core.validate_claims import main

        argv = ["--root", str(root if root is not None else tmp_path), *[str(p) for p in paths]]
        exit_code = main(argv)
        captured = capsys.readouterr()
        output = captured.out + captured.err
        return Outcome(exit_code, frozenset(_CODE_RE.findall(output)), output)

    return _run


@pytest.fixture
def validate_subprocess(tmp_path: Path):
    """Run the validator as a real process, to prove the exit status escapes."""

    def _run(*paths: Path, root: Path | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "zk_lab_core.validate_claims",
                "--root",
                str(root if root is not None else tmp_path),
                *[str(p) for p in paths],
            ],
            capture_output=True,
            text=True,
            check=False,
        )

    return _run

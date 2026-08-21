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
    "machine_checked": [],
    "extractor_path": None,
}


def assumption(name: str = "q-DLOG", **binds: str) -> dict[str, Any]:
    """A mapping-form assumption entry, optionally with backend bindings."""
    entry: dict[str, Any] = {"name": name}
    if binds:
        entry["binds"] = dict(binds)
    return entry


def check_record(**overrides: Any) -> dict[str, Any]:
    """A well-formed machine_checked entry. `entry` must exist on disk."""
    return {
        "backend": "lean4",
        "entry": "Proofs/Example.lean",
        "target": "Example.main_theorem",
        "toolchain": "lean4:4.9.0+mathlib:0" * 1,
        "role": "primary",
        **overrides,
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


# ---------------------------------------------------------------------------
# Experiment-runner fixtures
# ---------------------------------------------------------------------------

_MINIMAL_PARAMS: dict[str, Any] = {
    "curve": "bls12-381",
    "field": "scalar",
    "security_level_bits": 128,
    "circuit_size": 1048576,
    "proof_system": "plonk",
    "proof_system_commit": "0" * 40,
}

#: A command that behaves like a well-formed experiment: writes something into
#: raw/ and leaves a metrics.json behind.
GOOD_COMMAND = [
    sys.executable,
    "-c",
    (
        "import json,os,pathlib;"
        "run=pathlib.Path(os.environ['ZK_RUN_DIR']);"
        "(run/'raw'/'trace.txt').write_text('trace');"
        "(run/'metrics.json').write_text(json.dumps({'ok': True}))"
    ),
]

#: A command that exits cleanly but leaves no metrics.json. The runner must
#: treat that as a failed run, not a successful one.
SILENT_COMMAND = [sys.executable, "-c", "pass"]


def params(**overrides: Any) -> dict[str, Any]:
    return {**_MINIMAL_PARAMS, **overrides}


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    """A clean git repository with one commit."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    (repo / "tracked.txt").write_text("original\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "initial")
    return repo


@pytest.fixture
def dirty(git_repo: Path):
    def _dirty() -> None:
        (git_repo / "tracked.txt").write_text("modified\n", encoding="utf-8")

    return _dirty


@pytest.fixture
def make_config(tmp_path: Path):
    """Write a runner config *outside* the repository under test.

    Deliberate: an untracked file inside the tree makes it dirty, and the runner
    refuses a dirty tree. If configs lived in the repo, every test that rewrites
    one would start failing for dirtiness rather than for the reason it names,
    and would still be green. Dirtiness itself is covered by its own tests.
    """

    def _make(name: str = "config.yaml", **overrides: Any) -> Path:
        config: dict[str, Any] = {
            "slug": "unit-test",
            "seed": 4242,
            "params": params(),
            "command": GOOD_COMMAND,
        }
        config.update(overrides)
        path = tmp_path / name
        path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
        return path

    return _make


@pytest.fixture
def run_experiment(git_repo: Path, capsys: pytest.CaptureFixture[str]):
    def _run(config: Path, *flags: str, root: Path | None = None) -> Outcome:
        from zk_lab_core.run_experiment import main

        where = root if root is not None else git_repo
        exit_code = main(["--config", str(config), "--root", str(where), *flags])
        captured = capsys.readouterr()
        return Outcome(exit_code, frozenset(_CODE_RE.findall(captured.out + captured.err)),
                       captured.out + captured.err)

    return _run


def run_dirs(repo: Path) -> list[Path]:
    root = repo / "40-runs"
    return sorted(p for p in root.iterdir() if p.is_dir()) if root.exists() else []


@pytest.fixture
def dep_repo(tmp_path: Path):
    """A throwaway git checkout standing in for a proof-system dependency."""

    def _make(name: str) -> tuple[Path, str]:
        path = tmp_path / name
        path.mkdir()

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-C", str(path), *args], check=True, capture_output=True, text=True
            ).stdout.strip()

        git("init", "-q", "-b", "main")
        git("config", "user.email", "t@example.invalid")
        git("config", "user.name", "t")
        (path / "src.rs").write_text("// stand-in\n", encoding="utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", "dep")
        return path, git("rev-parse", "HEAD")

    return _make

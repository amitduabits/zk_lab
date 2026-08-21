#!/usr/bin/env python3
"""Break each verifier rule on purpose and confirm some test notices.

This repository's core principle is that an acceptance criterion is a command
that exits non-zero when violated. A green test suite does not establish that;
a suite of tautologies is also green. What establishes it is that disabling a
rule turns the suite red.

A mutation that SURVIVES is a hole: the suite would stay green with that rule
switched off, so the rule is not actually gated. Fix the tests, not this file.

Not wired into CI. Run it when adding or changing a verifier rule:

    python tools/mutation_check.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Mutation:
    name: str
    module: str
    old: str
    new: str


MUTATIONS: tuple[Mutation, ...] = (
    Mutation("machine_checked presence rule disabled", "validate_claims.py",
             "claim.machine_checked is MISSING", "False"),
    Mutation("scope/falsifier blank check disabled", "validate_claims.py",
             "def _check_prose(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_prose(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("cycle detection disabled", "validate_claims.py",
             "    WHITE, GREY, BLACK = 0, 1, 2",
             "    return\n    WHITE, GREY, BLACK = 0, 1, 2"),
    Mutation("supported-dependency rule disabled", "validate_claims.py",
             'if claim.status != "supported":\n            continue',
             "if True:\n            continue"),
    Mutation("path existence check disabled", "validate_claims.py",
             "def _check_paths(claim: BaseClaim, root: Path, out: list[Violation]) -> None:",
             "def _check_paths(claim: BaseClaim, root: Path, out: list[Violation]) -> None:\n"
             "    return"),
    Mutation("empty-assumption rule disabled", "validate_claims.py",
             "def _check_assumptions(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_assumptions(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("violations exit zero", "validate_claims.py",
             "EXIT_VIOLATIONS = 1", "EXIT_VIOLATIONS = 0"),
    Mutation("unknown-dependency rule disabled", "validate_claims.py",
             "if dep not in index:", "if False:"),
    Mutation("duplicate-id rule disabled", "validate_claims.py",
             "if cid in index:", "if False:"),
    Mutation("enum checks disabled", "validate_claims.py",
             "def _check_enums(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_enums(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("required-field presence disabled", "validate_claims.py",
             "if value is MISSING:", "if False:"),
    Mutation("unknown-field rejection disabled", "schema.py",
             "if key not in known:", "if False:"),
    Mutation("validator rejects everything", "validate_claims.py",
             "    return out\n\n\ndef _parser",
             "    out.append(Violation(V.MISSING_FIELD, 'x', 'x'))\n"
             "    return out\n\n\ndef _parser"),
)


def run_one(mutation: Mutation, work: Path) -> tuple[bool, str]:
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(
        REPO, work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv")
    )
    target = work / "src" / "zk_lab_core" / mutation.module
    text = target.read_text(encoding="utf-8")
    if mutation.old not in text:
        return False, "mutation pattern not found; this file is stale"
    target.write_text(text.replace(mutation.old, mutation.new, 1), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider"],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )
    summary = next(
        (ln for ln in reversed(result.stdout.splitlines()) if "passed" in ln or "failed" in ln),
        "no pytest summary",
    )
    return result.returncode != 0, summary


def main() -> int:
    work = Path("/tmp/zk-lab-core-mutation")
    holes: list[str] = []
    for mutation in MUTATIONS:
        caught, summary = run_one(mutation, work)
        if not caught:
            holes.append(mutation.name)
        print(f"  {'CAUGHT' if caught else 'SURVIVED':9} {mutation.name}  ->  {summary}")
    shutil.rmtree(work, ignore_errors=True)
    print()
    if holes:
        print(f"{len(holes)} mutation(s) survived; these rules are not gated:")
        for hole in holes:
            print(f"  - {hole}")
        return 1
    print(f"all {len(MUTATIONS)} mutations caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""The one pin that can only be checked while CI is provisioning.

EasyCrypt is built from a git tag. A tag is a mutable ref, and nothing
downstream of the build records which commit it was: opam installs the result as
``easycrypt.~dev``, and the binary itself answers ``git-hash: r2026.07`` -- the
tag name, embedded at build time. So the adapter, the toolchain string a claim
pins, and proofs_report.json would all read identically against different
source. The tag-to-commit binding is checkable exactly once, in the window
between cloning and building, and nowhere else.

That check lives here rather than in an inline shell comparison in gate.yml for
one reason: the workflow tests can read gate.yml, not run it, so a comparison
written in shell is a rule nothing gates. Deleting it would leave the suite
green. Here it is a function with tests, and tools/mutation_check.py can switch
it off and watch the suite go red -- the same standard every other rule in this
repository is held to.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import yaml

#: What `git rev-parse HEAD` prints. Abbreviations are refused on both sides:
#: they collide, and an abbreviated expectation would simply never match.
FULL_SHA = re.compile(r"\A[0-9a-f]{40}\Z")

EXIT_OK = 0
EXIT_PROBLEMS = 1


def load(path: str | Path = "toolchains.yaml") -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def easycrypt_commit_problems(observed: object, expected: object) -> list[str]:
    """Everything wrong with a tag-to-commit binding, or an empty list.

    Both sides are shape-checked, not just compared. `git rev-parse HEAD` in a
    directory that is not a checkout prints nothing useful, and comparing one
    empty string against another is a check that passes when it should fail.
    """
    problems: list[str] = []
    # One rule over both sides, not one rule each. Two separate shape checks
    # mask each other: the only input either can catch alone is a pair that is
    # equal and unusable, and then both fire. A rule no single mutation can
    # isolate is a rule the harness cannot gate, so there is one of them.
    for label, value in (
        ("toolchains.yaml records easycrypt rev_commit", expected),
        ("the easycrypt checkout reported", observed),
    ):
        if not isinstance(value, str) or not FULL_SHA.match(value):
            problems.append(
                f"{label} {value!r}, which is not a full 40-character lowercase commit "
                "sha; comparing two of those is a check that passes when it should fail"
            )
    if not problems and observed != expected:
        problems.append(
            f"the easycrypt tag now resolves to {observed}, but toolchains.yaml records "
            f"{expected}. The tag has moved: this is different source. Re-exercise the "
            "toolchain and update rev_commit; do not widen the pin."
        )
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--toolchains", default="toolchains.yaml")
    parser.add_argument(
        "--check-easycrypt-commit",
        metavar="SHA",
        required=True,
        help="the sha `git rev-parse HEAD` reported in the EasyCrypt checkout",
    )
    args = parser.parse_args(argv)

    pins = load(args.toolchains)
    problems = easycrypt_commit_problems(
        args.check_easycrypt_commit, pins.get("easycrypt", {}).get("rev_commit")
    )
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return EXIT_PROBLEMS
    print(f"easycrypt {pins['easycrypt']['rev']} = {args.check_easycrypt_commit}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

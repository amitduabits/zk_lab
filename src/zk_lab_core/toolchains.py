"""The pins that can only be checked while CI is provisioning.

EasyCrypt is built from a git tag. A tag is a mutable ref, and nothing
downstream of the build records which commit it was: opam installs the result as
``easycrypt.~dev``, and the binary itself answers ``git-hash: r2026.07`` -- the
tag name, embedded at build time. So the adapter, the toolchain string a claim
pins, and proofs_report.json would all read identically against different
source. Confirmed rather than inferred: a ``strings`` sweep of the 154 MB
executable finds the tag name once and neither the commit nor the tag object.

There are two different questions here and they are not interchangeable.

``--check-easycrypt-commit`` compares what the *clone* resolved to. That asks
upstream: does ``r2026.07`` still point where it did. It runs on every proofs
run, cold or warm, so a tag that moves fails the run it moves under.

``--check-installed-easycrypt-commit`` compares what *opam recorded building*.
That asks this machine: was the easycrypt that is about to check the proofs
built from the recorded commit. On a warm run the binary comes out of the opam
cache and the clone never touches it, so this is the only one of the two that is
about the toolchain doing the work.

Neither subsumes the other. The first catches upstream drift, the second catches
a cache holding something else, and a run wants both.

These checks live here rather than in inline shell comparisons in gate.yml for
one reason: the workflow tests can read gate.yml, not run it, so a comparison
written in shell is a rule nothing gates. Deleting it would leave the suite
green. Here they are functions with tests, and tools/mutation_check.py can
switch them off and watch the suite go red -- the same standard every other rule
in this repository is held to.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import yaml

#: What `git rev-parse HEAD` prints. Abbreviations are refused on both sides:
#: they collide, and an abbreviated expectation would simply never match.
FULL_SHA = re.compile(r"\A[0-9a-f]{40}\Z")

#: What `lean --version` prints: `commit 8f9843a4a5fe`, twelve characters. It is
#: an abbreviation, which is all the binary offers, and abbreviations collide in
#: principle -- so toolchains.yaml also records the full sha it abbreviates and a
#: test holds the two together.
LEAN_COMMIT = re.compile(r"\A[0-9a-f]{12}\Z")

#: elan's shims exit 0 when they fail and print `no default toolchain
#: configured`, so nothing here may read an exit status. The commit is extracted
#: by pattern, and anything that is not a commit becomes the empty string, which
#: the shape rule refuses.
LEAN_VERSION_COMMAND: tuple[str, ...] = ("lean", "--version")
_LEAN_COMMIT_RE = re.compile(r"\bcommit ([0-9a-f]{7,40})\b")

#: The opam switch gate.yml creates. `opam show` without a switch answers about
#: whichever switch happens to be current, which in a fresh workflow step is not
#: necessarily this one. A test holds this name and the workflow's together.
OPAM_SWITCH = "ec"

#: opam is the only thing on the machine that knows which commit easycrypt was
#: built from. Measured: with the switch's sources/easycrypt checkout absent, or
#: with its .git absent, this prints nothing and exits 0.
OPAM_SHOW_SOURCE_HASH: tuple[str, ...] = (
    "opam", "show", f"--switch={OPAM_SWITCH}", "easycrypt", "--field=source-hash",
)

#: Where an observed commit came from. The shape rule is identical for both;
#: what differs is what a mismatch means, and a message naming the wrong cause
#: sends the reader to the wrong place -- upstream when the cache is at fault,
#: or the cache when upstream is.
CHECKOUT = "checkout"
INSTALLED = "installed"

_ORIGIN_LABEL = {
    CHECKOUT: "the easycrypt checkout reported",
    INSTALLED: "opam reports the installed easycrypt was built from",
}

#: What a passing check actually established. Two checks that answer different
#: questions must not report success in identical words: the log is where a
#: reader finds out which one ran, and "easycrypt r2026.07 = ad94f3f" twice says
#: nothing about which of the two questions was asked.
_ORIGIN_SOURCE = {
    CHECKOUT: "the clone, so the tag still resolves here upstream",
    INSTALLED: "opam, so this is the build that will check the proofs",
}

_ORIGIN_MISMATCH = {
    CHECKOUT: (
        "the easycrypt tag now resolves to {observed}, but toolchains.yaml records "
        "{expected}. The tag has moved: this is different source. Re-exercise the "
        "toolchain and update rev_commit; do not widen the pin."
    ),
    INSTALLED: (
        "the installed easycrypt was built from {observed}, but toolchains.yaml "
        "records {expected}. The binary that is about to check the proofs is not the "
        "one this pin names; on a warm run it came from the cache, so the cache holds "
        "different source. Do not trust this run's results."
    ),
}

EXIT_OK = 0
EXIT_PROBLEMS = 1


def load(path: str | Path = "toolchains.yaml") -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def easycrypt_commit_problems(
    observed: object, expected: object, origin: str = CHECKOUT
) -> list[str]:
    """Everything wrong with a tag-to-commit binding, or an empty list.

    Both sides are shape-checked, not just compared. `git rev-parse HEAD` in a
    directory that is not a checkout prints nothing useful, and `opam show
    --field=source-hash` prints nothing at all when the switch's source checkout
    is gone -- and exits 0 while doing it. Comparing one empty string against
    another is a check that passes when it should fail.
    """
    problems: list[str] = []
    # One rule over both sides, not one rule each. Two separate shape checks
    # mask each other: the only input either can catch alone is a pair that is
    # equal and unusable, and then both fire. A rule no single mutation can
    # isolate is a rule the harness cannot gate, so there is one of them.
    for label, value in (
        ("toolchains.yaml records easycrypt rev_commit", expected),
        (_ORIGIN_LABEL[origin], observed),
    ):
        if not isinstance(value, str) or not FULL_SHA.match(value):
            problems.append(
                f"{label} {value!r}, which is not a full 40-character lowercase commit "
                "sha; comparing two of those is a check that passes when it should fail"
            )
    if not problems and observed != expected:
        problems.append(_ORIGIN_MISMATCH[origin].format(observed=observed, expected=expected))
    return problems


def lean_commit_problems(observed: object, expected: object) -> list[str]:
    """Everything wrong with the Lean commit binding, or an empty list.

    Deliberately separate from easycrypt_commit_problems rather than sharing a
    generic helper: the shapes differ (twelve characters against forty), the
    causes differ, and a mismatch message that named the wrong cause would send
    the reader to the wrong place. One rule over both sides, on the same
    reasoning as its EasyCrypt counterpart.
    """
    problems: list[str] = []
    for label, value in (
        ("toolchains.yaml records lean4 lean_commit", expected),
        ("lean --version reported", observed),
    ):
        if not isinstance(value, str) or not LEAN_COMMIT.match(value):
            problems.append(
                f"{label} {value!r}, which is not the twelve-character lowercase commit "
                "`lean --version` prints; comparing two of those checks nothing. An empty "
                "one usually means elan's shim failed and exited 0 anyway"
            )
    if not problems and observed != expected:
        problems.append(
            f"lean reports commit {observed}, but toolchains.yaml records {expected}. "
            f"elan installed a different build under the same toolchain name. Re-exercise "
            "the fixtures and update lean_commit; do not widen the pin."
        )
    return problems


def _run_opam(command: Sequence[str]) -> str:
    """stdout only. opam writes warnings to stderr and they are not the answer."""
    return subprocess.run(list(command), capture_output=True, text=True, check=False).stdout


def installed_easycrypt_commit(run: Callable[[Sequence[str]], str] = _run_opam) -> str:
    """The commit opam recorded building easycrypt from, or an empty string.

    The empty string is returned as-is rather than raising, because "opam could
    not answer" is exactly the case a shell comparison would silently read as
    "nothing wrong". It travels into easycrypt_commit_problems, which refuses it.
    """
    return run(OPAM_SHOW_SOURCE_HASH).strip()


def observed_lean_commit(run: Callable[[Sequence[str]], str] = _run_opam) -> str:
    """The commit `lean --version` names, or an empty string.

    Empty is returned rather than raised for the same reason opam's empty answer
    is: "the shim printed something that is not a version" has to reach the
    checker, which refuses it, instead of being swallowed here.
    """
    match = _LEAN_COMMIT_RE.search(run(LEAN_VERSION_COMMAND))
    return match.group(1) if match else ""


def main(
    argv: list[str] | None = None, run: Callable[[Sequence[str]], str] = _run_opam
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--toolchains", default="toolchains.yaml")
    # Exactly one mode, and argparse enforces it. A run with no mode that exited
    # zero would be a step that looks like a check and is not one.
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--check-easycrypt-commit",
        metavar="SHA",
        help="the sha `git rev-parse HEAD` reported in the EasyCrypt checkout",
    )
    mode.add_argument(
        "--check-installed-easycrypt-commit",
        action="store_true",
        help="ask opam which commit the installed easycrypt was built from",
    )
    mode.add_argument(
        "--check-lean-commit",
        action="store_true",
        help="ask `lean --version` which build elan installed",
    )
    mode.add_argument(
        "--print-easycrypt-pin",
        action="store_true",
        help="print the pin before the clone, so a clone that dies is still legible",
    )
    args = parser.parse_args(argv)

    pins = load(args.toolchains)
    easycrypt = pins.get("easycrypt", {})
    recorded = easycrypt.get("rev_commit")
    problems: list[str] = []
    observed: object = recorded
    origin = INSTALLED if args.check_installed_easycrypt_commit else CHECKOUT

    if args.print_easycrypt_pin:
        # Shape-checked against itself, so a blanked pin is refused here too
        # rather than printed as though it named something.
        problems += easycrypt_commit_problems(recorded, recorded)
        if not problems:
            print("easycrypt pin, from toolchains.yaml:")
            print(f"  git    {easycrypt.get('git')}")
            print(f"  rev    {easycrypt.get('rev')}")
            print(f"  commit {recorded}")
            print(
                "a clone failing after this line means the tag is no longer resolvable "
                "upstream under that name; a clone that succeeds at a different commit "
                "is a moved tag, and the next step says so"
            )
    if args.check_easycrypt_commit:
        observed = args.check_easycrypt_commit
        problems += easycrypt_commit_problems(observed, recorded, origin=CHECKOUT)
    # Each branch names its own origin rather than sharing one variable. They are
    # two rules, and a single mutation has to be able to switch off exactly one.
    if args.check_installed_easycrypt_commit:
        observed = installed_easycrypt_commit(run)
        problems += easycrypt_commit_problems(observed, recorded, origin=INSTALLED)
    if args.check_lean_commit:
        observed = observed_lean_commit(run)
        problems += lean_commit_problems(observed, pins.get("lean4", {}).get("lean_commit"))

    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return EXIT_PROBLEMS
    if args.check_lean_commit:
        print(f"lean4 {pins['lean4']['expect_version']} = {observed} -- from lean --version")
    elif not args.print_easycrypt_pin:
        print(f"easycrypt {easycrypt['rev']} = {observed} -- from {_ORIGIN_SOURCE[origin]}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())

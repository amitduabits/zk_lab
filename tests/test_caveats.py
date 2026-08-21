"""CAVEATS.md is part of the gate, so it is checked like part of the gate.

What these tests can do is narrow, and saying so is the point. They check that
the document exists, that the README points at it, that a caveat has not been
quietly dropped, and that the requirement it puts on paper repositories is
carried by the file a paper repository actually copies. They cannot check that
any sentence in it is true. Truth here comes from the runs the document cites;
these tests only stop the document, the link, or the warning disappearing.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CAVEATS = REPO_ROOT / "CAVEATS.md"
README = REPO_ROOT / "README.md"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "gate.yml"

#: Nine at 002-FINISH-8b. Adding one is fine; losing one is what this catches.
CAVEAT_COUNT = 9


@pytest.fixture(scope="module")
def caveats() -> str:
    assert CAVEATS.is_file(), "CAVEATS.md is gone; a green badge now says more than the gate does"
    return CAVEATS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def readme() -> str:
    return README.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_the_readme_points_at_the_caveats_document(readme):
    """Nobody navigates to a file they were not told about. The README names it
    once, deliberately: a single mention is a rule a single edit can break, and
    therefore a rule the mutation harness can gate."""
    assert "CAVEATS.md" in readme, (
        "README does not link CAVEATS.md, so the only thing a reader meets is the "
        "badge, and the badge overstates what the gate establishes"
    )


def test_no_caveat_has_been_quietly_dropped(caveats):
    """A one-line CAVEATS.md would satisfy the link test and establish nothing.

    Counting sections is a weak check and is meant to be: it cannot tell a
    weakened caveat from a strengthened one. What it does catch is deletion,
    which is the way documents like this actually decay.
    """
    sections = [line for line in caveats.splitlines() if line.startswith("## ")]
    assert len(sections) >= CAVEAT_COUNT, (
        f"{len(sections)} caveats recorded, expected at least {CAVEAT_COUNT}. "
        "A caveat is removed when the thing it describes has been established, "
        "and then this number goes down deliberately, in the same commit."
    )


def test_the_paper_template_report_requirement_is_stated(caveats):
    """The live hole, named rather than implied."""
    assert "if-no-files-found: error" in caveats, (
        "CAVEATS.md no longer tells a paper repository to fail on a missing "
        "proofs_report.json, which is the hole section 2 exists to record"
    )


def test_the_report_requirement_travels_with_the_workflow(workflow_text):
    """A paper repository copies gate.yml, not this test file.

    The requirement has to live in the artifact that gets copied, or it is a note
    in a repository nobody clones. Same reasoning that put the ZK_REQUIRE_CLAIMS
    warning in the workflow rather than only in the README.
    """
    assert "if-no-files-found: error" in workflow_text, (
        "gate.yml does not tell a paper repository to set if-no-files-found: "
        "error, so the copied workflow silently swallows a missing report"
    )
    assert "CAVEATS.md" in workflow_text, "the copied workflow does not say where the reasoning is"


def test_core_itself_still_ignores_a_missing_report(workflow_text):
    """The requirement is on paper repositories, not on core. Core holds no
    claims, writes no report, and `error` here would fail every run -- including
    the green ones this whole demonstration rested on."""
    assert "          if-no-files-found: ignore" in workflow_text

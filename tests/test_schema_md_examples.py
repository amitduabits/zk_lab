"""The two EXAMPLE claims in schema.md must actually validate.

Documentation that shows a shape the validator would reject is worse than no
documentation, because a reader copies it and then argues with the gate. These
tests run the documented examples through the real validator.

They also pin the other direction: this repository holds no claims of its own,
and the test below is what keeps it that way.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from zk_lab_core.schema import BACKENDS, ROLES, CheckRecord
from zk_lab_core.validate_claims import main

REPO_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_MD = REPO_ROOT / "schema.md"

_FENCE = re.compile(r"```yaml\n(.*?)```", re.DOTALL)


def _example_blocks() -> list[str]:
    return [
        block
        for block in _FENCE.findall(SCHEMA_MD.read_text(encoding="utf-8"))
        if "EXAMPLE ONLY" in block
    ]


def test_schema_md_carries_exactly_two_examples():
    """Guards the tests below against silently finding nothing to check, and
    guards the repository against acquiring a third example claim."""
    assert len(_example_blocks()) == 2


@pytest.mark.parametrize("index", [0, 1])
def test_documented_example_validates(index, tmp_path: Path, capsys):
    block = _example_blocks()[index]
    path = tmp_path / "example.yaml"
    path.write_text(block, encoding="utf-8")
    exit_code = main(["--root", str(tmp_path), str(path)])
    assert exit_code == 0, capsys.readouterr().out


@pytest.mark.parametrize("index", [0, 1])
def test_documented_example_is_marked_as_an_example(index):
    document = yaml.safe_load(_example_blocks()[index])
    for claim in document["claims"]:
        assert claim["id"].startswith("EXAMPLE-"), (
            "an example claim must be unmistakable as one, in its id and not only in a comment"
        )


def test_repository_holds_no_claim_files():
    """Nothing paper-specific belongs in core, and this is the check that says so."""
    found = [
        path
        for pattern in ("**/*.yaml", "**/*.yml")
        for path in REPO_ROOT.glob(pattern)
        if ".git" not in path.parts
        and ".github" not in path.parts
        and _looks_like_claims(path)
    ]
    assert found == [], f"claim files do not belong in core: {found}"


def _looks_like_claims(path: Path) -> bool:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError):
        return False
    return isinstance(document, dict) and "claims" in document


def test_documented_check_record_shape_matches_the_schema():
    """The check-record snippet in schema.md is not a claim, so the example
    tests above skip it. It can still drift, so it is checked here."""
    blocks = [
        block
        for block in _FENCE.findall(SCHEMA_MD.read_text(encoding="utf-8"))
        if block.lstrip().startswith("machine_checked:")
    ]
    assert len(blocks) == 1, "expected exactly one machine_checked snippet in schema.md"
    records = yaml.safe_load(blocks[0])["machine_checked"]
    assert records, "the snippet must show at least one record"
    for record in records:
        assert set(record) == set(CheckRecord.FIELDS), (
            f"documented record keys {sorted(record)} do not match the schema "
            f"{sorted(CheckRecord.FIELDS)}"
        )
        assert record["backend"] in BACKENDS
        assert record["role"] in ROLES
    assert {r["role"] for r in records} == set(ROLES), (
        "the snippet should show both roles, since the primary/crosscheck "
        "distinction is the reason the field is a list"
    )

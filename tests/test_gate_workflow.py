"""The gate's own shape is checked, because the gate is the artifact.

A workflow can be weakened in ways that leave every test green: mark the slow
job `continue-on-error`, add `if: github.event_name != 'pull_request'`, drop a
step. These tests are the mechanical version of "the proof job is not optional".
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "gate.yml"
TOOLCHAINS = REPO_ROOT / "toolchains.yaml"


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def raw() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


def test_both_jobs_exist(workflow):
    assert set(workflow["jobs"]) == {"gate", "proofs"}


def test_the_gate_runs_ruff_pytest_and_validate_claims(workflow):
    names = [step.get("name", "") for step in workflow["jobs"]["gate"]["steps"]]
    assert "ruff" in names
    assert "pytest" in names
    assert "validate_claims" in names


def test_the_proofs_job_runs_check_proofs(workflow):
    names = [step.get("name", "") for step in workflow["jobs"]["proofs"]["steps"]]
    assert "check_proofs" in names
    assert "Backend fixture tests" in names


def test_no_step_or_job_is_allowed_to_soft_fail(raw):
    assert "continue-on-error" not in raw, (
        "a step that may fail without failing the build is not part of a gate"
    )


def test_the_proofs_job_is_not_conditional(workflow):
    proofs = workflow["jobs"]["proofs"]
    assert "if" not in proofs, "the proof gate must not be conditional on the event or branch"
    for step in proofs["steps"]:
        condition = step.get("if")
        if condition is None:
            continue
        assert step.get("uses", "").startswith("actions/upload-artifact"), (
            f"only artifact upload may be conditional; step {step.get('name')!r} is not"
        )


def test_the_proofs_job_verifies_versions_before_running_checks(workflow):
    names = [step.get("name", "") for step in workflow["jobs"]["proofs"]["steps"]]
    assert names.index("Verify every assistant is present at its pinned version") < names.index(
        "Backend fixture tests"
    ), "a half-provisioned runner must fail before any check is attributed to it"


def test_the_two_jobs_partition_the_suite_by_marker(raw):
    assert "-m 'not toolchain'" in raw
    assert "-m toolchain" in raw
    assert "every test belongs to exactly one job" in raw, (
        "without the partition check, a test could be selected by neither job"
    )


def test_the_lean_fixture_pins_the_same_toolchain_as_ci():
    pins = yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))
    declared = (
        REPO_ROOT / "tests" / "fixtures" / "lean4" / "lean-toolchain"
    ).read_text(encoding="utf-8").strip()
    assert declared == pins["lean4"]["toolchain"], (
        "the fixture project would be built with a Lean other than the one CI "
        "provisions, so its result would not be evidence about the pinned one"
    )


def test_claims_requirement_switch_is_documented_in_the_workflow(raw):
    assert "ZK_REQUIRE_CLAIMS" in raw
    assert raw.count("ZK_REQUIRE_CLAIMS") >= 3, (
        "the switch guards both the claims step and the proof step; a paper "
        "repository that misses one gets a step that verifies nothing"
    )

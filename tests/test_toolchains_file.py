"""toolchains.yaml is the single source of the pins, so it is checked like one."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from zk_lab_core.schema import BACKENDS

TOOLCHAINS = Path(__file__).resolve().parent.parent / "toolchains.yaml"


@pytest.fixture(scope="module")
def pins() -> dict:
    return yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))


def test_every_backend_is_pinned(pins):
    assert set(pins) == set(BACKENDS), (
        "CI provisions exactly the backends the schema accepts, or the gate is "
        "narrower than the claims it checks"
    )


@pytest.mark.parametrize("backend", BACKENDS)
def test_each_pin_states_the_version_to_expect(backend, pins):
    expected = pins[backend].get("expect_version")
    assert isinstance(expected, str) and expected.strip(), (
        f"{backend} must state expect_version, so CI can assert it provisioned "
        "the version it meant to rather than whatever it got"
    )


def test_easycrypt_pins_its_solver_set(pins):
    """An EasyCrypt proof is trust-relative to the solvers that discharged it."""
    solvers = pins["easycrypt"].get("solvers")
    assert isinstance(solvers, dict) and solvers
    assert all(isinstance(v, str) and v.strip() for v in solvers.values())


def test_the_placeholder_warning_is_still_present_until_the_pins_are_agreed():
    """Delete this test in the same commit that replaces the placeholders."""
    assert "TODO-CONFIRM" in TOOLCHAINS.read_text(encoding="utf-8"), (
        "if the pins have been agreed, remove the TODO-CONFIRM banner and this "
        "test together; if they have not, leave the banner where reviewers see it"
    )

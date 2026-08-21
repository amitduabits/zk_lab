"""toolchains.yaml is the single source of the pins, so it is checked like one.

Every value in that file was installed and exercised before it was written down.
These tests keep it that way: they check the shape, and they check that gate.yml
does not reach for commands the real toolchains do not have.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
import yaml

from zk_lab_core.schema import BACKENDS

REPO_ROOT = Path(__file__).resolve().parent.parent
TOOLCHAINS = REPO_ROOT / "toolchains.yaml"
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "gate.yml"


@pytest.fixture(scope="module")
def pins() -> dict:
    return yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def workflow_text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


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


@pytest.mark.parametrize("backend", BACKENDS)
def test_each_pin_says_whether_it_is_pinned_or_merely_asserted(backend, pins):
    """A version that comes from the runner image is not pinned, and the file
    must not let the two be confused: one fails the install, the other fails a
    later assertion after an image bump."""
    assert pins[backend].get("provisioning") in {"pinned", "asserted"}


def test_lean_records_its_mathlib_revision_even_when_there_is_none(pins):
    """Present-and-null, not absent. Same rule as a theorem's machine_checked
    list: an omitted key is invisible in review."""
    assert "mathlib_rev" in pins["lean4"]


def test_easycrypt_pins_its_solver_set_exactly_as_the_tool_reports_it(pins):
    """An EasyCrypt proof is trust-relative to the solvers that discharged it,
    so the set is part of the pin, in the tool's own Name@Version spelling."""
    solvers = pins["easycrypt"]["solvers"]
    assert isinstance(solvers, list) and solvers
    for entry in solvers:
        assert re.fullmatch(r"[A-Za-z][\w+\-]*(\[[^\]]+\])?@[0-9][^\s,]*", entry), entry
    assert len(set(solvers)) == len(solvers), "duplicate solver entry"
    assert any("[" in s for s in solvers), (
        "the bracketed prover variants are separate entries in the trusted set; "
        "a list without them is the under-report this file exists to prevent"
    )


def test_no_placeholders_remain(pins):
    """The TODO-CONFIRM banner was removed once every value was verified. If a
    placeholder ever comes back, so must the banner."""
    raw = TOOLCHAINS.read_text(encoding="utf-8")
    assert "TODO-CONFIRM" not in raw
    for marker in ("PLACEHOLDER", "FIXME", "XXX", "<fill", "TBD"):
        assert marker not in raw, f"{marker} in toolchains.yaml but no banner warning about it"


# --------------------------------------------------------------------------
# gate.yml must not invoke commands the real toolchains do not have
# --------------------------------------------------------------------------


def test_gate_does_not_call_easycrypt_version(workflow_text):
    """Regression. EasyCrypt has no --version flag: it answers
    `Error: easycrypt: unknown option '--version'`. The workflow used to verify
    its version that way, which would have failed the job on every run."""
    assert "easycrypt --version" not in workflow_text


def test_gate_installs_the_system_dependency_easycrypt_actually_needs(workflow_text):
    """EasyCrypt pulls in bitwuzla-cxx, and opam refuses to build it without
    mpfr headers. Observed, not guessed: the first provisioning attempt stopped
    exactly there."""
    assert "libmpfr-dev" in workflow_text


def test_gate_answers_opams_system_package_prompt(workflow_text):
    """OPAMYES alone does not cover the depext prompt; opam stops and the
    install silently does not happen."""
    assert "depext-run-installs=true" in workflow_text


def test_gate_verifies_versions_through_the_adapters(workflow_text):
    """Rather than through bare --version calls. elan's shims exit 0 when they
    fail, so a shell check on exit status proves nothing, and verifying through
    the adapters means CI exercises the same code path check_proofs will."""
    assert "from zk_lab_core.backends import load_all" in workflow_text
    assert "cls().available()" in workflow_text


def test_gate_verifies_the_solver_set(workflow_text):
    assert "Verify the EasyCrypt solver set" in workflow_text
    assert "parse_solvers" in workflow_text


def test_gate_provisions_the_versions_toolchains_yaml_names(pins, workflow_text):
    assert pins["easycrypt"]["rev"] in workflow_text or "EC_REV" in workflow_text
    assert "LEAN_TOOLCHAIN" in workflow_text
    assert "OCAML_VERSION" in workflow_text
    assert "WHY3_VERSION" in workflow_text


# --------------------------------------------------------------------------
# Cache correctness. A cache key that omits an input the cached artifacts were
# built from lets a change restore the old cache and silently not take effect.
# That happened: run #3 went green in 65 seconds having provisioned nothing,
# because the key covered only toolchains.yaml.
# --------------------------------------------------------------------------

CACHE_INPUTS = (
    "toolchains.yaml",
    ".github/workflows/gate.yml",
    "tests/fixtures/lean4/lean-toolchain",
)


def _cache_keys(workflow_text: str) -> list[str]:
    return [line.strip() for line in workflow_text.splitlines() if line.strip().startswith("key:")]


def test_there_are_cache_keys_to_check(workflow_text):
    assert len(_cache_keys(workflow_text)) == 2, "expected an elan cache and an opam cache"


@pytest.mark.parametrize("source", CACHE_INPUTS)
def test_every_cache_key_covers_every_provisioning_input(source, workflow_text):
    for key in _cache_keys(workflow_text):
        assert source in key, f"cache key does not cover {source}: {key}"


def test_cache_keys_are_pinned_to_the_runner_image(workflow_text):
    """The opam cache is ~985 MB of natively compiled OCaml binaries built
    against one image. runner.os is only 'Linux' and does not distinguish one
    image from the next."""
    for key in _cache_keys(workflow_text):
        assert "env.ImageOS" in key, key


def test_the_runner_image_does_not_float(workflow_text):
    """ubuntu-latest moves without a commit, which would move the base under a
    cache keyed on ImageOS only at the family level."""
    assert "ubuntu-latest" not in workflow_text
    assert "runs-on: ubuntu-24.04" in workflow_text


# --------------------------------------------------------------------------
# Anything asserted must also be pinned to the installer
# --------------------------------------------------------------------------


def test_alt_ergo_is_pinned_and_matches_what_is_asserted(pins, workflow_text):
    """It was installed unpinned while its version was asserted. A cold rebuild
    after an upstream release would install one version and assert another."""
    version = pins["easycrypt"]["alt_ergo"]
    assert isinstance(version, str) and version.strip()
    assert f"Alt-Ergo@{version}" in pins["easycrypt"]["solvers"], (
        "the pinned Alt-Ergo version is not the one the solver set asserts"
    )
    assert "ALT_ERGO_VERSION" in workflow_text, "the pin is recorded but never used"
    assert "alt-ergo.${ALT_ERGO_VERSION}" in workflow_text


def test_every_pinned_version_reaches_the_installer(pins, workflow_text):
    """A version named here and never referenced by the workflow is decoration."""
    for var in ("LEAN_TOOLCHAIN", "OCAML_VERSION", "WHY3_VERSION", "ALT_ERGO_VERSION", "EC_REV"):
        assert workflow_text.count(var) >= 2, f"{var} is exported but never consumed"


# --------------------------------------------------------------------------
# A job whose purpose is proving specific checks ran must name them
# --------------------------------------------------------------------------


def test_both_test_steps_name_the_tests_they_run(workflow_text):
    """`pytest -q` prints dots. When the question is 'did this specific test
    actually run', dots force an inference from a count instead of an answer."""
    assert "pytest -v -m toolchain" in workflow_text
    assert "pytest -v -m 'not toolchain'" in workflow_text
    assert "pytest -q -m" not in workflow_text

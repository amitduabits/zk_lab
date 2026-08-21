"""Adapter tests, written before the adapters.

Two kinds of test live here and they establish different things.

**Parser tests** run everywhere, with no assistant installed. They pin what the
adapter concludes from a given piece of assistant output. The Coq samples below
were captured by running Coq 8.18.0 on the fixtures in `tests/fixtures/coq/`;
they are transcripts, not guesses. The Lean 4 and EasyCrypt samples are
best-effort reconstructions and are labelled as such, because nobody has run
those toolchains against these fixtures yet.

**Fixture tests** are marked `toolchain` and run the real assistant against the
real fixture pair. They are the only tests that establish an adapter works.
Locally they skip when the assistant is absent. In CI they must not: a gate that
quietly narrows to the backends that happen to be installed is the exact failure
this repository exists to prevent, so `require_toolchain` fails instead of
skipping whenever `CI` is set.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from zk_lab_core.backends import base
from zk_lab_core.backends.base import ERROR, FAIL, PASS, Adapter

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def require_toolchain(adapter: Adapter) -> str:
    version = adapter.available()
    if version is None:
        if os.environ.get("CI"):
            pytest.fail(
                f"the {adapter.name} toolchain is absent and CI is set. The gate provisions "
                "all three assistants; running with fewer would narrow it silently, which is "
                "worse than failing here."
            )
        pytest.skip(f"{adapter.name} is not installed")
    return version


@pytest.fixture
def fixture_project(tmp_path: Path):
    """A throwaway copy of a fixture project, so builds never dirty the repo."""

    def _copy(name: str) -> Path:
        destination = tmp_path / name
        shutil.copytree(FIXTURES / name, destination)
        return destination

    return _copy


# ==========================================================================
# The skip guard itself
# ==========================================================================


def test_require_toolchain_fails_rather_than_skips_when_ci_is_set(monkeypatch):
    """The guard is load-bearing, so it gets its own test."""

    class Absent(Adapter):
        name = "absent"

        def available(self):
            return None

        def observed_toolchain(self, entry):
            return None

        def check(self, entry, target):
            raise AssertionError("must not be reached")

    monkeypatch.setenv("CI", "true")
    with pytest.raises(BaseException) as caught:
        require_toolchain(Absent())
    assert "CI is set" in str(caught.value)
    assert not isinstance(caught.value, pytest.skip.Exception), (
        "in CI an absent toolchain must fail, never skip"
    )
    assert isinstance(caught.value, pytest.fail.Exception)


def test_require_toolchain_skips_when_ci_is_unset(monkeypatch):
    class Absent(Adapter):
        name = "absent"

        def available(self):
            return None

        def observed_toolchain(self, entry):
            return None

        def check(self, entry, target):
            raise AssertionError("must not be reached")

    monkeypatch.delenv("CI", raising=False)
    with pytest.raises(pytest.skip.Exception) as caught:
        require_toolchain(Absent())
    assert "not installed" in str(caught.value)


# ==========================================================================
# Coq -- transcripts captured from Coq 8.18.0 against tests/fixtures/coq/
# ==========================================================================

COQ_CLOSED = "Closed under the global context\n"
COQ_ADMITTED = "Axioms:\nplus_zero_right_admitted : forall n : nat, n + 0 = n\n"
COQ_AXIOM = "Axioms:\nclassical : forall P : Prop, P \\/ ~ P\n"
COQ_UNKNOWN_TARGET = (
    'File "./Probe.v", line 9, characters 18-33:\n'
    "Error: The reference no_such_theorem was not found in the current\n"
    "environment.\n"
)
COQ_VERSION = "The Coq Proof Assistant, version 8.18.0\ncompiled with OCaml 4.14.1\n"
# Section variables, printed when the target is inspected inside its section.
COQ_VARIABLE = "Variables:\nk : nat\n"


def test_coq_parses_closed_as_no_assumptions():
    from zk_lab_core.backends import coq

    parsed = coq.parse_assumptions(COQ_CLOSED)
    assert parsed is not None
    assert parsed.closed is True
    assert parsed.names() == ()


@pytest.mark.parametrize(
    ("sample", "expected"),
    [
        (COQ_ADMITTED, ("plus_zero_right_admitted",)),
        (COQ_AXIOM, ("classical",)),
        (COQ_VARIABLE, ("k",)),
    ],
)
def test_coq_parses_assumption_names(sample, expected):
    from zk_lab_core.backends import coq

    parsed = coq.parse_assumptions(sample)
    assert parsed is not None
    assert parsed.closed is False
    assert parsed.names() == expected


def test_coq_admitted_theorem_is_a_fail_not_an_error():
    """coqc exits 0 on an admitted theorem. Only the output says otherwise."""
    from zk_lab_core.backends import coq

    status, _ = coq.verdict(coq.parse_assumptions(COQ_ADMITTED))
    assert status == FAIL


def test_coq_closed_is_a_pass():
    from zk_lab_core.backends import coq

    status, _ = coq.verdict(coq.parse_assumptions(COQ_CLOSED))
    assert status == PASS


def test_coq_unparseable_output_is_an_error_not_a_pass():
    from zk_lab_core.backends import coq

    assert coq.parse_assumptions(COQ_UNKNOWN_TARGET) is None
    status, _ = coq.verdict(None)
    assert status == ERROR


def test_coq_empty_output_is_an_error_not_a_pass():
    from zk_lab_core.backends import coq

    assert coq.parse_assumptions("") is None


def test_coq_version_parsed():
    from zk_lab_core.backends import coq

    assert coq.parse_version(COQ_VERSION) == "8.18.0"


# ==========================================================================
# Lean 4 -- reconstructed samples; see the module docstring
# ==========================================================================

LEAN_NO_AXIOMS = "'plus_zero_right' does not depend on any axioms\n"
LEAN_STANDARD = "'thm' depends on axioms: [propext, Classical.choice, Quot.sound]\n"
LEAN_SORRY = "'plus_zero_right_sorried' depends on axioms: [sorryAx]\n"
LEAN_MIXED = "'thm' depends on axioms: [propext, sorryAx, Classical.choice]\n"
LEAN_EXTRA = "'thm' depends on axioms: [propext, Nat.someUnsoundAxiom]\n"
LEAN_VERSION = "Lean (version 4.9.0, x86_64-unknown-linux-gnu, commit 1234abcd, Release)\n"


def test_lean_parses_no_axioms():
    from zk_lab_core.backends import lean4

    assert lean4.parse_axiom_audit(LEAN_NO_AXIOMS) == ()


def test_lean_parses_the_standard_three():
    from zk_lab_core.backends import lean4

    assert lean4.parse_axiom_audit(LEAN_STANDARD) == (
        "propext",
        "Classical.choice",
        "Quot.sound",
    )


def test_lean_standard_axioms_pass():
    from zk_lab_core.backends import lean4

    assert lean4.verdict(())[0] == PASS
    assert lean4.verdict(lean4.parse_axiom_audit(LEAN_STANDARD))[0] == PASS


@pytest.mark.parametrize("sample", [LEAN_SORRY, LEAN_MIXED, LEAN_EXTRA])
def test_lean_any_other_axiom_fails(sample):
    from zk_lab_core.backends import lean4

    status, reason = lean4.verdict(lean4.parse_axiom_audit(sample))
    assert status == FAIL
    offending = set(lean4.parse_axiom_audit(sample)) - set(lean4.ALLOWED_AXIOMS)
    for name in offending:
        assert name in reason, "the record must name the offending axioms"


def test_lean_sorry_is_named_explicitly_in_the_reason():
    from zk_lab_core.backends import lean4

    _, reason = lean4.verdict(lean4.parse_axiom_audit(LEAN_SORRY))
    assert "sorryAx" in reason


def test_lean_unparseable_audit_is_an_error_not_a_pass():
    from zk_lab_core.backends import lean4

    assert lean4.parse_axiom_audit("error: unknown identifier 'nope'") is None
    assert lean4.verdict(None)[0] == ERROR


def test_lean_version_parsed():
    from zk_lab_core.backends import lean4

    assert lean4.parse_version(LEAN_VERSION) == "4.9.0"


def test_lean_grep_prefilter_is_not_the_authority():
    """A file with no literal `sorry` can still depend on sorryAx through an
    import. The audit, not the grep, decides."""
    from zk_lab_core.backends import lean4

    assert lean4.mentions_sorry("theorem t : True := trivial\n") is False
    assert lean4.verdict(lean4.parse_axiom_audit(LEAN_SORRY))[0] == FAIL


# ==========================================================================
# EasyCrypt -- synthetic samples; the live test below is what validates them
# ==========================================================================

EC_WITH_AXIOM = """(* comment mentioning axiom not_a_declaration *)
require import AllCore.
require import MyLocalTheory.

axiom dlog_hard : forall (x : int), x = x.
axiom [smt_lemma] tagged_axiom : true.

lemma leans_on_axiom (x : int) : x = x.
proof. apply dlog_hard. qed.
"""

EC_ADMIT = """require import AllCore.

lemma bad (x : int) : x = x.
proof. admit. qed.
"""

# SYNTHETIC. Nobody has run `easycrypt config` against this parser. The
# toolchain-marked test below is what turns this into a verified format.
EC_CONFIG = """Configuration file: /root/.config/easycrypt/easycrypt.conf
why3 library path: /root/.opam/default/lib/why3
known provers: Alt-Ergo@2.5.4, Z3@4.12.2, CVC5@1.0.8
"""


def test_easycrypt_finds_axiom_declarations():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_axiom_declarations(EC_WITH_AXIOM) == (
        "dlog_hard",
        "tagged_axiom",
    )


def test_easycrypt_ignores_the_word_axiom_inside_comments():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_axiom_declarations("(* axiom sneaky : true. *)\n") == ()


def test_easycrypt_finds_local_requires_only():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_requires(EC_WITH_AXIOM) == ("AllCore", "MyLocalTheory")


def test_easycrypt_detects_admit():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.mentions_admit(EC_ADMIT) is True
    assert easycrypt.mentions_admit(EC_WITH_AXIOM) is False


def test_easycrypt_parses_solvers_from_config():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_solvers(EC_CONFIG) == (
        "Alt-Ergo-2.5.4",
        "CVC5-1.0.8",
        "Z3-4.12.2",
    )


def test_easycrypt_unrecognised_config_yields_no_solvers():
    """And therefore no toolchain identifier, and therefore an ERROR rather
    than a check that silently forgets which solvers it trusted."""
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_solvers("something entirely different\n") == ()


# ==========================================================================
# Fixture pairs. These are the tests that establish an adapter works.
# ==========================================================================


@pytest.mark.toolchain
def test_coq_fixture_pair(fixture_project):
    from zk_lab_core.backends.coq import CoqAdapter

    adapter = CoqAdapter(timeout_seconds=300)
    require_toolchain(adapter)
    project = fixture_project("coq")

    good = adapter.check(project / "Good.v", "plus_zero_right")
    assert good.status == PASS, good.reason
    assert good.axioms == ()

    bad = adapter.check(project / "Admitted.v", "plus_zero_right_admitted")
    assert bad.status == FAIL, bad.reason
    assert "plus_zero_right_admitted" in bad.axioms


@pytest.mark.toolchain
def test_coq_unknown_target_is_an_error(fixture_project):
    from zk_lab_core.backends.coq import CoqAdapter

    adapter = CoqAdapter(timeout_seconds=300)
    require_toolchain(adapter)
    project = fixture_project("coq")
    outcome = adapter.check(project / "Good.v", "no_such_theorem")
    assert outcome.status == ERROR, "a target we could not audit is not a failure to report"


@pytest.mark.toolchain
def test_coq_observed_toolchain_is_reported(fixture_project):
    from zk_lab_core.backends.coq import CoqAdapter

    adapter = CoqAdapter()
    require_toolchain(adapter)
    project = fixture_project("coq")
    observed = adapter.observed_toolchain(project / "Good.v")
    assert observed is not None and observed.startswith("coq:")


@pytest.mark.toolchain
def test_lean4_fixture_pair(fixture_project):
    from zk_lab_core.backends.lean4 import Lean4Adapter

    adapter = Lean4Adapter(timeout_seconds=1800)
    require_toolchain(adapter)
    project = fixture_project("lean4")

    good = adapter.check(project / "Fixtures" / "Good.lean", "plus_zero_right")
    assert good.status == PASS, good.reason

    bad = adapter.check(project / "Fixtures" / "Sorried.lean", "plus_zero_right_sorried")
    assert bad.status == FAIL, bad.reason
    assert "sorryAx" in bad.axioms


@pytest.mark.toolchain
def test_easycrypt_fixture_pair(fixture_project):
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter

    adapter = EasyCryptAdapter(timeout_seconds=900)
    require_toolchain(adapter)
    project = fixture_project("easycrypt")

    good = adapter.check(project / "good.ec", "int_refl")
    assert good.status == PASS, good.reason

    bad = adapter.check(project / "admitted.ec", "int_refl_admitted")
    assert bad.status == FAIL, bad.reason


@pytest.mark.toolchain
def test_easycrypt_reports_axioms_in_scope_for_reconciliation(fixture_project):
    """The adapter enumerates; the dispatcher reconciles against assumption[]."""
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter

    adapter = EasyCryptAdapter(timeout_seconds=900)
    require_toolchain(adapter)
    project = fixture_project("easycrypt")
    outcome = adapter.check(project / "with_axiom.ec", "leans_on_axiom")
    assert "dlog_hard" in outcome.axioms
    assert outcome.evidence["axiom_scope"], "the record must state what the scope was"


@pytest.mark.toolchain
def test_easycrypt_config_format_matches_the_parser():
    """Validates the SYNTHETIC config sample used by the parser test above."""
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter, parse_solvers

    adapter = EasyCryptAdapter()
    require_toolchain(adapter)
    result = adapter.run([adapter.binary, "config"])
    assert parse_solvers(result.output), (
        "no solver was parsed from real `easycrypt config` output. The parser's "
        "expected format is wrong; fix parse_solvers and the sample in this file "
        "rather than loosening the check."
    )


def test_every_declared_backend_has_an_adapter():
    from zk_lab_core.backends import load_all
    from zk_lab_core.schema import BACKENDS

    assert set(load_all()) == set(BACKENDS), (
        "the schema accepts a backend the dispatcher cannot run, or the reverse"
    )


def test_adapter_statuses_are_the_only_three():
    assert set(base.STATUSES) == {PASS, FAIL, ERROR}, "there is no SKIP"

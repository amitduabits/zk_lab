"""Adapter tests, written before the adapters.

Two kinds of test live here and they establish different things.

**Parser tests** run everywhere, with no assistant installed. They pin what the
adapter concludes from a given piece of assistant output. The Coq samples were
captured by running Coq 8.18.0, and the Lean 4 samples by running Lean 4.9.0
under elan 4.2.3, both against the fixtures in `tests/fixtures/`. They are
transcripts, not guesses. The EasyCrypt samples are marked where they are still
reconstructions.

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


COQ_MISSING_FILE = "Error: Can't find file ./proofs/Good.v\n"


COQ_REAL_COMPILE_ERROR = (
    'File "./Good.v", line 3, characters 2-13:\n'
    "Error: In environment n : nat The term \"IH\" has type ... while it is expected ...\n"
)


def test_coq_unreadable_file_is_an_error_not_a_failed_proof():
    """coqc failing to open a file says nothing about the proof inside it."""
    from zk_lab_core.backends import coq

    assert coq.compile_failure_status(COQ_MISSING_FILE) == ERROR


def test_coq_genuine_compile_error_is_a_fail():
    from zk_lab_core.backends import coq

    assert coq.compile_failure_status(COQ_REAL_COMPILE_ERROR) == FAIL


def test_coq_version_parsed():
    from zk_lab_core.backends import coq

    assert coq.parse_version(COQ_VERSION) == "8.18.0"


# ==========================================================================
# Lean 4 -- transcripts from Lean 4.9.0 / elan 4.2.3 against tests/fixtures/lean4
# ==========================================================================

LEAN_NO_AXIOMS = "'plus_zero_right' does not depend on any axioms\n"
LEAN_STANDARD = "'thm' depends on axioms: [propext, Classical.choice, Quot.sound]\n"
LEAN_SORRY = "'plus_zero_right_sorried' depends on axioms: [sorryAx]\n"
LEAN_MIXED = "'thm' depends on axioms: [propext, sorryAx, Classical.choice]\n"
LEAN_EXTRA = "'thm' depends on axioms: [propext, Nat.someUnsoundAxiom]\n"
LEAN_VERSION = "Lean (version 4.9.0, x86_64-unknown-linux-gnu, commit 8f9843a4a5fe, Release)\n"
# Real output for the Classical fixture. Note the order differs from LEAN_STANDARD
# above; the parser must not care.
LEAN_CLASSICAL = (
    "'excluded_middle_holds' depends on axioms: "
    "[Classical.choice, propext, Quot.sound]\n"
)
# elan's shim failing. It prints this and exits 0, which is why nothing in the
# Lean adapter reads a returncode from a shimmed binary.
LEAN_NO_TOOLCHAIN = (
    "error: no default toolchain configured. run `elan default stable` to install "
    "& configure the latest Lean 4 stable release.\ninfo: backtrace:\n"
)
LEAN_TOOLCHAIN_LIST = "leanprover/lean4:v4.9.0\n"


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


def test_lean_classical_axioms_pass_and_order_does_not_matter():
    """PASS on a target that depends on no axioms is the easy case. This is the
    one the gate actually rests on: exactly the three foundational axioms are
    permitted, and anything else is not."""
    from zk_lab_core.backends import lean4

    axioms = lean4.parse_axiom_audit(LEAN_CLASSICAL)
    assert set(axioms) == set(lean4.ALLOWED_AXIOMS)
    assert lean4.verdict(axioms)[0] == PASS


def test_lean_shim_failure_does_not_parse_as_a_version():
    from zk_lab_core.backends import lean4

    assert lean4.parse_version(LEAN_NO_TOOLCHAIN) is None
    assert lean4.ELAN_NO_TOOLCHAIN in LEAN_NO_TOOLCHAIN


def test_lean_grep_prefilter_is_not_the_authority():
    """A file with no literal `sorry` can still depend on sorryAx through an
    import. The audit, not the grep, decides."""
    from zk_lab_core.backends import lean4

    assert lean4.mentions_sorry("theorem t : True := trivial\n") is False
    assert lean4.verdict(lean4.parse_axiom_audit(LEAN_SORRY))[0] == FAIL


# --------------------------------------------------------------------------
# Lean 4 adapter seams. elan's shims exit 0 when they fail, so these drive
# available() and check() with the shell-outs stubbed rather than trusting a
# returncode that carries no information.
# --------------------------------------------------------------------------


def _stub_lean(version_output: str, toolchain_list: str = "", build_output: str = "",
               have_elan: bool = True):
    from zk_lab_core.backends.base import CommandResult
    from zk_lab_core.backends.lean4 import Lean4Adapter

    class _Stub(Lean4Adapter):
        def which(self, program: str):
            if program == "elan" and not have_elan:
                return None
            return f"/usr/bin/{program}"

        def run(self, command, cwd=None, timeout=None):
            if command[:1] == ["elan"]:
                return CommandResult(0, toolchain_list, "", False)
            if "--version" in command:
                return CommandResult(0, version_output, "", False)
            return CommandResult(0, build_output, "", False)

    return _Stub()


def test_lean_available_reads_a_normal_version_string():
    assert _stub_lean(LEAN_VERSION).available() == "4.9.0"


def test_lean_available_survives_elan_having_no_default_toolchain():
    """elan installed, toolchains installed, no default set. An ordinary state,
    and one that used to make every Lean check ERROR while observed_toolchain
    happily reported the right version from inside the project."""
    adapter = _stub_lean(LEAN_NO_TOOLCHAIN, toolchain_list=LEAN_TOOLCHAIN_LIST)
    assert adapter.available() == "4.9.0"


def test_lean_available_is_none_when_elan_lists_no_toolchain():
    assert _stub_lean(LEAN_NO_TOOLCHAIN, toolchain_list="").available() is None


def test_lean_available_is_none_without_elan_and_without_a_version():
    assert _stub_lean(LEAN_NO_TOOLCHAIN, have_elan=False).available() is None


def test_lean_available_never_trusts_the_shim_exit_status():
    """Every stubbed command above returns 0, including the failing one. If
    available() consulted returncode it would report the error text as success."""
    from zk_lab_core.backends.base import CommandResult

    adapter = _stub_lean(LEAN_NO_TOOLCHAIN, toolchain_list="")
    assert adapter.run(["lean", "--version"]).returncode == 0
    assert isinstance(adapter.run(["lean", "--version"]), CommandResult)
    assert adapter.available() is None


def test_lean_build_hitting_the_shim_error_is_an_error_not_a_failed_proof(tmp_path: Path):
    entry = tmp_path / "T.lean"
    entry.write_text("theorem t : True := trivial\n", encoding="utf-8")
    adapter = _stub_lean(LEAN_VERSION, build_output=LEAN_NO_TOOLCHAIN)
    outcome = adapter.check(entry, "t")
    assert outcome.status == ERROR, outcome.reason
    assert "could not resolve a toolchain" in outcome.reason


# ==========================================================================
# EasyCrypt -- transcripts from EasyCrypt r2026.07 (why3 1.8.2, Alt-Ergo 2.6.3,
# Z3 4.8.12). The config sample below is real output, abridged only in the
# load-path block.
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

# Real `easycrypt config` output from EasyCrypt r2026.07. Two things it settles:
# the release identifier arrives as a `git-hash:` line and nowhere else (there is
# no --version flag at all), and provers carry bracketed variants that are
# separate entries in the trusted set.
#
# The load-path line is kept deliberately: it contains an `@` followed by a path,
# and the solver parser must not mistake it for a prover.
EC_CONFIG = """git-hash: r2026.07
load-path:
  <system>@/opt/opam/ec/lib/easycrypt/theories
why3 configuration file
  /root/.config/easycrypt/why3.conf
EasyCrypt configuration file
  <none>
known provers: Alt-Ergo@2.6.3, Alt-Ergo[BV]@2.6.3, Alt-Ergo[counterexamples]@2.6.3, \
Z3@4.8.12, Z3[counterexamples]@4.8.12, Z3[noBV]@4.8.12
Commands PATH: /opt/opam/ec/lib/easycrypt/commands
"""

# Real answer to `easycrypt --version`. There is no version flag; the whole
# command surface is compile, llm, cli, config, runtest, why3config, docgen.
EC_NO_VERSION_FLAG = "Error: easycrypt: unknown option '--version'.\n"


def test_easycrypt_finds_axiom_declarations():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_axiom_declarations(EC_WITH_AXIOM) == (
        "dlog_hard",
        "tagged_axiom",
    )


def test_easycrypt_ignores_the_word_axiom_inside_comments():
    """The commented axiom sits at the start of its own line on purpose: a
    single-line `(* axiom x. *)` would not match the declaration pattern anyway,
    so a test using one would pass whether or not comments are stripped."""
    from zk_lab_core.backends import easycrypt

    commented = "(*\naxiom sneaky : true.\n*)\naxiom real_one : true.\n"
    assert easycrypt.parse_axiom_declarations(commented) == ("real_one",)


def test_easycrypt_finds_local_requires_only():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_requires(EC_WITH_AXIOM) == ("AllCore", "MyLocalTheory")


def test_easycrypt_detects_admit():
    from zk_lab_core.backends import easycrypt

    assert easycrypt.mentions_admit(EC_ADMIT) is True
    assert easycrypt.mentions_admit(EC_WITH_AXIOM) is False


def test_easycrypt_parses_every_configured_prover_including_variants():
    """All six, not just the two unbracketed ones. The bracketed variants are
    separate entries in the set the result is trust-relative to, so dropping
    them would make the record understate what was trusted."""
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_solvers(EC_CONFIG) == (
        "Alt-Ergo@2.6.3",
        "Alt-Ergo[BV]@2.6.3",
        "Alt-Ergo[counterexamples]@2.6.3",
        "Z3@4.8.12",
        "Z3[counterexamples]@4.8.12",
        "Z3[noBV]@4.8.12",
    )


def test_easycrypt_load_path_is_not_mistaken_for_a_prover():
    """`<system>@/opt/...` is an `@` in the config that is not a prover."""
    from zk_lab_core.backends import easycrypt

    assert not any("system" in s for s in easycrypt.parse_solvers(EC_CONFIG))


def test_easycrypt_version_comes_from_the_git_hash_line():
    """EasyCrypt has no version flag. This is the only identifier it offers."""
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_git_hash(EC_CONFIG) == "r2026.07"
    assert easycrypt.parse_git_hash(EC_NO_VERSION_FLAG) is None


def test_easycrypt_unrecognised_config_yields_no_solvers():
    """And therefore no toolchain identifier, and therefore an ERROR rather
    than a check that silently forgets which solvers it trusted."""
    from zk_lab_core.backends import easycrypt

    assert easycrypt.parse_solvers("something entirely different\n") == ()


# --------------------------------------------------------------------------
# EasyCrypt adapter seams, exercised without the toolchain.
#
# The fixture tests below skip wherever EasyCrypt is not installed, which left
# three of this adapter's rules ungated everywhere except CI. These drive the
# adapter itself with its subprocess calls stubbed, so the rules are checked
# even on a machine that has never seen EasyCrypt.
# --------------------------------------------------------------------------


class StubEasyCrypt:
    """Builds an EasyCryptAdapter whose shell-outs are dictated by the test."""

    def __new__(cls, config_output: str, compile_result):
        from zk_lab_core.backends.base import CommandResult
        from zk_lab_core.backends.easycrypt import EasyCryptAdapter

        class _Stub(EasyCryptAdapter):
            def which(self, program: str) -> str:
                return f"/usr/bin/{program}"

            def run(self, command, cwd=None, timeout=None):
                if "config" in command:
                    return CommandResult(0, config_output, "", False)
                if "--version" in command:
                    return CommandResult(0, "EasyCrypt 2024.09", "", False)
                return compile_result

        return _Stub()


def test_easycrypt_adapter_fails_on_admit_even_when_compilation_succeeds(tmp_path: Path):
    """EasyCrypt happily compiles a file whose proof is admitted, so the exit
    status cannot be the authority here any more than it is for Coq."""
    from zk_lab_core.backends.base import CommandResult

    entry = tmp_path / "admitted.ec"
    entry.write_text("require import AllCore.\n\nlemma bad : true.\nproof. admit. qed.\n", "utf-8")
    adapter = StubEasyCrypt(EC_CONFIG, CommandResult(0, "", "", False))
    outcome = adapter.check(entry, "bad")
    assert outcome.status == FAIL, outcome.reason
    assert "admit" in outcome.reason


def test_easycrypt_adapter_passes_a_clean_file_and_reports_axioms_in_scope(tmp_path: Path):
    from zk_lab_core.backends.base import CommandResult

    entry = tmp_path / "good.ec"
    entry.write_text(
        "require import AllCore.\n\naxiom dlog_hard : true.\n\nlemma ok : true.\n"
        "proof. trivial. qed.\n",
        "utf-8",
    )
    adapter = StubEasyCrypt(EC_CONFIG, CommandResult(0, "", "", False))
    outcome = adapter.check(entry, "ok")
    assert outcome.status == PASS, outcome.reason
    assert outcome.axioms == ("dlog_hard",)
    assert outcome.evidence["axiom_scope"]
    assert "not the solvers that discharged" in outcome.evidence["solvers_caveat"]


def test_easycrypt_refuses_to_pin_a_toolchain_with_no_solver_set(tmp_path: Path):
    """An EasyCrypt result is trust-relative to its solvers. A pin that omits
    them would let a check pass while forgetting what it trusted, so the adapter
    reports no toolchain at all and the dispatcher turns that into ERROR.

    The stub config below carries a valid git-hash line on purpose. Without it
    the version lookup fails first and this test passes without the solver rule
    existing at all -- which is exactly what the mutation harness caught.
    """
    from zk_lab_core.backends.base import CommandResult

    entry = tmp_path / "good.ec"
    entry.write_text("lemma ok : true.\n", "utf-8")
    config = "git-hash: r2026.07\nno provers are listed here\n"
    from zk_lab_core.backends.easycrypt import parse_git_hash

    assert parse_git_hash(config) == "r2026.07", (
        "the version must resolve, so that only the solver rule can fail this"
    )
    adapter = StubEasyCrypt(config, CommandResult(0, "", "", False))
    assert adapter.observed_toolchain(entry) is None


def test_easycrypt_compile_failure_is_a_fail(tmp_path: Path):
    from zk_lab_core.backends.base import CommandResult

    entry = tmp_path / "broken.ec"
    entry.write_text("lemma nope : false.\nproof. trivial. qed.\n", "utf-8")
    adapter = StubEasyCrypt(EC_CONFIG, CommandResult(1, "cannot prove goal", "", False))
    outcome = adapter.check(entry, "nope")
    assert outcome.status == FAIL
    assert "SMT" in outcome.reason or "compile failed" in outcome.reason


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
def test_coq_accepts_a_relative_entry_path(fixture_project, monkeypatch):
    from zk_lab_core.backends.coq import CoqAdapter

    adapter = CoqAdapter(timeout_seconds=300)
    require_toolchain(adapter)
    project = fixture_project("coq")
    monkeypatch.chdir(project.parent)
    outcome = adapter.check(Path("coq") / "Good.v", "plus_zero_right")
    assert outcome.status == PASS, outcome.reason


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
def test_lean4_classical_fixture_passes_with_the_permitted_axioms(fixture_project):
    from zk_lab_core.backends.lean4 import ALLOWED_AXIOMS, Lean4Adapter

    adapter = Lean4Adapter(timeout_seconds=1800)
    require_toolchain(adapter)
    project = fixture_project("lean4")
    outcome = adapter.check(project / "Fixtures" / "Classical.lean", "excluded_middle_holds")
    assert outcome.status == PASS, outcome.reason
    assert set(outcome.axioms) == set(ALLOWED_AXIOMS), outcome.axioms


@pytest.mark.toolchain
def test_lean4_unknown_target_is_an_error(fixture_project):
    from zk_lab_core.backends.lean4 import Lean4Adapter

    adapter = Lean4Adapter(timeout_seconds=1800)
    require_toolchain(adapter)
    project = fixture_project("lean4")
    outcome = adapter.check(project / "Fixtures" / "Good.lean", "no_such_theorem")
    assert outcome.status == ERROR, outcome.reason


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
def test_easycrypt_config_format_still_matches_the_parser():
    """Guards the recorded sample against EasyCrypt changing its config format."""
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter, parse_git_hash, parse_solvers

    adapter = EasyCryptAdapter()
    require_toolchain(adapter)
    result = adapter.run([adapter.binary, "config"])
    assert parse_solvers(result.output), (
        "no solver was parsed from real `easycrypt config` output. The parser's "
        "expected format is wrong; fix parse_solvers and the sample in this file "
        "rather than loosening the check."
    )
    assert parse_git_hash(result.output) is not None, (
        "no git-hash line in real config output; EasyCrypt has no other version "
        "identifier, so the toolchain pin would be unbuildable"
    )


@pytest.mark.toolchain
def test_easycrypt_has_no_version_flag():
    """Pins the observation the adapter is built on. If a future EasyCrypt grows
    a --version, this fails and available() can be simplified."""
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter

    adapter = EasyCryptAdapter()
    require_toolchain(adapter)
    assert "unknown option" in adapter.run([adapter.binary, "--version"]).output


@pytest.mark.toolchain
def test_easycrypt_compile_exits_zero_on_an_admitted_lemma(fixture_project):
    """The observation that forces lexical admit detection.

    EasyCrypt compiles an admitted proof silently: exit 0, no output at all, no
    warning. Unlike Coq there is no assumption audit to fall back on, so this is
    the whole of the available signal, and the record says so.
    """
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter

    adapter = EasyCryptAdapter(timeout_seconds=900)
    require_toolchain(adapter)
    project = fixture_project("easycrypt")
    result = adapter.run([adapter.binary, "compile", str(project / "admitted.ec")])
    assert result.returncode == 0, (
        "if EasyCrypt has started reporting admits, use that instead of the "
        "lexical scan and say so in the adapter docstring"
    )


def test_every_declared_backend_has_an_adapter():
    from zk_lab_core.backends import load_all
    from zk_lab_core.schema import BACKENDS

    assert set(load_all()) == set(BACKENDS), (
        "the schema accepts a backend the dispatcher cannot run, or the reverse"
    )


def test_adapter_statuses_are_the_only_three():
    assert set(base.STATUSES) == {PASS, FAIL, ERROR}, "there is no SKIP"

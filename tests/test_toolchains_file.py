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
from zk_lab_core.toolchains import (
    OPAM_SWITCH,
    easycrypt_commit_problems,
    installed_easycrypt_commit,
)
from zk_lab_core.toolchains import main as toolchains_main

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


def test_easycrypt_records_the_commit_its_tag_resolved_to(pins):
    """`rev` names a tag, and a tag is a mutable ref.

    Nothing else in the system records which code was built. opam installs it as
    `easycrypt.~dev`; `easycrypt config` reports `git-hash: r2026.07`, the tag
    name again, embedded at build time. Observed in the cold-path log for
    31f2a3b:

        warning: refs/tags/r2026.07 5f617204... is not a commit!
        Note: switching to 'ad94f3fcbec39332c5c531f91ad64f8d4c7365fb'.
        easycrypt is now pinned to git+file:///...#HEAD (version ~dev)

    ad94f3f appeared in no artifact of the check. Upstream confirms the pairing
    (`git ls-remote ... refs/tags/r2026.07^{}`), and confirms the shape of the
    hazard: 5f61720 is the annotated tag object, ad94f3f the commit it peels to,
    and `git tag -f` can repoint the first at different code while every version
    string in this repository still reads r2026.07.
    """
    commit = pins["easycrypt"].get("rev_commit")
    assert isinstance(commit, str), (
        "easycrypt is provisioned from a tag, so the commit that tag resolved "
        "to must be recorded here; nothing else in the system holds it"
    )
    assert re.fullmatch(r"[0-9a-f]{40}", commit), (
        f"rev_commit must be a full 40-character lowercase sha, not {commit!r}: "
        "it is compared for equality against `git rev-parse HEAD`, which prints "
        "one, and an abbreviation would never match"
    )


def test_a_provisioning_marked_pinned_is_actually_pinned(pins):
    """`pinned` means the install fails unless it gets this exact thing. A tag
    alone does not deliver that, which is why rev_commit exists: with the commit
    recorded and checked, `pinned` is honest again."""
    if pins["easycrypt"]["provisioning"] == "pinned":
        assert pins["easycrypt"].get("rev_commit"), (
            "easycrypt claims to be pinned but names only a mutable ref"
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
# The EasyCrypt source is named by a tag; only a commit fixes the code
# --------------------------------------------------------------------------


def _at(workflow_text: str, needle: str) -> int:
    at = workflow_text.find(needle)
    assert at != -1, f"not in gate.yml: {needle}"
    return at


def _run_line(workflow_text: str, command: str) -> int:
    """Index of the line that *runs* `command`, not a comment that mentions it.

    Anchored on the exact indentation of a `run:` block body. A plain substring
    search is satisfied by the comment explaining the command, which is how the
    mutation deleting `elan --version` first survived: the rule was "this string
    appears somewhere", and the explanation kept it appearing.
    """
    at = workflow_text.find(f"\n          {command}\n")
    assert at != -1, (
        f"gate.yml does not run `{command}`; a comment mentioning it is not running it"
    )
    return at


CHECKER = "python -m zk_lab_core.toolchains --check-easycrypt-commit"


def test_gate_verifies_the_commit_the_easycrypt_tag_resolved_to(workflow_text):
    """Between cloning the tag and building it, the workflow must check what the
    tag actually resolved to. Nothing downstream can: the built binary only
    knows the tag name."""
    cloned = _at(workflow_text, 'git clone --depth 1 --branch "${EC_REV}"')
    read = _at(workflow_text, "rev-parse HEAD")
    checked = _at(workflow_text, CHECKER)
    built = _at(workflow_text, "opam pin add -y -n easycrypt")
    assert cloned < read < checked < built, (
        "the commit must be read from the clone and checked before anything is "
        f"built from it (clone={cloned} read={read} check={checked} build={built})"
    )


def test_the_easycrypt_commit_is_checked_on_warm_runs_too(workflow_text):
    """The build is guarded by `command -v easycrypt`, so on a cache hit nothing
    inside that guard runs. A commit check placed inside it would verify the pin
    only on cold rebuilds -- and a moved tag would pass unnoticed until the next
    unrelated edit busted the cache, weeks later."""
    assert _at(workflow_text, CHECKER) < _at(workflow_text, "if ! command -v easycrypt"), (
        "the commit check sits inside the install guard, so a warm run skips it"
    )


def _invocation(workflow_text: str, needle: str) -> str:
    """The one line that runs `needle`, named rather than raising StopIteration.

    A bare next() here failed with `StopIteration` and no message when the
    checker was gone, which is the one thing no test in this file is allowed to
    do: a red build that does not say what is wrong sends the reader back to the
    source to guess. Same rule that put refusal codes in the runner.
    """
    lines = [ln for ln in workflow_text.splitlines() if needle in ln]
    assert lines, f"not in gate.yml: {needle}"
    return lines[0]


def test_a_moved_easycrypt_tag_fails_the_job(workflow_text):
    """The checker exits non-zero, and the step must let that fail the job."""
    line = _invocation(workflow_text, CHECKER)
    for swallow in ("|| true", "|| :", "continue-on-error", "&& true"):
        assert swallow not in line, f"the commit check cannot fail the step: {line.strip()}"
    step = workflow_text[: _at(workflow_text, CHECKER)].rsplit("shell: bash", 1)[1]
    assert "set -euo pipefail" in step, "the step does not abort on a failing command"


def test_the_commit_check_is_code_with_tests_not_a_line_of_shell(workflow_text):
    """A shell comparison would work and nothing would gate its deletion: the
    workflow tests read gate.yml, they do not run it. Routing through the
    package puts the rule where the mutation harness can switch it off."""
    assert CHECKER in workflow_text
    assert 'rev-parse HEAD" ]' not in workflow_text
    assert "EC_REV_COMMIT" not in workflow_text, (
        "an env copy of the pin can drift from toolchains.yaml; the checker "
        "reads the file"
    )


def test_the_recorded_commit_is_not_duplicated_into_the_workflow(pins, workflow_text):
    """toolchains.yaml is the single source of the pins."""
    assert pins["easycrypt"]["rev_commit"] not in workflow_text


# --------------------------------------------------------------------------
# The clone check asks upstream. Something has to ask this machine.
# --------------------------------------------------------------------------

INSTALLED_CHECKER = "python -m zk_lab_core.toolchains --check-installed-easycrypt-commit"
PIN_PRINT = "python -m zk_lab_core.toolchains --print-easycrypt-pin"


def test_gate_verifies_the_installed_easycrypt_was_built_from_that_commit(workflow_text):
    """Two different questions, and the clone answers only one of them.

    `git rev-parse HEAD` in a fresh clone asks upstream whether the tag still
    points at the recorded commit. It says nothing about the binary that is going
    to check the proofs, which on a warm run comes out of the opam cache and
    which the clone never touched. Only opam knows what that was built from.
    """
    checked = _at(workflow_text, INSTALLED_CHECKER)
    installed = _at(workflow_text, "opam install -y easycrypt")
    assert checked > installed, (
        "the installed-commit check runs before the install, so on a cold run "
        f"there is nothing installed for it to be about (check={checked} "
        f"install={installed})"
    )


def test_the_installed_check_reads_the_switch_the_workflow_creates(workflow_text):
    """`opam show` without a switch answers about whichever switch happens to be
    current, which in a fresh workflow step is not necessarily this one."""
    assert f"opam switch create {OPAM_SWITCH}" in workflow_text, (
        f"the checker asks opam about switch {OPAM_SWITCH!r} and the workflow "
        "creates a differently named one, so it would answer about neither"
    )


def test_a_wrong_installed_commit_fails_the_job(workflow_text):
    line = _invocation(workflow_text, INSTALLED_CHECKER)
    for swallow in ("|| true", "|| :", "continue-on-error", "&& true"):
        assert swallow not in line, (
            f"the installed-commit check cannot fail the step: {line.strip()}"
        )
    step = workflow_text[: _at(workflow_text, INSTALLED_CHECKER)].rsplit("shell: bash", 1)[1]
    assert "set -euo pipefail" in step, "the step does not abort on a failing command"


def test_the_git_version_is_recorded_before_the_clone(workflow_text):
    """Whether the clone warns `is not a commit!` about the annotated tag is a
    property of the git version: 2.55.0 does, 2.43.0 does not, same resolved
    commit either way, both measured. A log that does not say which git ran turns
    a version difference into an argument about whose machine is right."""
    printed = _run_line(workflow_text, "git --version")
    cloned = _at(workflow_text, 'git clone --depth 1 --branch "${EC_REV}"')
    assert printed < cloned, (
        f"the git version is recorded after the clone it explains "
        f"(print={printed} clone={cloned})"
    )


def test_both_git_versions_stay_recorded(pins):
    """This checks that the two version numbers are still in the file, not that
    either behaves as described -- CI runs one git and cannot compare. It exists
    because the failure mode is editorial: a later reader who sees only one
    behaviour resolves the note to their own machine's answer and the
    disagreement stops being recorded at all."""
    raw = TOOLCHAINS.read_text(encoding="utf-8")
    for version in ("2.55.0", "2.43.0"):
        # The labelled block, not any mention: both versions are also named in
        # the sentence explaining the builtin/clone.c difference, so a substring
        # search passes with the measurement itself deleted. That is not
        # hypothetical -- it is how the first version of this test failed to
        # catch its own mutation.
        assert f"#   git {version}\n" in raw, (
            f"the measured output for git {version} is gone from toolchains.yaml. "
            "Both were measured and both are correct for their git; keep the block "
            "or re-measure, do not resolve it to one machine's answer"
        )
    assert "is not a commit!" in raw


def test_the_pin_is_printed_before_the_clone(workflow_text):
    """A deleted or renamed tag kills `git clone --branch` with exit 128 before
    any checker runs -- measured: `fatal: Remote branch <rev> not found in
    upstream origin`. The only way that log names the pin is to print it first."""
    printed = _at(workflow_text, PIN_PRINT)
    cloned = _at(workflow_text, 'git clone --depth 1 --branch "${EC_REV}"')
    assert printed < cloned, (
        f"the pin is printed after the clone, so a clone that dies names nothing "
        f"(print={printed} clone={cloned})"
    )


# --------------------------------------------------------------------------
# The commit check itself
# --------------------------------------------------------------------------

GOOD = "ad94f3fcbec39332c5c531f91ad64f8d4c7365fb"


def test_the_recorded_commit_passes_its_own_checker(pins):
    assert easycrypt_commit_problems(pins["easycrypt"]["rev_commit"],
                                     pins["easycrypt"]["rev_commit"]) == []


def test_a_moved_tag_is_a_problem():
    problems = easycrypt_commit_problems("b" * 40, GOOD)
    assert len(problems) == 1 and "tag has moved" in problems[0]


@pytest.mark.parametrize("observed", ["", None, GOOD[:12], GOOD.upper(), f" {GOOD} ", "HEAD"])
def test_anything_that_is_not_a_full_sha_is_a_problem(observed):
    """`git rev-parse HEAD` outside a checkout does not print one, and comparing
    one empty string against another is a check that passes when it should
    fail."""
    assert easycrypt_commit_problems(observed, GOOD)


@pytest.mark.parametrize("expected", ["", None, GOOD[:12]])
def test_an_unusable_recorded_commit_is_a_problem_even_when_it_matches(expected):
    """Both sides are shape-checked. Otherwise rev_commit could be blanked and a
    checkout that reported nothing would agree with it."""
    assert easycrypt_commit_problems(expected, expected)


def test_the_checker_exits_non_zero_on_a_moved_tag(tmp_path, capsys):
    pins = yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))
    pins["easycrypt"]["rev_commit"] = "c" * 40
    moved = tmp_path / "toolchains.yaml"
    moved.write_text(yaml.safe_dump(pins), encoding="utf-8")
    code = toolchains_main(["--toolchains", str(moved), "--check-easycrypt-commit", GOOD])
    assert code != 0
    assert "::error::" in capsys.readouterr().out


def test_the_checker_exits_zero_on_the_recorded_commit(capsys):
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-easycrypt-commit",
         yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))["easycrypt"]["rev_commit"]]
    )
    assert code == 0
    assert "::error::" not in capsys.readouterr().out


# --------------------------------------------------------------------------
# Asking opam what it built
# --------------------------------------------------------------------------


def _opam_says(answer: str):
    """A stubbed runner, so these run on a machine with no opam at all."""

    def run(command):
        assert command[0] == "opam", command
        return answer

    return run


def test_the_installed_commit_is_read_from_opam():
    assert installed_easycrypt_commit(_opam_says(f"{GOOD}\n")) == GOOD


def test_an_opam_that_cannot_answer_yields_an_empty_string_not_an_exception():
    """Measured against the real thing: with the switch's sources/easycrypt
    checkout gone, or with its .git gone, `opam show --field=source-hash` prints
    nothing and exits 0. That empty answer has to reach the checker, which
    refuses it -- swallowing it here is the fail-open this whole check exists to
    avoid."""
    assert installed_easycrypt_commit(_opam_says("\n")) == ""


def test_the_installed_check_passes_on_the_recorded_commit(capsys):
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-installed-easycrypt-commit"],
        run=_opam_says(GOOD),
    )
    assert code == 0
    assert "::error::" not in capsys.readouterr().out


def test_a_cache_holding_a_different_build_fails(capsys):
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-installed-easycrypt-commit"],
        run=_opam_says("b" * 40),
    )
    assert code != 0
    out = capsys.readouterr().out
    assert "::error::" in out
    assert "came from the cache" in out, (
        "a mismatch here is the cache holding different source, not a moved tag; "
        "naming the wrong cause sends the reader upstream for a local problem"
    )


def test_an_opam_that_cannot_answer_fails_the_check(capsys):
    """`[ "$(opam show ...)" = "$PIN" ]` would compare an empty string and pass."""
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-installed-easycrypt-commit"],
        run=_opam_says(""),
    )
    assert code != 0
    assert "::error::" in capsys.readouterr().out


def test_the_two_checks_report_success_differently(capsys):
    """The log is where a reader finds out which question was answered.

    Both checks pass with the same commit in them, so a shared success line
    would print `easycrypt r2026.07 = ad94f3f...` twice and say nothing about
    which one ran -- in a workflow whose entire point is that the two are not
    the same check.
    """
    toolchains_main(["--toolchains", str(TOOLCHAINS), "--check-easycrypt-commit", GOOD])
    upstream = capsys.readouterr().out
    toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-installed-easycrypt-commit"],
        run=_opam_says(GOOD),
    )
    local = capsys.readouterr().out
    assert upstream != local, f"both checks report success identically: {upstream.strip()!r}"
    assert "clone" in upstream and "opam" in local


def test_the_two_checks_name_different_causes():
    """The same shape rule, deliberately different mismatch messages."""
    from zk_lab_core.toolchains import CHECKOUT, INSTALLED

    upstream = easycrypt_commit_problems("b" * 40, GOOD, origin=CHECKOUT)[0]
    local = easycrypt_commit_problems("b" * 40, GOOD, origin=INSTALLED)[0]
    assert "tag has moved" in upstream
    assert "tag has moved" not in local


def test_the_pin_print_names_what_a_dead_clone_would_not(pins, capsys):
    code = toolchains_main(["--toolchains", str(TOOLCHAINS), "--print-easycrypt-pin"])
    assert code == 0
    out = capsys.readouterr().out
    for value in (pins["easycrypt"]["git"], pins["easycrypt"]["rev"],
                  pins["easycrypt"]["rev_commit"]):
        assert value in out, f"the printed pin does not name {value!r}"


def test_the_pin_print_refuses_an_unusable_recorded_commit(tmp_path, capsys):
    """Printing a blank pin as though it named something is worse than silence."""
    blanked = yaml.safe_load(TOOLCHAINS.read_text(encoding="utf-8"))
    blanked["easycrypt"]["rev_commit"] = ""
    path = tmp_path / "toolchains.yaml"
    path.write_text(yaml.safe_dump(blanked), encoding="utf-8")
    assert toolchains_main(["--toolchains", str(path), "--print-easycrypt-pin"]) != 0
    assert "::error::" in capsys.readouterr().out


def test_the_cli_refuses_to_run_with_no_mode():
    """A step that looks like a check and exits zero having checked nothing is
    the failure this repository is about."""
    with pytest.raises(SystemExit) as exit_info:
        toolchains_main(["--toolchains", str(TOOLCHAINS)])
    assert exit_info.value.code != 0


# --------------------------------------------------------------------------
# Lean: the commit was recorded and never read until 002-FINISH-9
# --------------------------------------------------------------------------

LEAN_CHECKER = "python -m zk_lab_core.toolchains --check-lean-commit"


def test_the_recorded_lean_commit_abbreviates_the_recorded_full_sha(pins):
    """`lean --version` prints twelve characters and elan offers no more, so the
    full sha was looked up once upstream and written down beside it. This holds
    the two together: an abbreviation that does not abbreviate the value next to
    it means one of them was edited without the other."""
    short = pins["lean4"]["lean_commit"]
    full = pins["lean4"]["lean_commit_full"]
    assert re.fullmatch(r"[0-9a-f]{40}", full), f"lean_commit_full is not a full sha: {full!r}"
    assert re.fullmatch(r"[0-9a-f]{12}", short), f"lean_commit is not twelve hex: {short!r}"
    assert full.startswith(short), (
        f"lean_commit {short!r} does not abbreviate lean_commit_full {full!r}"
    )


def test_gate_verifies_the_lean_commit(workflow_text):
    """It was decoration by this file's own standard until the workflow read it."""
    assert LEAN_CHECKER in workflow_text, (
        "lean_commit is recorded and nothing consumes it, which is the definition "
        "test_every_pinned_version_reaches_the_installer holds the rest of this file to"
    )


def test_a_wrong_lean_commit_fails_the_job(workflow_text):
    line = _invocation(workflow_text, LEAN_CHECKER)
    for swallow in ("|| true", "|| :", "continue-on-error", "&& true"):
        assert swallow not in line, f"the lean-commit check cannot fail the step: {line.strip()}"
    step = workflow_text[: _at(workflow_text, LEAN_CHECKER)].rsplit("shell: bash", 1)[1]
    assert "set -euo pipefail" in step, "the step does not abort on a failing command"


def test_the_elan_version_is_recorded_on_every_proofs_run(workflow_text):
    """Recorded, not asserted: elan's version does not decide which Lean is
    installed, so asserting it would red a correct run on the next elan release.
    It is the version `shim_exits_zero_on_failure` was observed on, and a log
    that does not name it turns the next disagreement into an argument."""
    assert _run_line(workflow_text, "elan --version") > 0, (
        "nothing records which elan installed the toolchain, so the shim "
        "observation in toolchains.yaml is attributable to no version"
    )


def test_the_lean_check_never_reads_an_exit_status(workflow_text):
    """elan's shims exit 0 when they fail. A shell comparison on `lean --version`
    would be reading a status that proves nothing, which is why the comparison
    lives in the package and this asserts the shell one is absent."""
    assert 'lean --version" ]' not in workflow_text
    assert "LEAN_COMMIT" not in workflow_text, (
        "an env copy of the pin can drift from toolchains.yaml; the checker reads the file"
    )


# --------------------------------------------------------------------------
# The Lean commit check itself
# --------------------------------------------------------------------------

LEAN_SHORT = "8f9843a4a5fe"
LEAN_SAMPLE = (
    "Lean (version 4.9.0, x86_64-unknown-linux-gnu, commit 8f9843a4a5fe, Release)\n"
)
#: What the shim prints instead, and it exits 0 while doing it.
ELAN_SHIM_FAILURE = "error: no default toolchain configured\n"


def _lean_says(answer: str):
    def run(command):
        assert command[0] == "lean", command
        return answer

    return run


def test_the_lean_commit_is_read_from_the_version_string():
    from zk_lab_core.toolchains import observed_lean_commit

    assert observed_lean_commit(_lean_says(LEAN_SAMPLE)) == LEAN_SHORT


def test_an_elan_shim_failure_yields_an_empty_commit_not_an_exception():
    """The shim exits 0, so nothing upstream of here notices. The empty string
    has to reach the checker, which refuses it."""
    from zk_lab_core.toolchains import observed_lean_commit

    assert observed_lean_commit(_lean_says(ELAN_SHIM_FAILURE)) == ""


def test_the_lean_check_passes_on_the_recorded_commit(capsys):
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-lean-commit"], run=_lean_says(LEAN_SAMPLE)
    )
    assert code == 0
    assert "::error::" not in capsys.readouterr().out


def test_a_different_lean_build_under_the_same_toolchain_name_fails(capsys):
    other = LEAN_SAMPLE.replace(LEAN_SHORT, "b" * 12)
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-lean-commit"], run=_lean_says(other)
    )
    assert code != 0
    assert "elan installed a different build" in capsys.readouterr().out


def test_an_elan_shim_failure_fails_the_lean_check(capsys):
    code = toolchains_main(
        ["--toolchains", str(TOOLCHAINS), "--check-lean-commit"],
        run=_lean_says(ELAN_SHIM_FAILURE),
    )
    assert code != 0
    assert "elan's shim failed" in capsys.readouterr().out


@pytest.mark.parametrize("recorded", ["", None, "8f9843a4a5f", "8F9843A4A5FE", LEAN_SHORT * 2])
def test_an_unusable_recorded_lean_commit_is_a_problem(recorded):
    from zk_lab_core.toolchains import lean_commit_problems

    assert lean_commit_problems(LEAN_SHORT, recorded)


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
    for var in (
        "LEAN_TOOLCHAIN",
        "OCAML_VERSION",
        "WHY3_VERSION",
        "ALT_ERGO_VERSION",
        "EC_REV",
    ):
        # Word-boundary, not substring: EC_REV is a prefix of EC_REV_COMMIT, so
        # a plain count would let EC_REV be exported and never used while the
        # test stayed green off its longer neighbour's occurrences.
        uses = re.findall(rf"\b{var}\b", workflow_text)
        assert len(uses) >= 2, f"{var} is exported but never consumed"


# --------------------------------------------------------------------------
# A job whose purpose is proving specific checks ran must name them
# --------------------------------------------------------------------------


def test_both_test_steps_name_the_tests_they_run(workflow_text):
    """`pytest -q` prints dots. When the question is 'did this specific test
    actually run', dots force an inference from a count instead of an answer."""
    assert "pytest -v -m toolchain" in workflow_text
    assert "pytest -v -m 'not toolchain'" in workflow_text
    assert "pytest -q -m" not in workflow_text

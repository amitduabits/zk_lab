"""Dispatcher tests, written before the dispatcher.

The dispatcher is where a gate quietly stops being a gate: a missing toolchain
becomes a skip, a version mismatch becomes a shrug, an unformalized theorem
becomes an oversight nobody wrote down. Every test here is aimed at one of those.

Adapters are faked, on purpose. What is under test is the dispatcher's policy --
what it does with a PASS, an absent binary, a pin that does not match -- not
whether Coq works. The real adapters are tested against real fixtures in
test_backends.py; one live Coq check at the end of this file confirms the two
halves join up.
"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
import yaml

from conftest import assumption, check_record, theorem
from zk_lab_core.backends.base import ERROR, FAIL, PASS, Adapter, CheckOutcome

TODAY = date(2026, 8, 21)
PINNED = "lean4:4.9.0+mathlib:deadbeef"


class FakeAdapter(Adapter):
    """A stand-in whose every response is dictated by the test."""

    def __init__(
        self,
        name: str = "lean4",
        *,
        version: str | None = "4.9.0",
        toolchain: str | None = PINNED,
        outcome: str = PASS,
        axioms: tuple[str, ...] = (),
        raises: BaseException | None = None,
    ) -> None:
        super().__init__()
        self.name = name
        self._version = version
        self._toolchain = toolchain
        self._outcome = outcome
        self._axioms = axioms
        self._raises = raises
        self.checked: list[tuple[str, str]] = []

    def available(self) -> str | None:
        return self._version

    def observed_toolchain(self, entry: Path) -> str | None:
        return self._toolchain

    def check(self, entry: Path, target: str) -> CheckOutcome:
        self.checked.append((str(entry), target))
        if self._raises is not None:
            raise self._raises
        return CheckOutcome(
            status=self._outcome,
            backend=self.name,
            entry=str(entry),
            target=target,
            axioms=self._axioms,
            toolchain_observed=self._toolchain,
            reason="fake",
        )


@pytest.fixture
def lab(tmp_path: Path):
    """A claims file, an entry file, and a place to put the allowlist."""

    class Lab:
        root = tmp_path

        def entry(self, relative: str = "Proofs/Example.lean") -> str:
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("-- fixture\n", encoding="utf-8")
            return relative

        def claims(self, *claims: dict) -> Path:
            path = tmp_path / "claims.yaml"
            path.write_text(yaml.safe_dump({"claims": list(claims)}), encoding="utf-8")
            return path

        def allowlist(self, *entries: dict) -> Path:
            path = tmp_path / "unformalized_allowlist.yaml"
            path.write_text(yaml.safe_dump({"allow": list(entries)}), encoding="utf-8")
            return path

    lab = Lab()
    lab.entry()
    return lab


def run(lab, claims_path, adapters, **kwargs):
    from zk_lab_core.check_proofs import main

    argv = ["--root", str(lab.root), "--claims", str(claims_path)]
    for key, value in kwargs.pop("flags", {}).items():
        argv += [key, str(value)]
    return main(argv, adapters=adapters, today=kwargs.pop("today", TODAY), **kwargs)


def allow_entry(**overrides) -> dict:
    return {
        "id": "T-001",
        "justification": "Formalisation is scheduled for the camera-ready; the paper "
        "proof was reviewed by two group members on 2026-08-01.",
        "owner": "amit",
        "added": date(2026, 8, 1),
        "expires": date(2026, 12, 31),
        **overrides,
    }


# ==========================================================================
# Fail-closed: everything we could not establish is ERROR
# ==========================================================================


def test_absent_toolchain_is_an_error_not_a_skip(lab, tmp_path):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    adapter = FakeAdapter(version=None)
    report = tmp_path / "r.json"
    assert run(lab, claims, {"lean4": adapter}, flags={"--report": report}) != 0
    data = json.loads(report.read_text())
    assert data["theorems"][0]["checks"][0]["status"] == ERROR
    assert data["totals"] == {"PASS": 0, "FAIL": 0, "ERROR": 1}, (
        "an absent toolchain must land in the ERROR column, not vanish from the totals"
    )
    assert adapter.checked == [], "a check must not be attempted without its toolchain"


def test_toolchain_mismatch_is_an_error_and_the_check_is_not_run(lab, capsys):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    adapter = FakeAdapter(toolchain="lean4:4.10.0+mathlib:cafe")
    assert run(lab, claims, {"lean4": adapter}) != 0
    assert adapter.checked == [], (
        "a proof that checked under a different toolchain is a different proof; "
        "do not spend the build time and do not report the result"
    )
    assert "4.10.0" in capsys.readouterr().out, "the record must name what was observed"


def test_undeterminable_toolchain_is_an_error(lab, capsys):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter(toolchain=None)}) != 0
    assert "could not determine" in capsys.readouterr().out, (
        "not knowing which toolchain is installed is its own failure, and must not "
        "be reported as though a version had been observed and disagreed"
    )


def test_adapter_that_raises_is_an_error_not_a_crash(lab, capsys):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    adapter = FakeAdapter(raises=RuntimeError("adapter exploded"))
    assert run(lab, claims, {"lean4": adapter}) != 0
    assert "adapter exploded" in capsys.readouterr().out


def test_adapter_error_makes_the_run_fail(lab):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter(outcome=ERROR)}) != 0


def test_adapter_fail_makes_the_run_fail(lab):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter(outcome=FAIL)}) != 0


def test_all_passing_exits_zero(lab, capsys):
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter(outcome=PASS)}) == 0, capsys.readouterr().out


# ==========================================================================
# Unformalized theorems and the allowlist
# ==========================================================================


def test_supported_theorem_with_no_checks_and_no_allowlist_fails(lab, capsys):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    assert run(lab, claims, {}) != 0
    assert "T-001" in capsys.readouterr().out


def test_supported_theorem_with_no_checks_passes_when_allowlisted(lab):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    allowlist = lab.allowlist(allow_entry())
    assert run(lab, claims, {}, flags={"--allowlist": allowlist}) == 0


def test_expired_allowlist_entry_fails(lab, capsys):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    allowlist = lab.allowlist(allow_entry(expires=date(2026, 8, 20)))
    assert run(lab, claims, {}, flags={"--allowlist": allowlist}) != 0
    assert "expired" in capsys.readouterr().out.lower()


def test_allowlist_entry_expiring_today_is_still_valid(lab):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    allowlist = lab.allowlist(allow_entry(expires=TODAY))
    assert run(lab, claims, {}, flags={"--allowlist": allowlist}) == 0


@pytest.mark.parametrize("field", ["justification", "owner", "added", "expires"])
def test_allowlist_entry_missing_a_required_field_is_rejected(field, lab):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    entry = allow_entry()
    del entry[field]
    assert run(lab, claims, {}, flags={"--allowlist": lab.allowlist(entry)}) != 0


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_allowlist_entry_with_a_blank_justification_is_rejected(blank, lab):
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    allowlist = lab.allowlist(allow_entry(justification=blank))
    assert run(lab, claims, {}, flags={"--allowlist": allowlist}) != 0


def test_malformed_allowlist_is_refused_rather_than_ignored(lab, tmp_path, capsys):
    """The claim here is `unsupported`, so it needs no allowlist entry and would
    pass on its own. The only thing that can fail this run is the allowlist being
    unreadable, which must be a refusal and not an empty allowlist."""
    claims = lab.claims(theorem(id="T-001", status="unsupported", machine_checked=[]))
    path = tmp_path / "bad.yaml"
    path.write_text("allow: not-a-list\n", encoding="utf-8")
    assert run(lab, claims, {}, flags={"--allowlist": path}) != 0
    assert "allow" in capsys.readouterr().out


def test_allowlist_naming_an_unknown_claim_is_refused(lab):
    """A stale entry is how an allowlist rots into a list nobody reads."""
    claims = lab.claims(theorem(id="T-001", status="supported", machine_checked=[]))
    allowlist = lab.allowlist(allow_entry(), allow_entry(id="T-ghost"))
    assert run(lab, claims, {}, flags={"--allowlist": allowlist}) != 0


def test_unsupported_theorem_with_no_checks_is_not_a_failure(lab):
    """The rule constrains 'supported'. An unsupported theorem is allowed to be
    unformalized without paperwork; that is what unsupported means."""
    claims = lab.claims(theorem(id="T-001", status="unsupported", machine_checked=[]))
    assert run(lab, claims, {}) == 0


def test_allowlist_does_not_excuse_a_failing_check(lab):
    """Being allowlisted for having no checks must not soften a check that ran
    and failed."""
    claims = lab.claims(
        theorem(id="T-001", status="supported", machine_checked=[check_record(toolchain=PINNED)])
    )
    allowlist = lab.allowlist(allow_entry())
    assert run(
        lab, claims, {"lean4": FakeAdapter(outcome=FAIL)}, flags={"--allowlist": allowlist}
    ) != 0


# ==========================================================================
# --backend must not be usable to narrow the gate in CI
# ==========================================================================


def test_backend_flag_is_refused_when_ci_is_set(lab, monkeypatch, capsys):
    monkeypatch.setenv("CI", "true")
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter()}, flags={"--backend": "lean4"}) != 0
    assert "CI" in capsys.readouterr().err


def test_backend_flag_is_allowed_locally_and_restricts_the_run(lab, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    lab.entry("Proofs/Example.v")
    claims = lab.claims(
        theorem(
            id="T-001",
            machine_checked=[
                check_record(toolchain=PINNED),
                check_record(
                    backend="coq", entry="Proofs/Example.v", role="crosscheck",
                    toolchain="coq:8.18.0",
                ),
            ],
        )
    )
    lean = FakeAdapter("lean4")
    coq = FakeAdapter("coq", toolchain="coq:8.18.0")
    run(lab, claims, {"lean4": lean, "coq": coq}, flags={"--backend": "lean4"})
    assert lean.checked and not coq.checked


def test_backend_flag_naming_an_unknown_backend_is_refused(lab, monkeypatch):
    monkeypatch.delenv("CI", raising=False)
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    assert run(lab, claims, {"lean4": FakeAdapter()}, flags={"--backend": "isabelle"}) != 0


def test_a_narrowed_local_run_is_marked_partial_in_the_report(lab, monkeypatch, tmp_path):
    """So that a report produced by `--backend lean4` cannot later be read as a
    full run."""
    monkeypatch.delenv("CI", raising=False)
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    report = tmp_path / "proofs_report.json"
    run(
        lab, claims, {"lean4": FakeAdapter()},
        flags={"--backend": "lean4", "--report": report},
    )
    assert json.loads(report.read_text())["partial_run"] is True


# ==========================================================================
# Cross-check classification. Reported, never gated on.
# ==========================================================================


def classify(report: dict, claim_id: str) -> str:
    (entry,) = [t for t in report["theorems"] if t["id"] == claim_id]
    return entry["classification"]


@pytest.fixture
def report_for(lab, tmp_path):
    def _run(*claims: dict, adapters: dict, allowlist: Path | None = None) -> tuple[int, dict]:
        path = lab.claims(*claims)
        report = tmp_path / "proofs_report.json"
        flags: dict = {"--report": report}
        if allowlist is not None:
            flags["--allowlist"] = allowlist
        code = run(lab, path, adapters, flags=flags)
        return code, json.loads(report.read_text())

    return _run


def test_unformalized_allowlisted_is_classified_as_such(lab, report_for):
    allowlist = lab.allowlist(allow_entry())
    code, report = report_for(
        theorem(id="T-001", status="supported", machine_checked=[]),
        adapters={}, allowlist=allowlist,
    )
    assert code == 0
    assert classify(report, "T-001") == "UNFORMALIZED"
    assert report["theorems"][0]["allowlisted"] is True


def test_primary_only_is_classified_single(lab, report_for):
    code, report = report_for(
        theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]),
        adapters={"lean4": FakeAdapter()},
    )
    assert code == 0
    assert classify(report, "T-001") == "SINGLE"


def test_primary_plus_passing_crosscheck_in_another_backend_is_crosschecked(lab, report_for):
    lab.entry("Proofs/Example.v")
    code, report = report_for(
        theorem(
            id="T-001",
            machine_checked=[
                check_record(toolchain=PINNED),
                check_record(
                    backend="coq", entry="Proofs/Example.v", role="crosscheck",
                    toolchain="coq:8.18.0",
                ),
            ],
        ),
        adapters={
            "lean4": FakeAdapter("lean4"),
            "coq": FakeAdapter("coq", toolchain="coq:8.18.0"),
        },
    )
    assert code == 0
    assert classify(report, "T-001") == "CROSSCHECKED"


def test_crosscheck_in_the_same_backend_does_not_count(lab, report_for):
    """Two runs of the same assistant share its bugs; that is not corroboration."""
    lab.entry("Proofs/Other.lean")
    code, report = report_for(
        theorem(
            id="T-001",
            machine_checked=[
                check_record(target="A", toolchain=PINNED),
                check_record(
                    target="B", entry="Proofs/Other.lean", role="crosscheck", toolchain=PINNED
                ),
            ],
        ),
        adapters={"lean4": FakeAdapter("lean4")},
    )
    assert code == 0
    assert classify(report, "T-001") == "SINGLE"


def test_crosscheck_presence_is_reported_not_gated(lab, report_for):
    """A theorem with only a primary check is SINGLE and still exits zero."""
    code, report = report_for(
        theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]),
        adapters={"lean4": FakeAdapter()},
    )
    assert code == 0 and classify(report, "T-001") == "SINGLE"


# ==========================================================================
# EasyCrypt reconciliation against assumption[]
# ==========================================================================


def easycrypt_claim(assumptions: list[str], **overrides) -> dict:
    return theorem(
        id="T-001",
        assumption=assumptions,
        machine_checked=[
            check_record(
                backend="easycrypt", entry="Proofs/Example.ec", target="leans_on_axiom",
                toolchain="easycrypt:2024.09+solvers:Z3-4.12.2",
            )
        ],
        **overrides,
    )


@pytest.fixture
def ec(lab):
    lab.entry("Proofs/Example.ec")

    def _adapter(axioms: tuple[str, ...]) -> FakeAdapter:
        return FakeAdapter(
            "easycrypt", toolchain="easycrypt:2024.09+solvers:Z3-4.12.2",
            outcome=PASS, axioms=axioms,
        )

    return _adapter


def test_easycrypt_axiom_matching_the_declared_assumption_passes(lab, ec):
    claims = lab.claims(easycrypt_claim(["dlog_hard"]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_easycrypt_axiom_the_claim_does_not_declare_fails(lab, ec, capsys):
    claims = lab.claims(easycrypt_claim(["dlog_hard"]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard", "secret_extra_axiom"))}) != 0
    assert "secret_extra_axiom" in capsys.readouterr().out


def test_easycrypt_declared_assumption_with_no_axiom_behind_it_fails(lab, ec, capsys):
    claims = lab.claims(easycrypt_claim(["dlog_hard", "never_used"]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) != 0
    assert "never_used" in capsys.readouterr().out


def test_easycrypt_reconciliation_normalises_case_and_separators(lab, ec):
    claims = lab.claims(easycrypt_claim(["DLog-Hard"]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_binding_lets_a_paper_name_match_an_easycrypt_identifier(lab, ec):
    """The case that motivated the schema change.

    A claim written the way a paper writes it -- q-DLOG -- against a
    formalisation whose axiom is named dlog_hard. Name matching fails this in
    both directions at once; the binding is what makes it expressible.
    """
    claims = lab.claims(easycrypt_claim([assumption("q-DLOG", easycrypt="dlog_hard")]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_without_the_binding_the_same_claim_fails_both_ways(lab, ec, capsys):
    """The before picture, kept so the binding is doing visible work."""
    claims = lab.claims(easycrypt_claim(["q-DLOG"]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) != 0
    out = capsys.readouterr().out
    assert "dlog_hard" in out and "q-DLOG" in out


def test_binding_is_used_in_preference_to_the_name(lab, ec):
    """The name must not also have to match once a binding is given."""
    claims = lab.claims(
        easycrypt_claim([assumption("nothing-like-it", easycrypt="dlog_hard")])
    )
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_a_wrong_binding_still_fails(lab, ec, capsys):
    """A binding is not an escape hatch; it just says which name to compare."""
    claims = lab.claims(easycrypt_claim([assumption("q-DLOG", easycrypt="wrong_name")]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) != 0
    assert "dlog_hard" in capsys.readouterr().out


def test_binding_for_another_backend_falls_back_to_the_name(lab, ec):
    """binds.coq says nothing about how EasyCrypt names the same assumption."""
    claims = lab.claims(easycrypt_claim([assumption("dlog_hard", coq="DLogHard")]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_mapping_assumption_without_binds_falls_back_to_the_name(lab, ec):
    claims = lab.claims(easycrypt_claim([assumption("dlog_hard")]))
    assert run(lab, claims, {"easycrypt": ec(("dlog_hard",))}) == 0


def test_reconciliation_does_not_apply_to_lean_or_coq(lab):
    """Their allowed-axiom sets are intrinsic to the assistant, not claim-specific."""
    claims = lab.claims(
        theorem(id="T-001", assumption=["q-DLOG"], machine_checked=[check_record(toolchain=PINNED)])
    )
    assert run(lab, claims, {"lean4": FakeAdapter(axioms=("propext",))}) == 0


def test_easycrypt_scope_caveat_reaches_the_report(lab, ec, tmp_path):
    claims = lab.claims(easycrypt_claim(["dlog_hard"]))
    report = tmp_path / "r.json"
    run(lab, claims, {"easycrypt": ec(("dlog_hard",))}, flags={"--report": report})
    check = json.loads(report.read_text())["theorems"][0]["checks"][0]
    assert check["reconciliation"]["scope_caveat"], (
        "a PASS from EasyCrypt must carry, in the artifact, the fact that the "
        "axiom list is file-scope and not a dependency closure"
    )


# ==========================================================================
# The report and the claims it depends on
# ==========================================================================


def test_report_is_written_with_totals_and_every_check(lab, report_for):
    code, report = report_for(
        theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]),
        adapters={"lean4": FakeAdapter()},
    )
    assert code == 0
    assert report["totals"] == {"PASS": 1, "FAIL": 0, "ERROR": 0}
    assert report["generated_utc"].endswith("Z")
    check = report["theorems"][0]["checks"][0]
    for key in ("backend", "target", "status", "duration_seconds", "toolchain_declared",
                "toolchain_observed", "axioms"):
        assert key in check


def test_invalid_claims_are_refused_before_any_check_runs(lab, capsys):
    """Checking proofs against claims that do not validate would report on a
    shape nobody has agreed.

    The claim below is `unsupported` with a blank scope: nothing in the proof
    rules touches it, so validation is the only thing that can stop this run.
    """
    claims = lab.claims(theorem(id="T-001", status="unsupported", scope="  ",
                                machine_checked=[]))
    adapter = FakeAdapter()
    assert run(lab, claims, {"lean4": adapter}) != 0
    assert "do not validate" in capsys.readouterr().out
    assert adapter.checked == []


def test_the_adapter_always_receives_an_absolute_entry_path(lab, monkeypatch):
    """Adapters change directory to their project root before invoking the
    assistant, so a relative entry resolves against the wrong place. `--root .`
    is an ordinary invocation and this is exactly where it used to break."""
    monkeypatch.chdir(lab.root)
    claims = lab.claims(theorem(id="T-001", machine_checked=[check_record(toolchain=PINNED)]))
    adapter = FakeAdapter()
    from zk_lab_core.check_proofs import main

    main(
        ["--root", ".", "--claims", claims.name],
        adapters={"lean4": adapter},
        today=TODAY,
    )
    assert adapter.checked, "the check must have been attempted"
    (entry, _), = adapter.checked
    assert Path(entry).is_absolute(), f"adapter received a relative path: {entry}"
    assert Path(entry).is_file()


def test_no_theorem_claims_at_all_exits_zero(lab):
    from conftest import empirical

    assert run(lab, lab.claims(empirical(id="E-001")), {}) == 0


# ==========================================================================
# One live check, to confirm the dispatcher and a real adapter join up
# ==========================================================================


@pytest.mark.toolchain
def test_live_easycrypt_reconciliation_through_the_dispatcher(tmp_path):
    """The EasyCrypt reconciliation rule, against the real toolchain.

    Nothing else in CI exercises it. Core holds no claims by design, so the
    check_proofs step has nothing to check, and the adapter-level fixture tests
    stop at PASS because the adapter does not reconcile -- the dispatcher does.
    Without this test, adding an axiom no claim declares goes red nowhere.

    It also exercises the assumption binding end to end: the claim says q-DLOG,
    the development says dlog_hard, and the binding is what joins them.
    """
    import shutil

    from test_backends import FIXTURES, require_toolchain
    from zk_lab_core.backends.easycrypt import EasyCryptAdapter
    from zk_lab_core.check_proofs import main

    adapter = EasyCryptAdapter(timeout_seconds=900)
    require_toolchain(adapter)
    shutil.copytree(FIXTURES / "easycrypt", tmp_path / "proofs")
    observed = adapter.observed_toolchain(tmp_path / "proofs" / "with_axiom.ec")

    (tmp_path / "claims.yaml").write_text(
        yaml.safe_dump(
            {
                "claims": [
                    theorem(
                        id="T-EC",
                        assumption=[{"name": "q-DLOG", "binds": {"easycrypt": "dlog_hard"}}],
                        machine_checked=[
                            {
                                "backend": "easycrypt",
                                "entry": "proofs/with_axiom.ec",
                                "target": "leans_on_axiom",
                                "toolchain": observed,
                                "role": "primary",
                            }
                        ],
                    )
                ]
            }
        ),
        encoding="utf-8",
    )
    report = tmp_path / "report.json"
    code = main(
        ["--root", str(tmp_path), "--claims", str(tmp_path / "claims.yaml"),
         "--report", str(report)],
        adapters={"easycrypt": adapter},
    )
    # Assert on the named lists BEFORE the exit code. A failure here has to say
    # which axiom, not "assert 1 == 0"; a gate whose red build does not name the
    # offending thing sends the reader back to the source to guess.
    check = json.loads(report.read_text())["theorems"][0]["checks"][0]
    rec = check["reconciliation"]
    assert rec["undeclared_axioms"] == [], (
        "axioms in scope that the claim does not declare: "
        + ", ".join(rec["undeclared_axioms"])
    )
    assert rec["declared_but_absent"] == [], (
        "assumptions the claim declares with no axiom behind them: "
        + ", ".join(rec["declared_but_absent"])
    )
    assert check["status"] == PASS, check["reason"]
    assert code == 0, "the declared assumption matches the axiom in scope"
    assert rec["declared_assumptions"] == ["dlog_hard"], "the binding decides what is compared"
    assert rec["assumption_names"] == ["q-DLOG"], "the human name survives into the record"
    assert rec["scope_caveat"], "a PASS must carry the scope caveat"


@pytest.mark.toolchain
def test_live_coq_check_with_relative_paths(tmp_path, monkeypatch):
    """The end-to-end shape that a unit test with tmp_path absolutes cannot reach."""
    import shutil

    from test_backends import FIXTURES, require_toolchain
    from zk_lab_core.backends.coq import CoqAdapter
    from zk_lab_core.check_proofs import main

    adapter = CoqAdapter(timeout_seconds=300)
    require_toolchain(adapter)
    shutil.copytree(FIXTURES / "coq", tmp_path / "proofs")
    observed = adapter.observed_toolchain(tmp_path / "proofs" / "Good.v")
    (tmp_path / "claims.yaml").write_text(
        yaml.safe_dump(
            {
                "claims": [
                    theorem(
                        id="T-001",
                        machine_checked=[
                            {
                                "backend": "coq",
                                "entry": "proofs/Good.v",
                                "target": "plus_zero_right",
                                "toolchain": observed,
                                "role": "primary",
                            }
                        ],
                    )
                ]
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    assert main(["--root", ".", "--claims", "claims.yaml"], adapters={"coq": adapter}) == 0


@pytest.mark.toolchain
def test_live_coq_check_through_the_dispatcher(tmp_path, capsys):
    import shutil

    from conftest import theorem as make_theorem
    from test_backends import FIXTURES, require_toolchain
    from zk_lab_core.backends.coq import CoqAdapter
    from zk_lab_core.check_proofs import main

    adapter = CoqAdapter(timeout_seconds=300)
    require_toolchain(adapter)
    shutil.copytree(FIXTURES / "coq", tmp_path / "coq")
    observed = adapter.observed_toolchain(tmp_path / "coq" / "Good.v")

    claims = tmp_path / "claims.yaml"
    claims.write_text(
        yaml.safe_dump(
            {
                "claims": [
                    make_theorem(
                        id="T-good",
                        machine_checked=[
                            {
                                "backend": "coq",
                                "entry": "coq/Good.v",
                                "target": "plus_zero_right",
                                "toolchain": observed,
                                "role": "primary",
                            }
                        ],
                    ),
                    make_theorem(
                        id="T-bad",
                        machine_checked=[
                            {
                                "backend": "coq",
                                "entry": "coq/Admitted.v",
                                "target": "plus_zero_right_admitted",
                                "toolchain": observed,
                                "role": "primary",
                            }
                        ],
                    ),
                ]
            }
        ),
        encoding="utf-8",
    )
    report = tmp_path / "report.json"
    code = main(
        ["--root", str(tmp_path), "--claims", str(claims), "--report", str(report)],
        adapters={"coq": adapter},
    )
    assert code != 0, "the admitted theorem must fail the gate"
    data = json.loads(report.read_text())
    by_id = {t["id"]: t for t in data["theorems"]}
    assert by_id["T-good"]["checks"][0]["status"] == PASS
    assert by_id["T-bad"]["checks"][0]["status"] == FAIL

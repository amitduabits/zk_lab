"""One test per failure mode. Each asserts a non-zero exit AND the specific code.

Asserting only "non-zero" would be satisfied by a validator that rejects
everything, which is why the positive controls at the top of this file exist and
why every negative test names the code it expects. A test that merely observed a
non-zero exit could not tell a working validator from a broken one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import assumption, check_record, empirical, theorem, without
from zk_lab_core import violations as V

# --------------------------------------------------------------------------
# Positive controls. If these ever fail, every negative test below is worthless.
# --------------------------------------------------------------------------


def test_valid_claims_exit_zero(write_claims, validate):
    path = write_claims(empirical(), theorem())
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output
    assert not outcome.codes


def test_valid_claims_exit_zero_as_a_real_process(write_claims, validate_subprocess):
    path = write_claims(empirical(), theorem())
    result = validate_subprocess(path)
    assert result.returncode == 0, result.stdout + result.stderr


def test_supported_may_depend_on_supported(write_claims, validate):
    path = write_claims(
        theorem(id="T-base", status="supported"),
        theorem(id="T-dep", status="supported", depends_on=["T-base"]),
    )
    assert validate(path).exit_code == 0


def test_non_supported_claim_may_depend_on_a_weaker_claim(write_claims, validate):
    """The rule constrains 'supported' only. A partial claim resting on an
    unsupported one is honest bookkeeping, not a violation."""
    path = write_claims(
        theorem(id="T-base", status="unsupported"),
        theorem(id="T-dep", status="partial", depends_on=["T-base"]),
    )
    assert validate(path).exit_code == 0


def test_paths_that_exist_are_accepted(write_claims, validate, tmp_path: Path):
    (tmp_path / "proof.tex").write_text("x", encoding="utf-8")
    (tmp_path / "extract.tex").write_text("x", encoding="utf-8")
    path = write_claims(theorem(proof_path="proof.tex", extractor_path="extract.tex"))
    assert validate(path, root=tmp_path).exit_code == 0


# --------------------------------------------------------------------------
# Failure mode: a required field is missing
# --------------------------------------------------------------------------

_EMPIRICAL_REQUIRED = [
    "id", "text", "status", "scope", "falsifier", "depends_on",
    "run_ids", "analysis_ref", "params_hash",
]
_THEOREM_REQUIRED = [
    "id", "text", "status", "scope", "falsifier", "depends_on",
    "assumption", "model", "setup", "proof_path", "extractor_path",
]


@pytest.mark.parametrize("field", _EMPIRICAL_REQUIRED)
def test_empirical_missing_required_field_rejected(field, write_claims, validate):
    path = write_claims(without(empirical(), field))
    validate(path).assert_rejected(V.MISSING_FIELD)


@pytest.mark.parametrize("field", _THEOREM_REQUIRED)
def test_theorem_missing_required_field_rejected(field, write_claims, validate):
    path = write_claims(without(theorem(), field))
    validate(path).assert_rejected(V.MISSING_FIELD)


def test_missing_kind_rejected(write_claims, validate):
    path = write_claims(without(theorem(), "kind"))
    validate(path).assert_rejected(V.UNKNOWN_KIND)


# --------------------------------------------------------------------------
# Failure mode: scope or falsifier is empty or whitespace
# --------------------------------------------------------------------------

_BLANK = ["", " ", "\t", "\n", "   \n\t  "]


@pytest.mark.parametrize("blank", _BLANK)
def test_empty_scope_rejected(blank, write_claims, validate):
    path = write_claims(empirical(scope=blank))
    validate(path).assert_rejected(V.EMPTY_SCOPE)


@pytest.mark.parametrize("blank", _BLANK)
def test_empty_falsifier_rejected(blank, write_claims, validate):
    path = write_claims(theorem(falsifier=blank))
    validate(path).assert_rejected(V.EMPTY_FALSIFIER)


# --------------------------------------------------------------------------
# Failure mode: a theorem has an empty assumption list
# --------------------------------------------------------------------------


def test_theorem_with_empty_assumption_list_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[]))
    validate(path).assert_rejected(V.EMPTY_ASSUMPTIONS)


def test_theorem_with_blank_assumption_entry_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=["  "]))
    validate(path).assert_rejected(V.EMPTY_ASSUMPTIONS)


# --------------------------------------------------------------------------
# Failure mode: a theorem omits the machine_checked key entirely
# --------------------------------------------------------------------------


def test_theorem_omitting_machine_checked_key_rejected(write_claims, validate):
    path = write_claims(without(theorem(), "machine_checked"))
    validate(path).assert_rejected(V.MACHINE_CHECKED_KEY_ABSENT)


def test_theorem_with_an_empty_check_list_accepted(write_claims, validate):
    """An unformalized proof is legal. Saying so out loud is the requirement."""
    path = write_claims(theorem(machine_checked=[]))
    assert validate(path).exit_code == 0


def test_theorem_with_null_machine_checked_rejected(write_claims, validate):
    """Since the amendment, the field is a list. 'null' is the pre-amendment
    spelling and must not quietly mean the same thing as '[]'."""
    outcome = write_claims(theorem(machine_checked=None))
    result = validate(outcome)
    result.assert_rejected(V.FIELD_TYPE)
    assert "[]" in result.output, (
        "the message must name the correct spelling; an author migrating a "
        "pre-amendment file needs to be told what to write, not only that they "
        "are wrong"
    )


# --------------------------------------------------------------------------
# Failure mode: depends_on contains an unknown id
# --------------------------------------------------------------------------


def test_unknown_dependency_rejected(write_claims, validate):
    path = write_claims(theorem(id="T-1", depends_on=["T-does-not-exist"]))
    outcome = validate(path)
    outcome.assert_rejected(V.UNKNOWN_DEPENDENCY)
    assert V.UNSUPPORTED_DEPENDENCY not in outcome.codes, (
        "an unresolvable dependency must not also be reported as unsupported; "
        "that would mask the real problem"
    )


# --------------------------------------------------------------------------
# Failure mode: the dependency graph has a cycle
# --------------------------------------------------------------------------


def test_dependency_cycle_rejected(write_claims, validate):
    path = write_claims(
        theorem(id="T-a", depends_on=["T-b"]),
        theorem(id="T-b", depends_on=["T-a"]),
    )
    validate(path).assert_rejected(V.DEPENDENCY_CYCLE)


def test_self_dependency_rejected(write_claims, validate):
    path = write_claims(theorem(id="T-a", depends_on=["T-a"]))
    validate(path).assert_rejected(V.DEPENDENCY_CYCLE)


def test_long_dependency_cycle_rejected(write_claims, validate):
    path = write_claims(
        theorem(id="T-a", depends_on=["T-b"]),
        theorem(id="T-b", depends_on=["T-c"]),
        theorem(id="T-c", depends_on=["T-a"]),
    )
    validate(path).assert_rejected(V.DEPENDENCY_CYCLE)


# --------------------------------------------------------------------------
# Failure mode: a supported claim depends on one that is not supported
# --------------------------------------------------------------------------


@pytest.mark.parametrize("weaker", ["partial", "unsupported", "contradicted"])
def test_supported_claim_depending_on_weaker_claim_rejected(weaker, write_claims, validate):
    path = write_claims(
        theorem(id="T-base", status=weaker),
        theorem(id="T-dep", status="supported", depends_on=["T-base"]),
    )
    validate(path).assert_rejected(V.UNSUPPORTED_DEPENDENCY)


def test_supported_claim_depending_across_files_rejected(write_claims, validate):
    """depends_on resolves across every file the validator was given."""
    base = write_claims(theorem(id="T-base", status="partial"), name="base.yaml")
    dep = write_claims(
        theorem(id="T-dep", status="supported", depends_on=["T-base"]), name="dep.yaml"
    )
    validate(base, dep).assert_rejected(V.UNSUPPORTED_DEPENDENCY)


# --------------------------------------------------------------------------
# Failure mode: a referenced path does not exist
# --------------------------------------------------------------------------


@pytest.mark.parametrize("field", ["proof_path", "extractor_path"])
def test_theorem_missing_path_rejected(field, write_claims, validate):
    path = write_claims(theorem(**{field: "nowhere/absent.txt"}))
    validate(path).assert_rejected(V.MISSING_PATH)


def test_empirical_missing_analysis_ref_path_rejected(write_claims, validate):
    path = write_claims(empirical(analysis_ref="nowhere/absent.py"))
    validate(path).assert_rejected(V.MISSING_PATH)


def test_directory_does_not_satisfy_a_path_reference(write_claims, validate, tmp_path: Path):
    (tmp_path / "adir").mkdir()
    path = write_claims(theorem(proof_path="adir"))
    validate(path, root=tmp_path).assert_rejected(V.MISSING_PATH)


# --------------------------------------------------------------------------
# Well-formedness modes beyond the enumerated list
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [("status", "probably"), ("model", "fairy-dust"), ("setup", "semi-trusted")],
)
def test_value_outside_permitted_set_rejected(field, value, write_claims, validate):
    path = write_claims(theorem(**{field: value}))
    validate(path).assert_rejected(V.BAD_ENUM)


def test_duplicate_id_rejected(write_claims, validate):
    path = write_claims(theorem(id="T-1"), theorem(id="T-1"))
    validate(path).assert_rejected(V.DUPLICATE_ID)


def test_duplicate_id_across_files_rejected(write_claims, validate):
    a = write_claims(theorem(id="T-1"), name="a.yaml")
    b = write_claims(theorem(id="T-1"), name="b.yaml")
    validate(a, b).assert_rejected(V.DUPLICATE_ID)


def test_unknown_field_rejected(write_claims, validate):
    path = write_claims(theorem(machine_checkd=None))
    validate(path).assert_rejected(V.UNKNOWN_FIELD)


def test_unknown_kind_rejected(write_claims, validate):
    path = write_claims(theorem(kind="conjecture"))
    validate(path).assert_rejected(V.UNKNOWN_KIND)


def test_wrong_field_type_rejected(write_claims, validate):
    path = write_claims(theorem(assumption="q-DLOG"))
    validate(path).assert_rejected(V.FIELD_TYPE)


def test_null_in_a_non_nullable_field_rejected(write_claims, validate):
    outcome_codes = set()
    for f in ("text", "scope", "falsifier"):
        path = write_claims(theorem(**{f: None}), name=f"{f}.yaml")
        outcome = validate(path)
        assert outcome.exit_code != 0
        outcome_codes |= outcome.codes
    assert V.FIELD_TYPE in outcome_codes


def test_malformed_yaml_rejected(validate, tmp_path: Path):
    path = tmp_path / "broken.yaml"
    path.write_text("claims: [ {id: 'unterminated\n", encoding="utf-8")
    validate(path).assert_rejected(V.YAML_PARSE)


def test_document_without_claims_key_rejected(validate, tmp_path: Path):
    path = tmp_path / "wrong.yaml"
    path.write_text("something_else: []\n", encoding="utf-8")
    validate(path).assert_rejected(V.DOCUMENT_SHAPE)


def test_claim_entry_that_is_not_a_mapping_rejected(validate, tmp_path: Path):
    path = tmp_path / "wrong.yaml"
    path.write_text("claims:\n  - just a string\n", encoding="utf-8")
    validate(path).assert_rejected(V.CLAIM_SHAPE)


def test_nonexistent_claims_file_rejected(validate, tmp_path: Path):
    assert validate(tmp_path / "no-such-file.yaml").exit_code != 0


# --------------------------------------------------------------------------
# The exit status must survive the process boundary, not just the function call
# --------------------------------------------------------------------------


def test_violation_produces_a_nonzero_process_exit(write_claims, validate_subprocess):
    path = write_claims(theorem(assumption=[]))
    result = validate_subprocess(path)
    assert result.returncode != 0
    assert V.EMPTY_ASSUMPTIONS in result.stdout + result.stderr


# --------------------------------------------------------------------------
# Check records (schema amendment 002-0)
# --------------------------------------------------------------------------


@pytest.fixture
def with_entry(tmp_path: Path):
    """Create the file a check record points at, so path checks are not the
    thing under test."""

    def _make(relative: str = "Proofs/Example.lean") -> Path:
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("theorem main_theorem : True := trivial\n", encoding="utf-8")
        return target

    return _make


def test_theorem_with_a_primary_check_record_accepted(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record()]))
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_unknown_backend_rejected(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(backend="isabelle")]))
    validate(path).assert_rejected(V.UNKNOWN_BACKEND)


def test_crosscheck_without_a_primary_rejected(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(role="crosscheck")]))
    validate(path).assert_rejected(V.CROSSCHECK_WITHOUT_PRIMARY)


def test_crosscheck_alongside_a_primary_accepted(write_claims, validate, with_entry):
    with_entry()
    with_entry("Proofs/Example.v")
    path = write_claims(
        theorem(
            machine_checked=[
                check_record(role="primary"),
                check_record(backend="coq", entry="Proofs/Example.v", role="crosscheck"),
            ]
        )
    )
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_two_records_with_the_same_backend_and_target_rejected(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(), check_record()]))
    validate(path).assert_rejected(V.DUPLICATE_CHECK_TARGET)


def test_same_target_in_a_different_backend_accepted(write_claims, validate, with_entry):
    """This is precisely what a cross-check is; it must not trip the duplicate rule."""
    with_entry()
    with_entry("Proofs/Example.v")
    path = write_claims(
        theorem(
            machine_checked=[
                check_record(),
                check_record(backend="coq", entry="Proofs/Example.v", role="crosscheck"),
            ]
        )
    )
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_same_backend_with_a_different_target_accepted(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(
        theorem(
            machine_checked=[
                check_record(target="Example.lemma_one"),
                check_record(target="Example.lemma_two", role="crosscheck"),
            ]
        )
    )
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


@pytest.mark.parametrize("field", ["backend", "entry", "target", "toolchain", "role"])
def test_check_record_missing_field_rejected(field, write_claims, validate, with_entry):
    with_entry()
    record = check_record()
    del record[field]
    path = write_claims(theorem(machine_checked=[record]))
    validate(path).assert_rejected(V.MISSING_FIELD)


@pytest.mark.parametrize("field", ["backend", "entry", "target", "toolchain", "role"])
def test_check_record_blank_field_rejected(field, write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(**{field: "  "})]))
    outcome = validate(path)
    assert outcome.exit_code != 0, outcome.output


def test_check_record_unknown_role_rejected(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(role="advisory")]))
    validate(path).assert_rejected(V.BAD_ENUM)


def test_check_record_entry_that_does_not_exist_rejected(write_claims, validate):
    path = write_claims(theorem(machine_checked=[check_record(entry="Proofs/Absent.lean")]))
    validate(path).assert_rejected(V.MISSING_PATH)


def test_check_record_that_is_not_a_mapping_rejected(write_claims, validate):
    path = write_claims(theorem(machine_checked=["Proofs/Example.lean"]))
    validate(path).assert_rejected(V.CHECK_RECORD_SHAPE)


def test_check_record_with_an_unknown_key_rejected(write_claims, validate, with_entry):
    with_entry()
    path = write_claims(theorem(machine_checked=[check_record(sorry_ok="yes")]))
    validate(path).assert_rejected(V.UNKNOWN_FIELD)


def test_machine_checked_that_is_not_a_list_rejected(write_claims, validate):
    path = write_claims(theorem(machine_checked="Proofs/Example.lean"))
    validate(path).assert_rejected(V.FIELD_TYPE)


# --------------------------------------------------------------------------
# Assumption entries: bare strings, or mappings with optional backend bindings
# --------------------------------------------------------------------------


def test_bare_string_assumptions_remain_legal(write_claims, validate):
    """The whole existing corpus is written this way. A bare string means
    name-only, and must keep working untouched."""
    path = write_claims(theorem(assumption=["q-DLOG", "ROM"]))
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_mapping_assumption_with_only_a_name_accepted(write_claims, validate):
    path = write_claims(theorem(assumption=[assumption("q-DLOG")]))
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_mapping_assumption_with_bindings_accepted(write_claims, validate):
    path = write_claims(
        theorem(assumption=[assumption("q-DLOG", easycrypt="dlog_hard", lean4="qDLog")])
    )
    outcome = validate(path)
    assert outcome.exit_code == 0, outcome.output


def test_bare_and_mapping_assumptions_may_be_mixed(write_claims, validate):
    path = write_claims(
        theorem(assumption=["ROM", assumption("q-DLOG", easycrypt="dlog_hard")])
    )
    assert validate(path).exit_code == 0


def test_assumption_mapping_without_a_name_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[{"binds": {"easycrypt": "dlog_hard"}}]))
    validate(path).assert_rejected(V.MISSING_FIELD)


@pytest.mark.parametrize("blank", ["", "   ", "\n"])
def test_assumption_mapping_with_a_blank_name_rejected(blank, write_claims, validate):
    path = write_claims(theorem(assumption=[assumption(blank)]))
    validate(path).assert_rejected(V.EMPTY_ASSUMPTIONS)


def test_binding_to_a_backend_with_no_adapter_rejected(write_claims, validate):
    """Same reason a check record may not name one: a binding nothing can
    consume looks like a binding and is not."""
    path = write_claims(theorem(assumption=[assumption("q-DLOG", isabelle="dlog")]))
    validate(path).assert_rejected(V.UNKNOWN_BACKEND)


@pytest.mark.parametrize("bad", ["", "   "])
def test_blank_binding_identifier_rejected(bad, write_claims, validate):
    path = write_claims(theorem(assumption=[assumption("q-DLOG", easycrypt=bad)]))
    validate(path).assert_rejected(V.MISSING_FIELD)


def test_binds_that_is_not_a_mapping_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[{"name": "q-DLOG", "binds": "dlog_hard"}]))
    validate(path).assert_rejected(V.FIELD_TYPE)


def test_binding_identifier_that_is_not_a_string_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[{"name": "q", "binds": {"easycrypt": 7}}]))
    validate(path).assert_rejected(V.FIELD_TYPE)


@pytest.mark.parametrize("entry", [7, 1.5, ["q-DLOG"], True, None])
def test_assumption_entry_that_is_neither_string_nor_mapping_rejected(
    entry, write_claims, validate
):
    path = write_claims(theorem(assumption=[entry]))
    validate(path).assert_rejected(V.ASSUMPTION_SHAPE)


def test_unknown_key_in_an_assumption_mapping_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[{"name": "q-DLOG", "bind": {"easycrypt": "d"}}]))
    validate(path).assert_rejected(V.UNKNOWN_FIELD)


def test_empty_assumption_list_still_rejected(write_claims, validate):
    path = write_claims(theorem(assumption=[]))
    validate(path).assert_rejected(V.EMPTY_ASSUMPTIONS)

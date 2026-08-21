"""Violation codes shared by the loader and every verifier.

Codes are part of the contract. Tests assert on them, CI logs quote them, and a
paper repo may grep for them. Renaming one is a breaking change; the registry
below is the single place they are defined, so a rename fails loudly at import
rather than silently turning a test into a tautology.
"""

from __future__ import annotations

from dataclasses import dataclass

# --- loader: the file could not be turned into claims at all -----------------
YAML_PARSE = "yaml-parse"
DOCUMENT_SHAPE = "document-shape"
CLAIM_SHAPE = "claim-shape"
UNKNOWN_KIND = "unknown-kind"
UNKNOWN_FIELD = "unknown-field"
FIELD_TYPE = "field-type"

# --- validator: the claims loaded, but they are not acceptable ---------------
MISSING_FIELD = "missing-field"
BAD_ENUM = "bad-enum"
DUPLICATE_ID = "duplicate-id"
EMPTY_SCOPE = "empty-scope"
EMPTY_FALSIFIER = "empty-falsifier"
EMPTY_ASSUMPTIONS = "empty-assumptions"
MACHINE_CHECKED_KEY_ABSENT = "machine-checked-key-absent"
UNKNOWN_DEPENDENCY = "unknown-dependency"
DEPENDENCY_CYCLE = "dependency-cycle"
UNSUPPORTED_DEPENDENCY = "unsupported-dependency"
MISSING_PATH = "missing-path"
UNKNOWN_BACKEND = "unknown-backend"
CROSSCHECK_WITHOUT_PRIMARY = "crosscheck-without-primary"
DUPLICATE_CHECK_TARGET = "duplicate-check-target"
CHECK_RECORD_SHAPE = "check-record-shape"
ASSUMPTION_SHAPE = "assumption-shape"

# --- experiment runner: the run must not start, or did not complete ----------
NOT_A_GIT_REPO = "not-a-git-repo"
DIRTY_TREE = "dirty-tree"
CONFIG_INVALID = "config-invalid"
SLUG_INVALID = "slug-invalid"
SEED_INVALID = "seed-invalid"
COMMAND_INVALID = "command-invalid"
PARAMS_ABSENT = "params-absent"
PARAMS_INCOMPLETE = "params-incomplete"
PARAMS_INVALID = "params-invalid"
DEP_PATH_MISSING = "dep-path-missing"
DEP_NOT_A_CHECKOUT = "dep-not-a-checkout"
COMMAND_FAILED = "command-failed"
COMMAND_TIMEOUT = "command-timeout"
METRICS_MISSING = "metrics-missing"
METRICS_INVALID = "metrics-invalid"

REGISTRY: dict[str, str] = {
    YAML_PARSE: "the file is not well-formed YAML",
    DOCUMENT_SHAPE: "the document is not a mapping with a 'claims' list",
    CLAIM_SHAPE: "a claims entry is not a mapping",
    UNKNOWN_KIND: "'kind' is absent or is not one of the known claim families",
    UNKNOWN_FIELD: "a key appears that the schema does not define",
    FIELD_TYPE: "a field is present but has the wrong type",
    MISSING_FIELD: "a required key is absent from the claim",
    BAD_ENUM: "a field's value is outside its permitted set",
    DUPLICATE_ID: "two claims share an id, so depends_on cannot resolve",
    EMPTY_SCOPE: "'scope' is empty or whitespace",
    EMPTY_FALSIFIER: "'falsifier' is empty or whitespace",
    EMPTY_ASSUMPTIONS: "a theorem's 'assumption' list is empty",
    MACHINE_CHECKED_KEY_ABSENT: "a theorem omits the 'machine_checked' key entirely",
    UNKNOWN_DEPENDENCY: "'depends_on' names an id that no claim defines",
    DEPENDENCY_CYCLE: "the dependency graph contains a cycle",
    UNSUPPORTED_DEPENDENCY: "a supported claim depends on a claim that is not supported",
    MISSING_PATH: "a referenced path does not exist on disk",
    UNKNOWN_BACKEND: "a proof assistant is named that the dispatcher has no adapter for",
    CROSSCHECK_WITHOUT_PRIMARY: "a theorem has a crosscheck record but no primary one",
    DUPLICATE_CHECK_TARGET: "two check records share a (backend, target) pair",
    CHECK_RECORD_SHAPE: "a machine_checked entry is not a mapping",
    ASSUMPTION_SHAPE: "an assumption entry is neither a string nor a mapping",
    NOT_A_GIT_REPO: "the root is not a git repository with a commit",
    DIRTY_TREE: "the tree or a proof-system dependency has uncommitted changes",
    CONFIG_INVALID: "the experiment config is unreadable or has unknown keys",
    SLUG_INVALID: "'slug' is absent, empty, or uses characters that are not portable",
    SEED_INVALID: "'seed' is present but is not an integer",
    COMMAND_INVALID: "'command' is absent or is not a non-empty list of strings",
    PARAMS_ABSENT: "the config carries no params block",
    PARAMS_INCOMPLETE: "the params block omits one of the required parameters",
    PARAMS_INVALID: "a required parameter is null, blank, or the wrong type",
    DEP_PATH_MISSING: "a declared proof-system dependency path does not exist",
    DEP_NOT_A_CHECKOUT: "a proof-system dependency is not a git checkout, so it cannot be pinned",
    COMMAND_FAILED: "the experiment command exited non-zero",
    COMMAND_TIMEOUT: "the experiment command exceeded its timeout",
    METRICS_MISSING: "the experiment command left no metrics.json",
    METRICS_INVALID: "metrics.json is not readable JSON",
}


@dataclass(frozen=True)
class Violation:
    """One reason the run must exit non-zero."""

    code: str
    where: str
    message: str

    def __post_init__(self) -> None:
        if self.code not in REGISTRY:
            raise KeyError(f"violation code {self.code!r} is not in the registry")

    def render(self) -> str:
        return f"{self.where}: [{self.code}] {self.message}"


def render_all(violations: list[Violation]) -> str:
    return "\n".join(v.render() for v in sorted(violations, key=lambda v: (v.where, v.code)))

"""The claim schema.

Two claim families, EMPIRICAL and THEOREM, share a common core and each add
their own fields. This module turns YAML into typed dataclasses and reports
what it could not turn. It deliberately does *not* decide whether a claim is
acceptable; that is `validate_claims.py`.

Why the split matters: several of the gate's failure modes turn on a key being
*present*, not on its value. `machine_checked: null` is a legal and meaningful
statement -- "this theorem is not formalized, and we are saying so out loud" --
while omitting the key entirely is a validation failure, because an absent key
is invisible in review and a null one is not. An ordinary dataclass default
cannot tell those two apart, so the loader substitutes the MISSING sentinel for
an absent key and never a plausible-looking default.

Implemented with stdlib dataclasses and pyyaml. No pydantic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

import yaml

from . import violations as V
from .violations import Violation

__all__ = [
    "INVALID",
    "MISSING",
    "Assumption",
    "BaseClaim",
    "CheckRecord",
    "EmpiricalClaim",
    "LoadResult",
    "SourceRef",
    "TheoremClaim",
    "from_yaml",
]


class _Sentinel:
    """Falsy singleton. Presence must always be tested with `is`, never `==`."""

    __slots__ = ("_name",)

    def __init__(self, name: str) -> None:
        self._name = name

    def __repr__(self) -> str:
        return self._name

    def __bool__(self) -> bool:
        return False


#: The key was not present in the source document at all.
MISSING = _Sentinel("MISSING")
#: The key was present but its value was unusable. The loader has already
#: reported it; downstream checks must stay silent rather than double-report.
INVALID = _Sentinel("INVALID")

STATUSES: tuple[str, ...] = ("supported", "partial", "unsupported", "contradicted")
#: Proof assistants the dispatcher has an adapter for. A claim naming anything
#: else is rejected at validation, rather than quietly going unchecked.
BACKENDS: tuple[str, ...] = ("lean4", "coq", "easycrypt")
ROLES: tuple[str, ...] = ("primary", "crosscheck")
MODELS: tuple[str, ...] = ("standard", "ROM", "AGM", "GGM", "CRS")
SETUPS: tuple[str, ...] = ("trusted", "universal", "transparent")

COMMON_FIELDS: tuple[str, ...] = ("id", "text", "status", "scope", "falsifier", "depends_on")


@dataclass(frozen=True)
class SourceRef:
    """Where a claim came from, for error messages that a human can act on."""

    path: str
    index: int
    claim_id: str | None = None

    def render(self) -> str:
        ident = f" ({self.claim_id})" if self.claim_id else ""
        return f"{self.path}[{self.index}]{ident}"


@dataclass
class Assumption:
    """One hardness or setup assumption a theorem rests on.

    Written either as a bare string, which means name-only, or as a mapping with
    a `name` and optional per-backend `binds`. The field was doing two jobs at
    once: naming the assumption the way a paper names it, and naming it the way
    a formalisation names it. Those are rarely the same word -- a paper's q-DLOG
    against an EasyCrypt `axiom dlog_hard` -- and reconciling one against the
    other by name fails in both directions at once. Worse, the same assumption
    cross-checked in two assistants has two different identifiers, which name
    matching cannot express at all.

    `binds` is genuinely optional, unlike the presence-required keys elsewhere in
    this schema. The discipline there exists to make an *absence of evidence*
    visible; an assumption with no binding is the ordinary case and its name is
    right there on the page, so nothing is hidden by leaving it out.
    """

    FIELDS: ClassVar[tuple[str, ...]] = ("name", "binds")

    source: SourceRef
    index: int = -1
    name: Any = MISSING
    binds: Any = MISSING

    @property
    def where(self) -> str:
        return f"{self.source.render()} assumption[{self.index}]"

    def identifier_for(self, backend: str) -> Any:
        """The name to compare against what `backend` actually declares."""
        if isinstance(self.binds, dict) and backend in self.binds:
            return self.binds[backend]
        return self.name


@dataclass
class CheckRecord:
    """One machine check of one declaration, in one assistant.

    A theorem carries a list of these. An empty list is legal and means the
    proof is not formalized; the key itself is never absent, so the difference
    between "not formalized" and "nobody filled this in" stays visible.

    `toolchain` is the pinned identifier the check must run under. It is
    compared for exact equality against what the adapter observes, and a
    mismatch is an ERROR rather than a pass, because a proof that checked under
    a different library revision is a different proof.
    """

    FIELDS: ClassVar[tuple[str, ...]] = ("backend", "entry", "target", "toolchain", "role")

    source: SourceRef
    index: int = -1
    backend: Any = MISSING
    entry: Any = MISSING
    target: Any = MISSING
    toolchain: Any = MISSING
    role: Any = MISSING

    @property
    def where(self) -> str:
        return f"{self.source.render()} machine_checked[{self.index}]"

    def identity(self) -> tuple[Any, Any]:
        return (self.backend, self.target)


@dataclass
class BaseClaim:
    """Fields common to every claim family."""

    #: Keys the schema defines for this family, beyond `kind`. Subclasses extend.
    FIELDS: ClassVar[tuple[str, ...]] = COMMON_FIELDS
    #: Keys whose value may legally be the literal null.
    NULLABLE: ClassVar[frozenset[str]] = frozenset()
    #: Keys holding a filesystem path that must exist when non-null.
    PATH_FIELDS: ClassVar[tuple[str, ...]] = ()
    KIND: ClassVar[str] = ""

    source: SourceRef
    id: Any = MISSING
    text: Any = MISSING
    status: Any = MISSING
    scope: Any = MISSING
    falsifier: Any = MISSING
    depends_on: Any = MISSING

    @property
    def kind(self) -> str:
        return self.KIND

    @property
    def where(self) -> str:
        return self.source.render()

    @classmethod
    def from_mapping(
        cls, data: dict[str, Any], source: SourceRef
    ) -> tuple[BaseClaim, list[Violation]]:
        reader = _Reader(data, source)
        claim = cls(source=source, **reader.read_all(cls))
        return claim, reader.violations


@dataclass
class EmpiricalClaim(BaseClaim):
    """A claim whose warrant is measurement."""

    FIELDS: ClassVar[tuple[str, ...]] = (*COMMON_FIELDS, "run_ids", "analysis_ref", "params_hash")
    NULLABLE: ClassVar[frozenset[str]] = frozenset({"analysis_ref", "params_hash"})
    PATH_FIELDS: ClassVar[tuple[str, ...]] = ("analysis_ref",)
    KIND: ClassVar[str] = "empirical"

    run_ids: Any = MISSING
    analysis_ref: Any = MISSING
    params_hash: Any = MISSING


@dataclass
class TheoremClaim(BaseClaim):
    """A claim whose warrant is proof."""

    FIELDS: ClassVar[tuple[str, ...]] = (
        *COMMON_FIELDS,
        "assumption",
        "model",
        "setup",
        "proof_path",
        "machine_checked",
        "extractor_path",
    )
    NULLABLE: ClassVar[frozenset[str]] = frozenset({"proof_path", "extractor_path"})
    PATH_FIELDS: ClassVar[tuple[str, ...]] = ("proof_path", "extractor_path")
    KIND: ClassVar[str] = "theorem"

    assumption: Any = MISSING
    model: Any = MISSING
    setup: Any = MISSING
    proof_path: Any = MISSING
    machine_checked: Any = MISSING
    extractor_path: Any = MISSING


KINDS: dict[str, type[BaseClaim]] = {
    EmpiricalClaim.KIND: EmpiricalClaim,
    TheoremClaim.KIND: TheoremClaim,
}

#: Fields declared as lists of strings rather than scalars.
_LIST_FIELDS: frozenset[str] = frozenset({"depends_on", "run_ids"})
#: Fields declared as a list of assumption entries (string or mapping).
_ASSUMPTION_FIELDS: frozenset[str] = frozenset({"assumption"})
#: Fields declared as a list of check-record mappings.
_RECORD_FIELDS: frozenset[str] = frozenset({"machine_checked"})


class _Reader:
    """Pulls typed values out of one claim mapping, recording what went wrong."""

    def __init__(self, data: dict[str, Any], source: SourceRef) -> None:
        self._data = data
        self._source = source
        self._where = source.render()
        self.violations: list[Violation] = []

    def _bad(self, code: str, message: str) -> None:
        self.violations.append(Violation(code=code, where=self._where, message=message))

    def read_all(self, cls: type[BaseClaim]) -> dict[str, Any]:
        known = {*cls.FIELDS, "kind"}
        for key in self._data:
            if key not in known:
                self._bad(
                    V.UNKNOWN_FIELD,
                    f"key {key!r} is not defined for a {cls.KIND} claim; "
                    f"known keys are {', '.join(sorted(known))}",
                )
        return {name: self._read(name, cls) for name in cls.FIELDS}

    def _read_assumptions(self, name: str, value: Any) -> Any:
        if not isinstance(value, list):
            self._bad(V.FIELD_TYPE, f"{name!r} must be a list")
            return INVALID
        entries: list[Assumption] = []
        for index, raw in enumerate(value):
            where = f"{name}[{index}]"
            if isinstance(raw, str):
                entries.append(Assumption(source=self._source, index=index, name=raw))
                continue
            if not isinstance(raw, dict):
                self._bad(
                    V.ASSUMPTION_SHAPE,
                    f"{where} must be a string or a mapping with a 'name', "
                    f"got {type(raw).__name__}",
                )
                continue
            for key in raw:
                if key not in Assumption.FIELDS:
                    self._bad(
                        V.UNKNOWN_FIELD,
                        f"{where} has key {key!r}; known keys are "
                        f"{', '.join(Assumption.FIELDS)}",
                    )
            entry_name: Any = MISSING
            if "name" in raw:
                if isinstance(raw["name"], str):
                    entry_name = raw["name"]
                else:
                    self._bad(V.FIELD_TYPE, f"{where}.name must be a string")
                    entry_name = INVALID
            binds: Any = MISSING
            if "binds" in raw:
                candidate = raw["binds"]
                if not isinstance(candidate, dict):
                    self._bad(V.FIELD_TYPE, f"{where}.binds must be a mapping")
                    binds = INVALID
                else:
                    bad = False
                    for backend, identifier in candidate.items():
                        if not isinstance(identifier, str):
                            self._bad(
                                V.FIELD_TYPE,
                                f"{where}.binds[{backend!r}] must be a string, "
                                f"got {type(identifier).__name__}",
                            )
                            bad = True
                    binds = INVALID if bad else dict(candidate)
            entries.append(
                Assumption(source=self._source, index=index, name=entry_name, binds=binds)
            )
        return tuple(entries)

    def _read_records(self, name: str, value: Any) -> Any:
        if not isinstance(value, list):
            self._bad(V.FIELD_TYPE, f"{name!r} must be a list of check records")
            return INVALID
        records: list[CheckRecord] = []
        for index, entry in enumerate(value):
            if not isinstance(entry, dict):
                self._bad(V.CHECK_RECORD_SHAPE, f"{name}[{index}] is not a mapping")
                continue
            for key in entry:
                if key not in CheckRecord.FIELDS:
                    self._bad(
                        V.UNKNOWN_FIELD,
                        f"{name}[{index}] has key {key!r}; known keys are "
                        f"{', '.join(CheckRecord.FIELDS)}",
                    )
            fields: dict[str, Any] = {}
            for field_name in CheckRecord.FIELDS:
                if field_name not in entry:
                    fields[field_name] = MISSING
                    continue
                raw = entry[field_name]
                if not isinstance(raw, str):
                    self._bad(
                        V.FIELD_TYPE,
                        f"{name}[{index}].{field_name} must be a string, "
                        f"got {type(raw).__name__}",
                    )
                    fields[field_name] = INVALID
                else:
                    fields[field_name] = raw
            records.append(CheckRecord(source=self._source, index=index, **fields))
        return tuple(records)

    def _read(self, name: str, cls: type[BaseClaim]) -> Any:
        if name not in self._data:
            return MISSING
        value = self._data[name]
        if value is None:
            if name in cls.NULLABLE:
                return None
            if name in _RECORD_FIELDS:
                self._bad(
                    V.FIELD_TYPE,
                    f"{name!r} must be a list of check records; write '[]' for an "
                    "unformalized proof, not 'null'",
                )
                return INVALID
            self._bad(V.FIELD_TYPE, f"{name!r} may not be null")
            return INVALID
        if name in _RECORD_FIELDS:
            return self._read_records(name, value)
        if name in _ASSUMPTION_FIELDS:
            return self._read_assumptions(name, value)
        if name in _LIST_FIELDS:
            if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
                self._bad(V.FIELD_TYPE, f"{name!r} must be a list of strings")
                return INVALID
            return tuple(value)
        if not isinstance(value, str):
            self._bad(V.FIELD_TYPE, f"{name!r} must be a string, got {type(value).__name__}")
            return INVALID
        return value


@dataclass
class LoadResult:
    """Everything a loader run produced: the claims it built, and its complaints."""

    claims: list[BaseClaim] = field(default_factory=list)
    violations: list[Violation] = field(default_factory=list)

    def extend(self, other: LoadResult) -> None:
        self.claims.extend(other.claims)
        self.violations.extend(other.violations)


def load_document(path: Path | str) -> LoadResult:
    """Load one claims file. Never raises on bad input; reports it instead."""
    path = Path(path)
    label = str(path)
    result = LoadResult()

    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        result.violations.append(Violation(V.YAML_PARSE, label, f"cannot read file: {exc}"))
        return result

    try:
        document = yaml.safe_load(raw)
    except yaml.YAMLError as exc:
        result.violations.append(Violation(V.YAML_PARSE, label, f"not well-formed YAML: {exc}"))
        return result

    if not isinstance(document, dict) or "claims" not in document:
        result.violations.append(
            Violation(V.DOCUMENT_SHAPE, label, "top level must be a mapping containing 'claims'")
        )
        return result
    entries = document["claims"]
    if not isinstance(entries, list):
        result.violations.append(Violation(V.DOCUMENT_SHAPE, label, "'claims' must be a list"))
        return result

    for index, entry in enumerate(entries):
        source = SourceRef(path=label, index=index)
        if not isinstance(entry, dict):
            result.violations.append(
                Violation(V.CLAIM_SHAPE, source.render(), "claim entry must be a mapping")
            )
            continue
        raw_id = entry.get("id")
        source = SourceRef(label, index, raw_id if isinstance(raw_id, str) else None)
        kind = entry.get("kind")
        cls = KINDS.get(kind) if isinstance(kind, str) else None
        if cls is None:
            result.violations.append(
                Violation(
                    V.UNKNOWN_KIND,
                    source.render(),
                    f"'kind' must be one of {', '.join(sorted(KINDS))}, got {kind!r}",
                )
            )
            continue
        claim, problems = cls.from_mapping(entry, source)
        result.claims.append(claim)
        result.violations.extend(problems)

    return result


def from_yaml(*paths: Path | str) -> LoadResult:
    """Load one or more claims files into typed dataclasses."""
    combined = LoadResult()
    for path in paths:
        combined.extend(load_document(path))
    return combined

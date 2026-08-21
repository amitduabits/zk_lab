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
    "BaseClaim",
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
    NULLABLE: ClassVar[frozenset[str]] = frozenset(
        {"proof_path", "machine_checked", "extractor_path"}
    )
    PATH_FIELDS: ClassVar[tuple[str, ...]] = ("proof_path", "machine_checked", "extractor_path")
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
_LIST_FIELDS: frozenset[str] = frozenset({"depends_on", "run_ids", "assumption"})


class _Reader:
    """Pulls typed values out of one claim mapping, recording what went wrong."""

    def __init__(self, data: dict[str, Any], source: SourceRef) -> None:
        self._data = data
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

    def _read(self, name: str, cls: type[BaseClaim]) -> Any:
        if name not in self._data:
            return MISSING
        value = self._data[name]
        if value is None:
            if name in cls.NULLABLE:
                return None
            self._bad(V.FIELD_TYPE, f"{name!r} may not be null")
            return INVALID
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

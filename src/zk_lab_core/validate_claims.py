"""Structural and dependency validation of claim files.

Exits non-zero when any claim in the given files is unacceptable. That exit
status is the acceptance criterion; everything printed is for the human reading
the failure, not for the gate.

Run:
    python -m zk_lab_core.validate_claims --root . claims/*.yaml
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from . import violations as V
from .schema import (
    BACKENDS,
    INVALID,
    MISSING,
    MODELS,
    ROLES,
    SETUPS,
    STATUSES,
    Assumption,
    BaseClaim,
    CheckRecord,
    TheoremClaim,
    from_yaml,
)
from .violations import Violation, render_all

EXIT_OK = 0
EXIT_VIOLATIONS = 1
EXIT_USAGE = 2

#: Reported through their own codes rather than the generic missing-field one.
_SPECIAL_PRESENCE = {"machine_checked"}


def _is_blank(value: object) -> bool:
    return isinstance(value, str) and not value.strip()


def _present(value: object) -> bool:
    """True when the loader produced a usable value for this field."""
    return value is not MISSING and value is not INVALID


def _check_presence(claim: BaseClaim, out: list[Violation]) -> None:
    for name in claim.FIELDS:
        if name in _SPECIAL_PRESENCE:
            continue
        value = getattr(claim, name)
        if value is MISSING:
            out.append(Violation(V.MISSING_FIELD, claim.where, f"required key {name!r} is absent"))
        elif value is INVALID:
            continue  # the loader already reported why
        elif _is_blank(value) and name not in ("scope", "falsifier"):
            out.append(
                Violation(V.MISSING_FIELD, claim.where, f"{name!r} is present but empty")
            )

    if isinstance(claim, TheoremClaim) and claim.machine_checked is MISSING:
        out.append(
            Violation(
                V.MACHINE_CHECKED_KEY_ABSENT,
                claim.where,
                "a theorem must always carry the 'machine_checked' key; write "
                "'machine_checked: null' when the proof is not formalized, so that "
                "the absence of a formalization is visible rather than inferred",
            )
        )


def _check_enums(claim: BaseClaim, out: list[Violation]) -> None:
    checks = [("status", STATUSES)]
    if isinstance(claim, TheoremClaim):
        checks += [("model", MODELS), ("setup", SETUPS)]
    for name, permitted in checks:
        value = getattr(claim, name)
        if _present(value) and value not in permitted:
            out.append(
                Violation(
                    V.BAD_ENUM,
                    claim.where,
                    f"{name}={value!r} is not one of {', '.join(permitted)}",
                )
            )


def _check_prose(claim: BaseClaim, out: list[Violation]) -> None:
    for name, code, why in (
        (
            "scope",
            V.EMPTY_SCOPE,
            "state what was NOT covered; an empty scope reads as a claim of universality",
        ),
        (
            "falsifier",
            V.EMPTY_FALSIFIER,
            "state the observation that would break the claim",
        ),
    ):
        value = getattr(claim, name)
        if _present(value) and _is_blank(value):
            out.append(Violation(code, claim.where, f"{name!r} is empty or whitespace: {why}"))


def _check_assumptions(claim: BaseClaim, out: list[Violation]) -> None:
    if not isinstance(claim, TheoremClaim):
        return
    assumptions = claim.assumption
    if not _present(assumptions):
        return
    if len(assumptions) == 0:
        out.append(
            Violation(
                V.EMPTY_ASSUMPTIONS,
                claim.where,
                "a theorem's 'assumption' list may not be empty; an unconditional result "
                "must say so with an explicit entry such as 'information-theoretic'",
            )
        )
        return
    for entry in assumptions:
        _check_one_assumption(entry, out)


def _check_one_assumption(entry: Assumption, out: list[Violation]) -> None:
    """A bare string arrives here as an Assumption with no binds. Nothing below
    treats the two spellings differently, which is the point: a bare string is
    the mapping form with the optional half left off."""
    if entry.name is MISSING:
        out.append(
            Violation(V.MISSING_FIELD, entry.where, "an assumption mapping needs a 'name'")
        )
    elif entry.name is not INVALID and _is_blank(entry.name):
        out.append(Violation(V.EMPTY_ASSUMPTIONS, entry.where, "the assumption name is blank"))

    if not _present(entry.binds):
        return
    for backend, identifier in sorted(entry.binds.items()):
        if backend not in BACKENDS:
            out.append(
                Violation(
                    V.UNKNOWN_BACKEND,
                    entry.where,
                    f"binds names {backend!r}, which has no adapter; known backends "
                    f"are {', '.join(BACKENDS)}. A binding nothing can consume looks "
                    "like a binding and is not.",
                )
            )
        elif _is_blank(identifier):
            out.append(
                Violation(
                    V.MISSING_FIELD,
                    entry.where,
                    f"binds[{backend!r}] is empty; give the identifier the "
                    "formalisation actually uses, or leave the binding out",
                )
            )


def _resolve(root: Path, value: str) -> Path:
    candidate = Path(value)
    return candidate if candidate.is_absolute() else root / candidate


def _check_records(claim: BaseClaim, root: Path, out: list[Violation]) -> None:
    """Validate the machine_checked list.

    Nothing here decides whether a proof is correct; that is check_proofs.py's
    job and it needs the toolchains. What this establishes is that the list
    describes checks a dispatcher could actually attempt: a backend it has an
    adapter for, a file that exists, a target named, a toolchain pinned.
    """
    if not isinstance(claim, TheoremClaim):
        return
    records = claim.machine_checked
    if not _present(records):
        return

    usable: list[CheckRecord] = []
    for record in records:
        complete = True
        for name in CheckRecord.FIELDS:
            value = getattr(record, name)
            if value is MISSING:
                out.append(
                    Violation(
                        V.MISSING_FIELD, record.where, f"required key {name!r} is absent"
                    )
                )
                complete = False
            elif value is INVALID:
                complete = False
            elif _is_blank(value):
                out.append(
                    Violation(V.MISSING_FIELD, record.where, f"{name!r} is present but empty")
                )
                complete = False
        if not complete:
            continue

        if record.backend not in BACKENDS:
            out.append(
                Violation(
                    V.UNKNOWN_BACKEND,
                    record.where,
                    f"backend={record.backend!r} has no adapter; known backends are "
                    f"{', '.join(BACKENDS)}. A claim may not name an assistant the "
                    "dispatcher cannot run, because that check would never happen.",
                )
            )
            continue
        if record.role not in ROLES:
            out.append(
                Violation(
                    V.BAD_ENUM,
                    record.where,
                    f"role={record.role!r} is not one of {', '.join(ROLES)}",
                )
            )
            continue
        if not _resolve(root, record.entry).is_file():
            out.append(
                Violation(
                    V.MISSING_PATH,
                    record.where,
                    f"entry={record.entry!r} does not exist (resolved against root {root})",
                )
            )
            continue
        usable.append(record)

    seen: dict[tuple[Any, Any], CheckRecord] = {}
    for record in usable:
        key = record.identity()
        if key in seen:
            out.append(
                Violation(
                    V.DUPLICATE_CHECK_TARGET,
                    record.where,
                    f"backend={record.backend!r} already audits target "
                    f"{record.target!r} at {seen[key].where}; a cross-check must use a "
                    "different assistant to be worth anything",
                )
            )
            continue
        seen[key] = record

    roles = {record.role for record in usable}
    if "crosscheck" in roles and "primary" not in roles:
        out.append(
            Violation(
                V.CROSSCHECK_WITHOUT_PRIMARY,
                claim.where,
                "the theorem has a crosscheck record but no primary one; a crosscheck "
                "corroborates a primary check and cannot stand in for it",
            )
        )


def _check_paths(claim: BaseClaim, root: Path, out: list[Violation]) -> None:
    for name in claim.PATH_FIELDS:
        value = getattr(claim, name)
        if not _present(value) or value is None:
            continue
        resolved = _resolve(root, value)
        if not resolved.is_file():
            what = "is a directory, not a file" if resolved.is_dir() else "does not exist"
            out.append(
                Violation(
                    V.MISSING_PATH,
                    claim.where,
                    f"{name}={value!r} {what} (resolved against root {root})",
                )
            )


def _build_index(claims: Sequence[BaseClaim], out: list[Violation]) -> dict[str, BaseClaim]:
    index: dict[str, BaseClaim] = {}
    for claim in claims:
        cid = claim.id
        if not _present(cid) or _is_blank(cid):
            continue
        if cid in index:
            out.append(
                Violation(
                    V.DUPLICATE_ID,
                    claim.where,
                    f"id {cid!r} is already defined at {index[cid].where}; "
                    "depends_on cannot resolve an ambiguous id",
                )
            )
            continue
        index[cid] = claim
    return index


def _check_graph(index: dict[str, BaseClaim], out: list[Violation]) -> None:
    edges: dict[str, list[str]] = {}
    for cid, claim in index.items():
        deps = claim.depends_on if _present(claim.depends_on) else ()
        known: list[str] = []
        for dep in deps:
            if dep not in index:
                out.append(
                    Violation(
                        V.UNKNOWN_DEPENDENCY,
                        claim.where,
                        f"depends_on names {dep!r}, which no loaded claim defines",
                    )
                )
                continue
            known.append(dep)
        edges[cid] = known

    _report_cycles(edges, index, out)

    # A supported claim may not rest on one that is not supported. Unknown
    # dependencies are skipped: they were reported above, and reporting them
    # twice would obscure which problem is the real one.
    for cid, claim in index.items():
        if claim.status != "supported":
            continue
        for dep in edges[cid]:
            dep_claim = index[dep]
            if dep_claim.status != "supported":
                out.append(
                    Violation(
                        V.UNSUPPORTED_DEPENDENCY,
                        claim.where,
                        f"status=supported but it depends on {dep!r}, whose status is "
                        f"{dep_claim.status!r} ({dep_claim.where})",
                    )
                )


def _report_cycles(
    edges: dict[str, list[str]], index: dict[str, BaseClaim], out: list[Violation]
) -> None:
    """Iterative three-colour DFS. Each cycle is reported once, at its entry node."""
    WHITE, GREY, BLACK = 0, 1, 2
    colour = dict.fromkeys(edges, WHITE)
    reported: set[frozenset[str]] = set()

    for start in edges:
        if colour[start] != WHITE:
            continue
        stack: list[tuple[str, int]] = [(start, 0)]
        path: list[str] = [start]
        colour[start] = GREY
        while stack:
            node, i = stack[-1]
            if i < len(edges[node]):
                stack[-1] = (node, i + 1)
                nxt = edges[node][i]
                if colour[nxt] == GREY:
                    cycle = [*path[path.index(nxt) :], nxt]
                    key = frozenset(cycle)
                    if key not in reported:
                        reported.add(key)
                        out.append(
                            Violation(
                                V.DEPENDENCY_CYCLE,
                                index[nxt].where,
                                "dependency cycle: " + " -> ".join(cycle),
                            )
                        )
                elif colour[nxt] == WHITE:
                    colour[nxt] = GREY
                    stack.append((nxt, 0))
                    path.append(nxt)
            else:
                colour[node] = BLACK
                stack.pop()
                path.pop()


def validate(paths: Iterable[Path | str], root: Path) -> list[Violation]:
    """Every reason the given claim files are unacceptable. Empty means acceptable."""
    loaded = from_yaml(*paths)
    out: list[Violation] = list(loaded.violations)

    for claim in loaded.claims:
        _check_presence(claim, out)
        _check_enums(claim, out)
        _check_prose(claim, out)
        _check_assumptions(claim, out)
        _check_paths(claim, root, out)
        _check_records(claim, root, out)

    index = _build_index(loaded.claims, out)
    _check_graph(index, out)
    return out


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zk-validate-claims",
        description="Validate claim files. Exits non-zero when any claim is unacceptable.",
    )
    p.add_argument("claims", nargs="*", type=Path, help="claim files to validate")
    p.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="directory that relative paths in claims resolve against (default: cwd)",
    )
    p.add_argument("--json", action="store_true", help="emit violations as JSON")
    p.add_argument(
        "--list-codes", action="store_true", help="print every violation code and exit"
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    if args.list_codes:
        for code, description in sorted(V.REGISTRY.items()):
            print(f"{code:34} {description}")
        return EXIT_OK

    if not args.claims:
        print("no claim files given", file=sys.stderr)
        return EXIT_USAGE

    found = validate(args.claims, args.root)

    if args.json:
        print(
            json.dumps(
                [{"code": v.code, "where": v.where, "message": v.message} for v in found],
                indent=2,
            )
        )
    elif found:
        print(render_all(found))

    if found:
        print(
            f"\n{len(found)} violation(s) across {len(args.claims)} file(s)",
            file=sys.stderr,
        )
        return EXIT_VIOLATIONS
    return EXIT_OK


def cli() -> None:
    sys.exit(main())


if __name__ == "__main__":
    cli()

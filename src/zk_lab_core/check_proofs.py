"""Run every declared machine check and refuse to soften the result.

The dispatcher is where a proof gate usually stops being a gate. Not through a
bug: through a series of individually reasonable accommodations. Lean is not
installed on this runner, so skip it. The pin says 4.9.0 and we have 4.10.0,
close enough. This theorem is not formalized yet, but everyone knows it is fine.
Each of those turns a red build green while the corpus gets no more trustworthy.

So the rules here are not negotiable and are stated as such:

* An absent toolchain is ERROR. Not SKIP. There is no SKIP.
* A toolchain that is not the pinned one is ERROR, and the check does not run.
  A proof that checked under a different Mathlib is a different proof.
* A timeout is ERROR. An adapter that raises is ERROR. Anything we could not
  determine is ERROR.
* A supported theorem with no checks at all FAILs, unless its id is in
  unformalized_allowlist.yaml with a written justification, an owner, and a date
  it expires. Absence from that file is a FAIL, and so is an expired entry.
* Any FAIL or ERROR exits non-zero.
* --backend narrows the run for local work and is REFUSED when CI is set.

Cross-check status is reported, never gated on. Requiring a second assistant
would be a policy about how much effort a theorem deserves, and this file has no
business making that call; it makes the fact visible and leaves the judgement to
people.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import yaml

from .backends import load_all
from .backends.base import DEFAULT_TIMEOUT_SECONDS, ERROR, FAIL, PASS, Adapter, CheckOutcome
from .backends.easycrypt import AXIOM_SCOPE
from .schema import BACKENDS, TheoremClaim, from_yaml
from .validate_claims import validate

EXIT_OK = 0
EXIT_PROBLEMS = 1
EXIT_USAGE = 2

ALLOWLIST_FILENAME = "unformalized_allowlist.yaml"
ALLOWLIST_FIELDS = ("id", "justification", "owner", "added", "expires")

UNFORMALIZED = "UNFORMALIZED"
SINGLE = "SINGLE"
CROSSCHECKED = "CROSSCHECKED"


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _normalise(name: str) -> str:
    """Fold case and separators so `DLog-Hard` and `dlog_hard` are one name."""
    return "".join(ch for ch in name.lower() if ch.isalnum())


# ---------------------------------------------------------------------------
# allowlist
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AllowEntry:
    id: str
    justification: str
    owner: str
    added: date
    expires: date

    def expired(self, today: date) -> bool:
        return self.expires < today


@dataclass
class Allowlist:
    entries: dict[str, AllowEntry] = field(default_factory=dict)
    problems: list[str] = field(default_factory=list)

    def get(self, claim_id: str) -> AllowEntry | None:
        return self.entries.get(claim_id)


def _as_date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value.strip())
        except ValueError:
            return None
    return None


def load_allowlist(path: Path | None) -> Allowlist:
    """An unreadable allowlist is a refusal, never an empty allowlist.

    Treating a malformed file as 'nothing is allowlisted' would be safe. Treating
    it as 'everything is fine' would not, and the difference is one typo, so the
    file is either understood or the run stops.
    """
    allowlist = Allowlist()
    if path is None or not path.exists():
        return allowlist
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        allowlist.problems.append(f"{path}: cannot be read: {exc}")
        return allowlist
    if document is None:
        return allowlist
    if not isinstance(document, dict) or not isinstance(document.get("allow"), list):
        allowlist.problems.append(f"{path}: must be a mapping with an 'allow' list")
        return allowlist

    for index, raw in enumerate(document["allow"]):
        where = f"{path}[allow][{index}]"
        if not isinstance(raw, dict):
            allowlist.problems.append(f"{where}: entry must be a mapping")
            continue
        unknown = set(raw) - set(ALLOWLIST_FIELDS)
        if unknown:
            allowlist.problems.append(f"{where}: unknown key(s) {', '.join(sorted(unknown))}")
            continue
        missing = [name for name in ALLOWLIST_FIELDS if name not in raw]
        if missing:
            allowlist.problems.append(
                f"{where}: absent key(s) {', '.join(missing)}. An allowlist entry that "
                "does not say who owns it and when it expires becomes permanent."
            )
            continue
        claim_id, justification, owner = raw["id"], raw["justification"], raw["owner"]
        if not isinstance(claim_id, str) or not claim_id.strip():
            allowlist.problems.append(f"{where}: 'id' must be a non-empty string")
            continue
        if not isinstance(justification, str) or not justification.strip():
            allowlist.problems.append(
                f"{where}: 'justification' is empty. The point of the entry is the reason."
            )
            continue
        if not isinstance(owner, str) or not owner.strip():
            allowlist.problems.append(f"{where}: 'owner' must be a non-empty string")
            continue
        added, expires = _as_date(raw["added"]), _as_date(raw["expires"])
        if added is None or expires is None:
            allowlist.problems.append(f"{where}: 'added' and 'expires' must be ISO dates")
            continue
        if claim_id in allowlist.entries:
            allowlist.problems.append(f"{where}: id {claim_id!r} is allowlisted twice")
            continue
        allowlist.entries[claim_id] = AllowEntry(
            claim_id, justification.strip(), owner.strip(), added, expires
        )
    return allowlist


# ---------------------------------------------------------------------------
# one check
# ---------------------------------------------------------------------------


def _reconcile_easycrypt(
    outcome: CheckOutcome, declared: Sequence[Any], backend: str = "easycrypt"
) -> tuple[CheckOutcome, dict[str, Any]]:
    """Compare the axioms EasyCrypt has in scope against the claim's assumptions.

    EasyCrypt has no per-lemma assumption audit, so this is the strongest check
    available: the theorem may rest on exactly the assumptions its claim admits
    to, no more and no less. An extra axiom means the proof leans on something
    unstated. A declared assumption with nothing behind it means the claim is
    carrying weight the proof never used.

    The comparison inherits the adapter's scope, which is the entry and its local
    requires and not a dependency closure. That caveat travels with the result
    into the report rather than being dropped once it has been noted here.
    """
    observed = tuple(outcome.axioms)
    # An assumption is compared under its binding for this backend when it has
    # one, and under its own name otherwise. A paper says q-DLOG; the EasyCrypt
    # development says dlog_hard; the binding is what lets those be the same
    # assumption without either side having to adopt the other's spelling.
    compared: dict[str, str] = {}
    names: dict[str, str] = {}
    for entry in declared:
        identifier = entry.identifier_for(backend) if hasattr(entry, "identifier_for") else entry
        if not isinstance(identifier, str) or not identifier.strip():
            continue
        compared[_normalise(identifier)] = identifier
        human = getattr(entry, "name", identifier)
        names[_normalise(identifier)] = human if isinstance(human, str) else identifier
    declared_map = compared
    observed_map = {_normalise(name): name for name in observed}
    undeclared = [observed_map[key] for key in sorted(set(observed_map) - set(declared_map))]
    unused = [declared_map[key] for key in sorted(set(declared_map) - set(observed_map))]
    detail = {
        "declared_assumptions": [declared_map[k] for k in sorted(declared_map)],
        "assumption_names": [names[k] for k in sorted(names)],
        "compared_under": backend,
        "axioms_in_scope": list(observed),
        "undeclared_axioms": undeclared,
        "declared_but_absent": unused,
        "scope_caveat": outcome.evidence.get("axiom_scope") or AXIOM_SCOPE,
    }
    if not undeclared and not unused:
        return outcome, detail

    reasons = []
    if undeclared:
        reasons.append(
            "axioms in scope that the claim does not declare: " + ", ".join(undeclared)
        )
    if unused:
        reasons.append(
            "assumptions the claim declares with no axiom behind them: " + ", ".join(unused)
        )
    outcome.status = FAIL
    outcome.reason = "; ".join(reasons)
    return outcome, detail


def run_one_check(
    record: Any, claim: TheoremClaim, root: Path, adapters: dict[str, Adapter]
) -> dict[str, Any]:
    """One check record, start to finish. Never raises."""
    # Absolute, always. The adapters change directory to their project root
    # before invoking the assistant, so a relative entry silently resolves
    # against the wrong directory. `--root .` is an ordinary invocation and this
    # is where it used to break.
    declared = Path(record.entry)
    entry = (declared if declared.is_absolute() else root / declared).resolve()
    result: dict[str, Any] = {
        "backend": record.backend,
        "entry": record.entry,
        "target": record.target,
        "role": record.role,
        "toolchain_declared": record.toolchain,
        "toolchain_observed": None,
        "status": ERROR,
        "axioms": [],
        "duration_seconds": 0.0,
        "reason": "",
        "evidence": {},
    }

    adapter = adapters.get(record.backend)
    if adapter is None:
        result["reason"] = (
            f"no adapter is loaded for backend {record.backend!r}; the check did not run"
        )
        return result

    try:
        version = adapter.available()
    except Exception as exc:
        result["reason"] = f"the {record.backend} adapter raised while probing: {exc!r}"
        return result
    if version is None:
        result["reason"] = (
            f"the {record.backend} toolchain is not installed. This is an ERROR and not a "
            "skip: a check that did not run has established nothing."
        )
        return result

    try:
        observed = adapter.observed_toolchain(entry)
    except Exception as exc:
        result["reason"] = f"the {record.backend} adapter raised while reading its version: {exc!r}"
        return result
    result["toolchain_observed"] = observed
    if observed is None:
        result["reason"] = (
            f"could not determine the {record.backend} toolchain for {record.entry}, so the "
            f"pin {record.toolchain!r} cannot be confirmed"
        )
        return result
    if observed != record.toolchain:
        result["reason"] = (
            f"toolchain mismatch: the claim pins {record.toolchain!r} and this machine has "
            f"{observed!r}. The check was not run; a proof that checked under a different "
            "toolchain is a different proof."
        )
        return result

    try:
        outcome = adapter.check(entry, record.target)
    except Exception as exc:
        result["reason"] = f"the {record.backend} adapter raised during the check: {exc!r}"
        return result

    if record.backend == "easycrypt" and outcome.status == PASS:
        assumptions = claim.assumption if isinstance(claim.assumption, tuple) else ()
        outcome, detail = _reconcile_easycrypt(outcome, assumptions, record.backend)
        result["reconciliation"] = detail

    result.update(
        {
            "status": outcome.status,
            "axioms": list(outcome.axioms),
            "duration_seconds": round(outcome.duration_seconds, 3),
            "reason": outcome.reason,
            "evidence": outcome.evidence,
            "toolchain_observed": outcome.toolchain_observed or observed,
        }
    )
    return result


def classify(checks: list[dict[str, Any]]) -> str:
    if not checks:
        return UNFORMALIZED
    primaries = {c["backend"] for c in checks if c["role"] == "primary" and c["status"] == PASS}
    if not primaries:
        return SINGLE
    for check in checks:
        if (
            check["role"] == "crosscheck"
            and check["status"] == PASS
            and check["backend"] not in primaries
        ):
            return CROSSCHECKED
    return SINGLE


# ---------------------------------------------------------------------------
# the run
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zk-check-proofs",
        description="Run every declared machine check. Exits non-zero on any FAIL or ERROR.",
    )
    p.add_argument("--claims", nargs="+", type=Path, required=True)
    p.add_argument("--root", type=Path, default=Path.cwd())
    p.add_argument("--allowlist", type=Path, default=None)
    p.add_argument(
        "--backend",
        default=None,
        help="run only this backend. Refused when CI is set, so the gate cannot be narrowed.",
    )
    p.add_argument("--report", type=Path, default=None)
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    return p


def main(
    argv: Sequence[str] | None = None,
    *,
    adapters: dict[str, Adapter] | None = None,
    today: date | None = None,
) -> int:
    args = _parser().parse_args(argv)
    args.root = args.root.resolve()
    today = today or datetime.now(UTC).date()

    if args.backend is not None and os.environ.get("CI"):
        print(
            "REFUSED: --backend narrows the run to one assistant and CI is set. The gate "
            "checks every declared backend or it is not the gate.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if args.backend is not None and args.backend not in BACKENDS:
        print(
            f"REFUSED: unknown backend {args.backend!r}; known backends are "
            f"{', '.join(BACKENDS)}",
            file=sys.stderr,
        )
        return EXIT_USAGE

    if adapters is None:
        adapters = {name: cls(timeout_seconds=args.timeout) for name, cls in load_all().items()}

    violations = validate(args.claims, args.root)
    if violations:
        print("REFUSED: the claims do not validate; fix that before checking proofs.")
        for violation in violations:
            print("  " + violation.render())
        return EXIT_PROBLEMS

    loaded = from_yaml(*args.claims)
    theorems = [claim for claim in loaded.claims if isinstance(claim, TheoremClaim)]

    allowlist_path = args.allowlist
    if allowlist_path is None:
        default = args.root / ALLOWLIST_FILENAME
        allowlist_path = default if default.exists() else None
    allowlist = load_allowlist(allowlist_path)

    problems: list[str] = list(allowlist.problems)
    known_ids = {claim.id for claim in theorems}
    for claim_id in sorted(set(allowlist.entries) - known_ids):
        problems.append(
            f"allowlist entry {claim_id!r} names no theorem claim. A stale entry is how an "
            "allowlist becomes a list nobody reads."
        )

    reports: list[dict[str, Any]] = []
    totals = {PASS: 0, FAIL: 0, ERROR: 0}

    for claim in theorems:
        records = list(claim.machine_checked or ())
        if args.backend is not None:
            records = [r for r in records if r.backend == args.backend]

        checks = [run_one_check(record, claim, args.root, adapters) for record in records]
        for check in checks:
            totals[check["status"]] = totals.get(check["status"], 0) + 1
            if check["status"] in (FAIL, ERROR):
                problems.append(
                    f"{claim.id} [{check['status']}] {check['backend']}:{check['target']} "
                    f"-- {check['reason']}"
                )

        allowed = allowlist.get(claim.id)
        allowlisted = False
        if not claim.machine_checked and claim.status == "supported":
            if allowed is None:
                problems.append(
                    f"{claim.id} [FAIL] is marked supported with no machine check and is not "
                    f"in {ALLOWLIST_FILENAME}. Formalize it, downgrade the status, or write "
                    "down why not."
                )
                totals[FAIL] += 1
            elif allowed.expired(today):
                problems.append(
                    f"{claim.id} [FAIL] its allowlist entry expired on {allowed.expires} "
                    f"(owner {allowed.owner}). Renew it deliberately or formalize the proof."
                )
                totals[FAIL] += 1
            else:
                allowlisted = True

        reports.append(
            {
                "id": claim.id,
                "status": claim.status,
                "classification": classify(checks),
                "allowlisted": allowlisted,
                "allowlist_expires": str(allowed.expires) if allowed and allowlisted else None,
                "checks": checks,
            }
        )

    report = {
        "generated_utc": _now(),
        "partial_run": args.backend is not None,
        "backend_filter": args.backend,
        "totals": {PASS: totals[PASS], FAIL: totals[FAIL], ERROR: totals[ERROR]},
        "theorems": reports,
        "allowlist": {
            claim_id: {
                "owner": entry.owner,
                "expires": str(entry.expires),
                "justification": entry.justification,
            }
            for claim_id, entry in sorted(allowlist.entries.items())
        },
    }
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n", "utf-8")

    for entry in reports:
        marker = "" if entry["classification"] != UNFORMALIZED else " (allowlisted)" * entry[
            "allowlisted"
        ]
        print(f"{entry['id']:24} {entry['classification']}{marker}")
        for check in entry["checks"]:
            print(
                f"    {check['status']:5} {check['backend']}:{check['target']} "
                f"[{check['role']}] {check['duration_seconds']}s"
            )
            if check["reason"]:
                print(f"          {check['reason'].splitlines()[0][:160]}")

    if problems:
        print("\nproblems:")
        for problem in problems:
            print(f"  {problem}")
        print(
            f"\n{totals[FAIL]} FAIL, {totals[ERROR]} ERROR across {len(theorems)} theorem claim(s)"
        )
        return EXIT_PROBLEMS

    print(f"\nall {totals[PASS]} check(s) passed across {len(theorems)} theorem claim(s)")
    return EXIT_OK


def cli() -> None:
    sys.exit(main())


if __name__ == "__main__":
    cli()

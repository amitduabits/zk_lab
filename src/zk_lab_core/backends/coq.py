"""Coq adapter.

`coqc` exits 0 on an admitted theorem. That was verified against Coq 8.18.0
before this adapter was written, and it is the reason nothing here trusts an
exit status: an adapter that took `coqc` returning 0 as a pass would pass every
`Admitted` lemma in the corpus. The authority is `Print Assumptions`, and the
only output that counts as a pass is the literal *Closed under the global
context*.
"""

from __future__ import annotations

import hashlib
import re
import shlex
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import ADAPTERS
from .base import ERROR, FAIL, PASS, Adapter, CheckOutcome, Timer

CLOSED_MARKER = "Closed under the global context"

_SECTION_RE = re.compile(r"^(Axioms|Variables|Section Variables|Opaque constants)\s*:\s*$")
_NAME_RE = re.compile(r"^(\S[^\s:]*)\s+:")
_VERSION_RE = re.compile(r"version\s+(\S+)")
_TARGET_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")
_NOT_FOUND = "was not found in the current"
#: coqc saying it cannot open a file is an environment problem, not a broken
#: proof, so it is ERROR rather than FAIL.
_MISSING_FILE_MARKERS = ("can't find file", "cannot find file", "no such file")

#: opam packages that are part of a Coq installation rather than a library
#: choice, and so are already covered by the Coq version itself.
_CORE_OPAM_PACKAGES = frozenset(
    {"coq", "coq-core", "coq-stdlib", "coqide", "coqide-server", "coq-lsp"}
)


def compile_failure_status(output: str) -> str:
    """FAIL when the proof is broken, ERROR when coqc could not read a file.

    coqc failing to open a file says nothing at all about the proof inside it,
    so it belongs in the 'we could not determine' bucket rather than being
    reported as a broken development.
    """
    lowered = output.lower()
    return ERROR if any(marker in lowered for marker in _MISSING_FILE_MARKERS) else FAIL


@dataclass(frozen=True)
class CoqAssumptions:
    closed: bool
    sections: dict[str, tuple[str, ...]]

    def names(self) -> tuple[str, ...]:
        return tuple(name for names in self.sections.values() for name in names)


def parse_assumptions(output: str) -> CoqAssumptions | None:
    """None when the output says neither 'closed' nor names any assumption.

    None means *we do not know*, and the caller must turn it into ERROR. It must
    never be collapsed into a pass.
    """
    sections: dict[str, tuple[str, ...]] = {}
    current: str | None = None
    collected: list[str] = []
    for line in output.splitlines():
        heading = _SECTION_RE.match(line.strip())
        if heading:
            if current is not None:
                sections[current] = tuple(collected)
            current, collected = heading.group(1), []
            continue
        if current is not None:
            match = _NAME_RE.match(line)
            if match:
                collected.append(match.group(1))
    if current is not None:
        sections[current] = tuple(collected)

    if sections:
        # Any named assumption means not closed, even if the word "Closed" also
        # appears somewhere in the output.
        return CoqAssumptions(closed=False, sections=sections)
    if CLOSED_MARKER in output:
        return CoqAssumptions(closed=True, sections={})
    return None


def verdict(parsed: CoqAssumptions | None) -> tuple[str, str]:
    if parsed is None:
        return ERROR, (
            "Print Assumptions produced no verdict we could read. Not knowing is "
            "not passing."
        )
    if parsed.closed:
        return PASS, CLOSED_MARKER
    detail = "; ".join(
        f"{section}: {', '.join(names)}" for section, names in sorted(parsed.sections.items())
    )
    return FAIL, f"the target is not closed under the global context -- {detail}"


def parse_version(output: str) -> str | None:
    match = _VERSION_RE.search(output)
    return match.group(1) if match else None


class CoqAdapter(Adapter):
    name = "coq"
    project_markers = ("_CoqProject",)
    binary = "coqc"

    def available(self) -> str | None:
        if self.which(self.binary) is None:
            return None
        result = self.run([self.binary, "--version"], timeout=60)
        return None if result.returncode != 0 else parse_version(result.output)

    def observed_toolchain(self, entry: Path) -> str | None:
        version = self.available()
        if version is None:
            return None
        digest = self._opam_digest()
        return f"coq:{version}" + (f"+opam:{digest}" if digest else "")

    def _opam_digest(self) -> str | None:
        """A digest of the Coq libraries installed in the switch.

        A stdlib-only development is fully pinned by the Coq version, so this
        returns None and the identifier stays `coq:<version>`. Once external
        libraries are in play they are part of what the proof depends on, and
        the pin has to say so.
        """
        if self.which("opam") is None:
            return None
        result = self.run(
            ["opam", "list", "--installed", "--short", "--columns=package"], timeout=120
        )
        if result.returncode != 0:
            return None
        packages = sorted(
            line.strip()
            for line in result.stdout.splitlines()
            if line.strip().startswith("coq-")
            and line.strip().split(".", 1)[0] not in _CORE_OPAM_PACKAGES
        )
        if not packages:
            return None
        return hashlib.sha256("\n".join(packages).encode("utf-8")).hexdigest()[:12]

    def _project_args(self, root: Path) -> list[str]:
        """Option lines from _CoqProject. File-name lines are not options."""
        project = root / "_CoqProject"
        if not project.is_file():
            return []
        args: list[str] = []
        for line in project.read_text(encoding="utf-8").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            tokens = shlex.split(stripped)
            if tokens and tokens[0].startswith("-"):
                args.extend(tokens)
        return args

    def check(self, entry: Path, target: str) -> CheckOutcome:
        if not _TARGET_RE.match(target):
            return self.error(entry, target, f"target {target!r} is not a Coq identifier")
        if self.available() is None:
            return self.error(entry, target, "coqc is not installed")
        entry = entry.resolve()
        if not entry.is_file():
            return self.error(entry, target, f"entry {entry} does not exist")

        root = self.project_root(entry)
        args = self._project_args(root)
        observed = self.observed_toolchain(entry)

        with Timer() as timer:
            compiled = self.run([self.binary, *args, str(entry)], cwd=root)
            if compiled.timed_out:
                return self._outcome(
                    ERROR, entry, target, observed, timer,
                    f"compiling {entry.name} exceeded {self.timeout_seconds}s",
                )
            if compiled.returncode != 0:
                status = compile_failure_status(compiled.output)
                unreachable = status == ERROR
                return self._outcome(
                    status, entry, target, observed, timer,
                    (
                        f"coqc could not read a file it needs; this is an environment "
                        f"problem, not a verdict on the proof:\n{compiled.output.strip()[-2000:]}"
                        if unreachable
                        else f"{entry.name} does not compile:"
                        f"\n{compiled.output.strip()[-2000:]}"
                    ),
                )

            scratch = entry.parent / f"ZkLabCoreAudit{uuid.uuid4().hex[:10]}.v"
            try:
                scratch.write_text(
                    entry.read_text(encoding="utf-8")
                    + f"\n\nPrint Assumptions {target}.\n",
                    encoding="utf-8",
                )
                audit = self.run([self.binary, *args, str(scratch)], cwd=root)
            finally:
                self._cleanup(scratch)

        if audit.timed_out:
            return self._outcome(
                ERROR, entry, target, observed, timer,
                f"the assumption audit exceeded {self.timeout_seconds}s",
            )
        if audit.returncode != 0:
            hint = (
                f"target {target!r} is not defined in {entry.name}"
                if _NOT_FOUND in audit.output
                else "the assumption audit did not run"
            )
            return self._outcome(
                ERROR, entry, target, observed, timer,
                f"{hint}:\n{audit.output.strip()[-2000:]}",
            )

        parsed = parse_assumptions(audit.output)
        status, reason = verdict(parsed)
        return CheckOutcome(
            status=status,
            backend=self.name,
            entry=str(entry),
            target=target,
            axioms=parsed.names() if parsed else (),
            duration_seconds=timer.seconds,
            toolchain_observed=observed,
            reason=reason,
            evidence={
                "authority": "Print Assumptions",
                "coq_project_args": args,
                "raw_audit_output": audit.output.strip()[-4000:],
            },
        )

    def _outcome(
        self, status: str, entry: Path, target: str, observed: str | None,
        timer: Timer, reason: str,
    ) -> CheckOutcome:
        return CheckOutcome(
            status=status, backend=self.name, entry=str(entry), target=target,
            duration_seconds=getattr(timer, "seconds", 0.0),
            toolchain_observed=observed, reason=reason,
        )

    @staticmethod
    def _cleanup(scratch: Path) -> None:
        for suffix in (".v", ".vo", ".vok", ".vos", ".glob"):
            scratch.with_suffix(suffix).unlink(missing_ok=True)
        (scratch.parent / f".{scratch.stem}.aux").unlink(missing_ok=True)


ADAPTERS["coq"] = CoqAdapter

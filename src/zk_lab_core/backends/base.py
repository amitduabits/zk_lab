"""The adapter interface every proof-assistant backend implements.

Two rules govern everything in this package.

**Adapters shell out.** No bindings, no assistant-specific Python dependency.
The thing being trusted is the assistant's own binary, and reproducing a result
must not require reproducing a Python wrapper around it.

**No adapter may report a pass it did not establish.** An adapter returns PASS
only when the assistant told it, in the assistant's own words, that the target
is closed. Everything it could not determine -- a missing tool, an unparseable
answer, a timeout, an unexpected exception -- is ERROR. There is no SKIP.

FAIL and ERROR both make the run exit non-zero, so the distinction is for the
reader, not the gate:

    FAIL   the assistant answered, and the answer is bad: an axiom that is not
           permitted, an admitted lemma, a development that does not compile.
    ERROR  we did not get an answer we can trust: the toolchain is absent or is
           not the pinned one, the check timed out, the output did not parse,
           the adapter itself blew up.
"""

from __future__ import annotations

import shutil
import subprocess
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

PASS = "PASS"
FAIL = "FAIL"
ERROR = "ERROR"
STATUSES = (PASS, FAIL, ERROR)

DEFAULT_TIMEOUT_SECONDS = 900.0


@dataclass(frozen=True)
class CommandResult:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool

    @property
    def output(self) -> str:
        return self.stdout + ("\n" + self.stderr if self.stderr else "")


@dataclass
class CheckOutcome:
    """One check of one declaration, in one assistant."""

    status: str
    backend: str
    entry: str
    target: str
    #: The axiom-like assumptions the audit attributed to the target. What
    #: counts as "attributed" differs per backend and is recorded in `evidence`,
    #: because the three assistants do not offer the same guarantee.
    axioms: tuple[str, ...] = ()
    duration_seconds: float = 0.0
    #: The toolchain the adapter actually observed, for comparison against the
    #: claim's pin. None when it could not be determined.
    toolchain_observed: str | None = None
    reason: str = ""
    #: Backend-specific facts a reader needs in order to know what the PASS is
    #: worth: the scope of the axiom audit, the SMT solvers in play, and so on.
    evidence: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise ValueError(f"status {self.status!r} is not one of {STATUSES}")

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "backend": self.backend,
            "entry": self.entry,
            "target": self.target,
            "axioms": list(self.axioms),
            "duration_seconds": round(self.duration_seconds, 3),
            "toolchain_observed": self.toolchain_observed,
            "reason": self.reason,
            "evidence": self.evidence,
        }


class Adapter(ABC):
    """One proof assistant.

    `available()` answers "is this assistant here at all", cheaply.
    `observed_toolchain()` answers "which exact assistant and libraries", also
    cheaply and without building, so the dispatcher can reject a pin mismatch
    before spending fifteen minutes proving something under the wrong Mathlib.
    `check()` does the work.
    """

    name: ClassVar[str]
    #: Markers that identify the assistant's project root, searched upward from
    #: the entry file.
    project_markers: ClassVar[tuple[str, ...]] = ()

    def __init__(self, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self.timeout_seconds = timeout_seconds

    @abstractmethod
    def available(self) -> str | None:
        """The assistant's own version string, or None when it is not installed."""

    @abstractmethod
    def observed_toolchain(self, entry: Path) -> str | None:
        """The full pinned identifier for `entry`'s project, or None."""

    @abstractmethod
    def check(self, entry: Path, target: str) -> CheckOutcome:
        """Audit `target` in `entry`. Never raises; returns ERROR instead."""

    # -- shared helpers ----------------------------------------------------

    def project_root(self, entry: Path) -> Path:
        """Nearest ancestor holding one of the project markers, else the parent."""
        entry = entry.resolve()
        for directory in [entry.parent, *entry.parent.parents]:
            if any((directory / marker).exists() for marker in self.project_markers):
                return directory
        return entry.parent

    def run(
        self, command: list[str], cwd: Path | None = None, timeout: float | None = None
    ) -> CommandResult:
        try:
            completed = subprocess.run(
                command,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=timeout if timeout is not None else self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return CommandResult(None, "", "timed out", timed_out=True)
        except OSError as exc:
            return CommandResult(None, "", f"could not start {command[0]!r}: {exc}", False)
        return CommandResult(completed.returncode, completed.stdout, completed.stderr, False)

    def which(self, program: str) -> str | None:
        return shutil.which(program)

    def error(self, entry: Path, target: str, reason: str, **extra: Any) -> CheckOutcome:
        return CheckOutcome(
            status=ERROR, backend=self.name, entry=str(entry), target=target, reason=reason,
            evidence=extra,
        )


class Timer:
    """Wall-clock for one check."""

    def __enter__(self) -> Timer:
        self._start = time.monotonic()
        return self

    def __exit__(self, *_: object) -> None:
        self.seconds = time.monotonic() - self._start

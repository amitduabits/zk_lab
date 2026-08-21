"""Lean 4 adapter.

The authority is the axiom audit, not the grep.

`mentions_sorry` exists only as a fast pre-filter and its result is advisory.
It cannot see a `sorry` that arrives through an import, a macro, or a
`partial def`, and a file with no literal `sorry` can still depend on `sorryAx`.
`#print axioms` follows the actual dependency graph, so it is what decides
PASS and FAIL.

Anyone tempted to "simplify" this module by dropping the audit and keeping the
grep: the grep answers a different question, and the answer it gives to this one
is wrong.
"""

from __future__ import annotations

import json
import re
import uuid
from pathlib import Path

from . import ADAPTERS
from .base import ERROR, FAIL, PASS, Adapter, CheckOutcome, Timer

#: The three axioms of Lean's own foundation. Anything else, sorryAx above all,
#: means the target rests on something the development did not prove.
ALLOWED_AXIOMS: tuple[str, ...] = ("propext", "Classical.choice", "Quot.sound")

_NO_AXIOMS_RE = re.compile(r"does not depend on any axioms")
_DEPENDS_RE = re.compile(r"depends on axioms:\s*\[([^\]]*)\]")
_VERSION_RE = re.compile(r"version\s+(\d+\.\d+\.\d+(?:-\S+)?)")
_SORRY_RE = re.compile(r"(?<![A-Za-z0-9_])sorry(?![A-Za-z0-9_])")
#: elan's shims print this and then exit 0. Observed on elan 4.2.3.
ELAN_NO_TOOLCHAIN = "no default toolchain configured"
_TOOLCHAIN_NAME_RE = re.compile(r"lean4[:-]v?(\d+\.\d+\.\d+(?:-\S+)?)")
_TARGET_RE = re.compile(r"^[A-Za-z_À-￿][A-Za-z0-9_'.À-￿]*$")


def parse_axiom_audit(output: str) -> tuple[str, ...] | None:
    """The axioms `#print axioms` attributed to the target.

    `()` means the target depends on no axioms at all. `None` means the output
    did not answer the question, which the caller must turn into ERROR.
    """
    match = _DEPENDS_RE.search(output)
    if match:
        return tuple(name.strip() for name in match.group(1).split(",") if name.strip())
    if _NO_AXIOMS_RE.search(output):
        return ()
    return None


def verdict(axioms: tuple[str, ...] | None) -> tuple[str, str]:
    if axioms is None:
        return ERROR, (
            "the axiom audit produced no verdict we could read. "
            "Not knowing is not passing."
        )
    offending = [name for name in axioms if name not in ALLOWED_AXIOMS]
    if not offending:
        return PASS, (
            "axioms are within Lean's own foundation: " + (", ".join(axioms) or "none")
        )
    reason = "the target depends on axioms outside Lean's foundation: " + ", ".join(offending)
    if "sorryAx" in offending:
        reason += " -- sorryAx means part of this proof is not proved"
    return FAIL, reason


def parse_version(output: str) -> str | None:
    match = _VERSION_RE.search(output)
    return match.group(1) if match else None


def mentions_sorry(text: str) -> bool:
    """Advisory pre-filter. See the module docstring: not the authority."""
    return bool(_SORRY_RE.search(text))


def parse_mathlib_rev(manifest_text: str) -> str | None:
    try:
        manifest = json.loads(manifest_text)
    except json.JSONDecodeError:
        return None
    for package in manifest.get("packages", []):
        if package.get("name") == "mathlib":
            return package.get("rev") or package.get("inputRev")
    return None


class Lean4Adapter(Adapter):
    name = "lean4"
    project_markers = ("lakefile.toml", "lakefile.lean")
    binary = "lake"

    def available(self) -> str | None:
        """Is Lean tooling present at all?

        Two things make this harder than running `lean --version`, and both were
        found by installing elan and watching this method report Lean as absent
        on a machine where it demonstrably worked.

        First, elan's shims **exit 0 when they fail**. Outside a Lean project
        `lean --version` prints `error: no default toolchain configured` and
        still returns status 0 (observed on elan 4.2.3), so exit status is not a
        signal here and this method never consults it.

        Second, under elan the `lean` binary is a shim that resolves its
        toolchain from the project being built. Outside a project it needs a
        *default* toolchain, and a machine with elan and several toolchains
        installed but no default set is an ordinary state -- one that would
        otherwise make every Lean check ERROR while `observed_toolchain` happily
        reported the right version from inside the project.
        """
        if self.which(self.binary) is None or self.which("lean") is None:
            return None
        version = parse_version(self.run(["lean", "--version"], timeout=120).output)
        if version is not None:
            return version
        if self.which("elan") is None:
            return None
        listed = self.run(["elan", "toolchain", "list"], timeout=120)
        for line in listed.output.splitlines():
            match = _TOOLCHAIN_NAME_RE.search(line)
            if match:
                return match.group(1)
        return None

    def observed_toolchain(self, entry: Path) -> str | None:
        """Lean version plus the Mathlib revision, without building anything.

        The Mathlib revision belongs in the pin: the same Lean checking the same
        file against a different Mathlib is checking different lemmas.
        """
        if self.which(self.binary) is None:
            return None
        root = self.project_root(entry)
        result = self.run([self.binary, "env", "lean", "--version"], cwd=root, timeout=300)
        version = parse_version(result.output) if result.returncode == 0 else None
        if version is None:
            return None
        manifest = root / "lake-manifest.json"
        if manifest.is_file():
            rev = parse_mathlib_rev(manifest.read_text(encoding="utf-8"))
            if rev:
                return f"lean4:{version}+mathlib:{rev}"
        return f"lean4:{version}"

    def check(self, entry: Path, target: str) -> CheckOutcome:
        if not _TARGET_RE.match(target):
            return self.error(entry, target, f"target {target!r} is not a Lean identifier")
        if self.available() is None:
            return self.error(entry, target, "lake or lean is not installed")
        entry = entry.resolve()
        if not entry.is_file():
            return self.error(entry, target, f"entry {entry} does not exist")

        root = self.project_root(entry)
        observed = self.observed_toolchain(entry)
        source = entry.read_text(encoding="utf-8")
        grep_hit = mentions_sorry(source)

        with Timer() as timer:
            built = self.run([self.binary, "build"], cwd=root)
            if built.timed_out:
                return self._outcome(
                    ERROR, entry, target, observed, timer,
                    f"lake build exceeded {self.timeout_seconds}s",
                    grep_hit,
                )
            if ELAN_NO_TOOLCHAIN in built.output:
                # An environment problem, not a verdict on the proof -- and it
                # arrives with exit status 0, so this check must precede the
                # returncode one rather than follow it.
                return self._outcome(
                    ERROR, entry, target, observed, timer,
                    "elan could not resolve a toolchain for this project; it needs a "
                    "lean-toolchain file or an elan default:\n"
                    + built.output.strip()[-1000:],
                    grep_hit,
                )
            if built.returncode != 0:
                return self._outcome(
                    FAIL, entry, target, observed, timer,
                    f"lake build failed:\n{built.output.strip()[-2000:]}",
                    grep_hit,
                )

            scratch = entry.parent / f"ZkLabCoreAudit{uuid.uuid4().hex[:10]}.lean"
            try:
                scratch.write_text(f"{source}\n\n#print axioms {target}\n", encoding="utf-8")
                audit = self.run([self.binary, "env", "lean", str(scratch)], cwd=root)
            finally:
                for suffix in (".lean", ".olean", ".ilean", ".c"):
                    scratch.with_suffix(suffix).unlink(missing_ok=True)

        if audit.timed_out:
            return self._outcome(
                ERROR, entry, target, observed, timer,
                f"the axiom audit exceeded {self.timeout_seconds}s", grep_hit,
            )

        axioms = parse_axiom_audit(audit.output)
        status, reason = verdict(axioms)
        if axioms is None and audit.returncode != 0:
            reason = f"{reason}\n{audit.output.strip()[-2000:]}"
        return CheckOutcome(
            status=status,
            backend=self.name,
            entry=str(entry),
            target=target,
            axioms=axioms or (),
            duration_seconds=timer.seconds,
            toolchain_observed=observed,
            reason=reason,
            evidence={
                "authority": "#print axioms",
                "allowed_axioms": list(ALLOWED_AXIOMS),
                "grep_prefilter_found_sorry": grep_hit,
                "grep_is_advisory": (
                    "the literal-sorry grep cannot see a sorry reaching the target "
                    "through an import; the axiom audit is what decides"
                ),
                "raw_audit_output": audit.output.strip()[-4000:],
            },
        )

    def _outcome(
        self, status: str, entry: Path, target: str, observed: str | None,
        timer: Timer, reason: str, grep_hit: bool,
    ) -> CheckOutcome:
        return CheckOutcome(
            status=status, backend=self.name, entry=str(entry), target=target,
            duration_seconds=getattr(timer, "seconds", 0.0),
            toolchain_observed=observed, reason=reason,
            evidence={"grep_prefilter_found_sorry": grep_hit},
        )


ADAPTERS["lean4"] = Lean4Adapter

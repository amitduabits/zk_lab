"""EasyCrypt adapter.

Read this before changing anything here.

EasyCrypt has no analogue of Coq's `Print Assumptions` or Lean's
`#print axioms`. There is no command that computes the transitive axiom closure
of a named lemma, so a check described as "unproved axioms reachable from the
target" cannot be implemented as written. This adapter does not pretend
otherwise.

Worse, the naive rule inverts EasyCrypt's semantics. In Coq and Lean an axiom is
a hole in the trust chain. In EasyCrypt `axiom` is the ordinary way to *state*
the cryptographic assumption -- DDH, the behaviour of a random oracle, an
algebraic fact -- and the standard library declares axioms of its own. A gate
that failed on any axiom in scope would fail every sound development ever
written here, and the pressure would then be to weaken it until it passed.

So the rule is reconciliation, not prohibition. This adapter enumerates the
axioms it can see and reports them in `axioms`; `check_proofs.py` compares that
list against the claim's own `assumption` field. An axiom in scope that the
claim does not declare is a FAIL, because the theorem rests on something its
claim does not admit to. A declared assumption with no axiom behind it is a FAIL
too, because the claim is carrying an assumption the proof never used.

The enumeration is file-scope: the entry plus local `.ec` files reachable from
its `require` lines. It over-approximates within that scope and misses anything
outside it. Every record says so in `evidence["axiom_scope"]`, so a PASS from
this backend never claims a closure it did not compute.

An EasyCrypt result is also trust-relative to the SMT solvers that discharged
it, and EasyCrypt does not report which solvers were used for a given goal. The
record carries the *configured* solver set, under that name. It is not a record
of which solvers ran.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import ADAPTERS
from .base import ERROR, FAIL, PASS, Adapter, CheckOutcome, Timer

_COMMENT_RE = re.compile(r"\(\*.*?\*\)", re.DOTALL)
_AXIOM_RE = re.compile(
    r"^\s*axiom\b\s*(?:\[[^\]]*\])?\s*([A-Za-z_][A-Za-z0-9_']*)", re.MULTILINE
)
_REQUIRE_RE = re.compile(
    r"^\s*require\s+(?:import\s+|export\s+)?([A-Za-z_][\w\s]*?)\.", re.MULTILINE
)
_ADMIT_RE = re.compile(r"(?<![A-Za-z0-9_])admit(?![A-Za-z0-9_])")
# `easycrypt config` reports provers as `Name@Version`, and the name may carry a
# bracketed variant: `Alt-Ergo[BV]@2.6.3`. Those variants are separate entries in
# the trusted set, so the bracket is part of the name and not noise to skip.
_SOLVER_RE = re.compile(r"([A-Za-z][A-Za-z0-9+\-]*(?:\[[^\]]*\])?)\s*@\s*([0-9][^,\s]*)")
# EasyCrypt has no version flag at all. `easycrypt config` reports its release as
# a git-hash line, and that is the only version identifier it offers.
_GIT_HASH_RE = re.compile(r"^git-hash:\s*(\S+)", re.MULTILINE)
_KNOWN_PROVERS_RE = re.compile(r"^known provers:.*$", re.MULTILINE)
_TARGET_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_'.]*$")
_SMT_FAILURE_MARKERS = ("cannot prove goal", "smt", "timeout", "unable to prove")

AXIOM_SCOPE = (
    "declarations in the entry and in local .ec files reachable from its require "
    "lines; NOT a per-target dependency closure, and not the EasyCrypt standard "
    "library. EasyCrypt exposes no per-lemma assumption audit."
)
SOLVER_CAVEAT = (
    "the solvers EasyCrypt was configured with at check time, not the solvers "
    "that discharged this goal; EasyCrypt does not report the latter"
)


def strip_comments(text: str) -> str:
    return _COMMENT_RE.sub(" ", text)


def parse_axiom_declarations(text: str) -> tuple[str, ...]:
    return tuple(_AXIOM_RE.findall(strip_comments(text)))


def parse_requires(text: str) -> tuple[str, ...]:
    names: list[str] = []
    for group in _REQUIRE_RE.findall(strip_comments(text)):
        names.extend(part for part in group.split() if part)
    return tuple(dict.fromkeys(names))


def mentions_admit(text: str) -> bool:
    return bool(_ADMIT_RE.search(strip_comments(text)))


def parse_solvers(output: str) -> tuple[str, ...]:
    """Configured provers, as `Name@Version`. Empty when the format is not the
    one this parser knows, which the caller must treat as 'cannot pin'."""
    return tuple(sorted({f"{name}@{version}" for name, version in _SOLVER_RE.findall(output)}))


def parse_git_hash(output: str) -> str | None:
    """EasyCrypt's release identifier, from `easycrypt config`."""
    match = _GIT_HASH_RE.search(output)
    return match.group(1) if match else None


class EasyCryptAdapter(Adapter):
    name = "easycrypt"
    project_markers = ("easycrypt.project",)
    binary = "easycrypt"

    def available(self) -> str | None:
        """EasyCrypt's release identifier, or None.

        There is deliberately no `--version` attempt here. EasyCrypt has no
        version flag: `easycrypt --version` answers
        `Error: easycrypt: unknown option '--version'`, and its whole command
        surface is compile, llm, cli, config, runtest, why3config, docgen.
        `easycrypt config` reports `git-hash: <release>`, which is the only
        version identifier the tool offers, so that is what this reads.
        """
        if self.which(self.binary) is None:
            return None
        result = self.run([self.binary, "config"], timeout=120)
        if result.returncode != 0:
            return None
        return parse_git_hash(result.output)

    def observed_toolchain(self, entry: Path) -> str | None:
        """`easycrypt:<git-hash>+solvers:<every configured prover>`.

        The pin is built from `easycrypt config` alone, because that is the one
        source that reports both the release and the prover set deterministically
        on any machine where EasyCrypt runs.

        The why3 version is deliberately NOT in the pin. EasyCrypt links why3 as
        a library rather than calling its CLI, `easycrypt config` reports only
        the path of the why3 configuration file and not its version, and a
        `why3 --version` shell-out would make the pin depend on whether an
        unrelated binary happens to be on PATH. It is recorded in evidence
        instead, where an unavailable value is visibly unavailable rather than
        quietly changing the identifier.
        """
        config = self.run([self.binary, "config"], timeout=180)
        if config.returncode != 0:
            return None
        version = parse_git_hash(config.output)
        if version is None:
            return None
        solvers = parse_solvers(config.output)
        if not solvers:
            # No solver set means no honest pin. Returning a partial identifier
            # here would let a check pass while silently forgetting what it
            # trusted.
            return None
        return f"easycrypt:{version}+solvers:{','.join(solvers)}"

    def _search_path(self, entry: Path) -> list[Path]:
        root = self.project_root(entry)
        return list(dict.fromkeys([entry.parent, root]))

    def _resolve_local(self, name: str, search: list[Path]) -> Path | None:
        for directory in search:
            for candidate in (f"{name}.ec", f"{name.lower()}.ec"):
                path = directory / candidate
                if path.is_file():
                    return path
        return None

    def _axioms_in_scope(self, entry: Path) -> tuple[tuple[str, ...], dict[str, object]]:
        search = self._search_path(entry)
        seen: dict[Path, str] = {}
        resolved: dict[str, str] = {}
        unresolved: list[str] = []
        queue = [entry]
        while queue:
            current = queue.pop()
            current = current.resolve()
            if current in seen or not current.is_file():
                continue
            text = current.read_text(encoding="utf-8", errors="replace")
            seen[current] = text
            for name in parse_requires(text):
                local = self._resolve_local(name, search)
                if local is None:
                    unresolved.append(name)
                    continue
                resolved[name] = str(local)
                queue.append(local)
        axioms: list[str] = []
        for text in seen.values():
            axioms.extend(parse_axiom_declarations(text))
        evidence = {
            "axiom_scope": AXIOM_SCOPE,
            "files_scanned": sorted(str(path) for path in seen),
            "requires_resolved": resolved,
            "requires_treated_as_library": sorted(set(unresolved)),
            "search_path": [str(path) for path in search],
        }
        return tuple(dict.fromkeys(axioms)), evidence

    def check(self, entry: Path, target: str) -> CheckOutcome:
        if not _TARGET_RE.match(target):
            return self.error(entry, target, f"target {target!r} is not an EasyCrypt identifier")
        if self.available() is None:
            return self.error(entry, target, "easycrypt is not installed")
        entry = entry.resolve()
        if not entry.is_file():
            return self.error(entry, target, f"entry {entry} does not exist")

        observed = self.observed_toolchain(entry)
        axioms, evidence = self._axioms_in_scope(entry)
        config = self.run([self.binary, "config"], timeout=180)
        evidence["solvers_configured"] = list(parse_solvers(config.output))
        evidence["solvers_caveat"] = SOLVER_CAVEAT
        known = _KNOWN_PROVERS_RE.search(config.output)
        evidence["known_provers_line"] = known.group(0) if known else None
        evidence["why3_version"] = self._why3_version()
        evidence["why3_caveat"] = (
            "not part of the toolchain pin; easycrypt config does not report it, "
            "and EasyCrypt links why3 as a library rather than calling its CLI"
        )
        evidence["authority"] = "easycrypt compile, plus a file-scope axiom enumeration"

        includes: list[str] = []
        for directory in self._search_path(entry):
            includes += ["-I", str(directory)]

        with Timer() as timer:
            compiled = self.run([self.binary, "compile", *includes, str(entry)])

        if compiled.timed_out:
            return CheckOutcome(
                status=ERROR, backend=self.name, entry=str(entry), target=target,
                axioms=axioms, duration_seconds=timer.seconds, toolchain_observed=observed,
                reason=f"easycrypt compile exceeded {self.timeout_seconds}s", evidence=evidence,
            )

        if mentions_admit(entry.read_text(encoding="utf-8", errors="replace")):
            evidence["admit_detection"] = (
                "lexical. EasyCrypt offers no assumption audit to fall back on, so "
                "unlike the Lean grep this detection has no authoritative backstop."
            )
            return CheckOutcome(
                status=FAIL, backend=self.name, entry=str(entry), target=target,
                axioms=axioms, duration_seconds=timer.seconds, toolchain_observed=observed,
                reason=f"{entry.name} contains an admit; part of it is not proved",
                evidence=evidence,
            )

        if compiled.returncode != 0:
            lowered = compiled.output.lower()
            smt = any(marker in lowered for marker in _SMT_FAILURE_MARKERS)
            return CheckOutcome(
                status=FAIL, backend=self.name, entry=str(entry), target=target,
                axioms=axioms, duration_seconds=timer.seconds, toolchain_observed=observed,
                reason=(
                    ("an SMT goal was not discharged" if smt else "easycrypt compile failed")
                    + f":\n{compiled.output.strip()[-2000:]}"
                ),
                evidence=evidence,
            )

        return CheckOutcome(
            status=PASS, backend=self.name, entry=str(entry), target=target,
            axioms=axioms, duration_seconds=timer.seconds, toolchain_observed=observed,
            reason=(
                "the development compiles with no admit. The axioms listed are in "
                "scope and are reconciled against the claim's assumption field by "
                "the dispatcher; this backend does not decide that on its own."
            ),
            evidence=evidence,
        )


    def _why3_version(self) -> str | None:
        """Informational only. See observed_toolchain for why it is not pinned."""
        if self.which("why3") is None:
            return None
        result = self.run(["why3", "--version"], timeout=60)
        match = re.search(r"version\s+(\S+)", result.output)
        return match.group(1) if match else None


ADAPTERS["easycrypt"] = EasyCryptAdapter

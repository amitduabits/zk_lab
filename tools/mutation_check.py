#!/usr/bin/env python3
"""Break each verifier rule on purpose and confirm some test notices.

This repository's core principle is that an acceptance criterion is a command
that exits non-zero when violated. A green test suite does not establish that;
a suite of tautologies is also green. What establishes it is that disabling a
rule turns the suite red.

A mutation that SURVIVES is a hole: the suite would stay green with that rule
switched off, so the rule is not actually gated. Fix the tests, not this file.

Not wired into CI. Run it when adding or changing a verifier rule:

    python tools/mutation_check.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Mutation:
    name: str
    module: str
    old: str
    new: str
    #: Set when the suite that gates this rule is not the one the module maps to.
    tests_override: str | None = None
    #: Repo-relative, for rules that do not live in the Python package. gate.yml
    #: and toolchains.yaml carry rules too, and a rule is only a rule if
    #: switching it off turns the suite red -- which file it lives in does not
    #: change that standard.
    path: str | None = None

    @property
    def target(self) -> Path:
        return Path(self.path) if self.path else Path("src/zk_lab_core") / self.module

    @property
    def tests(self) -> str:
        """Only the suite that is supposed to gate this rule.

        Scoping matters beyond speed: if a runner mutation were caught only by a
        validator test, that would be a coincidence, not a gate.
        """
        if self.tests_override:
            return self.tests_override
        return {
            "run_experiment.py": "tests/test_run_experiment.py",
            "check_proofs.py": "tests/test_check_proofs.py",
            "backends/coq.py": "tests/test_backends.py",
            "backends/lean4.py": "tests/test_backends.py",
            "backends/easycrypt.py": "tests/test_backends.py",
            "toolchains.py": "tests/test_toolchains_file.py",
        }.get(self.module, "tests/test_validate_claims.py")


MUTATIONS: tuple[Mutation, ...] = (
    Mutation("machine_checked presence rule disabled", "validate_claims.py",
             "claim.machine_checked is MISSING", "False"),
    Mutation("scope/falsifier blank check disabled", "validate_claims.py",
             "def _check_prose(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_prose(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("cycle detection disabled", "validate_claims.py",
             "    WHITE, GREY, BLACK = 0, 1, 2",
             "    return\n    WHITE, GREY, BLACK = 0, 1, 2"),
    Mutation("supported-dependency rule disabled", "validate_claims.py",
             'if claim.status != "supported":\n            continue',
             "if True:\n            continue"),
    Mutation("path existence check disabled", "validate_claims.py",
             "def _check_paths(claim: BaseClaim, root: Path, out: list[Violation]) -> None:",
             "def _check_paths(claim: BaseClaim, root: Path, out: list[Violation]) -> None:\n"
             "    return"),
    Mutation("empty-assumption rule disabled", "validate_claims.py",
             "def _check_assumptions(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_assumptions(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("violations exit zero", "validate_claims.py",
             "EXIT_VIOLATIONS = 1", "EXIT_VIOLATIONS = 0"),
    Mutation("unknown-dependency rule disabled", "validate_claims.py",
             "if dep not in index:", "if False:"),
    Mutation("duplicate-id rule disabled", "validate_claims.py",
             "if cid in index:", "if False:"),
    Mutation("enum checks disabled", "validate_claims.py",
             "def _check_enums(claim: BaseClaim, out: list[Violation]) -> None:",
             "def _check_enums(claim: BaseClaim, out: list[Violation]) -> None:\n    return"),
    Mutation("required-field presence disabled", "validate_claims.py",
             "if value is MISSING:", "if False:"),
    Mutation("unknown-field rejection disabled", "schema.py",
             "if key not in known:", "if False:"),
    Mutation("validator rejects everything", "validate_claims.py",
             "    return out\n\n\ndef _parser",
             "    out.append(Violation(V.MISSING_FIELD, 'x', 'x'))\n"
             "    return out\n\n\ndef _parser"),
    # --- check records (schema amendment 002-0) ---
    Mutation("unknown-backend rule disabled", "validate_claims.py",
             "if record.backend not in BACKENDS:", "if False:"),
    Mutation("crosscheck-without-primary rule disabled", "validate_claims.py",
             'if "crosscheck" in roles and "primary" not in roles:', "if False:"),
    Mutation("duplicate (backend, target) rule disabled", "validate_claims.py",
             "        if key in seen:", "        if False:"),
    Mutation("check-record entry path check disabled", "validate_claims.py",
             "if not _resolve(root, record.entry).is_file():", "if False:"),
    Mutation("check-record field presence disabled", "validate_claims.py",
             "            if value is MISSING:\n                out.append(\n"
             "                    Violation(\n"
             "                        V.MISSING_FIELD, record.where, "
             "f\"required key {name!r} is absent\"",
             "            if False:\n                out.append(\n"
             "                    Violation(\n"
             "                        V.MISSING_FIELD, record.where, "
             "f\"required key {name!r} is absent\""),
    Mutation("check-record role enum disabled", "validate_claims.py",
             "if record.role not in ROLES:", "if False:"),
    Mutation("null machine_checked treated as an empty list", "schema.py",
             "            if name in _RECORD_FIELDS:\n                self._bad(",
             "            if False:\n                self._bad("),
    # --- assumption bindings ---
    Mutation("binding ignored, falls back to name", "schema.py",
             "        if isinstance(self.binds, dict) and backend in self.binds:",
             "        if False:",
             tests_override="tests/test_check_proofs.py"),
    Mutation("unknown bind backend accepted", "validate_claims.py",
             "        if backend not in BACKENDS:", "        if False:"),
    Mutation("blank binding identifier accepted", "validate_claims.py",
             "        elif _is_blank(identifier):", "        elif False:"),
    Mutation("assumption name presence not required", "validate_claims.py",
             "    if entry.name is MISSING:", "    if False:"),
    Mutation("assumption entry shape not checked", "schema.py",
             "            if not isinstance(raw, dict):", "            if False:"),
    # --- experiment runner ---
    Mutation("dirty-tree refusal disabled", "run_experiment.py",
             "if (tree_dirty or dep_dirty) and not allow_dirty:", "if False:"),
    Mutation("dirty marker never stamped", "run_experiment.py",
             "        self.dirty = bool(self.dirty_files or self.dep_dirty)",
             "        self.dirty = False"),
    Mutation("required-params check disabled", "run_experiment.py",
             "    missing = [key for key in REQUIRED_PARAMS if key not in params]",
             "    missing = []"),
    Mutation("params value checks disabled", "run_experiment.py",
             "    for key in REQUIRED_PARAMS:\n        value = params[key]",
             "    for key in ():\n        value = params[key]"),
    Mutation("params hash not order-independent", "run_experiment.py",
             "json.dumps(params, sort_keys=True, indent=2, ensure_ascii=False)",
             "json.dumps(params, sort_keys=False, indent=2, ensure_ascii=False)"),
    Mutation("params hash decoupled from the file written", "run_experiment.py",
             "params_hash=_sha256(params_bytes),", 'params_hash=_sha256(b"constant"),'),
    Mutation("metrics.json requirement disabled", "run_experiment.py",
             "    metrics = run_dir / \"metrics.json\"\n    if failure is None:",
             "    metrics = run_dir / \"metrics.json\"\n    if False:"),
    Mutation("non-zero command treated as success", "run_experiment.py",
             "        if completed.returncode != 0:", "        if False:"),
    Mutation("git repository requirement disabled", "run_experiment.py",
             "    if probe.returncode != 0:\n        raise Refusal(",
             "    if False:\n        raise Refusal("),
    Mutation("dependency git-checkout requirement disabled", "run_experiment.py",
             "        if sha.returncode != 0:", "        if False:"),
    Mutation("dry run writes anyway", "run_experiment.py",
             "    if args.dry_run:\n        print(", "    if False:\n        print("),
    Mutation("idempotence disabled", "run_experiment.py",
             "    if plan.repeat_of and not args.force:", "    if False:"),
    Mutation("failed runs counted as completed repeats", "run_experiment.py",
             'if record.get("status") == "complete" and record.get("identity_hash")',
             'if record.get("identity_hash")'),
    Mutation("refusals exit zero", "run_experiment.py",
             "EXIT_REFUSED = 1", "EXIT_REFUSED = 0"),
    # --- proof dispatcher ---
    Mutation("absent toolchain no longer an ERROR", "check_proofs.py",
             "    if version is None:\n        result[\"reason\"] = (",
             "    if False:\n        result[\"reason\"] = ("),
    Mutation("toolchain mismatch ignored", "check_proofs.py",
             "    if observed != record.toolchain:", "    if False:"),
    Mutation("undeterminable toolchain ignored", "check_proofs.py",
             "    if observed is None:\n        result[\"reason\"] = (",
             "    if False:\n        result[\"reason\"] = ("),
    Mutation("adapter exception escapes instead of becoming ERROR", "check_proofs.py",
             "    try:\n        outcome = adapter.check(entry, record.target)\n"
             "    except Exception as exc:",
             "    if True:\n        outcome = adapter.check(entry, record.target)\n"
             "    if False:\n        exc = None"),
    Mutation("FAIL and ERROR no longer recorded as problems", "check_proofs.py",
             "            if check[\"status\"] in (FAIL, ERROR):", "            if False:"),
    Mutation("problems no longer exit non-zero", "check_proofs.py",
             "EXIT_PROBLEMS = 1", "EXIT_PROBLEMS = 0"),
    Mutation("supported theorem with no checks no longer needs the allowlist",
             "check_proofs.py",
             "        if not claim.machine_checked and claim.status == \"supported\":",
             "        if False:"),
    Mutation("expired allowlist entries accepted", "check_proofs.py",
             "            elif allowed.expired(today):", "            elif False:"),
    Mutation("malformed allowlist treated as empty", "check_proofs.py",
             "    problems: list[str] = list(allowlist.problems)",
             "    problems: list[str] = []"),
    Mutation("--backend permitted in CI", "check_proofs.py",
             "    if args.backend is not None and os.environ.get(\"CI\"):",
             "    if False:"),
    Mutation("easycrypt reconciliation disabled", "check_proofs.py",
             "    if not undeclared and not unused:", "    if True:"),
    Mutation("crosscheck in the same backend counts as corroboration",
             "check_proofs.py",
             "            and check[\"backend\"] not in primaries", "            and True"),
    Mutation("claims validated no longer gate the proof run", "check_proofs.py",
             "    if violations:", "    if False:"),
    # Deliberately NOT mutated: check_proofs makes the entry path absolute twice,
    # once by resolving args.root in main() and once by resolving the joined path
    # in run_one_check(). Either alone is sufficient, so single-mutation testing
    # will always report one of them as surviving. That is a property of the
    # harness, not a hole in the gate, and the fix is not to delete one of the two
    # -- adapters chdir to their project root before invoking an assistant, and a
    # relative entry there resolves against the wrong directory. This was a real
    # bug, found by an end-to-end run and not by any unit test, because every unit
    # test used absolute tmp_path fixtures.
    # --- adapters ---
    Mutation("unreadable file reported as a broken proof", "backends/coq.py",
             "    return ERROR if any(marker in lowered for marker in _MISSING_FILE_MARKERS) "
             "else FAIL",
             "    return FAIL"),
    Mutation("coq trusts the exit status instead of Print Assumptions",
             "backends/coq.py",
             "    if sections:", "    if False:"),
    Mutation("lean allows any axiom", "backends/lean4.py",
             "    offending = [name for name in axioms if name not in ALLOWED_AXIOMS]",
             "    offending = []"),
    Mutation("lean unparseable audit treated as a pass", "backends/lean4.py",
             "    if axioms is None:\n        return ERROR, (",
             "    if False:\n        return ERROR, ("),
    Mutation("easycrypt admit detection disabled", "backends/easycrypt.py",
             "        if mentions_admit(entry.read_text(encoding=\"utf-8\", errors=\"replace\")):",
             "        if False:"),
    Mutation("easycrypt axiom enumeration ignores comments", "backends/easycrypt.py",
             "    return tuple(_AXIOM_RE.findall(strip_comments(text)))",
             "    return tuple(_AXIOM_RE.findall(text))"),
    Mutation("easycrypt pins a toolchain with no solver set", "backends/easycrypt.py",
             "        if not solvers:", "        if False:"),
    # --- the easycrypt tag-to-commit pin ---
    Mutation("moved easycrypt tag ignored", "toolchains.py",
             "    if not problems and observed != expected:", "    if False:"),
    Mutation("commit sha shape check disabled", "toolchains.py",
             "        if not isinstance(value, str) or not FULL_SHA.match(value):",
             "        if False:"),
    Mutation("commit checker exits zero on problems", "toolchains.py",
             "EXIT_PROBLEMS = 1", "EXIT_PROBLEMS = 0"),
    Mutation("recorded commit blanked", "toolchains.yaml",
             'rev_commit: "ad94f3fcbec39332c5c531f91ad64f8d4c7365fb"', 'rev_commit: ""',
             tests_override="tests/test_toolchains_file.py", path="toolchains.yaml"),
    Mutation("commit check moved inside the install guard", "gate.yml",
             '          rm -rf "$RUNNER_TEMP/easycrypt"\n'
             '          git clone --depth 1 --branch "${EC_REV}" "${EC_GIT}" '
             '"$RUNNER_TEMP/easycrypt"\n'
             '          ec_commit=$(git -C "$RUNNER_TEMP/easycrypt" rev-parse HEAD)\n'
             '          python -m zk_lab_core.toolchains --check-easycrypt-commit '
             '"${ec_commit}"\n'
             "          if ! command -v easycrypt >/dev/null; then\n",
             "          if ! command -v easycrypt >/dev/null; then\n"
             '            rm -rf "$RUNNER_TEMP/easycrypt"\n'
             '            git clone --depth 1 --branch "${EC_REV}" "${EC_GIT}" '
             '"$RUNNER_TEMP/easycrypt"\n'
             '            ec_commit=$(git -C "$RUNNER_TEMP/easycrypt" rev-parse HEAD)\n'
             '            python -m zk_lab_core.toolchains --check-easycrypt-commit '
             '"${ec_commit}"\n',
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("commit check allowed to fail the step harmlessly", "gate.yml",
             'python -m zk_lab_core.toolchains --check-easycrypt-commit "${ec_commit}"',
             'python -m zk_lab_core.toolchains --check-easycrypt-commit "${ec_commit}" || true',
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("commit check removed from the workflow", "gate.yml",
             '          python -m zk_lab_core.toolchains --check-easycrypt-commit '
             '"${ec_commit}"\n',
             "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    # --- what opam built, as opposed to what upstream now says ---
    Mutation("installed easycrypt commit never checked", "toolchains.py",
             "    if args.check_installed_easycrypt_commit:", "    if False:"),
    Mutation("opam answering nothing treated as nothing wrong", "toolchains.py",
             "        problems += easycrypt_commit_problems(observed, recorded, "
             "origin=INSTALLED)",
             "        problems += (easycrypt_commit_problems(observed, recorded, "
             "origin=INSTALLED)\n"
             "                     if observed else [])"),
    # The fail-open path itself: opam prints nothing and exits 0 when the
    # switch's sources checkout is gone. If that empty answer never reaches the
    # checker, nothing downstream can refuse it.
    Mutation("installed commit never actually read from opam", "toolchains.py",
             "    return run(OPAM_SHOW_SOURCE_HASH).strip()", '    return ""'),
    Mutation("installed check asks about a switch the workflow does not create",
             "toolchains.py", 'OPAM_SWITCH = "ec"', 'OPAM_SWITCH = "default"'),
    Mutation("the two checks report success indistinguishably", "toolchains.py",
             '    INSTALLED: "opam, so this is the build that will check the proofs",',
             '    INSTALLED: "the clone, so the tag still resolves here upstream",'),
    Mutation("installed commit check removed from the workflow", "gate.yml",
             "          python -m zk_lab_core.toolchains "
             "--check-installed-easycrypt-commit\n",
             "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("installed commit check allowed to fail the step harmlessly", "gate.yml",
             "python -m zk_lab_core.toolchains --check-installed-easycrypt-commit",
             "python -m zk_lab_core.toolchains --check-installed-easycrypt-commit || true",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    # Moved earlier rather than deleted: on a cold run nothing is installed yet,
    # so opam answers nothing and the check reds a correct build.
    Mutation("installed commit checked before anything is installed", "gate.yml",
             '          opam install -y "why3.${WHY3_VERSION}" "alt-ergo.${ALT_ERGO_VERSION}"\n',
             '          opam install -y "why3.${WHY3_VERSION}" "alt-ergo.${ALT_ERGO_VERSION}"\n'
             "          python -m zk_lab_core.toolchains "
             "--check-installed-easycrypt-commit\n",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    # --- the Lean commit, recorded since 001 and read since 002-FINISH-9 ---
    Mutation("lean commit never checked", "toolchains.py",
             "    if args.check_lean_commit:", "    if False:"),
    Mutation("lean commit shape check disabled", "toolchains.py",
             "        if not isinstance(value, str) or not LEAN_COMMIT.match(value):",
             "        if False:"),
    Mutation("a different lean build under the same toolchain name ignored", "toolchains.py",
             "    if not problems and observed != expected:\n"
             "        problems.append(\n"
             '            f"lean reports commit {observed}',
             "    if False:\n"
             "        problems.append(\n"
             '            f"lean reports commit {observed}'),
    # The shim exits 0 when it fails, so an empty read has to survive to the
    # checker rather than being swallowed where it is produced.
    Mutation("lean version never actually read", "toolchains.py",
             '    return match.group(1) if match else ""', '    return "8f9843a4a5fe"'),
    Mutation("recorded lean abbreviation no longer abbreviates the recorded sha",
             "toolchains.yaml",
             'lean_commit_full: "8f9843a4a5fe1b0c2f24c74097f296e2818771ee"',
             'lean_commit_full: "0000000000000000000000000000000000000000"',
             tests_override="tests/test_toolchains_file.py", path="toolchains.yaml"),
    Mutation("lean commit check removed from the workflow", "gate.yml",
             "          python -m zk_lab_core.toolchains --check-lean-commit\n", "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("lean commit check allowed to fail the step harmlessly", "gate.yml",
             "python -m zk_lab_core.toolchains --check-lean-commit",
             "python -m zk_lab_core.toolchains --check-lean-commit || true",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("elan version no longer recorded", "gate.yml",
             "          elan --version\n", "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    # --- CAVEATS.md, and the requirement it puts on paper repositories ---
    Mutation("caveats link removed from the README", "README.md",
             "**[CAVEATS.md](CAVEATS.md) is part of the gate.**", "",
             tests_override="tests/test_caveats.py", path="README.md"),
    Mutation("a caveat quietly dropped", "CAVEATS.md",
             "\n## 9. ", "\n9. ",
             tests_override="tests/test_caveats.py", path="CAVEATS.md"),
    Mutation("paper-repo report requirement dropped from CAVEATS", "CAVEATS.md",
             "if-no-files-found: error", "if-no-files-found: ignore",
             tests_override="tests/test_caveats.py", path="CAVEATS.md"),
    Mutation("paper-repo report requirement dropped from the workflow", "gate.yml",
             "if-no-files-found: error", "if-no-files-found: ignore",
             tests_override="tests/test_caveats.py",
             path=".github/workflows/gate.yml"),
    # The mirror image: core made to fail on its own missing report. Anchored on
    # the indented step line, because the comment above it quotes the same value.
    Mutation("core made to fail on a report it never writes", "gate.yml",
             "          if-no-files-found: ignore", "          if-no-files-found: error",
             tests_override="tests/test_caveats.py",
             path=".github/workflows/gate.yml"),
    Mutation("pin no longer printed before the clone", "gate.yml",
             "          python -m zk_lab_core.toolchains --print-easycrypt-pin\n",
             "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    Mutation("git version no longer recorded before the clone", "gate.yml",
             "          git --version\n", "",
             tests_override="tests/test_toolchains_file.py",
             path=".github/workflows/gate.yml"),
    # Resolving a measured version-dependent behaviour to one machine's answer.
    Mutation("one git version dropped from the record", "toolchains.yaml",
             "  #   git 2.43.0\n"
             "  #     Note: switching to 'ad94f3fcbec39332c5c531f91ad64f8d4c7365fb'.\n",
             "",
             tests_override="tests/test_toolchains_file.py",
             path="toolchains.yaml"),
)


def run_one(mutation: Mutation, work: Path) -> tuple[bool, str]:
    shutil.rmtree(work, ignore_errors=True)
    shutil.copytree(
        REPO, work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv")
    )
    target = work / mutation.target
    text = target.read_text(encoding="utf-8")
    if mutation.old not in text:
        return False, "mutation pattern not found; this file is stale"
    target.write_text(text.replace(mutation.old, mutation.new, 1), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "--no-header",
         "-p", "no:cacheprovider", mutation.tests],
        cwd=work,
        capture_output=True,
        text=True,
        check=False,
    )
    summary = next(
        (ln for ln in reversed(result.stdout.splitlines()) if "passed" in ln or "failed" in ln),
        "no pytest summary",
    )
    return result.returncode != 0, summary


def main() -> int:
    work = Path("/tmp/zk-lab-core-mutation")
    holes: list[str] = []
    for mutation in MUTATIONS:
        caught, summary = run_one(mutation, work)
        if not caught:
            holes.append(mutation.name)
        print(f"  {'CAUGHT' if caught else 'SURVIVED':9} {mutation.name}  ->  {summary}")
    shutil.rmtree(work, ignore_errors=True)
    print()
    if holes:
        print(f"{len(holes)} mutation(s) survived; these rules are not gated:")
        for hole in holes:
            print(f"  - {hole}")
        return 1
    print(f"all {len(MUTATIONS)} mutations caught")
    return 0


if __name__ == "__main__":
    sys.exit(main())

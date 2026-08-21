"""The single entry point for every experiment.

The runner's contract is narrow: either it produces a run directory from which
the result can be reconstructed, or it refuses to start and writes nothing. It
never produces a half-recorded run, because a run directory that looks complete
but is missing its provenance is indistinguishable, later, from one that is not.

Everything that could make a result irreproducible is a refusal, not a warning:
an uncommitted change in the tree or in a proof-system dependency, a params
block that is absent or incomplete, a dependency checkout that is not under
version control. The one escape hatch is --allow-dirty, and it stamps the run
record loudly enough that nobody can mistake such a run for a clean one.

Run:
    python -m zk_lab_core.run_experiment --config experiment.yaml
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import secrets
import shlex
import shutil
import socket
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from . import violations as V

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_USAGE = 2

RUNS_DIRNAME = "40-runs"
TIMESTAMP_FORMAT = "%Y%m%dT%H%M%SZ"

#: Every key the resolved config carries. Values here are the defaults; keys
#: whose default is None must be supplied by the config file.
DEFAULTS: dict[str, Any] = {
    "slug": None,
    "seed": None,
    "params": None,
    "command": None,
    "proof_system_deps": {},
    "env": {},
    "timeout_seconds": 3600,
}

#: The params block must carry at least these, explicitly. They are the
#: parameters that decide whether two runs are measuring the same thing.
REQUIRED_PARAMS: tuple[str, ...] = (
    "curve",
    "field",
    "security_level_bits",
    "circuit_size",
    "proof_system",
    "proof_system_commit",
)
POSITIVE_INT_PARAMS = frozenset({"security_level_bits", "circuit_size"})

DIRTY_MARKER = "DIRTY -- the working tree was not clean; this run is NOT reproducible from git"


class Refusal(Exception):
    """The run must not start.

    Carries a code as well as prose. Tests assert on the code, because a test
    that only checks for a non-zero exit cannot tell a runner that refused for
    the stated reason from one that refused for an unrelated one, and would stay
    green either way.
    """

    def __init__(self, code: str, message: str) -> None:
        if code not in V.REGISTRY:
            raise KeyError(f"refusal code {code!r} is not in the registry")
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# environment description
# ---------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cpu_model() -> str | None:
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("model name"):
                return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or None


def _ram_bytes() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return None


# ---------------------------------------------------------------------------
# git
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, check=False
    )


def _require_git_repo(path: Path) -> str:
    if shutil.which("git") is None:
        raise Refusal(
            V.NOT_A_GIT_REPO,
            "git is not on PATH; a run without a git SHA cannot be reproduced",
        )
    probe = _git(path, "rev-parse", "HEAD")
    if probe.returncode != 0:
        raise Refusal(
            V.NOT_A_GIT_REPO,
            f"{path} is not a git repository with a commit "
            f"({probe.stderr.strip()}); a run must be anchored to a commit",
        )
    return probe.stdout.strip()


def _dirty_files(repo: Path, ignore: Path | None = None) -> list[str]:
    """Uncommitted paths, untracked ones included. Run outputs are not source."""
    status = _git(repo, "status", "--porcelain")
    if status.returncode != 0:
        raise Refusal(
            V.NOT_A_GIT_REPO, f"cannot read git status of {repo}: {status.stderr.strip()}"
        )
    entries: list[str] = []
    ignored_prefix = None
    if ignore is not None:
        try:
            ignored_prefix = str(ignore.resolve().relative_to(repo.resolve())) + "/"
        except ValueError:
            ignored_prefix = None
    for line in status.stdout.splitlines():
        name = line[3:].strip().strip('"')
        if ignored_prefix and name.startswith(ignored_prefix):
            continue
        entries.append(line.rstrip())
    return entries


# ---------------------------------------------------------------------------
# config and params
# ---------------------------------------------------------------------------


def _load_config(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise Refusal(V.CONFIG_INVALID, f"config file {path} does not exist")
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise Refusal(
            V.CONFIG_INVALID, f"config file {path} is not well-formed YAML: {exc}"
        ) from exc
    if not isinstance(raw, dict):
        raise Refusal(V.CONFIG_INVALID, f"config file {path} must contain a mapping")
    unknown = set(raw) - set(DEFAULTS)
    if unknown:
        raise Refusal(
            V.CONFIG_INVALID,
            f"config file {path} has unknown key(s) {', '.join(sorted(unknown))}; "
            f"known keys are {', '.join(sorted(DEFAULTS))}",
        )
    resolved: dict[str, Any] = {}
    for key, default in DEFAULTS.items():
        value = raw.get(key, default)
        resolved[key] = dict(default) if value is None and isinstance(default, dict) else value
    return resolved


def _check_params(config: dict[str, Any]) -> dict[str, Any]:
    params = config.get("params")
    if params is None:
        raise Refusal(
            V.PARAMS_ABSENT,
            "the config has no 'params' block. It is required and must be explicit: "
            f"{', '.join(REQUIRED_PARAMS)}",
        )
    if not isinstance(params, dict):
        raise Refusal(V.PARAMS_ABSENT, "'params' must be a mapping")

    missing = [key for key in REQUIRED_PARAMS if key not in params]
    if missing:
        raise Refusal(
            V.PARAMS_INCOMPLETE,
            f"the params block is incomplete; absent: {', '.join(missing)}. "
            "Every one of these must be stated explicitly, because two runs that "
            "disagree on any of them are not measuring the same thing.",
        )
    for key in REQUIRED_PARAMS:
        value = params[key]
        if value is None:
            raise Refusal(V.PARAMS_INVALID, f"params.{key} is null; it must be stated explicitly")
        if key in POSITIVE_INT_PARAMS:
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise Refusal(
                    V.PARAMS_INVALID, f"params.{key} must be a positive integer, got {value!r}"
                )
        elif not isinstance(value, str) or not value.strip():
            hint = ""
            if isinstance(value, int | float):
                # A commit SHA of all digits is valid hex and valid YAML int.
                hint = (
                    f". YAML read it as a {type(value).__name__}; quote it as "
                    f'"{value}" if it is meant to be a string'
                )
            raise Refusal(
                V.PARAMS_INVALID,
                f"params.{key} must be a non-empty string, got {value!r}{hint}",
            )
    return params


def _canonical_params_bytes(params: dict[str, Any]) -> bytes:
    """Sorted keys so that config key order cannot change the hash."""
    return (json.dumps(params, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# dependencies
# ---------------------------------------------------------------------------


def _python_deps() -> list[str]:
    seen = {
        dist.metadata["Name"]: dist.version
        for dist in metadata.distributions()
        if dist.metadata["Name"]
    }
    return [f"{name}=={version}" for name, version in sorted(seen.items(), key=lambda kv: kv[0])]


@dataclass(frozen=True)
class DepCheckout:
    name: str
    path: str
    sha: str
    dirty_files: tuple[str, ...]

    @property
    def dirty(self) -> bool:
        return bool(self.dirty_files)


def _proof_system_deps(config: dict[str, Any]) -> list[DepCheckout]:
    declared = config.get("proof_system_deps") or {}
    if not isinstance(declared, dict):
        raise Refusal(
            V.CONFIG_INVALID, "'proof_system_deps' must be a mapping of name to checkout path"
        )
    out: list[DepCheckout] = []
    for name, raw_path in sorted(declared.items()):
        path = Path(str(raw_path)).expanduser()
        if not path.is_dir():
            raise Refusal(
                V.DEP_PATH_MISSING, f"proof-system dependency {name!r}: {path} is not a directory"
            )
        sha = _git(path, "rev-parse", "HEAD")
        if sha.returncode != 0:
            raise Refusal(
                V.DEP_NOT_A_CHECKOUT,
                f"proof-system dependency {name!r} at {path} is not a git checkout, so its "
                "version cannot be recorded. Every proof-system dependency must be pinned "
                "to a commit.",
            )
        out.append(
            DepCheckout(name, str(path), sha.stdout.strip(), tuple(_dirty_files(path)))
        )
    return out


def _deps_lock_text(deps: list[DepCheckout]) -> str:
    lines = [
        "# zk-lab-core deps.lock",
        f"# python {platform.python_version()} ({platform.python_implementation()})",
        "",
        "[python]",
        *_python_deps(),
        "",
        "[proof-system]",
    ]
    if deps:
        lines += [
            f"{d.name}\t{d.path}\t{d.sha}\t{'dirty' if d.dirty else 'clean'}" for d in deps
        ]
    else:
        lines.append("# none declared")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# the plan
# ---------------------------------------------------------------------------


@dataclass
class Plan:
    root: Path
    runs_root: Path
    config: dict[str, Any]
    params: dict[str, Any]
    params_bytes: bytes
    params_hash: str
    git_sha: str
    dirty_files: list[str]
    dep_dirty: list[str]
    seed: int
    seed_origin: str
    deps_lock: str
    slug: str
    command: list[str]
    invoking_command: str
    identity_hash: str = ""
    repeat_of: str | None = None
    dirty: bool = field(init=False)

    def __post_init__(self) -> None:
        self.dirty = bool(self.dirty_files or self.dep_dirty)


_SLUG_OK = set("abcdefghijklmnopqrstuvwxyz0123456789-_")


def build_plan(
    config_path: Path, root: Path, runs_dir: Path | None, allow_dirty: bool, invoking: str
) -> Plan:
    """Resolve and check everything. Raises Refusal rather than writing anything."""
    root = root.resolve()
    runs_root = (runs_dir.resolve() if runs_dir else root / RUNS_DIRNAME)

    config = _load_config(config_path)

    slug = config.get("slug")
    if not isinstance(slug, str) or not slug.strip():
        raise Refusal(
            V.SLUG_INVALID, "the config must set a non-empty 'slug'; it names the run directory"
        )
    slug = slug.strip()
    if not set(slug) <= _SLUG_OK:
        raise Refusal(
            V.SLUG_INVALID,
            f"slug {slug!r} may use only lowercase letters, digits, '-' and '_', "
            "so that run directory names stay portable",
        )

    command = config.get("command")
    if (
        not isinstance(command, list)
        or not command
        or not all(isinstance(part, str) for part in command)
    ):
        raise Refusal(
            V.COMMAND_INVALID, "the config must set 'command' to a non-empty list of strings"
        )

    params = _check_params(config)
    params_bytes = _canonical_params_bytes(params)

    git_sha = _require_git_repo(root)
    tree_dirty = _dirty_files(root, ignore=runs_root)
    deps = _proof_system_deps(config)
    dep_dirty = [f"{d.name} ({d.path})" for d in deps if d.dirty]

    if (tree_dirty or dep_dirty) and not allow_dirty:
        detail = []
        if tree_dirty:
            detail.append("working tree:\n  " + "\n  ".join(tree_dirty))
        if dep_dirty:
            detail.append("proof-system dependencies: " + ", ".join(dep_dirty))
        raise Refusal(
            V.DIRTY_TREE,
            "refusing to run: uncommitted changes mean this run cannot be reconstructed "
            "from its git SHA.\n"
            + "\n".join(detail)
            + "\nCommit them, or pass --allow-dirty and accept that the run record will "
            "carry a DIRTY marker.",
        )

    seed_value = config.get("seed")
    if seed_value is None:
        seed, seed_origin = secrets.randbits(64), "generated"
    elif isinstance(seed_value, bool) or not isinstance(seed_value, int):
        raise Refusal(V.SEED_INVALID, f"'seed' must be an integer, got {seed_value!r}")
    else:
        seed, seed_origin = seed_value, "config"

    deps_lock = _deps_lock_text(deps)

    plan = Plan(
        root=root,
        runs_root=runs_root,
        config=config,
        params=params,
        params_bytes=params_bytes,
        params_hash=_sha256(params_bytes),
        git_sha=git_sha,
        dirty_files=tree_dirty,
        dep_dirty=dep_dirty,
        seed=seed,
        seed_origin=seed_origin,
        deps_lock=deps_lock,
        slug=slug,
        command=list(command),
        invoking_command=invoking,
    )
    plan.identity_hash = _identity_hash(plan)
    plan.repeat_of = _find_completed_repeat(plan)
    return plan


def _identity_hash(plan: Plan) -> str:
    """What makes two invocations 'the same run'.

    Not the timestamp, and not the run directory name. Two invocations are the
    same run when the code, the parameters, the seed and the dependency set all
    match; a run whose seed was generated therefore never repeats, which is
    correct rather than unfortunate.
    """
    identity = {
        "git_sha": plan.git_sha,
        "dirty": bool(plan.dirty_files or plan.dep_dirty),
        "params_hash": plan.params_hash,
        "config": _sha256(
            json.dumps(plan.config, sort_keys=True, default=str).encode("utf-8")
        ),
        "seed": plan.seed,
        "deps": _sha256(plan.deps_lock.encode("utf-8")),
    }
    return _sha256(json.dumps(identity, sort_keys=True).encode("utf-8"))


def _find_completed_repeat(plan: Plan) -> str | None:
    if not plan.runs_root.is_dir():
        return None
    for candidate in sorted(plan.runs_root.iterdir()):
        manifest = candidate / "manifest.json"
        if not manifest.is_file():
            continue
        try:
            record = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if record.get("status") == "complete" and record.get("identity_hash") == plan.identity_hash:
            return candidate.name
    return None


# ---------------------------------------------------------------------------
# execution
# ---------------------------------------------------------------------------


def _allocate_run_dir(plan: Plan, stamp: str) -> Path:
    base = f"{stamp}-{plan.slug}"
    candidate = plan.runs_root / base
    suffix = 2
    while candidate.exists():
        candidate = plan.runs_root / f"{base}.{suffix:02d}"
        suffix += 1
    candidate.mkdir(parents=True)
    return candidate


def _manifest(plan: Plan, run_dir: Path, started: str) -> dict[str, Any]:
    record: dict[str, Any] = {
        "run_id": run_dir.name,
        "status": "running",
        "git_sha": plan.git_sha,
        "dirty": plan.dirty,
        "dirty_files": plan.dirty_files,
        "dirty_dependencies": plan.dep_dirty,
        "started_utc": started,
        "ended_utc": None,
        "hostname": socket.gethostname(),
        "cpu_model": _cpu_model(),
        "ram_bytes": _ram_bytes(),
        "invoking_command": plan.invoking_command,
        "params_hash": plan.params_hash,
        "identity_hash": plan.identity_hash,
        "seed": plan.seed,
        "seed_origin": plan.seed_origin,
        "python_version": platform.python_version(),
        "zk_lab_core_version": __version__,
        "command": plan.command,
        "command_returncode": None,
    }
    if plan.dirty:
        record["DIRTY"] = DIRTY_MARKER
    return record


def execute(plan: Plan) -> int:
    started = _now()
    stamp = datetime.now(UTC).strftime(TIMESTAMP_FORMAT)
    run_dir = _allocate_run_dir(plan, stamp)
    raw_dir = run_dir / "raw"
    raw_dir.mkdir()

    (run_dir / "params.json").write_bytes(plan.params_bytes)
    (run_dir / "config.yaml").write_text(
        yaml.safe_dump(plan.config, sort_keys=True, default_flow_style=False), encoding="utf-8"
    )
    (run_dir / "deps.lock").write_text(plan.deps_lock, encoding="utf-8")
    (run_dir / "seed.txt").write_text(f"{plan.seed}\n", encoding="utf-8")
    if plan.dirty:
        (run_dir / "DIRTY").write_text(
            DIRTY_MARKER
            + "\n\nuncommitted in the tree:\n"
            + "\n".join(plan.dirty_files or ["(none)"])
            + "\n\ndirty dependencies:\n"
            + "\n".join(plan.dep_dirty or ["(none)"])
            + "\n",
            encoding="utf-8",
        )

    record = _manifest(plan, run_dir, started)
    _write_manifest(run_dir, record)

    env = {
        **os.environ,
        **{str(k): str(v) for k, v in (plan.config.get("env") or {}).items()},
        "ZK_RUN_DIR": str(run_dir),
        "ZK_RAW_DIR": str(raw_dir),
        "ZK_SEED": str(plan.seed),
        "ZK_PARAMS_FILE": str(run_dir / "params.json"),
        "ZK_PARAMS_HASH": plan.params_hash,
    }

    failure: tuple[str, str] | None = None
    try:
        completed = subprocess.run(
            plan.command,
            cwd=plan.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=plan.config.get("timeout_seconds"),
            check=False,
        )
        (raw_dir / "stdout.log").write_text(completed.stdout, encoding="utf-8")
        (raw_dir / "stderr.log").write_text(completed.stderr, encoding="utf-8")
        record["command_returncode"] = completed.returncode
        if completed.returncode != 0:
            failure = (V.COMMAND_FAILED, f"the experiment command exited {completed.returncode}")
    except subprocess.TimeoutExpired:
        record["command_returncode"] = None
        limit = plan.config["timeout_seconds"]
        failure = (V.COMMAND_TIMEOUT, f"the experiment command exceeded timeout_seconds={limit}")
    except OSError as exc:
        failure = (V.COMMAND_FAILED, f"the experiment command could not be started: {exc}")

    metrics = run_dir / "metrics.json"
    if failure is None:
        if not metrics.is_file():
            failure = (
                V.METRICS_MISSING,
                "the experiment command left no metrics.json in the run directory; "
                "a run that produced no metrics has produced no evidence",
            )
        else:
            try:
                json.loads(metrics.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                failure = (V.METRICS_INVALID, f"metrics.json is not readable JSON: {exc}")

    record["ended_utc"] = _now()
    record["status"] = "failed" if failure else "complete"
    if failure:
        record["failure_code"], record["failure"] = failure
    _write_manifest(run_dir, record)

    if failure:
        print(f"run {run_dir.name} FAILED [{failure[0]}]: {failure[1]}", file=sys.stderr)
        return EXIT_REFUSED
    print(f"run {run_dir.name} complete (params_hash {plan.params_hash})")
    return EXIT_OK


def _write_manifest(run_dir: Path, record: dict[str, Any]) -> None:
    (run_dir / "manifest.json").write_text(
        json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="zk-run-experiment",
        description="Run one experiment, or refuse and write nothing.",
    )
    p.add_argument("--config", type=Path, required=True, help="experiment config YAML")
    p.add_argument("--root", type=Path, default=Path.cwd(), help="repository root (default: cwd)")
    p.add_argument("--runs-dir", type=Path, default=None, help=f"default: <root>/{RUNS_DIRNAME}")
    p.add_argument(
        "--allow-dirty",
        action="store_true",
        help="run despite uncommitted changes, stamping a DIRTY marker into the record",
    )
    p.add_argument("--dry-run", action="store_true", help="check everything, write nothing")
    p.add_argument(
        "--force", action="store_true", help="run even if an identical run already completed"
    )
    return p


def main(argv: Sequence[str] | None = None) -> int:
    effective = list(argv) if argv is not None else sys.argv[1:]
    args = _parser().parse_args(effective)
    invoking = shlex.join([Path(sys.argv[0]).name, *effective])

    try:
        plan = build_plan(args.config, args.root, args.runs_dir, args.allow_dirty, invoking)
    except Refusal as refusal:
        print(f"REFUSED [{refusal.code}]: {refusal}", file=sys.stderr)
        return EXIT_REFUSED

    if plan.dirty:
        print(DIRTY_MARKER, file=sys.stderr)

    if plan.repeat_of and not args.force:
        print(
            f"identical run already completed as {plan.repeat_of} "
            f"(identity {plan.identity_hash[:12]}); nothing to do. Use --force to repeat it."
        )
        return EXIT_OK

    if args.dry_run:
        print(
            json.dumps(
                {
                    "would_write_under": str(plan.runs_root),
                    "slug": plan.slug,
                    "git_sha": plan.git_sha,
                    "dirty": plan.dirty,
                    "params_hash": plan.params_hash,
                    "identity_hash": plan.identity_hash,
                    "seed": plan.seed,
                    "seed_origin": plan.seed_origin,
                    "command": plan.command,
                },
                indent=2,
            )
        )
        return EXIT_OK

    return execute(plan)


def cli() -> None:
    sys.exit(main())


if __name__ == "__main__":
    cli()

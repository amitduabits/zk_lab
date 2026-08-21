"""Tests for the experiment runner.

The runner's job is to make a run reproducible or refuse to start. Most of these
tests are therefore refusals: they assert that the runner exits non-zero and
writes nothing, because a half-written run directory is worse than no run.

Each refusal test names the code it expects rather than settling for a non-zero
exit. That distinction is not cosmetic. Several of the runner's rules overlap --
a command that crashes usually also leaves no metrics.json, and a directory that
is not a git checkout also cannot report its status -- so a test that only
watched the exit code would stay green with the rule it names switched off,
caught incidentally by a neighbouring rule. tools/mutation_check.py found
exactly that, four times, before these assertions were tightened.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest
import yaml

from conftest import SILENT_COMMAND, params, run_dirs
from zk_lab_core import violations as V

# --------------------------------------------------------------------------
# The happy path, so the refusals below mean something
# --------------------------------------------------------------------------


def test_clean_tree_run_succeeds_and_writes_every_artifact(make_config, run_experiment, git_repo):
    outcome = run_experiment(make_config())
    assert outcome.exit_code == 0, outcome.output
    (run,) = run_dirs(git_repo)
    for artifact in ("manifest.json", "config.yaml", "params.json", "deps.lock",
                     "seed.txt", "metrics.json"):
        assert (run / artifact).is_file(), f"{artifact} missing from {run}"
    assert (run / "raw").is_dir()
    assert (run / "raw" / "trace.txt").read_text() == "trace"


def test_run_directory_is_named_utc_timestamp_then_slug(make_config, run_experiment, git_repo):
    run_experiment(make_config(slug="my-sweep"))
    (run,) = run_dirs(git_repo)
    assert run.parent.name == "40-runs"
    stamp, _, slug = run.name.partition("-")
    assert slug == "my-sweep"
    assert len(stamp) == 16 and stamp.endswith("Z") and stamp[8] == "T", stamp


def test_manifest_carries_the_required_provenance(make_config, run_experiment, git_repo):
    run_experiment(make_config())
    (run,) = run_dirs(git_repo)
    manifest = json.loads((run / "manifest.json").read_text())
    for key in ("git_sha", "dirty", "started_utc", "ended_utc", "hostname",
                "cpu_model", "ram_bytes", "invoking_command", "params_hash"):
        assert key in manifest, f"manifest is missing {key}"
    assert len(manifest["git_sha"]) == 40
    assert manifest["dirty"] is False
    assert manifest["started_utc"].endswith("Z")
    assert manifest["ended_utc"].endswith("Z")


# --------------------------------------------------------------------------
# Refusal: a dirty tree
# --------------------------------------------------------------------------


def test_dirty_tree_is_refused(make_config, run_experiment, git_repo, dirty):
    dirty()
    outcome = run_experiment(make_config())
    outcome.assert_rejected(V.DIRTY_TREE)
    assert run_dirs(git_repo) == [], "a refused run must leave no directory behind"


def test_allow_dirty_runs_and_stamps_the_record(make_config, run_experiment, git_repo, dirty):
    dirty()
    outcome = run_experiment(make_config(), "--allow-dirty")
    assert outcome.exit_code == 0, outcome.output
    (run,) = run_dirs(git_repo)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["dirty"] is True
    assert "DIRTY" in json.dumps(manifest), "the marker must be loud in the manifest"
    assert (run / "DIRTY").is_file(), "a bare `ls` of the run must show that it is dirty"
    assert manifest["dirty_files"], "the manifest must name what was uncommitted"


def test_outside_a_git_repository_is_refused(tmp_path: Path, make_config, run_experiment):
    elsewhere = tmp_path / "not-a-repo"
    elsewhere.mkdir()
    run_experiment(make_config(), root=elsewhere).assert_rejected(V.NOT_A_GIT_REPO)
    assert not (elsewhere / "40-runs").exists()


def test_a_repository_with_no_commits_is_refused(tmp_path: Path, make_config, run_experiment):
    """`git init` with nothing committed yet.

    The tree is clean, so the dirtiness rule has nothing to say; only the
    requirement that the run be anchored to a commit stands between this and a
    run record whose git_sha is the empty string.
    """
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    subprocess.run(["git", "-C", str(fresh), "init", "-q", "-b", "main"], check=True)
    run_experiment(make_config(), root=fresh).assert_rejected(V.NOT_A_GIT_REPO)
    assert not (fresh / "40-runs").exists()


def test_an_untracked_file_makes_the_tree_dirty(make_config, run_experiment, git_repo):
    (git_repo / "scratch.py").write_text("# not committed\n", encoding="utf-8")
    outcome = run_experiment(make_config())
    outcome.assert_rejected(V.DIRTY_TREE)
    assert run_dirs(git_repo) == []


def test_run_outputs_do_not_make_the_tree_dirty(make_config, run_experiment, git_repo):
    """Otherwise the first run would poison every run after it."""
    assert run_experiment(make_config(name="a.yaml", seed=1)).exit_code == 0
    assert run_experiment(make_config(name="b.yaml", seed=2)).exit_code == 0
    assert len(run_dirs(git_repo)) == 2


def test_a_dirty_proof_system_dependency_is_refused(
    make_config, run_experiment, git_repo, dep_repo
):
    dep, _ = dep_repo("halo2-like")
    (dep / "src.rs").write_text("// edited, uncommitted\n", encoding="utf-8")
    config = make_config(proof_system_deps={"halo2-like": str(dep)})
    # An uncommitted change in a dependency is as unrecoverable as one in the tree.
    run_experiment(config).assert_rejected(V.DIRTY_TREE)
    assert run_experiment(config, "--allow-dirty").exit_code == 0


# --------------------------------------------------------------------------
# Refusal: the params block
# --------------------------------------------------------------------------

_REQUIRED_PARAMS = [
    "curve", "field", "security_level_bits", "circuit_size",
    "proof_system", "proof_system_commit",
]


def test_absent_params_block_is_refused(make_config, run_experiment, git_repo):
    config = make_config()
    data = yaml.safe_load(config.read_text())
    del data["params"]
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    run_experiment(config).assert_rejected(V.PARAMS_ABSENT)
    assert run_dirs(git_repo) == []


@pytest.mark.parametrize("key", _REQUIRED_PARAMS)
def test_incomplete_params_block_is_refused(key, make_config, run_experiment, git_repo):
    incomplete = params()
    del incomplete[key]
    run_experiment(make_config(params=incomplete)).assert_rejected(V.PARAMS_INCOMPLETE)
    assert run_dirs(git_repo) == []


@pytest.mark.parametrize("key", _REQUIRED_PARAMS)
def test_null_param_is_refused(key, make_config, run_experiment, git_repo):
    run_experiment(make_config(params=params(**{key: None}))).assert_rejected(V.PARAMS_INVALID)
    assert run_dirs(git_repo) == []


@pytest.mark.parametrize("key", ["curve", "field", "proof_system", "proof_system_commit"])
def test_blank_string_param_is_refused(key, make_config, run_experiment, git_repo):
    run_experiment(make_config(params=params(**{key: "   "}))).assert_rejected(V.PARAMS_INVALID)


def test_an_all_digit_commit_is_refused_with_a_hint_to_quote_it():
    """A commit SHA of all digits is valid hex and also a valid YAML integer, so
    it silently arrives as an int. Refusing is right; refusing without saying why
    sends people hunting."""
    from zk_lab_core.run_experiment import Refusal, _check_params

    with pytest.raises(Refusal) as caught:
        _check_params({"params": params(proof_system_commit=1111111111111111111111)})
    assert "quote it" in str(caught.value)


@pytest.mark.parametrize("key", ["security_level_bits", "circuit_size"])
@pytest.mark.parametrize("bad", [0, -1, "128", 1.5, True])
def test_non_positive_integer_param_is_refused(key, bad, make_config, run_experiment):
    run_experiment(make_config(params=params(**{key: bad}))).assert_rejected(V.PARAMS_INVALID)


def test_extra_params_are_kept_and_hashed(make_config, run_experiment, git_repo):
    run_experiment(make_config(params=params(lookup_table_rows=64)))
    (run,) = run_dirs(git_repo)
    written = json.loads((run / "params.json").read_text())
    assert written["lookup_table_rows"] == 64


# --------------------------------------------------------------------------
# params_hash
# --------------------------------------------------------------------------


def test_params_hash_is_the_sha256_of_the_params_file_as_written(
    make_config, run_experiment, git_repo
):
    """Anyone must be able to confirm the hash with sha256sum params.json."""
    run_experiment(make_config())
    (run,) = run_dirs(git_repo)
    on_disk = hashlib.sha256((run / "params.json").read_bytes()).hexdigest()
    assert json.loads((run / "manifest.json").read_text())["params_hash"] == on_disk


def test_params_hash_is_stable_across_key_order(make_config, run_experiment, git_repo):
    ordered = params()
    reversed_order = dict(reversed(list(ordered.items())))
    run_experiment(make_config(name="a.yaml", params=ordered, seed=1))
    run_experiment(make_config(name="b.yaml", params=reversed_order, seed=2))
    hashes = {
        json.loads((run / "manifest.json").read_text())["params_hash"]
        for run in run_dirs(git_repo)
    }
    assert len(hashes) == 1, "key order in the config must not change the params hash"


def test_params_hash_changes_when_a_param_changes(make_config, run_experiment, git_repo):
    run_experiment(make_config(name="a.yaml", seed=1))
    run_experiment(make_config(name="b.yaml", seed=2, params=params(circuit_size=2048)))
    hashes = {
        json.loads((run / "manifest.json").read_text())["params_hash"]
        for run in run_dirs(git_repo)
    }
    assert len(hashes) == 2


# --------------------------------------------------------------------------
# Resolved config, deps.lock, seed
# --------------------------------------------------------------------------


def test_config_is_written_fully_resolved_with_defaults(make_config, run_experiment, git_repo):
    from zk_lab_core.run_experiment import DEFAULTS

    run_experiment(make_config())
    (run,) = run_dirs(git_repo)
    resolved = yaml.safe_load((run / "config.yaml").read_text())
    for key, value in DEFAULTS.items():
        assert key in resolved, f"default {key} absent from the resolved config"
        if key not in ("slug", "seed", "params", "command"):
            assert resolved[key] == value


def test_deps_lock_records_python_packages(make_config, run_experiment, git_repo):
    run_experiment(make_config())
    (run,) = run_dirs(git_repo)
    text = (run / "deps.lock").read_text()
    assert "PyYAML==" in text


def test_deps_lock_records_proof_system_dependency_shas(
    make_config, run_experiment, git_repo, dep_repo
):
    dep, sha = dep_repo("halo2-like")
    run_experiment(make_config(proof_system_deps={"halo2-like": str(dep)}))
    (run,) = run_dirs(git_repo)
    text = (run / "deps.lock").read_text()
    assert "halo2-like" in text and sha in text


def test_proof_system_dependency_that_is_not_a_git_checkout_is_refused(
    make_config, run_experiment, git_repo, tmp_path
):
    plain = tmp_path / "plain"
    plain.mkdir()
    config = make_config(proof_system_deps={"x": str(plain)})
    run_experiment(config).assert_rejected(V.DEP_NOT_A_CHECKOUT)
    assert run_dirs(git_repo) == []


def test_absent_proof_system_dependency_path_is_refused(make_config, run_experiment, git_repo):
    config = make_config(proof_system_deps={"x": "/nowhere/at/all"})
    run_experiment(config).assert_rejected(V.DEP_PATH_MISSING)


def test_explicit_seed_is_written_verbatim(make_config, run_experiment, git_repo):
    run_experiment(make_config(seed=987654321))
    (run,) = run_dirs(git_repo)
    assert (run / "seed.txt").read_text().strip() == "987654321"


def test_absent_seed_is_generated_and_recorded(make_config, run_experiment, git_repo):
    config = make_config()
    data = yaml.safe_load(config.read_text())
    del data["seed"]
    config.write_text(yaml.safe_dump(data), encoding="utf-8")
    assert run_experiment(config).exit_code == 0
    (run,) = run_dirs(git_repo)
    assert (run / "seed.txt").read_text().strip().isdigit()
    assert json.loads((run / "manifest.json").read_text())["seed_origin"] == "generated"


# --------------------------------------------------------------------------
# The experiment command itself
# --------------------------------------------------------------------------


def test_command_that_writes_no_metrics_is_a_failed_run(make_config, run_experiment, git_repo):
    outcome = run_experiment(make_config(command=SILENT_COMMAND))
    outcome.assert_rejected(V.METRICS_MISSING)
    (run,) = run_dirs(git_repo)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["failure_code"] == V.METRICS_MISSING


def test_command_that_exits_non_zero_is_a_failed_run(make_config, run_experiment, git_repo):
    """The command writes a perfectly good metrics.json and *then* fails.

    Written this way on purpose: if the command produced no metrics, the missing
    metrics.json would fail the run on its own and this test would pass without
    the exit-status rule existing at all.
    """
    import sys as _sys

    failing = [
        _sys.executable,
        "-c",
        (
            "import os,pathlib;"
            "(pathlib.Path(os.environ['ZK_RUN_DIR'])/'metrics.json').write_text('{}');"
            "raise SystemExit(3)"
        ),
    ]
    outcome = run_experiment(make_config(command=failing))
    outcome.assert_rejected(V.COMMAND_FAILED)
    (run,) = run_dirs(git_repo)
    manifest = json.loads((run / "manifest.json").read_text())
    assert manifest["status"] == "failed"
    assert manifest["command_returncode"] == 3
    assert (run / "metrics.json").is_file(), "the metrics were written; the exit status is why"


def test_stdout_and_stderr_are_captured_into_raw(make_config, run_experiment, git_repo):
    import sys as _sys

    noisy = [
        _sys.executable,
        "-c",
        (
            "import json,os,pathlib,sys;"
            "print('hello-stdout');print('hello-stderr',file=sys.stderr);"
            "run=pathlib.Path(os.environ['ZK_RUN_DIR']);"
            "(run/'metrics.json').write_text('{}')"
        ),
    ]
    run_experiment(make_config(command=noisy))
    (run,) = run_dirs(git_repo)
    assert "hello-stdout" in (run / "raw" / "stdout.log").read_text()
    assert "hello-stderr" in (run / "raw" / "stderr.log").read_text()


# --------------------------------------------------------------------------
# --dry-run
# --------------------------------------------------------------------------


def test_dry_run_writes_nothing(make_config, run_experiment, git_repo):
    outcome = run_experiment(make_config(), "--dry-run")
    assert outcome.exit_code == 0, outcome.output
    assert run_dirs(git_repo) == []


def test_dry_run_still_refuses_bad_params(make_config, run_experiment, git_repo):
    """A dry run that accepts what a real run would reject is worthless."""
    incomplete = params()
    del incomplete["curve"]
    outcome = run_experiment(make_config(params=incomplete), "--dry-run")
    outcome.assert_rejected(V.PARAMS_INCOMPLETE)


def test_dry_run_still_refuses_a_dirty_tree(make_config, run_experiment, dirty):
    dirty()
    run_experiment(make_config(), "--dry-run").assert_rejected(V.DIRTY_TREE)


# --------------------------------------------------------------------------
# Idempotence
# --------------------------------------------------------------------------


def test_identical_second_invocation_creates_no_second_run(make_config, run_experiment, git_repo):
    config = make_config()
    assert run_experiment(config).exit_code == 0
    first = run_dirs(git_repo)
    second = run_experiment(config)
    assert second.exit_code == 0, second.output
    assert run_dirs(git_repo) == first, "an identical run must not be repeated"


def test_force_repeats_an_identical_run(make_config, run_experiment, git_repo):
    config = make_config()
    run_experiment(config)
    run_experiment(config, "--force")
    assert len(run_dirs(git_repo)) == 2


def test_changed_params_are_not_treated_as_a_repeat(make_config, run_experiment, git_repo):
    run_experiment(make_config(name="a.yaml"))
    run_experiment(make_config(name="b.yaml", params=params(circuit_size=99)))
    assert len(run_dirs(git_repo)) == 2


def test_changed_seed_is_not_treated_as_a_repeat(make_config, run_experiment, git_repo):
    run_experiment(make_config(name="a.yaml", seed=1))
    run_experiment(make_config(name="b.yaml", seed=2))
    assert len(run_dirs(git_repo)) == 2


def test_a_failed_run_is_not_treated_as_a_completed_repeat(make_config, run_experiment, git_repo):
    """Otherwise one failure would permanently suppress every retry."""
    config = make_config(command=SILENT_COMMAND)
    assert run_experiment(config).exit_code != 0
    assert run_experiment(config).exit_code != 0
    assert len(run_dirs(git_repo)) == 2

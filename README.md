# zk-lab-core

The shared substrate for the group's ZK research output. This repository holds
the experiment runner, the claim schema, all verifiers, the CI workflow, and the
skill protocols. It holds nothing else.

## The core / corpus / paper split

**core** — this repository. Mechanism, not content. The experiment runner, the
claim schema, every verifier, the CI gate, the skill protocols. It is installed,
never edited, by the repositories below.

**corpus** — the accumulated evidence produced by running core: run directories
under `40-runs/`, claim files, proof artifacts, machine-check reports. The corpus
lives with whatever produces it and is addressed by the identifiers core defines
(`run_ids`, `params_hash`, claim `id`). Core defines the shape of the corpus and
the checks over it; core does not contain a corpus.

**paper** — one repository per paper. It pins a version of core:

```toml
dependencies = ["zk-lab-core==0.1.0"]
```

and supplies everything paper-specific: the claims, the configs, the proofs, the
prose. A paper repo calls core's entry points; it does not reimplement them.

Nothing paper-specific belongs in this repository. No claims beyond the two
entries in `schema.md` that are explicitly marked EXAMPLE, no golden data, no
results, no prose.

## Core principle

Every artifact must be mechanically checkable: the acceptance criterion is a
command that exits non-zero when violated.

If a property cannot be expressed as such a command, this repository says so
explicitly rather than shipping a check that appears to verify it. A verifier
that passes when it should fail is worse than no verifier. Where a check
necessarily approximates, the approximation is named in the record it emits, so
that a passing result never claims more than it established.

## Entry points

| Command | Purpose |
|---|---|
| `zk-validate-claims` | Structural and dependency validation of claim files |
| `zk-run-experiment`  | The single entry point for every experiment |

## Run directories

`zk-run-experiment` writes to `40-runs/<UTC-timestamp>-<slug>/`:

| File | Contents |
|---|---|
| `manifest.json` | git SHA, dirty flag, UTC start and end, hostname, CPU model, RAM, invoking command, `params_hash`, seed and its origin, status |
| `config.yaml` | the fully resolved config, defaults included |
| `params.json` | the explicit parameter block, canonical JSON with sorted keys |
| `deps.lock` | every installed python distribution, and the commit of every declared proof-system dependency |
| `seed.txt` | the seed actually used |
| `raw/` | `stdout.log`, `stderr.log`, and whatever the experiment writes |
| `metrics.json` | written by the experiment. A run without it is a failed run. |

`params_hash` is `sha256(params.json)` over the bytes on disk, so anyone can
confirm it with `sha256sum params.json`.

The runner refuses, and writes nothing at all, when the tree or any declared
proof-system dependency has uncommitted changes, when the root is not a git
repository with a commit, when the params block is absent or incomplete, or when
a declared dependency is not a git checkout. `--allow-dirty` overrides the first
of those and stamps a `DIRTY` file and a `DIRTY` manifest key into the run, so a
dirty run cannot be mistaken for a clean one at a glance.

Two invocations are the *same run* when the commit, the params, the seed, the
resolved config and the dependency set all match. An identical run that already
completed is not repeated; `--force` repeats it anyway. A run whose seed was
generated rather than pinned never matches an earlier one, which is correct: it
is not the same run.

## Layout

```
src/zk_lab_core/     package
tests/               one test per failure mode, each asserting a non-zero exit
tools/               mutation_check.py -- proves the failure modes are gated
schema.md            field-by-field documentation of the claim schema
.github/workflows/   the gate
```

### On testing the tests

Every verifier rule is covered by a test that asserts both a non-zero exit and
the *specific* violation code. `tools/mutation_check.py` disables each rule in
turn and confirms the suite turns red; a mutation that survives means the suite
would stay green with that rule switched off.

Run it after adding or changing a rule:

```sh
python tools/mutation_check.py
```

It is not part of the gate. It is how you find out whether the gate is real.

## Development

```sh
pip install -e '.[dev]'
ruff check .
pytest
```

## Versioning

Paper repos pin an exact version. Any change to a verifier's verdict for an
unchanged input is a breaking change and takes a version bump, whether or not
the public API moved.

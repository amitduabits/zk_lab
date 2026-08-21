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

## Layout

```
src/zk_lab_core/     package
tests/               one test per failure mode, each asserting a non-zero exit
schema.md            field-by-field documentation of the claim schema
.github/workflows/   the gate
```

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

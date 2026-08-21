# zk-lab-core

The shared substrate for the group's ZK research output. This repository holds
the experiment runner, the claim schema, all verifiers, the CI workflow, and the
skill protocols. It holds nothing else.

**[CAVEATS.md](CAVEATS.md) is part of the gate.** It records what a green run
does *not* establish, and two live holes that a paper repository has to close.
A badge read without it says more than the gate does.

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
| `zk-check-proofs`    | Runs every declared machine check, in every declared assistant |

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

## Proof checking

`zk-check-proofs` runs the check records on every theorem claim, dispatching to
Lean 4, Coq or EasyCrypt. The rules are fail-closed and are not negotiable:

- An absent toolchain is **ERROR**, never SKIP. There is no SKIP in this package.
- A toolchain that is not the one the claim pins is **ERROR**, and the check does
  not run. A proof that checked under a different Mathlib is a different proof.
- A timeout is ERROR. An adapter that raises is ERROR. Anything undetermined is
  ERROR.
- Any FAIL or ERROR exits non-zero.
- `--backend` narrows the run for local work and is **refused when `CI` is set**,
  so the gate cannot be narrowed where it matters. A narrowed local run stamps
  `partial_run: true` into its report.

A `supported` theorem with no check records FAILs unless its id appears in
`unformalized_allowlist.yaml` with a justification, an owner, and an expiry date:

```yaml
allow:
  - id: T-014
    justification: >-
      The paper proof was reviewed by two group members on 2026-08-01.
      Formalisation is scheduled before the camera-ready.
    owner: amit
    added: 2026-08-01
    expires: 2026-12-31
```

Expired entries FAIL. Entries naming no claim FAIL. A malformed allowlist is a
refusal, not an empty allowlist, because the difference between the two is a
typo.

`toolchains.yaml` holds the pinned versions CI provisions, in one place, so a
version change is a corpus-wide event rather than a CI tweak.

### EasyCrypt is pinned to a commit, and it costs something

EasyCrypt is built from the git tag `r2026.07`. A tag is a mutable ref, and the
build records only the tag name: `easycrypt config` answers `git-hash: r2026.07`
because dune-build-info fills it from `git describe`, and a `strings` sweep of
the executable finds neither the commit nor the tag object. So a moved tag would
build different source while the adapter, every claim's `toolchain` pin and
`proofs_report.json` all still read `r2026.07`.

`rev_commit` records the commit the tag resolved to, and the proofs job checks it
twice, because the two checks answer different questions. `git rev-parse HEAD` in
a fresh clone asks *upstream* whether the tag still points there. `opam show
--field=source-hash` asks *this machine* what the installed binary was built
from, which on a warm run came out of the cache and which the clone never
touched. Neither subsumes the other.

Two costs, recorded because they are the price of the above and not defects:

- Every proofs run now needs github.com reachable and the tag present, where a
  warm run previously needed neither. A tag deleted or renamed upstream kills
  `git clone --branch` with exit 128 *before* any checker runs, so the pin is
  printed on the line before the clone; otherwise that failure names nothing.
- A moved ref reds a warm run whose cached binary is still the one that was
  exercised. That is a supply-chain alarm about upstream, not a statement about
  that run's toolchain. The installed-commit check is the one that speaks about
  the run.

### Every paper repository must set `ZK_REQUIRE_CLAIMS=1`

Core sets it to `0`, and that is correct here: core holds no claims, so the
claims and proof steps have nothing to check and say so out loud.

Carried into a paper repository, that default is the exact failure this
repository exists to prevent. `ZK_REQUIRE_CLAIMS=0` with a claims glob that
matches nothing produces a proof gate that passes having verified nothing, and
it looks identical in the Actions list to one that verified everything. Set it
to `1`, where an empty glob is a hard failure.

This is a requirement on the paper template in instruction 004, recorded here
because the observation came from reading a real CI log: the `check_proofs`
step in gate run #3 printed

```
No claim files found. Expected in core, which holds no claims.
```

and exited zero, which is right for core and would be a lie anywhere else.

### And `if-no-files-found: error` on the report upload

The same requirement, in the step that uploads `proofs_report.json`. That step
runs `if: always()` because the report is most worth having on a red run, and
core sets `if-no-files-found: ignore` because core produces no report and should
not fail for its absence. Together, in a paper repository, those two settings
cancel: `check_proofs` returns before writing the report in three places -- a
`--backend` narrowing refused under CI, an unknown backend, and claims that do
not validate -- and in exactly those failures the artifact explaining why is
absent without a word in the log.

`ZK_REQUIRE_CLAIMS=1` should already make a *green* run unable to leave the
report missing. That is an inference about a code path; `error` is a command that
exits non-zero. Set both. This is the second requirement on the paper template in
instruction 004, and `gate.yml` carries it at the step so a repository that
copies the workflow copies the warning.

### Cross-checking

Each theorem is reported as `UNFORMALIZED`, `SINGLE`, or `CROSSCHECKED`, where
CROSSCHECKED needs a passing primary plus a passing crosscheck in a **different**
assistant: two runs of the same one share its bugs. This is reported into
`proofs_report.json` and never gated on. How much corroboration a theorem
deserves is a judgement about that theorem, and this repository has no business
making it.

### What the EasyCrypt backend does and does not establish

EasyCrypt has no analogue of Coq's `Print Assumptions` or Lean's
`#print axioms`. There is no command that computes the transitive axiom closure
of a named lemma, so "unproved axioms reachable from the target" cannot be
checked as such, and this repository does not pretend to.

The rule here is reconciliation instead. In EasyCrypt an `axiom` is how a
cryptographic assumption is *stated*, not a hole in the trust chain, so failing
on any axiom in scope would fail every sound development. The adapter enumerates
the axioms it can see, and the dispatcher compares that list against the claim's
own `assumption` field: an axiom the claim does not declare is a FAIL, and a
declared assumption with no axiom behind it is a FAIL too.

The enumeration is file-scope -- the entry plus local `.ec` files reachable from
its `require` lines -- and every record says so in
`evidence["axiom_scope"]`. A PASS from this backend never claims a closure it did
not compute.

An EasyCrypt result is also trust-relative to the SMT solvers that discharged it,
and EasyCrypt does not report which solvers ran for a given goal. The record
carries the *configured* solver set, under that name.

## Layout

```
src/zk_lab_core/          package
src/zk_lab_core/backends/ one adapter per proof assistant; they shell out
tests/                    one test per failure mode, each asserting a non-zero exit
tests/fixtures/           a PASS/FAIL pair per assistant, run by the CI proof job
tools/                    mutation_check.py -- proves the failure modes are gated
schema.md                 field-by-field documentation of the claim schema
toolchains.yaml           the pinned assistant versions CI provisions
.github/workflows/        the gate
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

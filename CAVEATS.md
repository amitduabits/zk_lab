# What a green gate does not establish

Read this next to the badge, not after it.

Instruction 002 is complete: the `proofs` job provisions Lean 4, Coq and
EasyCrypt at the versions `toolchains.yaml` names, refuses to run narrower than
the claims declare, and four deliberate RED branches were pushed on 2026-08-21
and observed failing for the reason each was built to demonstrate. What follows
is what a green run still does **not** mean.

Two of these are live holes rather than limitations, and both become
requirements on the paper template in instruction 004. They are marked **004**.

---

## 1. `check_proofs` has never checked a claim in CI

Core holds no claims by design, so on every run to date the step has printed

```
No claim files found. Expected in core, which holds no claims.
```

and exited zero. `ZK_REQUIRE_CLAIMS=1` has never been set in a real run.
Everything claim-level -- the allowlist, expiry, cross-check classification, the
report -- rests on unit tests plus three toolchain-marked live tests that build
their claims in `tmp_path`. None of it has been exercised against a claims tree
on disk. The first paper repository is what establishes it.

## 2. **004** A missing `proofs_report.json` is silent on every run

The upload step carries `if: always()`, which is deliberate: the report is most
worth having when the job went red. It also carries `if-no-files-found: ignore`,
which cancels that out. Verbatim from the branch-4 run:

```
No files were found with the provided path: proofs_report.json.
No artifacts will be uploaded.
```

`check_proofs` returns before writing the report in three places -- `--backend`
refused under CI, an unknown backend, and claims that do not validate. All three
exit non-zero, so the job is red; and in exactly those cases the artifact that
would say why is absent, without a word in the log.

For core this is correct: there is nothing to report and no reason to fail on
its absence. **A paper repository must set `if-no-files-found: error`.** With
`ZK_REQUIRE_CLAIMS=1` a green run should already be unable to leave the report
missing -- but that is an inference about a code path, and `error` is a command
that exits non-zero. Set both. `gate.yml` says so at the step, so a paper repo
that copies the file copies the warning.

## 3. The four RED branches are a demonstration, not a standing check

They were pushed once and observed to fail. Nothing in this repository re-runs
them, and deleting the branches removes the evidence with them.

What *is* standing is narrower: the fixtures are gated, because `main`'s
toolchain tests assert that `Good.v` and `Good.lean` PASS and that
`with_axiom.ec` reconciles, so a fixture drifting into a broken state fails
`main`. That the gate *notices* a broken fixture is a historical fact about four
runs on one day. `tools/mutation_check.py` is the re-runnable analogue and
covers the verifier rules; it does not cover the fixtures.

## 4. **004** `run_experiment` has never run in CI

The gate runs `ruff`, the partition check, `pytest`, `validate_claims` and
`check_proofs`. It does not run the experiment runner.

This is not an open-ended gap, it is a missing half. The runner is the empirical
side of the same apparatus the proof gate covers on the formal side: every
refusal code it has -- `dirty-tree`, `not-a-git-repo`, `params-incomplete`,
`dep-not-a-checkout`, `metrics-missing`, `command-failed` -- is established by
unit tests only, and no CI run has ever produced a run record, a manifest or a
`deps.lock`. **Exercising it end to end in CI belongs early in instruction 004**,
not at the end: a paper repo's first real run is a bad place to discover that the
runner's refusals only ever ran against `tmp_path`.

## 5. The fixtures are trivial, and the adapters have only been shown on trivia

`plus_zero_right`, `int_refl`, `excluded_middle_holds`. Nothing establishes how
the adapters behave on a development with real dependencies.

- `mathlib_rev` has been `null` on every run, so the Lean adapter's
  `lake-manifest.json` reading has never been exercised against a pinned Mathlib.
- EasyCrypt's axiom scope is the entry plus its *local* `require`s.
  `requires_treated_as_library` has been empty in every real run, so the
  over-approximation boundary -- the place where the scope caveat actually bites
  -- has never been crossed against the real toolchain.

### 5a. No check has ever timed out

Worth its own line rather than a bullet. Against these fixtures a timeout is
unsurprising to have never seen: no Lean check has taken more than a few seconds
and no EasyCrypt compile more than two. Against a real Mathlib development, with
`timeout_seconds=1800` and a cold `lake build`, **this becomes the most likely
unexercised failure path in the whole gate** -- and it is the one whose handling
matters most, because a timeout must read as ERROR ("we did not get an answer we
can trust") and never as FAIL ("the assistant answered and the answer is bad").
That distinction is stub-tested only.

## 6. A green proofs job is a statement about closure, not about correctness

It means: three assistants were present at their pinned versions, they were asked
about the declared targets, and they reported those targets closed under their
own foundations. It does not mean the formal statement says what the paper's
English says. Nothing here can check that, and `check_proofs` does not try.

For EasyCrypt it means less again: `admit` detection is lexical, the axiom set is
reconciled rather than audited, and the result is trust-relative to the six
configured solvers, which the record names as *configured* rather than as *used*.

## 7. Cross-checking is reported and has never been observed

`CROSSCHECKED` needs a passing primary plus a passing crosscheck in a *different*
assistant. The classification is unit-tested; no CI run has produced one, because
every live test is single-backend. The first theorem formalised twice establishes
it.

## 8. `pinned` versus `asserted` has not been tested by an image bump

`coq 8.18.0` and `Z3 4.8.12` come from `ubuntu-24.04`; they are asserted after the
fact. Every run so far used image `20260816.277.1`. That an image bump fails the
job loudly rather than silently changing the toolchain is a design intention, not
an observation.

One thing seen in passing that will eventually trigger it: `why3 config detect`
reports `Found prover Coq version 8.18.0, but no Why3 libraries were compiled for
it`. If an image ever ships those libraries, Coq becomes a seventh prover, the
solver set stops matching, and the job reds -- correctly, and for a reason that
lives in the runner image rather than in this repository.

## 9. The EasyCrypt commit checks have only ever passed

002-FINISH-8 added two: the clone against upstream, and opam's record against the
pin. Both have been green on every real run. Their failure paths were measured
locally -- wrong sha, abbreviated, uppercase, empty, and opam answering nothing
with the switch's `sources/easycrypt` removed -- and are gated by the mutation
harness. None has fired on a runner.

- No run has occurred with `r2026.07` pointing anywhere but `ad94f3f`, so the
  supply-chain alarm has never alarmed.
- The `git clone --branch` exit-128 path (tag deleted or renamed) was measured
  locally and never seen in CI.
- Branch 4 deleted the installed-commit step, so its fail-open refusal has never
  executed on a runner at all.

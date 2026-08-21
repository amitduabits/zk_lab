# Backend fixtures

One project per assistant, each holding a pair: a declaration that must PASS and
one that must FAIL because it is admitted.

These are the smallest developments that exercise the real thing. They are not
mocks. An adapter that passes its parser tests but has never run its own fixture
pair has not been shown to work, which is why `tests/test_backends.py` marks the
fixture tests `toolchain` and turns a skip into a failure when `CI` is set.

| Assistant | Fixture | Expected | Why |
|---|---|---|---|
| Coq | `coq/Good.v` | PASS | `Print Assumptions` reports *Closed under the global context* |
| Coq | `coq/Admitted.v` | FAIL | `Admitted` becomes an axiom, and `coqc` still exits 0 |
| Lean 4 | `lean4/Fixtures/Good.lean` | PASS | audit reports no axioms |
| Lean 4 | `lean4/Fixtures/Classical.lean` | PASS | audit reports exactly Lean's three foundational axioms, which are permitted |
| Lean 4 | `lean4/Fixtures/Sorried.lean` | FAIL | audit reports `sorryAx` |
| EasyCrypt | `easycrypt/good.ec` | PASS | no axiom in scope, no `admit` |
| EasyCrypt | `easycrypt/admitted.ec` | FAIL | `admit` |
| EasyCrypt | `easycrypt/with_axiom.ec` | depends | the axiom is reconciled against the claim's `assumption[]` |

`Classical.lean` exists because without it PASS is only ever observed on a target
that depends on no axioms at all. That is the easy case, and it leaves the
distinction the gate actually rests on -- these three axioms are the foundation,
anything else is a hole -- untested against a real toolchain.

## What has actually been run

| Assistant | Status |
|---|---|
| Coq 8.18.0 | Run. PASS, FAIL naming the admitted lemma, ERROR on an unknown target. |
| Lean 4.9.0 (elan 4.2.3) | Run. PASS with no axioms, PASS with the three permitted axioms, FAIL naming `sorryAx`, ERROR on an unknown constant. |
| EasyCrypt | See the row below; updated as of the run that established it. |

Two things that run established, and that the adapters now depend on:

- `coqc` exits 0 on an admitted theorem and prints `Axioms:`. An adapter that
  trusted the exit status would pass every `Admitted` lemma.
- `lake build` exits 0 on a file containing `sorry`; it only warns. And elan's
  shims print `error: no default toolchain configured` and **still exit 0**, so
  exit status is not a usable signal anywhere near the Lean toolchain.

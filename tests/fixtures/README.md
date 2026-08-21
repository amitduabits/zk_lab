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
| Lean 4 | `lean4/Fixtures/Sorried.lean` | FAIL | audit reports `sorryAx` |
| EasyCrypt | `easycrypt/good.ec` | PASS | no axiom in scope, no `admit` |
| EasyCrypt | `easycrypt/admitted.ec` | FAIL | `admit` |
| EasyCrypt | `easycrypt/with_axiom.ec` | depends | the axiom is reconciled against the claim's `assumption[]` |

The Coq fixtures were run and their exact output recorded. The Lean 4 and
EasyCrypt fixtures have **never been executed**: neither toolchain was available
where they were written. They are best-effort and the first CI run that
provisions those toolchains is what establishes them.

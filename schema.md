# Claim schema

A claims file is a YAML mapping with a single top-level key, `claims`, holding a
list. Every entry is one claim. Two families exist, selected by `kind`.

```yaml
claims:
  - kind: empirical
    ...
  - kind: theorem
    ...
```

## Presence discipline

**Every key listed for a family must be physically present in the document.**
Some keys accept the literal `null`; none may be omitted.

This is not pedantry. A theorem whose `machine_checked` list is written out and
empty says out loud that the proof is not formalized, and a reviewer sees it. A
theorem that simply lacks the key says the same thing invisibly. The loader
therefore distinguishes an absent key from a present one and the validator
rejects the absent one (`missing-field`, or `machine-checked-key-absent` for the
field where this matters most). Keys the schema does not define are rejected too
(`unknown-field`), so that a typo cannot silently disable a check.

## Common fields

Both families carry these.

| Field | Type | Null allowed | Meaning |
|---|---|---|---|
| `kind` | string | no | `empirical` or `theorem`. Selects the family. |
| `id` | string | no | Stable identifier, unique across all loaded files. `depends_on` resolves against it. Changing an id is a breaking change to every claim that depends on it. |
| `text` | string | no | The claim itself, stated so that its truth or falsity is decidable in principle. Not a topic, not a title. |
| `status` | string | no | One of `supported`, `partial`, `unsupported`, `contradicted`. |
| `scope` | string | no | **What was not covered.** The negative space: the parameter ranges not swept, the adversary classes not modelled, the platforms not measured. May not be empty or whitespace. A scope that reads "none" is a claim that the result is universal, and will be read that way. |
| `falsifier` | string | no | The observation that would break the claim. Concrete enough that someone could go and look for it. May not be empty or whitespace. |
| `depends_on` | list of strings | no (use `[]`) | Ids of claims this one rests on. The graph must be acyclic, and a `supported` claim may not depend on a claim that is not `supported`. |

### On `status`

| Value | Means |
|---|---|
| `supported` | The evidence named in this claim establishes it within `scope`. |
| `partial` | Some of the claim is established; the rest is not. `scope` must say which is which. |
| `unsupported` | Stated but not yet established. Not a defect; an honest placeholder. |
| `contradicted` | Evidence exists against it. The claim stays in the file rather than being deleted, so the record of what was believed survives. |

## EMPIRICAL fields

| Field | Type | Null allowed | Meaning |
|---|---|---|---|
| `run_ids` | list of strings | no (use `[]`) | Run directory names under `40-runs/` that produced the evidence. Each names a directory the experiment runner wrote. |
| `analysis_ref` | string | yes | Path to the analysis that turns those runs into this claim: a script or notebook, not a description of one. Must exist on disk when non-null. |
| `params_hash` | string | yes | The `sha256` of the `params.json` shared by the runs in `run_ids`, as computed by the experiment runner. Runs that disagree on parameters cannot back one claim, and this is how that is detected. |

## THEOREM fields

| Field | Type | Null allowed | Meaning |
|---|---|---|---|
| `assumption` | list of entries | no | The hardness and setup assumptions the theorem rests on, each a bare string or a mapping (see **Assumptions** below). **Must be non-empty.** A theorem that truly assumes nothing is unconditional and should say so with an explicit entry such as `information-theoretic`; an empty list is far more often an omission than a claim of unconditionality, so it is rejected. For EasyCrypt-backed theorems this list is not documentation only: the checker reconciles it against the axioms in scope of the entry (see below). |
| `model` | string | no | One of `standard`, `ROM`, `AGM`, `GGM`, `CRS`. The idealized model the proof lives in. |
| `setup` | string | no | One of `trusted`, `universal`, `transparent`. |
| `proof_path` | string | yes | Path to the human-readable proof. Must exist on disk when non-null. |
| `machine_checked` | list of check records | no (use `[]`) | The machine checks that audit this theorem, one record per check. An empty list means the proof is not formalized. **The key is always present.** `null` is rejected: it was the pre-amendment spelling and must not quietly pass for `[]`. |
| `extractor_path` | string | yes | Path to the extractor construction, where the theorem asserts knowledge soundness or simulation extractability. `null` when the theorem asserts neither. |

## Assumptions

An assumption entry is either a bare string, which means name-only:

```yaml
assumption:
  - ROM
  - q-DLOG
```

or a mapping, which can also say how each formalisation spells it:

```yaml
assumption:
  - name: q-DLOG
    binds:
      easycrypt: dlog_hard
      lean4: qDLog
      coq: q_dlog
  - ROM
```

| Field | Required | Meaning |
|---|---|---|
| `name` | yes | The assumption as a paper would write it. This is what a reader sees. |
| `binds` | **no** | Per-backend identifiers. Keys must be backends that have an adapter. |

### Why the field is not just a string

It was doing two jobs at once: naming the assumption the way a paper names it,
and naming it the way a formalisation names it. Those are rarely the same word.
A claim that says `q-DLOG` against an EasyCrypt development whose axiom is
`dlog_hard` fails reconciliation **in both directions at once** -- the axiom is
undeclared, and the assumption is unbacked -- and no amount of case or separator
folding helps, because they are different words.

The deeper reason is cross-checking. The same assumption formalised in two
assistants has two different identifiers, and a single string cannot hold both.
Name matching cannot express that situation at all.

Reconciliation compares `binds[<backend>]` when the entry has one for the
backend being checked, and `name` otherwise. A binding is not an escape hatch:
it says *which name to compare*, and a wrong binding still fails.

`binds` is genuinely optional, unlike the presence-required keys elsewhere in
this schema. That discipline exists to make an absence of *evidence* visible; an
assumption with no binding is the ordinary case and its name is right there on
the page, so nothing is hidden by leaving it out.

Today only the EasyCrypt backend consumes bindings, because Lean's and Coq's
permitted axiom sets are intrinsic to the assistant rather than claim-specific.
A `lean4` or `coq` binding is recorded and validated but not yet compared
against anything, and this paragraph is here so that is not mistaken for a check
that runs.

## Check records

Each entry of `machine_checked` audits one declaration in one assistant.

```yaml
machine_checked:
  - backend: lean4
    entry: Proofs/Reduction.lean
    target: Reduction.knowledge_soundness
    toolchain: lean4:4.9.0+mathlib:1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e
    role: primary
  - backend: coq
    entry: Proofs/Reduction.v
    target: Reduction.knowledge_soundness
    toolchain: coq:8.19.2+opam:9f13c2ab4471
    role: crosscheck
```

| Field | Meaning |
|---|---|
| `backend` | `lean4`, `coq` or `easycrypt`. A claim may not name an assistant the dispatcher has no adapter for; that check would never run, and the claim would look checked. |
| `entry` | Path to the file containing the declaration. Must exist. |
| `target` | The **declaration** being audited, not the file. Checking that a file compiles establishes nothing about a particular theorem in it. |
| `toolchain` | The pinned identifier the check must run under. Compared for exact equality against what the adapter observes; a mismatch is an ERROR, never a pass. |
| `role` | `primary` or `crosscheck`. A crosscheck corroborates a primary and cannot stand in for one, so a theorem with a crosscheck and no primary is rejected. |

Two records may not share a `(backend, target)` pair. The same `target` under two
*different* backends is not a duplicate; it is the cross-check, and it is the
point of the field.

### Toolchain identifiers

The pin includes the library revision, not only the assistant version, because a
Lean proof that checked against one Mathlib revision is not the same proof
against another.

| Backend | Form |
|---|---|
| `lean4` | `lean4:<lean version>+mathlib:<git sha>` (the sha comes from `lake-manifest.json`; omit the `+mathlib` part only if the project does not depend on Mathlib) |
| `coq` | `coq:<version>`, or `coq:<version>+opam:<digest>` when external Coq libraries are installed in the switch |
| `easycrypt` | `easycrypt:<version>+why3:<version>+solvers:<name-version,...>` |

An EasyCrypt result is trust-relative to its SMT solver set, so the solvers are
part of the pin rather than an incidental detail of the machine it ran on.

## Path resolution

`analysis_ref`, `proof_path`, `machine_checked` and `extractor_path` are
resolved relative to the validator's `--root` (default: the current directory)
and must exist **as a file** when non-null. A path that does not exist, or that
names a directory, is `missing-path`. Directories are rejected on purpose: a
reference to a directory says the artifact is somewhere inside it, which is not
a thing a checker can confirm.

## Worked examples

The two entries below are the only claims in this repository. They exist to
document the schema and nothing else.

### EXAMPLE — empirical

```yaml
# EXAMPLE ONLY. Not a result. Do not cite, copy into a paper, or treat the
# numbers as measurements; they are placeholders chosen to show the fields.
claims:
  - kind: empirical
    id: EXAMPLE-E-001
    text: >-
      Prover wall-clock time for the example circuit stays below 2x the
      baseline across the swept sizes.
    status: partial
    scope: >-
      Single machine, single thread, one curve. Not swept: multi-threading,
      GPU backends, circuit sizes above the largest swept, and any adversarial
      or worst-case witness distribution. Memory was not measured at all.
    falsifier: >-
      A run at a swept size, on the recorded parameters, whose median prover
      time exceeds 2x the baseline median.
    depends_on: []
    run_ids:
      - 20260101T000000Z-example-sweep
    analysis_ref: null
    params_hash: null
```

`status: partial` and not `supported`, because the `scope` says memory was never
measured while the claim's `text` speaks only of time. The two must be read
together; that is the point of the field.

### EXAMPLE — theorem

```yaml
# EXAMPLE ONLY. Not a theorem anyone has proved. The paths are deliberately
# null so that the entry stands alone.
claims:
  - kind: theorem
    id: EXAMPLE-T-001
    text: >-
      The example argument is knowledge-sound against algebraic adversaries.
    status: unsupported
    scope: >-
      Knowledge soundness only. Says nothing about zero-knowledge, about
      non-algebraic adversaries, or about the concrete extraction loss.
    falsifier: >-
      An algebraic adversary that produces an accepting transcript from which
      the extractor fails to recover a witness with the stated probability.
    depends_on: []
    assumption:
      - q-DLOG
    model: AGM
    setup: universal
    proof_path: null
    machine_checked: []
    extractor_path: null
```

`machine_checked: []` is written out rather than the key being omitted, so that
the absence of a formalization is visible on the page instead of inferred from
silence. A `supported` theorem with an empty list is a separate matter: the
proof checker refuses it unless the claim is named in
`unformalized_allowlist.yaml`.

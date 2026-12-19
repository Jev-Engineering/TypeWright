# ADR 124 — Keep YAML and JSON as Jev source formats

**Decision for [#124](https://github.com/Jev-Engineering/TypeWright/issues/124)**
— Reject a separate `.jev` language for v1. Keep the authoring front end in
TypeWright alongside its models, schema export and [offline lint contract](LINT.md).
Reserve `Box` for a possible future decision type. It has no syntax or
semantics here. This does not reserve identifiers or labels in existing files.

Phase 2 implementation in [#115](https://github.com/Jev-Engineering/TypeWright/issues/115)
is out of scope. Close #125–#128 as **not planned** when this decision lands.
The parser, formatter, editor extension and example ports all depend on adopting
the language. The YAML and JSON examples remain the reference sources.

## What would a new syntax buy?

We compared two ways to review a declaration or a route. Both must preserve
the original public contract, produce the same v1 data and locate mistakes
without printing input values.

* **Strict YAML/JSON plus lint.** Use explicit state types, a versioned model,
  string keys (quote YAML Noul keys), named Choice labels and ordered Score
  lists. Use JSON for graphs with explicit input bindings, typed predicates
  under `all`, output scopes and review policies. This is authoring guidance.
  The existing loaders and validators still decide what compiles. The lint
  contract adds positions, model alias checks and project checks.
* **Dedicated syntax.** A language could give Noul criteria dedicated keywords,
  name a Score scale in the declaration and put a guard next to the stage.
  For instance, a sketch of the billing guard in the support graph is
  `when all(router.department.value eq "billing")`. This groups the producer,
  decision and field on one line and avoids JSON punctuation. It would still
  require the [v1 rules](HIERARCHY_CONTRACT.md) for type compatibility,
  reachability and missing outputs. No code expressions or `or` are needed.

Flat examples already group each goal with its criteria. In
[`support_triage`](../examples/support_triage/usecase.yaml) all three decision
types fit in 33 lines including state and metadata.
[`file_organizer.yaml`](../examples/file_organizer.yaml) pairs Choice and Noul
in 21 lines. [`pr_risk.yaml`](../examples/pr_risk.yaml) pairs Noul and Score in
20. A keyword would avoid YAML's boolean-key trap. D001 targets that error
and JSON already requires quoted keys. The three `flat_source.json` files in
[`examples/hierarchy`](../examples/hierarchy/) also load as `UseCase` and have
the same `fingerprint` as the corresponding graph's `source` object.

## Where the graph complexity lives

We loaded and lowered all seven valid graph sources at revision `4076397`.
Count each authored stage once, including those in definitions, before
expansion. The last two columns test a stronger proposal than shorter guards.
Could a shorthand leaf that retains only name, model, state and decisions
reconstruct the original embedded program using `architect.template_program`?

| Source under examples | Stages | Guarded | Leaves | Exact template | Additional matches with original policies |
|---|---:|---:|---:|---:|---:|
| hierarchy/support/source.json | 6 | 5 | 6 | 6 | 0 |
| hierarchy/pr_risk/source.json | 3 | 0 | 3 | 0 | 2 |
| hierarchy/nested/source.json | 3 | 1 | 1 | 1 | 0 |
| hierarchy_contract/chain.json | 2 | 0 | 2 | 0 | 2 |
| hierarchy_contract/conditional.json | 3 | 2 | 3 | 0 | 3 |
| hierarchy_contract/diamond.json | 3 | 0 | 3 | 0 | 3 |
| hierarchy_contract/nested.json | 3 | 0 | 1 | 0 | 1 |
| **Total** | **23** | **8** | **19** | **7** | **11** |

To reproduce, read each file with `io.load_document`. Sum
`len(canonical(value))` separately over whole documents, stage `when` values
and embedded `program` objects. The totals are 32,359, 992 and 18,384
characters respectively. For each program, pass the four fields above to
`UseCase`, generate the template and call `model_dump(mode="json")`. Compare
its `io.fingerprint` with the original program object's, then retry mismatches
with just the original `policies` restored. No inference is involved.

Guard shorthand helps most in support. In the corpus, guards occupy about 3%
of canonical text and embedded programs about 57%. We did not measure human
reading speed. The strongest case for shorthand is the
18 leaves reproducible with explicit policies. The cost is a new dependency
on the precise wording, ordering and defaults of a particular template
version. A small example of what could be lost is the `min_gate` of 0.0 on
the first two PR risk stages. The template uses 0.8. The `combined`
stage needs two custom Score questions and a weighted binding even with policies retained.
The nested examples already express reuse through one local definition and
two distinct invocation sites.

## Why keep the current profile?

The largest opportunity is generating repetitive leaf data. The existing
template API already does this for authors who want it, and its result can
be reviewed explicitly. Making it part of a grammar would require a stable
expansion contract and a way to express every override. A fully explicit
grammar would leave most of that data in place. Either approach adds a
second parser, escaping rules, formatter and editor tooling. A syntax that
expands one span into many fields also needs a mapping back to the right
source location for every error.

The three invalid contract fixtures illustrate the limits of syntax.
`invalid_incomplete.json` fails the `HierarchySource` model check for final
mappings. `invalid_cycle.json` and `invalid_unbound.json` fail graph validation.
A different spelling still needs these same authorities. The position
contract from #116 can point directly to the source object, stage or
reference. The split, artifact and credential checks also apply independently
of how authors write decisions.

Keep the existing bounded loader, Pydantic and PyYAML in this repository.
No new parser dependency, source map format, runtime semantics or separate
repository is required. Revisit the decision if authoring studies show a
recurring review problem after positioned lint and schema support, or a
prototype makes the weighted join, nested reuse and conditional branches
easier to change while preserving fingerprints and diagnostic positions.

# Offline project lint v1

This is the implementation contract for [epic #115](https://github.com/Jev-Engineering/TypeWright/issues/115).
The command and individual rule families land separately. A clean report
establishes neither accuracy nor calibration, safety, measurement or release approval.

## Invocation and discovery

Use the existing CLI, `typewright lint`. One command keeps discovery and flags
consistent with compile. There is no separate `jevlint` installation.

```sh
typewright lint examples/support_triage
typewright lint examples/file_organizer.yaml
typewright lint examples/hierarchy/support --format sarif --out report.sarif
typewright lint examples/support_triage/usecase.yaml examples/compiled_demo/program.s1.json
typewright lint usecase.yaml --train train.jsonl --validation validation.jsonl \
  --calibration calibration.jsonl --test test.jsonl --min-calibration-samples 10
```

- Supply a project directory (default `.`) or explicit file paths. A directory
  discovers one primary `source.json` (hierarchy), `usecase.yaml`, `usecase.yml`,
  `usecase.json` or `flat_source.json`. Prefer the graph over its flat baseline.
  Look for the four named JSONL splits beside that source, `*.s1.json` artifacts
  and project hygiene inputs in the same directory. Discovery is nonrecursive.
- An explicit YAML/JSON source checks only that source unless accompanied by
  artifacts or split flags. Use one source per invocation to make associations
  unambiguous. Detect graphs by the `systemone-hierarchy-source/v1` format.
  Allow standalone artifacts and `.env` for independent checks. Compare flat
  artifacts only when a flat declaration is available.
- If any split is supplied or discovered, require all four and a source. Never
  infer missing rows. A directory with no recognized inputs, ambiguous primary
  sources, incomplete split arguments or invalid options is a usage error.
- Base Python install with Pydantic and PyYAML only. No optional SDK, DSPy or
  GEPA imports, model calls, network, caches or writes except the requested
  `--out FILE`. Default output goes to stdout.

## Catalog

IDs are stable across formats. **Wrapped** rows use the named authority, with
its exact rejection semantics. **New** rows are additional offline checks.
Examples describe minimal changes to otherwise valid inputs. Location and
severity remain distinct from the process exit code.

| ID | Severity | Origin and purpose | Failing example | Passing example |
|---|---|---|---|---|
| D001 | error | Wrapped · `load_document` requires bounded, unique-key, JSON-compatible objects | duplicate YAML key or unquoted boolean key | distinct string keys |
| D002 | error | Wrapped · `UseCase` enforces fields, identifiers and decision shapes | one Choice option, eleven Score levels or unknown field | two Choice options, three Score levels, quoted Noul keys |
| D003 | error | New preflight · share the `ManagedBackend` alias guard to prevent model drift | `jev-latest`, `jev` or `jev-preview` | `jev-1.13.0` |
| S001 | error | Wrapped · `read_jsonl` requires bounded JSON records matching Example | malformed row | typed record |
| S002 | error | Wrapped · `validate_example` and `project_state` enforce required state and gold contracts | missing required field or wrong label type | complete typed state and labels |
| S003 | error | Wrapped · `read_jsonl` and `assert_disjoint` require nonempty splits | blank train file | one valid train row |
| S004 | error | Wrapped · `assert_disjoint` enforces unique IDs | repeated ID | distinct IDs |
| S005 | error | Wrapped · `assert_disjoint` prevents duplicate projected states | rows differing only in dropped fields | distinct projected inputs |
| S006 | error | Wrapped · `assert_disjoint` isolates nonempty groups between splits | same group in train and test | group confined to train |
| S007 | info | New · identify extra state keys dropped by projection | extra state key | declared keys only |
| S008 | warning | New · flag calibration below `--min-calibration-samples` (default 10) | nine rows at default | ten rows at default |
| H001 | error | Wrapped · `HierarchySource` enforces the v1 graph schema | invalid stage kind or `invalid_incomplete.json` | typed leaf |
| H002 | error | Wrapped · `validate_hierarchy_source` and `lower_hierarchy` enforce references, types, routes, acyclicity, use, final coverage, model and expansion limits | `invalid_cycle.json` or `invalid_unbound.json` | support graph |
| H003 | error | Wrapped · `read_hierarchy_jsonl` and `validate_hierarchy_compile_inputs` enforce graph data and projection isolation | unknown annotation target or repeated static projection across splits | support graph splits |
| A001 | error | Wrapped · `load_artifact` verifies envelope, checksum and typed payload | tampered program | intact envelope |
| A002 | error | Wrapped · `assert_contract` protects the associated flat declaration | changed model after freezing | matching declaration |
| A003 | error | Wrapped · `validate_hierarchy_artifact` enforces frozen graph integrity | invalid frozen reference | valid lowered graph |
| A004 | info | New · surface provenance other than measured before release checks | synthetic or draft | measured |
| P001 | error | New · detect likely credentials in project YAML, JSON, JSONL and `.env` | populated provider key resembling a credential | empty setting or clearly fake test placeholder |

Use D001 for source load failures and A001 for artifact load failures,
except that frozen graph validation inside the loader takes A003. Check
source lowering even without splits.
Shared split checks apply to graph inputs too. S004–S006 report the offending
row and the other row as a related location, even across files. Never rely on
mock scores, rewrite provenance or relax a loader to clear a finding.

## Project hygiene and output files

P001 looks for literal scalar assignments under names such as `TYPESAFE_API_KEY`,
`access_token`, `auth_token`, `client_secret`, `secret_key`, `private_key` and
`password`. Matching ignores case and accepts provider prefixes. Directory
discovery checks visible YAML, JSON and JSONL files and `.env` at the top level.
It does not read the process environment or follow discovered symlinks.
This is a heuristic. Malformed documents, oversize rows, unusual key names
and credentials embedded in ordinary text can escape detection.

Use obviously fake fixtures. Empty or null settings, variable references
(`$NAME` or `${NAME}`) and the following exact case-insensitive placeholders
are exempt after trimming whitespace: `fake`, `dummy`, `placeholder`, `changeme`,
`fake-test-key`, `fake-test-key-not-real`, `test-key-not-real`, and
`obviously-fake-offline-fixture`. Other values containing these words are
still checked. P001 reports the location without the key or value.

Keep `--out` separate from inputs and configuration. Discovered input files
cannot be overwritten. A previous JSON lint report at the output path can
be refreshed after its schema is verified. Prefer an output directory
outside the project for repeated CI runs.

## Privacy, positions and completeness

Report one finding per independently detectable problem. Continue across
rows and files. When an authority must stop early, name the checks skipped
in the diagnostic message. A missing field points to its containing object.
Use the offending key, value, stage, route or reference otherwise. Positions
are one-based lines and Unicode code-point columns, ignoring an initial BOM.
Use 1:1 for a file-wide problem. Preserve JSONL physical lines including blanks.

File paths, coordinates, rule IDs, splits, safe field paths and example IDs
are sufficient context. Never emit state values, gold labels, group IDs,
secrets, source excerpts, suppression reasons or raw exception text. Resolve
Pydantic locations internally. Use fixed safe wording even when a validator's
message, dynamic key or parser error contains input. Apply this to stderr,
all renderers and related locations as well.

## Policy

Severity increases from info to warning to error. The default fail level is
error. Override with `--fail-level info|warning|error`, which takes precedence
over the project's `pyproject.toml`. Read `[tool.typewright.lint]` from the
project directory (first file's parent for explicit inputs). Python 3.11's
TOML reader needs no extra dependency.

```toml
[tool.typewright.lint]
fail_level = "warning"

[[tool.typewright.lint.suppress]]
rule = "S008"
file = "calibration.jsonl"
reason = "Small synthetic demonstration"
```

Match the exact project-relative file and rule, optionally restricted by a
positive integer `line`. JSON and JSONL use this configuration. YAML also
allows a trailing comment on the finding's line, for example
`model: jev-preview  # typewright: ignore D003 -- offline compatibility fixture`.
Only actual comments count. Require a known rule and a nonblank reason.
Invalid configuration or malformed directives are usage errors. Suppressions
remove matching findings from reports and threshold decisions only. They
cannot change compilation, turn an unreadable input into success or alter data.

- **0** — no unsuppressed finding meets the fail level.
- **1** — at least one unsuppressed finding meets it. Malformed content that
  can be diagnosed, including a rejected document or row, is a finding.
- **2** — usage, configuration or load/I/O failure (e.g. inaccessible file),
  taking precedence over findings. Keep operational errors value-free.

## Output contract

Default `--format text` uses `file:line:column: severity rule message` with
related locations following the primary. Use deterministic ordering by file,
position and rule. `--format json` conforms to
[lint-findings.schema.json](../schemas/lint-findings.schema.json). Example
with an unpinned model, a synthetic artifact and a reused example ID:

```json
{
  "version": 1,
  "findings": [
    {"file":"program.s1.json","line":4,"column":5,"rule":"A004","severity":"info","message":"Program is not measured."},
    {"file":"test.jsonl","line":3,"column":2,"rule":"S004","severity":"error","split":"test","message":"Duplicate example ID.","related":[{"file":"train.jsonl","line":1,"column":2}]},
    {"file":"usecase.yaml","line":2,"column":8,"rule":"D003","severity":"error","message":"Pin a versioned model."}
  ]
}
```

`--format sarif` produces SARIF 2.1.0 with one run. Include rule metadata
under `tool.driver.rules` (ID, short description and default level).
Map findings to `results` with `ruleId`, `level`, `message.text` and
`locations[0].physicalLocation`. Encode file paths as URI references, use
`region.startLine` and `region.startColumn`, and set `columnKind` to
`unicodeCodePoints`. Map related rows to `relatedLocations` with distinct
integer IDs. The example above maps as follows.

| ruleId | level | artifactLocation.uri | startLine | startColumn | relatedLocations |
|---|---|---|---|---|---|
| A004 | note | program.s1.json | 4 | 5 | — |
| S004 | error | test.jsonl | 3 | 2 | train.jsonl at 1:2 |
| D003 | error | usecase.yaml | 2 | 8 | — |

Warnings map to `warning`. CI should retain the lint exit status while making
the SARIF available for annotation even when findings fail the threshold.
